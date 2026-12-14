import csv
from datetime import datetime,timezone
import io
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from recent_catch_rate_receipt import valid_point_only
from sync_private_nfl_snapshot import validate_payload
from audit_nfl_recent_catch_rate import build
from audit_nfl_prospective_calibration import observation

F=json.loads(Path("tests/fixtures/nfl_recent_catch_rate_point_only.json").read_text())
class TestRecentCatchRatePublic(unittest.TestCase):
    def test_point_only_and_scope(self):
        self.assertTrue(valid_point_only(F["row"]))
        for patch in ({"model_pct":"62"},{"proj":"999"},{"target":"REC"},{"team":"JAX"},{"odds_type":"demon"}):
            self.assertFalse(valid_point_only({**F["row"],**patch}))
    def test_validated_relay_accepts_only_proven_point_only(self):
        def payload(row):
            data=io.StringIO()
            writer=csv.DictWriter(data,fieldnames=list(row))
            writer.writeheader()
            for i in range(5):
                writer.writerow({**row,"projection_id":str(i)})
            return {"latest_2026_00.csv":data.getvalue().encode()}
        manifest={**F["manifest"],"season":2026,"files":["latest_2026_00.csv"],"rows":5}
        self.assertEqual(validate_payload(manifest,payload(F["row"])),5)
        with self.assertRaises(ValueError):
            validate_payload(manifest,payload({**F["row"],"proj":"900"}))
    def test_paired_actual_identical_original_line_and_no_probability(self):
        row=F["row"]
        now=datetime(2026,12,15,6,tzinfo=timezone.utc)
        schedule={"games":[{**F["schedule"]["games"][0],"status":"final","home_score":20,"away_score":10}]}
        grade={**row,"grade_status":"graded","line":"70.5","actual":"69","pick":"Less","result":"Less","won":"1"}
        report=build([row],[grade],schedule,now)
        self.assertEqual(report["records"][0]["line"],65.5)
        self.assertEqual(report["arms"],{"baseline":{"loss":1},"long":{"loss":1},"recent":{"win":1}})
        self.assertEqual(observation(grade,{row["game_id"]:schedule["games"][0]})[1],"point_only_no_candidate_probability")
        self.assertEqual(build([row],[],schedule,now)["counts"],{"pending_verified_actual":1})
        self.assertEqual(build([row],[grade],F["schedule"],now)["counts"],{"pending_not_final":1})
    def test_preexisting_shadow_and_other_markets_never_invented(self):
        row={**F["row"],"matchup_evidence":""}
        report=build([row],[],F["schedule"],datetime(2026,12,15,6,tzinfo=timezone.utc))
        self.assertEqual(report["records"],[])
if __name__=="__main__":unittest.main()
