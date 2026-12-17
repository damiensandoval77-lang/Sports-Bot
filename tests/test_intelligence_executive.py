import unittest
from datetime import datetime, timezone
from research.intelligence_executive import audit
class ExecutiveTests(unittest.TestCase):
    def test_structure_and_no_idle_department(self):
        now=datetime.now(timezone.utc)
        r,p=audit({}, {}, None, {}, {}, {"candidates":[],"errors":[],"credit_spending_allowed":False},{},now)
        self.assertEqual(len(r["organization"]),30)
        self.assertEqual(len(r["departments"]),6)
        self.assertTrue(all(d["program"] for d in r["departments"].values()))
        self.assertEqual(r["departments"]["COO"]["audit_state"],"BLOCKED_ON_SOURCE")
        self.assertEqual(r["departments"]["CFO"]["audit_state"],"EXECUTED")
    def test_routing_and_dedup(self):
        now=datetime.now(timezone.utc)
        plan={"candidates":[{"workflow":"model-learning.yml"},{"workflow":"phase1-free-recovery.yml"}],"errors":[],"credit_spending_allowed":False}
        reviews={"tasks":{"x":{"owner":"line_collector","state":"OPEN","overdue":True}}}
        meta={"production":{"ok":True,"sha256":"a"}}
        r,p=audit({},meta,None,{},reviews,plan,{},now)
        self.assertEqual(p["candidates"][0]["workflow"],"phase1-free-recovery.yml")
        self.assertEqual(r["deputy_queue"],["COO"])
        r2,_=audit({},meta,None,{},reviews,plan,r["departments"],now)
        self.assertEqual(r2["departments"]["COO"]["distinct_evidence_reviews"],1)
        self.assertFalse(p["credit_spending_allowed"])
    def test_unknown_route_blocked(self):
        r,p=audit({}, {}, None, {}, {}, {"candidates":[{"workflow":"paid.yml"}],"errors":[]}, {},datetime.now(timezone.utc))
        self.assertIn("UNASSIGNED_EXECUTIVE_ROUTE",p["errors"])
        self.assertEqual(p["candidates"],[])

    def test_successful_audit_not_successful_department(self):
        from research.intelligence_executive import repair_candidates, annotate_execution
        from research.intelligence_team import HISTORICAL_PROOF, ODDS_BALANCE, BROWSER_RECHECK
        now=datetime.now(timezone.utc)
        data={"release":{"evidence":{"nfl_missing_provenance_reported":400}},"budget":{},"browser":{"browser_render_verified":True,"NBA":{"market_render":{"expected":2,"rendered":1}},"NFL":{"market_render":{}}}}
        meta={k:{"ok":True} for k in ("release","browser","production","learning")}
        p=repair_candidates({"candidates":[],"errors":[],"credit_spending_allowed":False},data,meta)
        self.assertEqual({c["workflow"] for c in p["candidates"]},{HISTORICAL_PROOF,ODDS_BALANCE,BROWSER_RECHECK})
        r,p=audit(data,meta,None,{}, {},p,{},now)
        self.assertEqual(r["departments"]["CFO"]["audit_state"],"EXECUTED")
        self.assertEqual(r["departments"]["CFO"]["performance_state"],"BLOCKED")
        annotate_execution(r,{"results":[{"workflow":HISTORICAL_PROOF,"state":"DISPATCH_ACCEPTED"}]})
        self.assertEqual(r["departments"]["CQO"]["execution_status"],"DISPATCH_ACCEPTED")
        self.assertFalse(r["verified_repair_from_dispatch"])
    def test_no_rerun_for_warning_only(self):
        from research.intelligence_executive import repair_candidates
        rows={"expected":5,"rendered":5,"missing":0,"duplicates":0,"hidden":0,"unexpected":0}
        d={"browser":{"browser_render_verified":True,"NBA":{"market_render":rows,"errors":["upstream"]},"NFL":{"market_render":rows}}}
        p=repair_candidates({"candidates":[],"errors":[],"credit_spending_allowed":False},d,{"browser":{"ok":True}})
        self.assertEqual(p["candidates"],[])

    def test_daily_budget_recomputed_and_fail_closed(self):
        import json
        import tempfile
        from pathlib import Path
        from copy import deepcopy
        from research.intelligence_executive import odds_usage_evidence
        now=datetime(2026,12,17,17,20,tzinfo=timezone.utc)
        board={"generated_at":"2026-12-17T17:16:00+00:00",
            "legacy_budget":{"status":"verified_cutover_budget","source":"cloudflare_d1_audit",
                "observed_at":"2026-12-13T15:51:00+00:00",
                "evidence_url":"https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/123",
                "month_utc":"2026-12","day_utc":"2026-12-09","used_credits":97,"daily_used":4,
                "reserved_credits":0,"daily_reserved":0},
            "provider_ledger":{"2026-12":{"last_used":51,"last_remaining":449,
                "last_observed_at":"2026-12-17T12:01:00+00:00","daily_baselines":{"2026-12-17":43}}},
            "credit_upper_bounds":{"month_utc":"2026-12","day_utc":"2026-12-17","monthly":148,
                "daily":8,"monthly_cap":450,"daily_cap":12},"attempts":[]}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"docs").mkdir()
            path=root/"docs/nba_odds_github_board.json"
            def check(b):
                path.write_text(json.dumps(b))
                return odds_usage_evidence(root,now)
            result=check(board)
            self.assertTrue(result["verified"])
            self.assertTrue(result["within_caps"])
            self.assertEqual(result["daily_upper_bound"],8)
            self.assertEqual(result["monthly_upper_bound"],148)
            for key,value in (("daily",0),("monthly",0),("daily_cap",500),("day_utc","2026-12-16")):
                bad=deepcopy(board)
                bad["credit_upper_bounds"][key]=value
                self.assertFalse(check(bad)["verified"])
            bad=deepcopy(board)
            bad["provider_ledger"]["2026-12"]["last_observed_at"]="2026-12-16T12:00:00+00:00"
            self.assertFalse(check(bad)["verified"])
            bad=deepcopy(board)
            bad["generated_at"]="2026-12-17T15:00:00+00:00"
            self.assertFalse(check(bad)["verified"])
            bad=deepcopy(board)
            bad["budget_halt"]="provider_counter_regressed"
            self.assertFalse(check(bad)["verified"])
            bad=deepcopy(board)
            bad["provider_ledger"]["2026-12"]["last_used"]=57
            bad["credit_upper_bounds"].update(monthly=154,daily=14)
            self.assertFalse(check(bad)["within_caps"])
