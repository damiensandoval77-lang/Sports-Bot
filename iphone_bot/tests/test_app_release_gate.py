import copy
import datetime as dt
import unittest
from iphone_bot.app_release_gate import evaluate

NOW=dt.datetime(2026,11,10,23,30,tzinfo=dt.timezone.utc)
STAMP=NOW.isoformat()
def fixture():
    return {
        "unified_artifacts":{"checked_at":STAMP,"status":"READY","app":{"state":"READY"},"sports":{"NBA":{"state":"READY"},"NFL":{"state":"READY"}}},
        "public_unified_browser":{"checked_at":STAMP,"status":"READY","browser_render_verified":True,
            "site_url":"https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/",
            "NBA":{"selected":"NBA","loaded":True,"rendered":20},
            "NFL":{"selected":"NFL","loaded":True,"rendered":10}},
        "nba_production":{"checked_at":STAMP,"status":"READY","ready_for_trustworthy_picks":True,"components":{}},
        "nba_capture":{"checked_at":STAMP,"status":"CAPTURE_VERIFIED","summary":{"total_standard_markets_without_frozen_model":0}},
        "nba_grading":{"checked_at":STAMP,"status":"ALL_ARCHIVED_FORECASTS_ACCOUNTED_FOR",
                       "days":{"2026-11-09":{"pending":0,"captured":756,"accounted_for":756}}},
        "nfl_grading":{"official_grading_scope":"FROZEN_STANDARD_LINE_ONLY","standard_settled":60,"standard_wins":60,"pending_picks":0,"standard_pending_picks":0},
        "nfl_results":{"status":"verified","season":2026,"schema":"NFL_FROZEN_STANDARD_DAY_STAT_V1",
                       "rows":[dict(day="2026-11-01",stat="REC",result="win",count=60,supported=60,withheld=0,legacy=0)]},
        "published_pick_settlement":{"checked_at":STAMP,"status":"READY",
                                     "counts":{"frozen_picks":120,"graded":30,"pending":90}}
    }

class AppReleaseGateTests(unittest.TestCase):
    def test_browser_provenance_warning_counts_once_and_blocks_certification(self):
        data=fixture()
        for sport in ("NBA","NFL"):
            data["public_unified_browser"][sport]["errors"]=[
                "NFL: 400 historical grades withheld because pregame provenance is unverified"]
        r=evaluate(data,NOW)
        self.assertEqual(r["evidence"]["nfl_missing_provenance_reported"],400)
        self.assertEqual(r["blocking_checks"],["nfl_grading"])
        self.assertIsNone(r["healthy_streak_started_at"])
        data["public_unified_browser"]["NBA"]["errors"]=["NBA published capture incomplete"]
        self.assertIn("public_unified_browser",evaluate(data,NOW)["blocking_checks"])

    def test_browser_silence_does_not_erase_missing_pregame_evidence(self):
        data=fixture()
        data["nfl_results"]["rows"][0].update(supported=57,withheld=2,legacy=1)
        report=evaluate(data,NOW)
        self.assertEqual(report["evidence"]["nfl_decision_evidence"]["withheld"],2)
        self.assertIn("NFL_HISTORICAL_PREGAME_EVIDENCE_MISSING",report["checks"]["nfl_grading"]["issues"])
        self.assertIn("NFL_BROWSER_LEDGER_EVIDENCE_DISAGREES",report["checks"]["nfl_grading"]["issues"])
        for value in (None,-1,True,10):
            data["nfl_results"]["rows"][0]["withheld"]=value
            self.assertIn("NFL_DECISION_EVIDENCE_NOT_RECONCILED",evaluate(data,NOW)["checks"]["nfl_grading"]["issues"])

    def test_detail_rejects_a_stale_input_digest(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from iphone_bot.app_release_gate import load_nfl_detail
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            hashes={}
            for name in ("pp_graded_2026.csv","pp_grading_pending_2026.csv","schedule_2026.json","grading_health_2026.json"):
                (root/name).write_bytes(b"first")
                hashes[name]=hashlib.sha256(b"first").hexdigest()
            detail={"input_sha256":hashes}
            self.assertEqual(load_nfl_detail(detail,root),detail)
            (root/"pp_graded_2026.csv").write_bytes(b"changed")
            self.assertEqual(load_nfl_detail(detail,root),{})

    def test_zero_pending_alone_cannot_conceal_unbalanced_grades(self):
        data=fixture()
        data["nfl_grading"].update(standard_expected_final_picks=66,
            standard_graded_picks_including_pushes=62,standard_void_picks=3,source_snapshot_status="verified")
        self.assertIn("nfl_grading",evaluate(data,NOW)["blocking_checks"])
        data["nfl_grading"]["standard_void_picks"]=4
        self.assertTrue(evaluate(data,NOW)["checks_passing"])

    def test_failed_prior_checks_cannot_donate_a_streak(self):
        prior=dict(checks_passing=True,checked_at=STAMP,blocking_checks=["nba_capture"],
                   healthy_streak_started_at=(NOW-dt.timedelta(hours=80)).isoformat())
        self.assertEqual(evaluate(fixture(),NOW,prior)["status"],"MONITORING")

    def test_all_green_starts_monitoring_not_certification(self):
        r=evaluate(fixture(),NOW)
        self.assertEqual(r["status"],"MONITORING")
        self.assertTrue(r["checks_passing"])
        self.assertFalse(r["release_certified"])
    def test_streak_requires_actual_sustained_72_hours(self):
        inp=fixture()
        prev={"checks_passing":True,"checked_at":(NOW-dt.timedelta(minutes=30)).isoformat(),
              "healthy_streak_started_at":(NOW-dt.timedelta(hours=72)).isoformat()}
        r=evaluate(inp,NOW,prev)
        self.assertEqual(r["status"],"CERTIFIED")
    def test_gap_resets_streak(self):
        prev={"checks_passing":True,"checked_at":(NOW-dt.timedelta(hours=3)).isoformat(),
              "healthy_streak_started_at":(NOW-dt.timedelta(hours=72)).isoformat()}
        self.assertEqual(evaluate(fixture(),NOW,prev)["status"],"MONITORING")
    def test_missing_primary_frozen_quote_blocks(self):
        inp=fixture()
        inp["nba_capture"]["status"]="CAPTURE_INCOMPLETE"
        inp["nba_capture"]["summary"]["total_standard_markets_without_frozen_model"]=154
        r=evaluate(inp,NOW)
        self.assertFalse(r["checks_passing"])
        self.assertIn("nba_capture",r["blocking_checks"])
    def test_unmodeled_raw_quotes_block_full_app_certification(self):
        inp=fixture()
        inp["nba_capture"]={
            "checked_at":STAMP,"status":"CAPTURE_INCOMPLETE",
            "issues":["Example @ Fixture: STANDARD_MARKETS_WITHOUT_FROZEN_MODEL"],
            "summary":{"schedule_games":1,"games_with_line_backed_models":1,
                       "total_standard_markets_without_frozen_model":139}}
        r=evaluate(inp,NOW)
        self.assertFalse(r["checks_passing"])
        self.assertIn("PRIMARY_STANDARD_COVERAGE_INCOMPLETE",r["checks"]["nba_capture"]["issues"])
    def test_uncaptured_game_blocks_app_even_with_good_other_picks(self):
        inp=fixture()
        inp["nba_capture"]={
            "checked_at":STAMP,"status":"CAPTURE_INCOMPLETE",
            "issues":["Example @ Fixture: PROVIDER_QUOTES_WITH_NO_FROZEN_LINE_BACKED_MODEL"],
            "summary":{"schedule_games":1,"games_with_line_backed_models":0,
                       "total_standard_markets_without_frozen_model":1}}
        r=evaluate(inp,NOW)
        self.assertIn("nba_capture",r["blocking_checks"])
        self.assertIn("REQUIRED_PREGAME_PICK_ARTIFACT_MISSING",
                      r["checks"]["nba_capture"]["issues"])
    def test_both_sports_must_render(self):
        inp=fixture()
        inp["public_unified_browser"]["NFL"]["rendered"]=0
        r=evaluate(inp,NOW)
        self.assertIn("NFL_BROWSER_MISSING_CARDS",r["checks"]["public_unified_browser"]["issues"])
    def test_published_pick_pending_final_blocks_app_release(self):
        inp=fixture()
        inp["published_pick_settlement"]["status"]="DEGRADED"
        inp["published_pick_settlement"]["issues"]={"VERIFIED_FINAL_NOT_APPLIED":11}
        result=evaluate(inp,NOW)
        self.assertIn("published_pick_settlement",result["blocking_checks"])
        self.assertFalse(result["release_certified"])

    def test_stale_reports_fail_even_if_flagged_ready(self):
        inp=fixture()
        inp["nba_production"]["checked_at"]=(NOW-dt.timedelta(hours=3)).isoformat()
        r=evaluate(inp,NOW)
        self.assertIn("MISSING_OR_STALE_REPORT",r["checks"]["nba_production"]["issues"])

    def scheduled_capture_wait(self):
        inp=fixture()
        inp["nba_production"].update(status="WAITING_FOR_CAPTURE",operationally_ready=False,
            ready_for_trustworthy_picks=False,components={
                name:{"required":True,"state":"WAITING","reasons":["SCHEDULED_CAPTURE_NOT_YET_DUE"]}
                for name in ("prizepicks_lines","pregame_capture")})
        return inp

    def test_not_yet_due_capture_is_waiting_but_cannot_start_or_keep_a_release_streak(self):
        inp=self.scheduled_capture_wait()
        original=copy.deepcopy(inp)
        previous={"checks_passing":True,"checked_at":STAMP,"blocking_checks":[],
                  "healthy_streak_started_at":(NOW-dt.timedelta(hours=80)).isoformat()}
        report=evaluate(inp,NOW,previous)
        self.assertEqual(report["checks"]["nba_production"],{
            "state":"WAITING","issues":["NBA_PRODUCTION_WAITING_FOR_CAPTURE",
                "NBA_WAITING_PRIZEPICKS_LINES","NBA_WAITING_PREGAME_CAPTURE"]})
        self.assertEqual((report["status"],report["checks_passing"],report["release_certified"],
                          report["healthy_streak_hours"],report["healthy_streak_started_at"],
                          report["blocking_checks"],report["required_consecutive_hours"]),
                         ("DEGRADED",False,False,0,None,["nba_production"],72))
        self.assertEqual(inp,original)

    def test_due_capture_failure_retains_failed_reasons_and_blocks_release(self):
        inp=self.scheduled_capture_wait()
        inp["nba_production"]["status"]="DEGRADED"
        for component in inp["nba_production"]["components"].values():
            component.update(state="DEGRADED",reasons=["DUE_SHARED_STANDARD_CAPTURES_MISSING"])
        report=evaluate(inp,NOW)
        self.assertEqual(report["checks"]["nba_production"],{
            "state":"DEGRADED","issues":["NBA_PRODUCTION_NOT_READY",
                "NBA_FAILED_PRIZEPICKS_LINES","NBA_FAILED_PREGAME_CAPTURE"]})
        self.assertEqual((report["checks_passing"],report["release_certified"],
                          report["healthy_streak_hours"],report["blocking_checks"]),
                         (False,False,0,["nba_production"]))

    def test_waiting_status_cannot_hide_stale_or_failed_components(self):
        stale=self.scheduled_capture_wait()
        stale["nba_production"]["checked_at"]=(NOW-dt.timedelta(minutes=56)).isoformat()
        cases=[(stale,"MISSING_OR_STALE_REPORT")]
        for state in ("BLOCKED","DEGRADED","UNKNOWN"):
            inp=self.scheduled_capture_wait()
            inp["nba_production"]["components"]["ai_forecasts"]={"required":True,"state":state}
            cases.append((inp,"NBA_FAILED_AI_FORECASTS"))
        for inp,reason in cases:
            with self.subTest(reason=reason,production=inp["nba_production"]):
                report=evaluate(inp,NOW)
                self.assertEqual(report["checks"]["nba_production"]["state"],"DEGRADED")
                self.assertIn(reason,report["checks"]["nba_production"]["issues"])
                self.assertFalse(report["checks_passing"])
                self.assertFalse(report["release_certified"])
                self.assertEqual(report["healthy_streak_hours"],0)
    def test_nfl_historical_grades_require_standard_only(self):
        inp=fixture()
        inp["nfl_grading"]["official_grading_scope"]="ALL_TIERS"
        self.assertIn("NFL_STANDARD_GRADE_SCOPE_INVALID",
                      evaluate(inp,NOW)["checks"]["nfl_grading"]["issues"])
if __name__=="__main__":unittest.main()

class StandardOnlyReleaseTests(unittest.TestCase):
    def test_alternative_pending_does_not_block_complete_standard_scope(self):
        inp=fixture();inp["nfl_grading"].update(pending_picks=4,standard_pending_picks=0)
        self.assertEqual(evaluate(inp,NOW)["checks"]["nfl_grading"]["state"],"READY")
    def test_unknown_or_invalid_standard_count_does_not_pass(self):
        for value in [None,False,-1,"0",1]:
            inp=fixture();inp["nfl_grading"]["standard_pending_picks"]=value
            self.assertEqual(evaluate(inp,NOW)["checks"]["nfl_grading"]["state"],"DEGRADED")

import datetime as dt
import unittest
from iphone_bot.app_release_gate import evaluate


def live_fixture():
    obj=fixture()
    obj['nba_grading']={'checked_at':STAMP,'status':'VERIFIED_FINAL_ROWS_OUTSTANDING',
        'days':{'2026-11-10':{'captured':10,'accounted_for':2,'pending':8,'pending_by_game':{'A @ B':8}}}}
    obj['nba_scoreboard']={'generated_at':STAMP,'status':'OBSERVED_NBA_LIVE_SCOREBOARD','is_live_score_source':True,
        'games':[{'id':'123','game':'A @ B','date_eastern':'2026-11-10','start':(NOW-dt.timedelta(hours=1)).isoformat(),'game_state':'in'}]}
    return obj

class LivePendingGateTests(unittest.TestCase):
    def blocked(self,obj):
        return 'nba_grading' in evaluate(obj,NOW)['blocking_checks']
    def test_verified_live_pending_not_overdue(self):
        self.assertFalse(self.blocked(live_fixture()))
    def test_scheduled_delay_with_fresh_observation_not_overdue(self):
        obj=live_fixture();obj['nba_scoreboard']['games'][0]['game_state']='pre'
        self.assertFalse(self.blocked(obj))
    def test_final_unknown_stale_or_future_observation_blocks(self):
        for state in ['post','unknown','']:
            obj=live_fixture();obj['nba_scoreboard']['games'][0]['game_state']=state
            self.assertTrue(self.blocked(obj),state)
        for minutes in [-1,21]:
            obj=live_fixture();obj['nba_scoreboard']['generated_at']=(NOW-dt.timedelta(minutes=minutes)).isoformat()
            self.assertTrue(self.blocked(obj))
    def test_overdue_or_mismatched_fixture_blocks(self):
        for field,value in [('start',(NOW-dt.timedelta(hours=7)).isoformat()),('date_eastern','2026-11-09'),('game','B @ A'),('id','')]:
            obj=live_fixture();obj['nba_scoreboard']['games'][0][field]=value
            self.assertTrue(self.blocked(obj),field)
    def test_conflicting_or_missing_evidence_blocks(self):
        obj=live_fixture();obj['nba_scoreboard']['games'].append(copy.deepcopy(obj['nba_scoreboard']['games'][0]))
        self.assertTrue(self.blocked(obj))
        obj=live_fixture();obj.pop('nba_scoreboard');self.assertTrue(self.blocked(obj))
    def test_bad_accounting_and_unlisted_pending_block(self):
        for field,value in [('captured',11),('pending',True),('pending_by_game',{'A @ B':7}),('pending_by_game',{'A @ B':7,'C @ D':1})]:
            obj=live_fixture();obj['nba_grading']['days']['2026-11-10'][field]=value
            self.assertTrue(self.blocked(obj),field)
    def test_no_mutation_and_unresolved_old_day_still_blocks(self):
        obj=live_fixture();original=copy.deepcopy(obj);evaluate(obj,NOW);self.assertEqual(obj,original)
        obj['nba_grading']['days']['2026-11-09']={'captured':1,'accounted_for':0,'pending':1,'pending_by_game':{'A @ B':1}}
        self.assertTrue(self.blocked(obj))
    def test_final_remains_blocked_until_real_settlement(self):
        obj=live_fixture();obj['nba_scoreboard']['games'][0]['game_state']='post';self.assertTrue(self.blocked(obj))
        obj['nba_grading']['status']='ALL_ARCHIVED_FORECASTS_ACCOUNTED_FOR'
        obj['nba_grading']['days']['2026-11-10'].update(pending=0,accounted_for=10,pending_by_game={})
        self.assertFalse(self.blocked(obj))

    def test_reported_fixture_day_must_match_actual_start(self):
        obj=live_fixture()
        obj['nba_grading']['days']['2026-11-09']=obj['nba_grading']['days'].pop('2026-11-10')
        obj['nba_scoreboard']['games'][0]['date_eastern']='2026-11-09'
        self.assertTrue(self.blocked(obj))
