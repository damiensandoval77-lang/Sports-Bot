import datetime as dt
import unittest
from copy import deepcopy
from iphone_bot.final_grade_backstop import due_finals,allowed

NOW=dt.datetime.fromisoformat("2026-12-17T03:15:00+00:00")

class FinalGradeBackstopTests(unittest.TestCase):
    def setUp(self):
        self.score={"status":"OBSERVED_NBA_LIVE_SCOREBOARD","is_live_score_source":True,
                    "generated_at":"2026-12-17T03:10:00+00:00","games":[
            {"game":"A @ B","date_eastern":"2026-12-16","id":"001","start":"2026-12-17T00:00:00+00:00","game_state":"post"},
            {"game":"C @ D","date_eastern":"2026-12-16","id":"002","start":"2026-12-17T01:00:00+00:00","game_state":"in"}]}
        self.audit={"status":"VERIFIED_FINAL_ROWS_OUTSTANDING","checked_at":"2026-12-17T03:09:00+00:00",
            "days":{"2026-12-16":{"pending":40,"captured":100,"accounted_for":60,"pending_by_game":{"A @ B":20,"C @ D":20}}}}
    def test_only_verified_final_groups(self):
        self.assertEqual(due_finals(self.score,self.audit,NOW),[{"game_id":"001","game":"A @ B","pending":20}])
    def test_no_duplicate_or_stale_observations(self):
        s=deepcopy(self.score)
        s["games"].append(deepcopy(s["games"][0]))
        self.assertEqual(due_finals(s,self.audit,NOW),[])
        s=deepcopy(self.score)
        s["generated_at"]="2026-12-17T02:00:00+00:00"
        self.assertEqual(due_finals(s,self.audit,NOW),[])
    def test_inconsistent_audit_no_dispatch(self):
        self.audit["days"]["2026-12-16"]["pending"]=39
        self.assertEqual(due_finals(self.score,self.audit,NOW),[])
    def test_active_and_recent_grader_dedup(self):
        r={"head_branch":"main","status":"completed","created_at":"2026-12-17T02:50:00+00:00","updated_at":"2026-12-17T03:00:00+00:00"}
        self.assertTrue(allowed([r],NOW))
        self.assertFalse(allowed([{**r,"status":"in_progress"}],NOW))
        self.assertFalse(allowed([{**r,"updated_at":"2026-12-17T03:12:00+00:00"}],NOW))
        self.assertFalse(allowed([{**r,"head_branch":"test"}],NOW))
        self.assertFalse(allowed(None,NOW))
