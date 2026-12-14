"""Source freshness recovery must not consume credits or misstate readiness."""
import datetime as dt
import ast
import json
import re
import tempfile
import unittest
from pathlib import Path
from iphone_bot.phase1_free_recovery import plan

NOW=dt.datetime(2026,11,10,19,0,tzinfo=dt.timezone.utc)
def put(root,name,doc):
    p=Path(root)/"docs"/name
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(doc))

class FreeRecoveryTests(unittest.TestCase):
    def test_stale_sources_replay_without_paid_collectors(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T12:00:00Z"})
            put(root,"ai_prizepicks_quick_join_health.json",{"status":"STALE_OR_UNVERIFIED_SOURCE"})
            put(root,"ai_forecast_grade_status.json",{"game_date_eastern":"2026-11-09","ungraded":136,"generated_at":"2026-11-10T12:00:00Z"})
            report=plan(root,NOW)
            flows=[x["workflow"] for x in report["dispatch_candidates"]]
            self.assertEqual(flows,["nba-schedule.yml","nba-prizepicks-site-publish.yml","grade_frozen_ai_forecasts.yml"])
            self.assertFalse(report["credit_spending_allowed"])
    def test_fresh_pregame_lines_allow_model_rebuild(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
               "official_fixture_reconciliation":{"verified_daily_counts":{"2026-11-10":{"complete":True}}}})
            put(root,"ai_prizepicks_quick_join_health.json",{"generated_at":"2026-11-10T18:30:00Z",
                "status":"FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS",
                "model_generated_at":"2026-11-10T10:00:00Z"})
            put(root,"prizepicks_model_input.json",{"status":"FRESH_AUTHENTIC_PRIZEPICKS_LINES",
                "is_live":True,"updated_at":"2026-11-10T18:30:00Z","picks":[{"line":25.5}]})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertEqual(flows,["nba-prizepicks-ai-board.yml"])
    def test_old_lines_never_retrain(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"prizepicks_model_input.json",{"status":"FRESH_AUTHENTIC_PRIZEPICKS_LINES",
                "is_live":True,"updated_at":"2026-11-09T18:30:00Z","picks":[{"line":25.5}]})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertNotIn("nba-prizepicks-ai-board.yml",flows)
    def test_stale_no_line_ai_dispatches_credit_free_projection_job(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
                "games":[{"date_eastern":"2026-11-10","start":"2026-11-10T22:00:00Z"}],
                "official_fixture_reconciliation":{"verified_daily_counts":{"2026-11-10":{"complete":True}}}})
            put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
                "generated_at":"2026-11-10T12:00:00Z","predictions":[{"player":"Test"}]})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertIn("nba-no-line-daily-projections.yml",flows)
            self.assertNotIn("nba-schedule.yml",flows)
    def test_fresh_ai_avoids_duplicate_model_generation(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
                "games":[{"date_eastern":"2026-11-10","start":"2026-11-10T22:00:00Z"}],
                "official_fixture_reconciliation":{"verified_daily_counts":{"2026-11-10":{"complete":True}}}})
            put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
                "generated_at":"2026-11-10T18:50:00Z","predictions":[{"player":"Test"}]})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertNotIn("nba-no-line-daily-projections.yml",flows)
    def test_verified_season_horizon_prevents_unneeded_schedule_dispatch(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
                "games":[{"date_eastern":"2026-11-10","start":"2026-11-10T22:00:00Z"}]})
            put(root,"nba_schedule_horizon_audit.json",{"status":"READY",
                "checked_at":"2026-11-10T18:30:00Z",
                "next_two_days_reconciliation":{"2026-11-10":{
                    "season_fixed_games":1,"daily_games":1,"missing":[]}}})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertNotIn("nba-schedule.yml",flows)
    def test_invalid_schedule_timestamp_does_not_crash_planner(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
                "games":[{"start":"invalidZ"}]})
            flows=[x["workflow"] for x in plan(root,NOW)["dispatch_candidates"]]
            self.assertNotIn("nba-no-line-daily-projections.yml",flows)

    def test_fresh_model_and_provider_replay_stale_research_join(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
                "games":[{"start":"2026-11-10T22:00:00Z"}]})
            put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
                "generated_at":"2026-11-10T18:50:00Z","predictions":[{"player":"Test"}]})
            put(root,"prizepicks_site.json",{"status":"LIVE_THIRD_PARTY_PRIZEPICKS_LINES",
                "generated_at":"2026-11-10T18:40:00Z"})
            put(root,"ai_prizepicks_quick_join_health.json",{"generated_at":"2026-11-10T18:20:00Z",
                "status":"STALE_OR_UNVERIFIED_SOURCE","model_generated_at":"2026-11-10T10:00:00Z"})
            report=plan(root,NOW)
            flows=[r["workflow"] for r in report["dispatch_candidates"]]
            self.assertIn("publish_live_pp_ai_join.yml",flows)
            self.assertFalse(report["credit_spending_allowed"])
    def test_no_verified_provider_never_replays_research_join(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"nba_schedule.json",{"games":[{"start":"2026-11-10T22:00:00Z"}]})
            put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
                "generated_at":"2026-11-10T18:50:00Z","predictions":[{"player":"Test"}]})
            put(root,"prizepicks_site.json",{"status":"LIVE_THIRD_PARTY_PRIZEPICKS_LINES",
                "generated_at":"2026-11-10T11:00:00Z"})
            flows=[r["workflow"] for r in plan(root,NOW)["dispatch_candidates"]]
            self.assertNotIn("publish_live_pp_ai_join.yml",flows)

    def shared_inputs(self,root):
        put(root,"nba_schedule.json",{"generated_at":"2026-11-10T18:00:00Z",
            "games":[{"start":"2026-11-10T22:00:00Z"}],
            "official_fixture_reconciliation":{"verified_daily_counts":{"2026-11-10":{"complete":True}}}})
        put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
            "generated_at":"2026-11-10T18:20:00Z","predictions":[{"player":"Test"}]})
        put(root,"nba_odds_github_board.json",{"schema":1,"source":"the_odds_api",
            "generated_at":"2026-11-10T18:30:00Z","quotes":[]})
        # Even valid legacy inputs cannot select the retired production route.
        put(root,"prizepicks_model_input.json",{"status":"FRESH_AUTHENTIC_PRIZEPICKS_LINES",
            "is_live":True,"updated_at":"2026-11-10T18:30:00Z","picks":[{"line":25.5}]})
        put(root,"prizepicks_site.json",{"status":"LIVE_THIRD_PARTY_PRIZEPICKS_LINES",
            "generated_at":"2026-11-10T18:40:00Z"})

    def test_shared_source_recovery_never_restarts_retired_feeds(self):
        with tempfile.TemporaryDirectory() as root:
            self.shared_inputs(root)
            report=plan(root,NOW)
            self.assertEqual([r["workflow"] for r in report["dispatch_candidates"]],
                ["nba-current-exact-line-comparisons.yml"])
            self.assertEqual(report["active_standard_source"],"nba_odds_github_board.json")
            self.assertFalse(report["credit_spending_allowed"])

    def test_corrupt_selected_shared_source_does_not_fall_back_to_old_collectors(self):
        with tempfile.TemporaryDirectory() as root:
            self.shared_inputs(root)
            for invalid in ("{broken", "[]", "null"):
                with self.subTest(invalid=invalid):
                    (Path(root)/"docs/nba_odds_github_board.json").write_text(invalid)
                    (Path(root)/"docs/nba_current_comparison_status.json").write_text(invalid)
                    self.assertEqual([r["workflow"] for r in plan(root,NOW)["dispatch_candidates"]],
                        ["nba-current-exact-line-comparisons.yml"])

    def test_current_receipt_deduplicates_replay_but_new_model_requires_one(self):
        with tempfile.TemporaryDirectory() as root:
            self.shared_inputs(root)
            put(root,"nba_current_comparison_status.json",{
                "schema":"CURRENT_NBA_EXACT_LINE_COMPARISONS_V1",
                "status":"WAITING_FOR_CAPTURE","checked_at":"2026-11-10T18:40:00Z",
                "source_generated_at":"2026-11-10T18:30:00Z",
                "schedule_generated_at":"2026-11-10T18:00:00Z"})
            self.assertEqual(plan(root,NOW)["dispatch_candidates"],[])
            put(root,"ai_projection_fallback.json",{"status":"PREGAME_PROJECTIONS_NO_LINES",
                "generated_at":"2026-11-10T18:50:00Z","predictions":[{"player":"Test"}]})
            self.assertEqual([r["workflow"] for r in plan(root,NOW)["dispatch_candidates"]],
                ["nba-current-exact-line-comparisons.yml"])

    def test_shared_source_with_no_upcoming_fixture_does_not_replay_retired_history(self):
        with tempfile.TemporaryDirectory() as root:
            self.shared_inputs(root)
            schedule=json.loads((Path(root)/"docs/nba_schedule.json").read_text())
            schedule["games"]=[]
            put(root,"nba_schedule.json",schedule)
            self.assertEqual(plan(root,NOW)["dispatch_candidates"],[])

    def test_midnight_rollover_recovers_both_original_grade_dates(self):
        now=dt.datetime(2026,12,14,9,53,tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as root:
            put(root,"ai_forecast_grade_status.json",{
                "game_date_eastern":"2026-12-12","ungraded":4,
                "generated_at":"2026-12-14T03:46:38Z"})
            put(root,"ai_forecast_today_grade_status.json",{
                "game_date_eastern":"2026-12-13","ungraded":92,
                "generated_at":"2026-12-14T03:46:38Z"})
            report=plan(root,now)
            graders=[r for r in report["dispatch_candidates"]
                     if r["workflow"]=="grade_frozen_ai_forecasts.yml"]
            self.assertEqual(graders,[{"workflow":"grade_frozen_ai_forecasts.yml",
                "reason":"PREVIOUS_DAY_GRADES_UNRESOLVED"}])
            self.assertEqual(report["grades_unresolved"],96)
            self.assertEqual(report["grades_unresolved_by_date"],
                {"2026-12-12":4,"2026-12-13":92})
            self.assertFalse(report["credit_spending_allowed"])

    def test_newer_same_day_settlement_supersedes_old_unresolved_report(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"ai_forecast_today_grade_status.json",{
                "game_date_eastern":"2026-11-09","ungraded":92,
                "generated_at":"2026-11-10T03:46:00Z"})
            put(root,"ai_forecast_grade_status.json",{
                "game_date_eastern":"2026-11-09","ungraded":0,
                "generated_at":"2026-11-10T12:00:00Z"})
            report=plan(root,NOW)
            self.assertNotIn("grade_frozen_ai_forecasts.yml",
                [r["workflow"] for r in report["dispatch_candidates"]])
            self.assertEqual(report["grades_unresolved"],0)

    def test_tied_conflicting_day_reports_keep_unresolved_count(self):
        for previous,today in ((0,4),(4,0)):
            with self.subTest(previous=previous),tempfile.TemporaryDirectory() as root:
                for name,remaining in (("ai_forecast_grade_status.json",previous),
                                       ("ai_forecast_today_grade_status.json",today)):
                    put(root,name,{"game_date_eastern":"2026-11-09","ungraded":remaining,
                                   "generated_at":"2026-11-10T12:00:00Z"})
                result=plan(root,NOW)
                self.assertEqual(result["grades_unresolved"],4)
                self.assertIn("grade_frozen_ai_forecasts.yml",
                    [r["workflow"] for r in result["dispatch_candidates"]])

    def test_recent_older_unresolved_day_still_recovers(self):
        with tempfile.TemporaryDirectory() as root:
            put(root,"ai_forecast_grade_status.json",{
                "game_date_eastern":"2026-11-08","ungraded":4,
                "generated_at":"2026-11-10T12:00:00Z"})
            graders=[r for r in plan(root,NOW)["dispatch_candidates"]
                     if r["workflow"]=="grade_frozen_ai_forecasts.yml"]
            self.assertEqual(graders,[{"workflow":"grade_frozen_ai_forecasts.yml",
                "reason":"RECENT_ARCHIVED_GRADES_UNRESOLVED"}])

    def test_grade_recovery_respects_recency_and_supported_date_scope(self):
        for date,observed in (("2026-11-09","2026-11-10T18:30:00Z"),
                              ("2026-11-10","2026-11-10T12:00:00Z"),
                              ("2026-11-11","2026-11-10T12:00:00Z"),
                              ("2026-11-06","2026-11-10T12:00:00Z")):
            with self.subTest(date=date,observed=observed),tempfile.TemporaryDirectory() as root:
                put(root,"ai_forecast_today_grade_status.json",{
                    "game_date_eastern":date,"ungraded":4,"generated_at":observed})
                self.assertNotIn("grade_frozen_ai_forecasts.yml",
                    [r["workflow"] for r in plan(root,NOW)["dispatch_candidates"]])

    def test_invalid_grade_receipt_does_not_crash_or_claim_recovered(self):
        for report in ([],{"game_date_eastern":"invalid","ungraded":4},
                       {"game_date_eastern":"2026-11-09","ungraded":"bad",
                        "generated_at":"2026-11-10T12:00:00Z"},
                       {"game_date_eastern":"2026-11-09","ungraded":4,
                        "generated_at":"2026-11-10T12:00:00"}):
            with self.subTest(report=report),tempfile.TemporaryDirectory() as root:
                put(root,"ai_forecast_today_grade_status.json",report)
                result=plan(root,NOW)
                self.assertNotIn("grade_frozen_ai_forecasts.yml",
                    [r["workflow"] for r in result["dispatch_candidates"]])
                self.assertIsNone(result["grades_unresolved"])

    def test_collector_clock_only_wakes_trusted_main_free_recovery(self):
        workflow=(Path(__file__).resolve().parents[2]/
            ".github/workflows/phase1-free-recovery.yml").read_text()
        trigger=workflow.split("  workflow_run:\n",1)[1].split("  push:\n",1)[0]
        self.assertIn('workflows: ["Shared NBA standard prop collector"]',trigger)
        self.assertIn("types: [completed]",trigger)
        self.assertIn("branches: [main]",trigger)
        condition=re.search(r"^    if: (.*)$",workflow,re.M).group(1)
        for branch,repo,event,allowed in (
            ("main","owner/repo","workflow_dispatch",True),
            ("main","owner/repo","schedule",True),
            ("feature","owner/repo","push",False),
            ("main","fork/repo","push",False),
            ("main","owner/repo","pull_request",False),
            ("main","owner/repo","pull_request_target",False)):
            with self.subTest(branch=branch,repo=repo,event=event):
                values={"github.event_name":"workflow_run",
                    "github.event.workflow_run.head_branch":branch,
                    "github.event.workflow_run.head_repository.full_name":repo,
                    "github.event.workflow_run.event":event,
                    "github.repository":"owner/repo"}
                expression=condition
                for field in sorted(values,key=len,reverse=True):
                    expression=expression.replace(field,repr(values[field]))
                self.assertEqual(eval(expression.replace("&&"," and ").replace("||"," or "),
                    {"__builtins__":{}},{}),allowed)
        # Collector failure still permits independent read-only final recovery.
        self.assertNotIn("conclusion",condition)
        # No coordinator/collector cycle and no paid-provider workflow dispatch.
        allowed=ast.literal_eval(re.search(r"allow=(\{.*?\})",workflow,re.S).group(1))
        self.assertNotIn("phase1-free-recovery.yml",allowed)
        self.assertNotIn("nba-odds-github-collector.yml",allowed)
        self.assertIn("grade_frozen_ai_forecasts.yml",allowed)
        self.assertIn("if: github.event_name != 'pull_request'",workflow)

if __name__=="__main__":unittest.main()
