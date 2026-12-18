"""Actual local competing writers cannot replace a newer form or its proof."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import publish_sports_snapshot as pub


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
        self.assertIn("python scripts/publish_sports_snapshot.py form",workflow)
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


if __name__ == "__main__":
    unittest.main()
