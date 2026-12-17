import sys
from pathlib import Path
import unittest
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import recover_nfl_historical_proof as r

class RecoveryTests(unittest.TestCase):
    def fixture(self):
        return {"captured_at":"2026-11-15T10:00:00Z","game_id":"g","player_id":"p","player":"P","target":"REC","odds_type":"standard","line":"2.5","proj":"3","pick":"More","model_pct":"60"}
    def test_original_forecast_and_grade_unchanged(self):
        a={**self.fixture(),"actual":"4","won":"1"}
        b={**self.fixture(),"matchup_evidence":"proof"}
        m=r.exact_merge(a,b)
        self.assertEqual(m["actual"],"4")
        self.assertEqual(m["won"],"1")
        self.assertEqual(m["matchup_evidence"],"proof")
        for field in ("proj","pick","line","team","model_pct","captured_at"):
            self.assertIsNone(r.exact_merge(a,{**b,field:"changed"}))
        self.assertIsNone(r.exact_merge({**a,"matchup_evidence":"different"},b))
    def test_skip_unrelated_capture(self):
        a=self.fixture()
        f=Mock(return_value='{"season":2026,"captured_at":"other"}')
        matches,scanned,conflicts=r.scan({r.identity(a):a},{},f,refs=("x",))
        self.assertEqual(matches,{})
        self.assertEqual(scanned,[])
        f.assert_called_once_with("x","latest_2026.json")

    def test_authenticated_git_object_read(self):
        from unittest.mock import patch
        import subprocess
        ref=r.REFS[0]
        blob=b'{"season":2026}'
        with patch.object(r.subprocess,"run",return_value=subprocess.CompletedProcess([],0)) as run, patch.object(r.subprocess,"check_output",side_effect=[str(len(blob)).encode(),blob]) as output:
            self.assertEqual(r.fetcher()(ref,"latest_2026.json"),blob)
            self.assertEqual(run.call_count,1)
            self.assertEqual(output.call_args_list[-1].args[0],["git","show",ref+":docs/nfl/data/latest_2026.json"])
        with self.assertRaises(ValueError):
            r.fetcher()(ref,"../../secret")

    def test_all_pinned_refs_are_full_and_unique(self):
        import re
        from unittest.mock import patch
        self.assertEqual(len(r.REFS),21)
        self.assertEqual(len(set(r.REFS)),21)
        self.assertTrue(all(re.fullmatch(r"[a-f0-9]{40}", x) for x in r.REFS))
        self.assertIn("7ea55fc6677ff0ed4bab35072f8f5f2b10868ceb",r.REFS)
        with patch.object(r,"REFS",("bad",)):
            with self.assertRaises(ValueError):r.fetcher()

    def test_private_fetch_is_pinned_bounded_and_uses_existing_relay(self):
        import re
        self.assertTrue(r.PRIVATE_REFS)
        self.assertEqual(len(r.PRIVATE_REFS),len(set(r.PRIVATE_REFS)))
        self.assertFalse(set(r.PRIVATE_REFS)&set(r.REFS))
        self.assertTrue(all(re.fullmatch(r"[a-f0-9]{40}",x) for x in r.PRIVATE_REFS))
        public=Mock(return_value=b"public")
        private=Mock(return_value=b"private")
        fetch=r.combined_fetcher("test-token",public,private)
        self.assertEqual(fetch(r.REFS[0],"latest_2026.json"),b"public")
        self.assertEqual(fetch(r.PRIVATE_REFS[0],"latest_2026_00.csv"),b"private")
        private.assert_called_once_with("latest_2026_00.csv","test-token",r.PRIVATE_REFS[0])
        for ref,name in ((r.PRIVATE_REFS[0],"../../secret"),("0"*40,"latest_2026.json")):
            with self.assertRaises(ValueError):fetch(ref,name)
        with self.assertRaises(ValueError):r.combined_fetcher("",public,private)
        private.return_value=b"x"*(16*1024*1024+1)
        with self.assertRaises(ValueError):fetch(r.PRIVATE_REFS[0],"latest_2026.json")

    def test_original_ledger_exact_match_and_conflicting_evidence(self):
        import csv,gzip,tempfile
        a=self.fixture()
        k=r.identity(a)
        schedule={"g":{"kickoff_utc":"2026-11-15T20:00:00Z"}}
        good={**a,"matchup_evidence":"proof"}
        bad={**a,"proj":"4","matchup_evidence":"proof"}
        wrong={**good,"captured_at":"2026-11-15T11:00:00Z"}
        def classify(rows,sched):
            return ["supported"]*len(rows)
        found,counts,conflicts=r.scan_original_ledger({k:a},schedule,[bad,wrong,good],classify)
        self.assertEqual(found[k]["matchup_evidence"],"proof")
        self.assertEqual(counts,{"matching_capture_rows":2,"exact_candidates":1})
        self.assertEqual(conflicts,0)
        found,_,conflicts=r.scan_original_ledger({k:a},schedule,[good,{**good,"matchup_evidence":"different"}],classify)
        self.assertFalse(found)
        self.assertEqual(conflicts,1)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"ledger.csv.gz"
            with gzip.open(path,"wt",encoding="utf-8",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=r.FIELDS)
                writer.writeheader()
                writer.writerow(good)
            self.assertEqual(list(r.original_ledger_rows(path))[0]["matchup_evidence"],"proof")
            with gzip.open(path,"wt",encoding="utf-8") as f:
                f.write("unexpected,header\n")
            with self.assertRaises(ValueError):list(r.original_ledger_rows(path))
