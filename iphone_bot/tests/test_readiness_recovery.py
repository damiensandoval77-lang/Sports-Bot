import unittest
from iphone_bot.readiness_recovery import recovery_targets

class RecoveryRoutingTests(unittest.TestCase):
    def test_delayed_cron_only_wakes_free_producer_before_expiry(self):
        report = dict(status="READY", upcoming_games=2, active_standard_source={},
                      components={key:dict(required=True,state="READY",age_minutes=89)
                                  for key in ("schedule","ai_forecasts")})
        self.assertEqual(recovery_targets(report), [])
        report["components"]["schedule"]["age_minutes"]=90
        self.assertEqual(recovery_targets(report), ["nba-schedule.yml"])
        report["components"]["ai_forecasts"]["age_minutes"]=91
        for status in ("READY","WAITING_FOR_CAPTURE","DEGRADED"):
            report["status"]=status
            self.assertEqual(recovery_targets(report), ["nba-no-line-daily-projections.yml"])
        report["upcoming_games"]=0
        self.assertEqual(recovery_targets(report), [])

    def test_shared_source_waiting_does_not_wake_retired_or_paid_collectors(self):
        report={"status":"WAITING_FOR_CAPTURE","upcoming_games":11,
                "active_standard_source":{"source_quotes":0},"components":{
            "prizepicks_lines":{"required":True,"state":"WAITING"},
            "pregame_capture":{"required":True,"state":"WAITING"}}}
        self.assertEqual(recovery_targets(report), [])
        report["status"]="BLOCKED"
        report["components"]["prizepicks_lines"]["state"]="BLOCKED"
        self.assertEqual(recovery_targets(report), [])

    def test_shared_model_gap_routes_to_free_exact_comparison_publisher(self):
        report={"status":"DEGRADED","upcoming_games":1,
                "active_standard_source":{"source_quotes":10},"components":{
            "current_standard_model_comparisons":{"required":True,"state":"DEGRADED"},
            "pregame_capture":{"required":True,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report), ["nba-current-exact-line-comparisons.yml"])
        report["upcoming_games"]=0
        self.assertEqual(recovery_targets(report), [])

    def test_stale_schedule_and_forecast_route_to_free_collectors(self):
        report={"status":"BLOCKED","upcoming_games":1,"components":{
            "schedule":{"required":True,"state":"BLOCKED"},
            "ai_forecasts":{"required":True,"state":"BLOCKED"}}}
        self.assertEqual(recovery_targets(report),[
            "nba-schedule.yml","nba-no-line-daily-projections.yml"])

    def test_posttip_forecasts_not_recreated_but_schedule_recovers(self):
        report={"status":"BLOCKED","upcoming_games":0,"components":{
            "schedule":{"required":True,"state":"BLOCKED"},
            "ai_forecasts":{"required":True,"state":"BLOCKED"}}}
        self.assertEqual(recovery_targets(report),["nba-schedule.yml"])

    def test_stale_required_audits_get_independent_free_recovery(self):
        report={"status":"BLOCKED","upcoming_games":0,"components":{
            "season_calendar":{"required":True,"state":"BLOCKED","reasons":["SEASON_HORIZON_AUDIT_STALE"]},
            "published_pick_settlement":{"required":True,"state":"DEGRADED","reasons":["PUBLISHED_GRADEABILITY_AUDIT_STALE"]},
            "nightly_grades":{"required":True,"state":"DEGRADED","reasons":["STALE_SOURCE"]}}}
        self.assertEqual(recovery_targets(report),["nba-season-horizon-audit.yml","nba-published-pick-settlement.yml","nightly_settlement_health.yml"])
        report["components"]["nightly_grades"]["reasons"]=["PREVIOUS_DAY_MISSING_PAPER_AND_PRIZEPICKS_CAPTURES"]
        self.assertEqual(recovery_targets(report),["nba-season-horizon-audit.yml","nba-published-pick-settlement.yml"])
    def test_missing_ai_or_overdue_grades_route_to_free_actual_grader(self):
        report={"status":"DEGRADED","upcoming_games":0,"components":{
            "nightly_grades":{"required":True,"state":"DEGRADED","reasons":["PREVIOUS_DAY_AI_GRADING_INCOMPLETE","OVERDUE_GRADING"]}}}
        self.assertEqual(recovery_targets(report),["nightly_settlement_health.yml","grade_frozen_ai_forecasts.yml","nba-prizepicks-research-ledger.yml"])
    def test_shared_nightly_evidence_failure_rechecks_existing_evidence_only(self):
        report={"status":"DEGRADED","upcoming_games":0,"active_standard_source":{},"components":{
            "nightly_grades":{"required":True,"state":"DEGRADED","reasons":["SHARED_NIGHTLY_EVIDENCE_UNVERIFIED"]}}}
        self.assertEqual(recovery_targets(report),["nba-prospective-comparison-audit.yml",
            "authoritative-nba-grading-reconciliation.yml"])
        report["components"]["nightly_grades"]["state"]="READY"
        self.assertEqual(recovery_targets(report),[])
        report["components"]["nightly_grades"].update(state="DEGRADED",reasons=["PREVIOUS_DAY_MISSING_PAPER_AND_PRIZEPICKS_CAPTURES"])
        self.assertEqual(recovery_targets(report),[])
    def test_ready_does_not_trigger_spend(self):
        self.assertEqual(recovery_targets({"status":"READY","components":{}}), [])
    def test_stale_lines_triggers_collector(self):
        report={"status":"DEGRADED","upcoming_games":6,"components":{
            "prizepicks_lines":{"required":True,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),["nba-prizepicks-full-slate.yml"])
    def test_non_required_card_issue_does_not_trigger_paid_refresh(self):
        report={"status":"DEGRADED","upcoming_games":6,"components":{
            "published_pick_cards":{"required":False,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),[])
    def test_capture_triggers_model_generation_not_another_audit(self):
        report={"status":"DEGRADED","upcoming_games":6,"components":{
            "pregame_capture":{"required":True,"state":"DEGRADED"},
            "public_browser":{"required":True,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),[
            "verify_unified_dames_browser.yml","nba-new-ai-all-markets.yml"])
    def test_browser_only_failure_rechecks_actual_public_app_without_provider_refresh(self):
        report={"status":"DEGRADED","upcoming_games":0,"components":{
            "public_browser":{"required":True,"state":"DEGRADED"},
            "scoreboard":{"required":True,"state":"READY"},
            "live_player_stats":{"required":True,"state":"READY"}}}
        self.assertEqual(recovery_targets(report),["verify_unified_dames_browser.yml"])

    def test_capture_does_not_attempt_to_recreate_models_after_tipoff(self):
        report={"status":"DEGRADED","upcoming_games":0,"components":{
            "pregame_capture":{"required":True,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),[])

    def test_live_scoreboard_and_player_stats_route_to_free_recovery(self):
        report={"status":"BLOCKED","upcoming_games":5,"started_not_marked_final":1,
                "components":{
                   "scoreboard":{"required":True,"state":"BLOCKED"},
                   "live_player_stats":{"required":True,"state":"BLOCKED"}}}
        self.assertEqual(recovery_targets(report),[
          "independent_scoreboard_refresh.yml",
          "independent_nba_player_boxscores.yml",
          "nba-live-tracker-backup.yml"])

    def test_only_raw_provider_coverage_gap_does_not_trigger_paid_refresh(self):
        report={"status":"READY","components":{
            "unmodeled_provider_market_coverage":{"required":False,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),[])

    def test_no_paid_refresh_after_tipoff_without_upcoming_games(self):
        report={"status":"DEGRADED","upcoming_games":0,"components":{
            "prizepicks_lines":{"required":True,"state":"DEGRADED"}}}
        self.assertEqual(recovery_targets(report),[])
if __name__=="__main__": unittest.main()
