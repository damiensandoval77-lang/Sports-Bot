"""Actual local competing writers cannot replace a newer form or its proof."""
import copy
import datetime as dt
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from scripts import publish_sports_snapshot as pub
from scripts import refresh_current_form as runner
from iphone_bot.fetch_current_form import retry_receipts


class FormPublicationTests(unittest.TestCase):
    def test_exact_form_dependency_contract_and_workflow(self):
        self.assertEqual(pub.OUTPUTS["form"],("docs/current_form.json",))
        patterns=pub.SHARED+pub.EXTRA["form"]+pub.OUTPUTS["form"]
        for path in ("docs/current_form.json","docs/nba_season_schedule_2026_27.json",
                     "docs/nba/verified_historical_start_revisions.json","docs/official_nba_game_ids.json",
                     "docs/verified_final_player_cache.json","iphone_bot/fetch_current_form.py",
                     "iphone_bot/official_form_supplement.py"):
            self.assertTrue(pub.matches(path,patterns),path)
        self.assertFalse(pub.matches("docs/model_learning.json",patterns))
        workflow=(Path(__file__).resolve().parents[1]/".github/workflows/nba-current-form.yml").read_text()
        self.assertIn("python -m scripts.refresh_current_form",workflow)
        self.assertIn("scripts/refresh_current_form.py",workflow)
        self.assertIn("tests.test_form_snapshot_publication",workflow)

    def test_real_concurrent_form_publication(self):
        report="docs/current_form.json"
        for incoming,expected in (("docs/model_learning.json",0),
                (report,75),("docs/nba_season_schedule_2026_27.json",75),
                ("docs/nba/verified_historical_start_revisions.json",75),
                ("docs/official_nba_game_ids.json",75),("docs/verified_final_player_cache.json",75)):
            with self.subTest(incoming=incoming),tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                def git(cwd,*args):
                    return subprocess.check_output(["git","-c","user.name=Test","-c","user.email=test@example.org",*args],
                                                   cwd=cwd,text=True,stderr=subprocess.PIPE)
                def commit(repo,path,value):
                    dest=repo/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(value)
                    git(repo,"add",path);git(repo,"commit","-m",value)
                git(root,"init","-b","main","writer");writer=root/"writer"
                commit(writer,report,"old form")
                git(root,"clone","--bare","writer","origin")
                git(writer,"remote","add","origin",(root/"origin").as_uri())
                git(root,"clone","--depth=1",(root/"origin").as_uri(),"worker");worker=root/"worker"
                git(worker,"config","user.name","Test");git(worker,"config","user.email","test@example.org")
                commit(worker,report,"new complete form")
                commit(writer,incoming,"concurrent input")
                git(writer,"push","origin","main")
                self.assertEqual(pub.publish("form",worker),expected)
                self.assertEqual(git(root/"origin","show","main:"+incoming),"concurrent input")
                self.assertEqual(git(root/"origin","show","main:"+report),
                                 "new complete form" if expected==0 else "concurrent input" if incoming==report else "old form")


class FormRecomputationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.git(self.root,"init","-b","main","writer")
        self.writer=self.root/"writer"
        self.calendar="docs/nba_season_schedule_2026_27.json"
        self.form="docs/current_form.json"
        self.commit(self.writer,self.calendar,json.dumps({"version":1}))
        self.original=self.payload(0,[])
        self.commit(self.writer,self.form,json.dumps(self.original))
        self.git(self.root,"clone","--bare","writer","origin")
        self.origin=self.root/"origin"
        self.git(self.writer,"remote","add","origin",self.origin.as_uri())
        self.git(self.root,"clone","--depth=1",self.origin.as_uri(),"worker")
        self.worker=self.root/"worker"
        self.git(self.worker,"config","user.name","Test")
        self.git(self.worker,"config","user.email","test@example.org")
        self.versions=[]
        self.fetches=0
        self.observation={"canonical_game_id":"one","captured_at":"2026-12-18T06:07:05Z"}

    @staticmethod
    def git(repo,*args):
        return subprocess.check_output(["git","-c","user.name=Test","-c","user.email=test@example.org",*args],
                                       cwd=repo,text=True,stderr=subprocess.PIPE)

    def commit(self,repo,path,value):
        dest=repo/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(value)
        self.git(repo,"add",path);self.git(repo,"commit","-m","test input")

    @staticmethod
    def payload(version,receipts):
        return {"season":"2026-27","log_fields":["date","opponent","PTS","REB","AST","PRA","MIN"],
                "log_games":20,"is_ai":False,"is_prizepicks":False,"observed_player_games":1000,
                "players":[{"log":[["2026-12-17","BOS",1,2,3,6,20]]} for _ in range(80)],
                "input_version":version,"official_form_supplement":{"receipts":receipts}}

    def produce(self,repo,cache):
        version=json.loads((repo/self.calendar).read_text())["version"]
        self.versions.append(version)
        prior=json.loads((repo/self.form).read_text())
        saved=json.loads(cache.read_text()) if cache.exists() else {}
        receipts=retry_receipts(prior,saved)["official_form_supplement"]["receipts"]
        if not receipts:
            self.fetches+=1
            receipts=[copy.deepcopy(self.observation)]
        (repo/self.form).write_text(json.dumps(self.payload(version,receipts)))

    def test_changed_input_is_recomputed_from_new_main_not_replayed(self):
        publications=[]
        def competing(kind,repo):
            if not publications:
                self.commit(self.writer,self.calendar,json.dumps({"version":2}))
                self.git(self.writer,"push","origin","main")
            result=pub.publish(kind,repo)
            publications.append(result)
            return result
        self.assertEqual(runner.run(self.worker,producer=self.produce,publisher=competing),0)
        self.assertEqual(publications,[75,0])
        self.assertEqual(self.versions,[1,2])
        final=json.loads(self.git(self.origin,"show","main:"+self.form))
        self.assertEqual(final["input_version"],2)
        self.assertEqual(final["official_form_supplement"]["receipts"],[self.observation])
        self.assertEqual(self.fetches,1,"a publication race must not re-fetch already captured observations")
        self.assertEqual(len(self.git(self.origin,"rev-list","main","--",self.form).splitlines()),2)

    def test_continued_input_races_stop_after_three_without_stale_overwrite(self):
        def competing(kind,repo):
            self.commit(self.writer,self.calendar,json.dumps({"version":len(self.versions)+1}))
            self.git(self.writer,"push","origin","main")
            return pub.publish(kind,repo)
        self.assertEqual(runner.run(self.worker,producer=self.produce,publisher=competing),75)
        self.assertEqual(self.versions,[1,2,3])
        self.assertEqual(self.fetches,1)
        self.assertEqual(json.loads(self.git(self.origin,"show","main:"+self.form)),self.original)

    def test_competing_form_keeps_its_receipt_when_recomputing(self):
        current={"canonical_game_id":"one","captured_at":"2026-12-18T06:08:00Z"}
        publications=[]
        def competing(kind,repo):
            if not publications:
                self.commit(self.writer,self.form,json.dumps(self.payload(1,[current])))
                self.git(self.writer,"push","origin","main")
            result=pub.publish(kind,repo)
            publications.append(result)
            return result
        self.assertEqual(runner.run(self.worker,producer=self.produce,publisher=competing),0)
        self.assertEqual(publications,[75])
        self.assertEqual(self.versions,[1,1])
        final=json.loads(self.git(self.origin,"show","main:"+self.form))
        self.assertEqual(final["official_form_supplement"]["receipts"],[current])
        self.assertEqual(self.fetches,1)

    def test_nonretry_failure_and_invalid_form_do_not_repeat_production(self):
        publish=Mock(return_value=9)
        self.assertEqual(runner.run(self.worker,producer=self.produce,publisher=publish),9)
        self.assertEqual(self.versions,[1])
        self.assertEqual(publish.call_count,1)
        def invalid(repo,cache):
            self.produce(repo,cache)
            value=json.loads((repo/self.form).read_text());value["is_ai"]=True
            (repo/self.form).write_text(json.dumps(value))
        publish.reset_mock()
        with self.assertRaises(ValueError):runner.run(self.worker,producer=invalid,publisher=publish)
        publish.assert_not_called()
        self.assertEqual(json.loads(self.git(self.origin,"show","main:"+self.form)),self.original)

    def test_retry_cache_preserves_current_receipts_and_revalidates_exact_boxes(self):
        from iphone_bot.tests.test_official_form_supplement import NOW,inputs,snapshot
        from iphone_bot.official_form_supplement import collect
        base,calendar,official,boxes,request=inputs()
        rows,proof=collect(base,"2026-11-09",calendar,official,{},NOW,request)
        cached=snapshot(base,rows,proof)
        previous={"official_form_supplement":{"receipts":[proof["receipts"][0]]}}
        old=copy.deepcopy(cached)
        old["official_form_supplement"]["receipts"][0]["captured_at"]="2000-01-01T00:00:00Z"
        reused=retry_receipts(previous,old)
        self.assertEqual(reused["official_form_supplement"]["receipts"],proof["receipts"])
        self.assertNotIn("players",reused)
        no_network=Mock(side_effect=AssertionError("valid saved receipts must not be fetched"))
        again,receipt=collect(base,"2026-11-09",calendar,official,reused,NOW+dt.timedelta(minutes=1),no_network)
        self.assertEqual(again,rows)
        self.assertEqual(receipt["provider_requests"],0)
        no_network.assert_not_called()
        # A changed independent official ID invalidates the cached raw box;
        # the cache cannot certify an obsolete fixture or coverage claim.
        revised=copy.deepcopy(official);revised["games"][0]["game_id"]="0022699999"
        unavailable=Mock(side_effect=OSError("new exact box unavailable"))
        held,receipt=collect(base,"2026-11-09",calendar,revised,reused,NOW+dt.timedelta(minutes=1),unavailable)
        self.assertEqual(held,[])
        self.assertFalse(receipt["coverage_complete"])
        self.assertEqual(unavailable.call_count,1)


if __name__ == "__main__":
    unittest.main()
