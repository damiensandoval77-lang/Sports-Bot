"""Audit entry points must supply independent form-coverage evidence.

The supplement's receipt-validation tests own coverage rules. These integration
tests exercise the filesystem boundary so a correct validator does not silently
lose its calendar/ID inputs, or receive self-asserted copies from current_form.
"""
import contextlib
import copy
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iphone_bot import audit_failure_domains, current_nba_capture_audit
from iphone_bot import end_to_end_readiness, production_readiness


NOW = dt.datetime(2026, 12, 18, 5, 30, tzinfo=dt.timezone.utc)
CALENDAR = "nba_season_schedule_2026_27.json"
GAME_IDS = "official_nba_game_ids.json"
START_REVISIONS = "nba/verified_historical_start_revisions.json"


class FormAuditInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        docs = Path(__file__).resolve().parents[2] / "docs"
        self.calendar = json.loads((docs / CALENDAR).read_text())
        self.game_ids = json.loads((docs / GAME_IDS).read_text())
        self.start_revisions = json.loads((docs / START_REVISIONS).read_text())
        self.put(CALENDAR, self.calendar)
        self.put(GAME_IDS, self.game_ids)
        self.put(START_REVISIONS, self.start_revisions)
        self.put("current_form.json", {
            "source_version": "2026-12-16",
            CALENDAR: {"untrusted_embedded_copy": True},
            GAME_IDS: {"untrusted_embedded_copy": True},
        })
        self.pinned_form = {"source_version": "2026-12-16", "retained_model_input": True}
        self.put("ai_projection_form_evidence.json", self.pinned_form)
        self.put("nba_schedule.json", {
            "coverage_complete": True,
            "generated_at": NOW.isoformat(),
            "games": [game for game in self.calendar["games"]
                      if game["date_eastern"] == "2026-12-18"],
        })

    def put(self, name, value):
        path = self.root / "docs" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def assert_independent_context(self, inputs):
        self.assertEqual(inputs[CALENDAR], self.calendar)
        self.assertEqual(inputs[GAME_IDS], self.game_ids)
        self.assertEqual(inputs[START_REVISIONS], self.start_revisions)
        self.assertEqual(inputs["ai_projection_form_evidence.json"], self.pinned_form)
        self.assertEqual(inputs["current_form.json"]["source_version"], "2026-12-16")
        self.assertNotEqual(inputs[CALENDAR], inputs["current_form.json"][CALENDAR])
        self.assertNotEqual(inputs[GAME_IDS], inputs["current_form.json"][GAME_IDS])

    def test_capture_entrypoint_forwards_independent_artifacts_without_mutation(self):
        before = {str(path): path.read_bytes() for path in self.root.rglob("*.json")}
        with patch("iphone_bot.automatic_line_coverage.load_inputs", return_value={}), \
                patch.object(current_nba_capture_audit, "evaluate", return_value={}) as evaluate:
            current_nba_capture_audit.from_root(self.root, NOW)
        self.assert_independent_context(evaluate.call_args.kwargs["eligibility"])
        self.assertEqual({str(path): path.read_bytes() for path in self.root.rglob("*.json")}, before)

    def test_production_entrypoint_passes_independent_calendar_to_eligibility(self):
        result = {"status": "WAITING_FOR_CAPTURE", "passing_required_checks": 0,
                  "required_checks": 1, "blocking_components": [], "degraded_components": []}
        with patch.object(production_readiness, "ROOT", self.root), \
                patch.object(production_readiness, "OUTPUT", self.root / "docs/production_readiness.json"), \
                patch.object(production_readiness, "check", return_value=result) as check, \
                patch("research.intelligence_comparison_history.recent_receipts", return_value=[]), \
                contextlib.redirect_stdout(io.StringIO()):
            production_readiness.main()
        self.assert_independent_context(check.call_args.args[1])

    def test_end_to_end_reuses_independent_calendar_for_both_checks(self):
        with patch.object(end_to_end_readiness, "ROOT", self.root), \
                patch.object(end_to_end_readiness, "shared_evidence", return_value={}) as shared, \
                patch.object(end_to_end_readiness, "evaluate", return_value={"status": "READY"}) as evaluate, \
                contextlib.redirect_stdout(io.StringIO()):
            end_to_end_readiness.main()
        inputs = shared.call_args.args[3]
        self.assert_independent_context(inputs)
        self.assertIs(evaluate.call_args.kwargs["season"], inputs[CALENDAR])

    def test_failure_domain_recompute_supplies_independent_coverage_context(self):
        with patch.object(audit_failure_domains, "ROOT", self.root / "docs"), \
                patch("iphone_bot.current_standard_source_health.check", return_value={}) as check:
            self.assertEqual(audit_failure_domains.recompute_active_source(NOW), {})
        check.assert_called_once()
        self.assert_independent_context(check.call_args.kwargs["inputs"])

    def test_missing_or_malformed_independent_ids_never_use_embedded_form_claim(self):
        path = self.root / "docs" / GAME_IDS
        for body in (None, "{broken-json"):
            with self.subTest(body=body):
                if body is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(body)
                with patch("iphone_bot.automatic_line_coverage.load_inputs", return_value={}), \
                        patch.object(current_nba_capture_audit, "evaluate", return_value={}) as evaluate:
                    current_nba_capture_audit.from_root(self.root, NOW)
                self.assertEqual(evaluate.call_args.kwargs["eligibility"][GAME_IDS], {})


class SupplementEligibilityWiringTests(unittest.TestCase):
    def setUp(self):
        from iphone_bot.nba_standard_quote_archive import freeze
        from iphone_bot.tests.test_current_standard_source_health import source_fixture, NOW as source_now
        self.now = source_now
        self.board, self.schedule, self.receipt = source_fixture()
        game = self.schedule["games"][0]
        game.update(game_state="pre", away_abbreviation="BOS", home_abbreviation="BKN")
        quote = self.board["quotes"][0]
        player = dict(player=quote["player"], player_id="111", team="BOS", games=1,
                      latest_game="2026-12-12", log=[["2026-12-12", "SAS", 4, 3, 2, 9, 18]])
        final = dict(player=player["player"], team="BOS", opponent="SAS", date="2026-12-12",
                     source="NBA_CDN_FINAL", source_game_id="0022600123", nba_person_id="111",
                     final_confirmed=True, PTS=4, REB=3, AST=2, PRA=9, MIN=18)
        other = dict(player="Other", player_id="222", start=quote["event_start"])
        hold = dict(player_id="111", player=quote["player"], game_id=game["id"], team="BOS",
                    start=game["start"], same_team_dates=["2026-12-12"], form_at=self.now.isoformat(),
                    reason="INSUFFICIENT_SAME_TEAM_HISTORY")
        self.inputs = {
            "current_form.json": dict(players=[player], season="2026-27", updated_at=self.now.isoformat(),
                source_version="2026-12-12", player_count=1, failed_game_count=0,
                log_fields=["date", "opponent", "PTS", "REB", "AST", "PRA", "MIN"]),
            "verified_final_player_cache.json": dict(rows=[final]),
            "nba/standard-quotes/2026-12-14.json": freeze([quote], "2026-12-14", self.now),
            "verified_nba_roster_departures.json": dict(
                status="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED", roster_departures=[]),
            "ai_projection_fallback.json": dict(status="PREGAME_PROJECTIONS_NO_LINES", predictions=[other],
                generated_at=self.now.isoformat(), history_exclusions=[hold]),
            "ai_no_line_pregame_archive.json": dict(status="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                predictions=[other], prediction_versions=[]),
            CALENDAR: {"independent_calendar": True},
            GAME_IDS: {"independent_game_ids": True},
            START_REVISIONS: {"independent_start_revisions": True},
        }

    def check(self, inputs):
        from iphone_bot.current_standard_source_health import check
        return check(self.board, self.schedule, self.receipt, self.now, inputs=inputs)

    def test_stale_csv_requires_verified_prior_et_date_and_forwards_exact_context(self):
        # Coverage receipt replay is tested in test_official_form_supplement;
        # only that boundary is mocked here, while player/quote/hold checks run.
        for through, expected in ((dt.date(2026, 12, 13), 1), (None, 0),
                                  (dt.date(2026, 12, 12), 0), (dt.date(2026, 12, 14), 0),
                                  (dt.date(2026, 12, 15), 0)):
            with self.subTest(through=through), patch(
                    "iphone_bot.official_form_supplement.verified_through", return_value=through) as verify:
                report = self.check(self.inputs)
            verify.assert_called_once_with(self.inputs["current_form.json"], self.inputs[CALENDAR],
                self.inputs[GAME_IDS], self.now, revisions=self.inputs[START_REVISIONS])
            self.assertEqual(report["verified_history_exclusions"], expected)
            self.assertEqual(report["unresolved_quotes"], 1-expected)
            self.assertEqual(report["source_quotes"], 1)
            self.assertEqual(report["frozen_research_comparisons"], 0)

    def test_verified_supplement_cannot_waive_existing_player_final_or_hold_checks(self):
        changes = (
            lambda data: data["current_form.json"]["players"][0].update(team="SAS"),
            lambda data: data["verified_final_player_cache.json"]["rows"][0].update(nba_person_id="333"),
            lambda data: data["ai_projection_fallback.json"]["history_exclusions"][0].update(game_id="wrong"),
            lambda data: data["ai_projection_fallback.json"]["history_exclusions"][0].update(reason="GAP_OVER_NINE_DAYS"),
            lambda data: data["current_form.json"].update(updated_at=(self.now+dt.timedelta(seconds=1)).isoformat()),
        )
        for change in changes:
            data = copy.deepcopy(self.inputs)
            change(data)
            with self.subTest(change=change), patch(
                    "iphone_bot.official_form_supplement.verified_through", return_value=dt.date(2026, 12, 13)):
                report = self.check(data)
            self.assertEqual(report["verified_history_exclusions"], 0)
            self.assertEqual(report["unresolved_quotes"], 1)


if __name__ == "__main__":
    unittest.main()
