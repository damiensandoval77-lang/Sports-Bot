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
