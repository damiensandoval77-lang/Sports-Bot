"""Current-source audit regressions: original evidence, due windows and grading."""
import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iphone_bot.current_nba_capture_audit import evaluate, from_root, ACCEPTED
from iphone_bot.nba_prospective_comparisons import freeze, SCHEMA
from iphone_bot.nba_market_projection_join import attach_rows
from iphone_bot.current_standard_source_health import check as source_health
from iphone_bot.unified_dames_readiness import capture_issue_codes, evaluate as unified
from iphone_bot.app_release_gate import evaluate as release_gate
from iphone_bot.tests import test_publish_current_nba_comparisons as publisher_fixtures
from iphone_bot.tests import test_unified_dames_readiness as unified_fixtures
from iphone_bot.tests.test_app_release_gate import fixture as release_fixture


def fixture():
    source = publisher_fixtures.CurrentComparisonPublisherTests()
    source.setUp()
    source.schedule["games"][0]["game"] = source.quote["matchup"]
    source.board["handoff_observation"] = {
        "mode": "github-shared-nba-v1", "last_observed_at": source.now.isoformat()}
    source.board["credit_upper_bounds"].update(daily_cap=12, monthly_cap=450)
    game = source.schedule["games"][0]
    receipt = {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1",
        "generated_at": source.now.isoformat(), "input_errors": [], "games": [
            {"sport": "NBA", "game_id": game["id"], "start": game["start"],
             "game": game["game"], "away": game["away"], "home": game["home"],
             "originally_saved_pretip_quotes": 1, "game_has_capture_proof": True}]}
    forecasts = {"status": "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
        "predictions": copy.deepcopy(source.reports[0]["predictions"])}
    return source, receipt, forecasts


class CurrentCaptureAuditTests(unittest.TestCase):
    def setUp(self):
        self.source, self.receipt, self.forecasts = fixture()
        self.now = self.source.now
        self.comparisons = {"schema": SCHEMA, "records": []}
        self.grades = {"version": 1, "records": []}

    def report(self, **kwargs):
        return evaluate(self.source.schedule, self.source.board, self.receipt,
            self.forecasts, self.comparisons, self.grades, self.now, **kwargs)

    def test_original_source_and_forecast_are_separate_from_research_and_certification(self):
        before = copy.deepcopy((self.source.board, self.forecasts, self.receipt))
        report = self.report()
        self.assertEqual(report["status"], "OBSERVED_SOURCE_CAPTURE")
        self.assertEqual(report["summary"]["total_quotes"], 1)
        self.assertEqual(report["summary"]["total_ai_only"], 1)
        self.assertEqual(report["summary"]["total_frozen_research_comparisons"], 0)
        self.assertEqual(report["summary"]["total_line_backed"], 0)
        self.assertFalse(report["ready_for_trustworthy_picks"])
        self.assertFalse(report["all_players_and_lines_verified"])
        self.assertEqual(report["provider_requests"], 0)
        self.assertEqual((self.source.board, self.forecasts, self.receipt), before)

    def test_audit_forwards_only_verified_abstentions_and_keeps_quote_denominator(self):
        with patch("iphone_bot.current_standard_source_health.short_history",
                   return_value={"reason":"INSUFFICIENT_SAME_TEAM_HISTORY"}) as proof:
            result=self.report(eligibility={"current_form.json":{}})
        proof.assert_called_once()
        self.assertEqual(result["summary"]["total_quotes"],1)
        self.assertEqual(result["summary"]["total_frozen_research_comparisons"],0)
        self.assertEqual(result["current_upcoming_coverage"]["verified_history_exclusions"],1)
        self.assertEqual(result["current_upcoming_coverage"]["unresolved_quotes"],0)
        self.assertEqual(self.report()["current_upcoming_coverage"]["unresolved_quotes"],1)
        self.assertFalse(result["ready_for_trustworthy_picks"])

    def test_waiting_does_not_pass_after_the_exact_capture_deadline(self):
        self.source.board["quotes"] = []
        self.receipt["games"] = []
        self.source.schedule["games"][0]["start"] = (self.now+dt.timedelta(minutes=30,seconds=1)).isoformat()
        waiting = self.report()
        self.assertEqual(waiting["status"], "WAITING_FOR_CAPTURE")
        self.assertFalse(waiting["ready_for_trustworthy_picks"])
        self.source.schedule["games"][0]["start"] = (self.now+dt.timedelta(minutes=30)).isoformat()
        blocked = self.report()
        self.assertEqual(blocked["status"], "CAPTURE_INCOMPLETE")
        self.assertIn("NO_CAPTURED_PROVIDER_LINES", blocked["games"][0]["issues"])

    def test_historical_misses_remain_failed_while_future_slate_waits(self):
        self.source.board["quotes"] = []
        self.source.schedule["games"][0]["start"] = (self.now+dt.timedelta(hours=7)).isoformat()
        self.receipt["games"] = [{"sport": "NBA", "game_id": "401910101",
            "game": "Houston Rockets @ Chicago Bulls", "away": "Houston Rockets",
            "home": "Chicago Bulls", "start": (self.now-dt.timedelta(hours=5)).isoformat(),
            "originally_saved_pretip_quotes": 0, "game_has_capture_proof": False}]
        report = self.report(upcoming_only=True)
        self.assertEqual(report["status"], "CAPTURE_INCOMPLETE")
        self.assertEqual(report["current_operational_status"], "WAITING_FOR_CAPTURE")
        self.assertEqual(report["historical_capture_status"], "FAILED")
        self.assertEqual(report["historical_capture_gaps"][0]["game_id"], "401910101")
        self.assertIn("HISTORICAL_PRETIP_CAPTURE_GAPS", capture_issue_codes(report))

    def test_receipt_must_match_the_exact_game_and_original_archive_proof(self):
        for field, value in (("start", (self.now+dt.timedelta(hours=1)).isoformat()),
                ("away", "Chicago Bulls"), ("game_has_capture_proof", False),
                ("originally_saved_pretip_quotes", 0)):
            original = copy.deepcopy(self.receipt)
            with self.subTest(field=field):
                self.receipt["games"][0][field] = value
                report = self.report()
                self.assertEqual(report["status"], "CAPTURE_INCOMPLETE")
                self.assertIn("ORIGINAL_PRETIP_ARCHIVE_PROOF_MISSING", report["games"][0]["issues"])
            self.receipt = original

    def test_original_prediction_cannot_be_created_from_refresh_or_other_game(self):
        for field, value in (("captured_at", None), ("captured_at", "2026-12-13"),
                ("captured_at", self.source.quote["event_start"]),
                ("captured_at", (self.now+dt.timedelta(seconds=1)).isoformat()),
                ("game", "Sacramento Kings @ New Orleans Pelicans"),
                ("team", "LAC"), ("is_pregame_prediction", False),
                ("projection", float("nan"))):
            original = copy.deepcopy(self.forecasts)
            with self.subTest(field=field, value=value):
                self.forecasts["generated_at"] = self.now.isoformat()
                self.forecasts["predictions"][0][field] = value
                report = self.report()
                self.assertEqual(report["summary"]["total_ai_only"], 0)
                self.assertNotIn(report["status"], ACCEPTED)
            self.forecasts = original

    def test_later_versions_do_not_replace_missing_original_predictions(self):
        self.forecasts["prediction_versions"] = self.forecasts["predictions"]
        self.forecasts["predictions"] = []
        self.assertEqual(self.report()["summary"]["total_ai_only"], 0)
        self.assertEqual(self.report()["status"], "CAPTURE_INCOMPLETE")

    def test_research_requires_valid_durable_pre_tip_freeze(self):
        quotes = attach_rows([self.source.quote], self.source.schedule,
            self.source.reports, self.source.injuries, self.now)
        self.comparisons = freeze(quotes, self.comparisons, self.now)
        report = self.report()
        self.assertEqual(report["summary"]["total_frozen_research_comparisons"], 1)
        self.assertEqual(report["summary"]["total_line_backed"], 0)
        self.comparisons["records"][0]["quote"]["line"] += 1
        self.assertIn("PROSPECTIVE_RESEARCH_ARCHIVE_INVALID", self.report()["issues"])

    def test_future_freeze_cannot_count_as_current_evidence(self):
        quotes = attach_rows([self.source.quote], self.source.schedule,
            self.source.reports, self.source.injuries, self.now)
        self.comparisons = freeze(quotes, self.comparisons, self.now+dt.timedelta(minutes=1))
        self.assertIn("PROSPECTIVE_RESEARCH_ARCHIVE_INVALID", self.report()["issues"])

    def test_grading_counts_only_the_same_original_forecast_with_final_source(self):
        prediction = self.forecasts["predictions"][0]
        grade = {**prediction, "status": "GRADED", "actual": 9,
            "final_source": "ESPN_FINAL", "source_game_id": "401910103", "betting_grade": None}
        self.grades["records"] = [grade]
        self.assertEqual(self.report()["summary"]["total_ai_only_graded"], 0,
            "A final cannot count before the original fixture starts")
        self.now += dt.timedelta(minutes=34)
        self.assertEqual(self.report()["summary"]["total_ai_only_graded"], 1)
        for field, value in (("projection", 12), ("game", "Sacramento Kings @ New Orleans Pelicans"),
                ("actual", None), ("final_source", "ESTIMATED"), ("source_game_id", None)):
            self.grades["records"] = [{**grade, field: value}]
            with self.subTest(field=field):
                self.assertEqual(self.report()["summary"]["total_ai_only_graded"], 0)

    def test_stale_schedule_clock_and_malformed_receipts_never_pass(self):
        for kind in ("schedule", "clock", "count", "duplicate", "forecast_shape"):
            source, receipt, forecasts = fixture()
            if kind == "schedule": source.schedule["generated_at"] = (self.now-dt.timedelta(hours=13)).isoformat()
            if kind == "clock": source.board["handoff_observation"]["last_observed_at"] = (self.now-dt.timedelta(hours=1)).isoformat()
            if kind == "count": receipt["games"][0]["originally_saved_pretip_quotes"] = True
            if kind == "duplicate": receipt["games"] *= 2
            if kind == "forecast_shape": forecasts["predictions"] = None
            with self.subTest(kind=kind):
                report = evaluate(source.schedule, source.board, receipt, forecasts,
                    self.comparisons, now=self.now)
                self.assertEqual(report["status"], "CAPTURE_INCOMPLETE")

    def test_cancelled_and_postponed_games_are_not_expected_capture_targets(self):
        self.source.board["quotes"] = []
        self.receipt["games"] = []
        for state in ("cancelled", "postponed"):
            self.source.schedule["games"][0]["game_state"] = state
            with self.subTest(state=state):
                self.assertEqual(self.report(upcoming_only=True)["status"], "NO_UPCOMING_GAMES")
                self.assertEqual(source_health(self.source.board, self.source.schedule,
                    self.receipt, self.now)["status"], "NO_UPCOMING_GAMES")

    def test_from_root_recomputes_saved_source_receipt_without_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path, value in (("docs/nba_schedule.json", self.source.schedule),
                    ("docs/nba_odds_github_board.json", self.source.board),
                    ("docs/ai_no_line_pregame_archive.json", self.forecasts),
                    ("data/nba/research/exact_line_model_comparisons.json", self.comparisons),
                    ("docs/ai_forecast_actual_ledger.json", self.grades)):
                target = root/path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(value))
            original = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.json")}
            with patch("iphone_bot.automatic_line_coverage.load_inputs", return_value=self.receipt) as build:
                report = from_root(root, self.now)
            build.assert_called_once_with(root, self.now)
            self.assertEqual(report["status"], "OBSERVED_SOURCE_CAPTURE")
            self.assertEqual({str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.json")}, original)

    def test_unified_gate_uses_current_inputs_and_never_claims_certification(self):
        setup = unified_fixtures.UnifiedIntegrityTests()
        setup.setUp()
        try:
            for path, data in (("nba_schedule.json", self.source.schedule),
                    ("nba_odds_github_board.json", self.source.board),
                    ("ai_no_line_pregame_archive.json", self.forecasts),
                    ("automatic_line_coverage.json", self.receipt),
                    ("tonight_capture_gradeability.json", self.report())):
                setup.put(path, json.dumps(data))
            result = unified(setup.root, self.now)
            self.assertEqual(result["sports"]["NBA"]["state"], "READY")
            self.assertFalse(result["ready_for_trustworthy_picks"])
            self.source.board["handoff_observation"]["last_observed_at"] = (self.now-dt.timedelta(hours=1)).isoformat()
            setup.put("nba_odds_github_board.json", json.dumps(self.source.board))
            self.assertEqual(unified(setup.root, self.now)["sports"]["NBA"]["state"], "DEGRADED")
        finally:
            setup.doCleanups()

    def test_changed_report_cannot_hide_current_or_historical_failures(self):
        report = self.report()
        self.assertEqual(capture_issue_codes(report), [])
        for field, value in (("issues", ["UNKNOWN_FAILURE"]), ("issues", None),
                ("historical_capture_status", "UNKNOWN"), ("ready_for_trustworthy_picks", True)):
            with self.subTest(field=field):
                self.assertTrue(capture_issue_codes({**report, field: value}))
        report["games"][0]["issues"] = ["NO_CAPTURED_PROVIDER_LINES"]
        self.assertTrue(capture_issue_codes(report))

    def test_release_gate_explains_current_schema_without_relaxing_certification(self):
        inputs = release_fixture()
        for value in inputs.values():
            if isinstance(value, dict) and "checked_at" in value:
                value["checked_at"] = self.now.isoformat()
        inputs["nba_capture"] = self.report()
        previous = {"checks_passing": True, "checked_at": self.now.isoformat(),
            "healthy_streak_started_at": (self.now-dt.timedelta(hours=100)).isoformat()}
        report = release_gate(inputs, self.now, previous)
        self.assertFalse(report["release_certified"])
        self.assertEqual(report["checks"]["nba_capture"]["issues"], [
            "SHARED_RESEARCH_COMPARISONS_NOT_CERTIFIED_PRIMARY_PICKS"])


if __name__ == "__main__":
    unittest.main()
