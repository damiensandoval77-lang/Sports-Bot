import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from research import intelligence_team as t

class TeamTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,16,22,0,tzinfo=timezone.utc)
    def test_team_has_real_hierarchy_and_fail_closed(self):
        data={"release":{"status":"DEGRADED","release_certified":False,"checks":{}},"production":{"active_standard_source":{"source_quotes":12,"unresolved_quotes":1,"missing_due_games":0,"provider_board_complete":False}}}
        meta={"production":{"ok":True}}
        memory={"incidents":{"capture:one":{"state":"OPEN","evidence":{"capture_due":True},"episodes":2}}}
        report=t.management_report(data,meta,None,memory,{"candidates":[],"errors":[]})
        self.assertEqual(len(report["agents"]),12)
        self.assertEqual(len(report["supervisors"]),3)
        self.assertEqual(report["chief"]["state"],"DEGRADED")
        self.assertFalse(report["chief"]["release_certified"])
        self.assertEqual(report["assignments"][0]["owner"],"line_collector")
        self.assertEqual(report["assignments"][0]["priority"],"P0")
        self.assertEqual(report["agents"]["website_agent"]["state"],"UNVERIFIED")
    def test_do_not_equate_browser_with_provider_completeness(self):
        counts={"expected":5,"rendered":5,"missing":0,"duplicates":0,"hidden":0,"unexpected":0}
        data={"browser":{"browser_render_verified":True,"NBA":{"market_render":counts,"errors":["upstream missing"]},"NFL":{"market_render":counts,"errors":[]}}}
        r=t.management_report(data,{},None,{},{"candidates":[],"errors":[]})
        self.assertTrue(r["agents"]["website_agent"]["evidence"]["render_verified"])
        self.assertEqual(r["agents"]["website_agent"]["state"],"DEGRADED")
    def test_budget_and_active_run(self):
        run={"head_branch":"main","created_at":(self.now-timedelta(hours=3)).isoformat(),"status":"completed"}
        self.assertTrue(t.dispatch_permission([], [run], self.now)[0])
        self.assertFalse(t.dispatch_permission([], [{**run,"status":"queued"}], self.now)[0])
        self.assertFalse(t.dispatch_permission([], [{**run,"created_at":self.now.isoformat()}], self.now)[0])
        h=[{"attempted_at":(self.now-timedelta(hours=x)).isoformat()} for x in (3,5)]
        self.assertEqual(t.dispatch_permission(h,[],self.now)[1],"DAILY_SUPERVISOR_ATTEMPT_CAP")
        self.assertFalse(t.dispatch_permission([], [{"status":"completed"}], self.now)[0])
    def test_shadow_unapproved_and_one_handoff(self):
        env={"GITHUB_REPOSITORY":t.REPOSITORY,"GITHUB_REF":"refs/heads/main"}
        calls=[]
        def api(args):
            return {"workflow_runs":[]} if "/runs?" in args[0] else {"state":"active"}
        plan={"credit_spending_allowed":False,"errors":[],"candidates":[{"workflow":t.COMPARISONS,"reason":"test"},{"workflow":t.LEARNING,"reason":"test"}]}
        with patch.dict(os.environ,env):
            r,h=t.bounded_recovery(plan,[],self.now,False,api,calls.append)
            self.assertFalse(r["attempted"]);self.assertEqual(calls,[])
            r,h=t.bounded_recovery({**plan,"candidates":[{"workflow":"paid.yml"}]},[],self.now,True,api,calls.append)
            self.assertEqual(r["reason"],"UNAPPROVED_WORKFLOW")
            r,h=t.bounded_recovery(plan,[],self.now,True,api,calls.append)
            self.assertEqual(calls,[t.COMPARISONS]);self.assertEqual(len(h),1)
            self.assertFalse(r["successful_recovery_verified"])
            r,h=t.bounded_recovery(plan,h,self.now+timedelta(minutes=10),True,api,calls.append)
            self.assertEqual(len(calls),1)
    def test_unverified_plan_fails_closed(self):
        with patch.dict(os.environ,{"GITHUB_REPOSITORY":t.REPOSITORY,"GITHUB_REF":"refs/heads/main"}):
            r,h=t.bounded_recovery({"credit_spending_allowed":False,"errors":["bad"],"candidates":[{"workflow":t.LEARNING}]},[],self.now,True)
        self.assertEqual(r["reason"],"PLAN_NOT_VERIFIED")
        self.assertFalse(r["attempted"])

    def test_successful_immutable_scan_not_repeated(self):
        env={"GITHUB_REPOSITORY":t.REPOSITORY,"GITHUB_REF":"refs/heads/main"}
        def api(args):
            return {"workflow_runs":[{"conclusion":"success"}]} if "/runs?" in args[0] else {"state":"active"}
        plan={"credit_spending_allowed":False,"errors":[],"candidates":[{"workflow":t.HISTORICAL_PROOF,"reason":"test"}]}
        with patch.dict(os.environ,env):
            r,h=t.bounded_recovery(plan,[],self.now,True,api,lambda _:self.fail("repeated immutable scan"))
        self.assertFalse(r["attempted"])
        self.assertEqual(r["results"][0]["reason"],"LAST_SCAN_SUCCEEDED_REQUIRE_NEW_EVIDENCE")
if __name__=="__main__": unittest.main()
