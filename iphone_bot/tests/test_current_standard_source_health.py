import copy
import datetime as dt
import unittest
from unittest.mock import patch

from iphone_bot.current_standard_source_health import check
from iphone_bot.production_readiness import check as readiness
from iphone_bot.pipeline_heartbeat import evaluate as heartbeat
from iphone_bot.tests.test_automatic_line_coverage import fixtures, NOW, TIP
from iphone_bot.tests.test_production_readiness import fixtures as readiness_fixtures, NOW as READY_NOW


def source_fixture():
    data = fixtures()
    board, schedule = data[1], data[0]
    board["handoff_observation"] = {"mode": "github-shared-nba-v1", "last_observed_at": NOW.isoformat()}
    board["credit_upper_bounds"] = {"monthly_cap": 450, "daily_cap": 12}
    report = {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1", "generated_at": NOW.isoformat(),
              "input_errors": [], "games": [{"sport": "NBA", "game_id": "401910098",
              "start": TIP.isoformat(), "away": "Boston Celtics", "home": "Brooklyn Nets",
              "originally_saved_pretip_quotes": 1}]}
    return board, schedule, report


class CurrentStandardSourceTests(unittest.TestCase):
    def test_operational_research_coverage_never_certifies_primary_picks(self):
        files = readiness_fixtures()
        files["nba_odds_github_board.json"] = {}
        result = {"errors":[],"missing_due_games":0,"waiting_games":0,
            "source_quotes":1,"frozen_research_comparisons":1,"games":[],
            "observed_at":READY_NOW.isoformat(),"status":"OBSERVED_STANDARD_QUOTES"}
        with patch("iphone_bot.production_readiness.check_shared_source", return_value=result):
            report=readiness(READY_NOW,files)
        self.assertEqual(report["status"],"READY")
        self.assertTrue(report["operationally_ready"])
        self.assertFalse(report["ready_for_trustworthy_picks"])
        self.assertEqual(report["primary_pick_certification"],"NOT_CERTIFIED_SHARED_RESEARCH")

    def test_shared_heartbeat_keeps_real_past_gaps_and_never_wakes_retired_feeds(self):
        board, schedule, receipt = source_fixture()
        receipt["games"].append({"sport":"NBA","started":True,"game_has_capture_proof":False,
            "game":"Missed Away @ Home","start":(NOW-dt.timedelta(days=1)).isoformat()})
        result = heartbeat(NOW, {"nba_odds_github_board.json":board,
            "nba_schedule.json":schedule,"automatic_line_coverage.json":receipt}, {"events":[]})
        stages = {row["stage"]:row for row in result["stages"]}
        self.assertEqual(stages["lines_publish"]["status"], "OK")
        self.assertIsNone(stages["lines_publish"]["recovery_workflow"])
        self.assertEqual(stages["historical_capture_integrity"]["status"], "FAIL")
        self.assertEqual(stages["picks_frozen"]["recovery_workflow"], "nba-current-exact-line-comparisons.yml")
        self.assertFalse(stages["picks_frozen"]["evidence"]["calibrated"])

    def test_real_line_coverage_does_not_invent_model_or_full_provider_coverage(self):
        result = check(*source_fixture(), NOW)
        self.assertEqual(result["status"], "OBSERVED_STANDARD_QUOTES")
        self.assertEqual(result["source_quotes"], 1)
        self.assertEqual(result["frozen_research_comparisons"], 0)
        self.assertFalse(result["provider_board_complete"])

    def test_waiting_and_due_failures_are_separate(self):
        board, schedule, report = source_fixture()
        board["quotes"] = []
        schedule["games"][0]["start"] = (NOW+dt.timedelta(hours=7)).isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["games"][0]["status"], "WAITING_FOR_CAPTURE_WINDOW")
        schedule["games"][0]["start"] = (NOW+dt.timedelta(hours=2)).isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["games"][0]["status"], "WAITING_FOR_PROVIDER_LINES")
        schedule["games"][0]["start"] = TIP.isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["status"], "CAPTURE_GAPS")

    def test_current_quote_requires_separate_original_archive_receipt(self):
        board, schedule, report = source_fixture()
        report["games"][0]["originally_saved_pretip_quotes"] = 0
        result = check(board, schedule, report, NOW)
        self.assertEqual(result["games"][0]["status"], "ARCHIVE_PROOF_MISSING")
        self.assertEqual(result["status"], "CAPTURE_GAPS")

    def test_stale_clock_invalid_quote_and_bad_limits_stay_blocked(self):
        for kind in ("clock", "quote", "caps", "receipt"):
            with self.subTest(kind=kind):
                board, schedule, report = source_fixture()
                if kind == "clock": board["handoff_observation"]["last_observed_at"] = (NOW-dt.timedelta(hours=1)).isoformat()
                if kind == "quote": board["quotes"][0]["is_standard"] = False
                if kind == "caps": board["credit_upper_bounds"]["daily_cap"] = 100
                if kind == "receipt": report["input_errors"] = ["INVALID_CALENDAR"]
                self.assertEqual(check(board, schedule, report, NOW)["status"], "BLOCKED")

    def test_wrong_game_quote_is_rejected_and_historical_quotes_do_not_cover_today(self):
        board, schedule, report = source_fixture()
        board["quotes"][0]["matchup"] = "Boston Celtics @ Chicago Bulls"
        self.assertEqual(check(board, schedule, report, NOW)["status"], "BLOCKED")
        board, schedule, report = source_fixture()
        board["quotes"][0]["canonical_game_id"] = "401910099"
        result = check(board, schedule, report, NOW)
        self.assertEqual(result["source_quotes"], 0)
        self.assertEqual(result["status"], "CAPTURE_GAPS")

    def test_invalid_board_has_stable_fail_closed_output(self):
        _, schedule, report = source_fixture()
        result = check({}, schedule, report, NOW)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["source_quotes"], 0)

    def test_readiness_uses_current_source_and_records_expected_wait_without_certifying_picks(self):
        files = readiness_fixtures()
        game = files["nba_schedule.json"]["games"][0]
        game.update(id="401910098", away="Away", home="Home",
                    start=(READY_NOW+dt.timedelta(hours=7)).isoformat())
        files["nba_odds_github_board.json"] = {"schema": 1, "source": "the_odds_api", "quotes": [],
            "handoff_observation": {"mode": "github-shared-nba-v1", "last_observed_at": READY_NOW.isoformat()},
            "credit_upper_bounds": {"monthly_cap": 450, "daily_cap": 12}}
        files["automatic_line_coverage.json"] = {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1",
            "generated_at": READY_NOW.isoformat(), "input_errors": [], "games": []}
        files["prizepicks_site.json"] = {"generated_at": "2026-10-01T00:00:00Z"}
        result = readiness(READY_NOW, files)
        self.assertEqual(result["components"]["prizepicks_lines"]["state"], "WAITING")
        self.assertEqual(result["status"], "WAITING_FOR_CAPTURE")
        self.assertFalse(result["ready_for_trustworthy_picks"])
        self.assertEqual(result["legacy_source_diagnostics"]["prizepicks_lines"]["state"], "DEGRADED")
        files["nba_odds_github_board.json"] = {}
        self.assertEqual(readiness(READY_NOW, files)["status"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
