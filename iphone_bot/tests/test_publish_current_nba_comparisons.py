import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from iphone_bot import publish_current_nba_comparisons as publisher
from iphone_bot import nba_prospective_comparisons as prospective
from iphone_bot.tests import test_nba_market_projection_join as fixtures


class CurrentComparisonPublisherTests(unittest.TestCase):
    def setUp(self):
        source = fixtures.ProjectionJoinTests()
        source.setUp()
        self.now, self.quote = source.now, source.quote
        self.schedule = {**source.schedule, "generated_at": self.now.isoformat(),
            "dates_eastern": ["2026-12-13"], "games": [{**source.game, "game_state": "pre"}]}
        self.board = {"schema": 1, "source": "the_odds_api", "status": "verified",
            "generated_at": self.now.isoformat(), "quotes": [self.quote],
            "credit_upper_bounds": {"daily": 12, "monthly": 109},
            "attempts": [{"event_id": self.quote["event_id"], "credits": 1}]}
        self.reports, self.injuries = [source.report], source.injuries
        self.archive = {"schema": prospective.SCHEMA, "records": []}

    def build(self):
        return publisher.build(self.board, self.schedule, self.reports,
            self.injuries, self.archive, self.now)

    def test_publishes_existing_primary_evidence_and_original_receipts_unchanged(self):
        original = copy.deepcopy(self.board)
        board, archive, report = self.build()
        self.assertEqual(self.board, original)
        original_quote = copy.deepcopy(board["quotes"][0])
        evidence = original_quote.pop("model_attachment")
        self.assertEqual(original_quote, original["quotes"][0])
        self.assertEqual({k: v for k, v in board.items() if k != "quotes"},
            {k: v for k, v in original.items() if k != "quotes"})
        self.assertEqual(evidence["projection"], self.reports[0]["predictions"][0]["projection"])
        self.assertEqual(report["status"], "READY_FOR_RESEARCH")
        self.assertEqual(report["new_prospective_records"], 1)
        self.assertEqual(len(archive["records"]), 1)
        self.assertEqual(report["provider_requests"], 0)
        self.assertIsNone(report["american_odds"])
        self.assertIsNone(report["expected_value"])
        self.assertFalse(report["calibrated"])

    def test_original_unattached_quote_stays_raw_on_every_republish(self):
        from iphone_bot import nba_standard_quote_archive as source
        day = "2026-12-13"
        original = source.freeze([self.quote], day, self.now)
        self.assertEqual(len(original["records"]), 1)
        history = {f"nba/standard-quotes/{day}.json": original}
        attached, frozen, _ = self.build()
        saved = copy.deepcopy((original, frozen, attached))
        for board in (self.board, attached):
            result, after, status = publisher.build(
                board, self.schedule, self.reports, self.injuries, frozen,
                self.now + dt.timedelta(seconds=1), history_inputs=history)
            self.assertEqual(result, self.board)
            self.assertEqual(after, frozen)
            self.assertEqual(status["quote_only_by_reason"], {"ARCHIVED_WITHOUT_ATTACHMENT": 1})
            self.assertEqual(status["new_comparisons"], 0)
            self.assertEqual(status["unresolved_quote_only_rows"], 1)
            self.assertEqual(status["provider_requests"], 0)
        self.assertEqual(saved, (original, frozen, attached))

    def test_original_attached_quote_not_downgraded(self):
        from iphone_bot import nba_standard_quote_archive as source
        attached, frozen, _ = self.build()
        day = "2026-12-13"
        history = {f"nba/standard-quotes/{day}.json": source.freeze(attached["quotes"], day, self.now)}
        result, after, status = publisher.build(
            attached, self.schedule, self.reports, self.injuries, frozen,
            self.now + dt.timedelta(seconds=1), history_inputs=history)
        self.assertEqual(result, attached)
        self.assertEqual(after, frozen)
        self.assertEqual(status["current_comparisons"], 1)

    def test_later_forecast_cannot_fill_an_earlier_quote(self):
        self.reports[0]["predictions"][0]["captured_at"] = (self.now + dt.timedelta(seconds=1)).isoformat()
        board, archive, report = self.build()
        self.assertEqual(board, self.board)
        self.assertEqual(archive, self.archive)
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["reason"], "NO_COMPATIBLE_PREQUOTE_FORECAST")

    def test_quote_only_receipts_explain_rejected_join_without_changing_it(self):
        self.reports[0]["predictions"][0]["captured_at"]=(self.now+dt.timedelta(seconds=1)).isoformat()
        board,archive,report=self.build()
        self.assertEqual(report["quote_only_by_reason"],{"NO_ELIGIBLE_PREQUOTE_FORECAST":1})
        self.assertEqual(report["quote_only_diagnostics"][0]["prequote_candidates"],0)
        self.assertEqual(board,self.board)
        self.reports[0]["predictions"][0]["game"]="Different @ Fixture"
        self.assertEqual(self.build()[2]["quote_only_by_reason"],{"FORECAST_FIXTURE_OR_TEAM_MISMATCH":1})
        self.reports[0]["predictions"]=[]
        self.assertEqual(self.build()[2]["quote_only_by_reason"],{"NO_EXACT_PLAYER_STAT_FORECAST":1})
    def test_history_pass_requires_independent_proof_and_does_not_create_forecast(self):
        from iphone_bot.nba_standard_quote_archive import freeze
        from iphone_bot.tests.test_current_standard_source_health import source_fixture, NOW
        board, schedule, _ = source_fixture()
        board["generated_at"] = NOW.isoformat()
        schedule.update(generated_at=NOW.isoformat(), dates_eastern=["2026-12-14"])
        schedule["games"][0].update(game_state="pre", away_abbreviation="BOS", home_abbreviation="BKN")
        q = board["quotes"][0]
        player = dict(player=q["player"], player_id="111", team="BOS", games=1,
                      latest_game="2026-12-12", log=[["2026-12-12", "SAS", 4, 3, 2, 9, 18]])
        final = dict(player=q["player"], team="BOS", opponent="SAS", date="2026-12-12",
                     source="NBA_CDN_FINAL", source_game_id="0022600123", nba_person_id="111",
                     final_confirmed=True, PTS=4, REB=3, AST=2, PRA=9, MIN=18)
        other = dict(player="Other", player_id="222", start=q["event_start"])
        proof = {"current_form.json": dict(players=[player], season="2026-27", updated_at=NOW.isoformat(),
                     source_version="2026-12-14", player_count=1, failed_game_count=0,
                     log_fields=["date", "opponent", "PTS", "REB", "AST", "PRA", "MIN"]),
                 "verified_final_player_cache.json": dict(rows=[final]),
                 "nba/standard-quotes/2026-12-14.json": freeze([q], "2026-12-14", NOW),
                 "verified_nba_roster_departures.json": dict(status="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED",
                                                           roster_departures=[]),
                 "ai_projection_fallback.json": dict(status="PREGAME_PROJECTIONS_NO_LINES", predictions=[other]),
                 "ai_no_line_pregame_archive.json": dict(status="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                                                      predictions=[other], prediction_versions=[])}
        def evaluate(reports=()):
            new, archive, report = publisher.build(board, schedule, list(reports), {}, self.archive, NOW, history_inputs=proof)
            self.assertEqual((new, archive), (board, self.archive))
            self.assertEqual(report["quote_only_rows"], 1)
            self.assertEqual(report["current_comparisons"], 0)
            self.assertEqual(report["new_prospective_records"], 0)
            self.assertFalse(report["eligible_for_top_picks"])
            return report
        report = evaluate()
        self.assertEqual(report["verified_history_exclusions"], 1)
        self.assertEqual(report["unresolved_quote_only_rows"], 0)
        self.assertEqual(report["quote_only_by_reason"], {"INSUFFICIENT_SAME_TEAM_HISTORY": 1})
        self.assertEqual(report["quote_only_diagnostics"][0]["verified_model_pass"]["appearances"], 1)
        old = dict(player=q["player"], player_id="111", team="BOS",
                   stat=publisher.join.MARKETS[q["market_key"]],
                   game="Boston Celtics @ San Antonio Spurs",
                   start="2026-12-12T23:00:00+00:00",
                   captured_at="2026-12-12T20:00:00+00:00")
        archive_report = proof["ai_no_line_pregame_archive.json"]
        archive_report["prediction_versions"].append(old)
        old_fixture = evaluate([archive_report])
        self.assertEqual(old_fixture["verified_history_exclusions"], 1)
        self.assertEqual(old_fixture["unresolved_quote_only_rows"], 0)
        self.assertEqual(old_fixture["quote_only_diagnostics"][0]["exact_name_stat_candidates"], 1)
        self.assertEqual(old_fixture["quote_only_diagnostics"][0]["exact_fixture_candidates"], 0)
        # An old same-name row is not by itself permission to hide a gap.
        final["final_confirmed"] = False
        self.assertEqual(evaluate([archive_report])["quote_only_by_reason"],
                         {"FORECAST_FIXTURE_OR_TEAM_MISMATCH": 1})
        final["final_confirmed"] = True
        # Any contradictory exact current fixture forecast defeats the proof.
        contradiction = {**old, "start": q["event_start"]}
        archive_report["prediction_versions"].append(contradiction)
        self.assertEqual(evaluate([archive_report])["unresolved_quote_only_rows"], 1)
        archive_report["prediction_versions"].clear()
        for field, bad in (("nba_person_id", "333"), ("final_confirmed", False)):
            with self.subTest(field=field):
                original = final[field]
                final[field] = bad
                rejected = evaluate()
                self.assertEqual(rejected["verified_history_exclusions"], 0)
                self.assertEqual(rejected["unresolved_quote_only_rows"], 1)
                self.assertEqual(rejected["quote_only_by_reason"], {"NO_EXACT_PLAYER_STAT_FORECAST": 1})
                final[field] = original
        del proof["nba/standard-quotes/2026-12-14.json"]
        self.assertEqual(evaluate()["unresolved_quote_only_rows"], 1)

    def test_after_tip_run_never_creates_a_backdated_comparison(self):
        self.now += dt.timedelta(hours=1)
        board, archive, report = self.build()
        self.assertEqual(board, self.board)
        self.assertEqual(archive, self.archive)
        self.assertEqual(report["status"], "NO_UPCOMING_GAMES")
        self.assertEqual(report["new_comparisons"], 0)

    def test_newer_model_cannot_replace_a_frozen_original(self):
        self.board, self.archive, first = self.build()
        frozen = copy.deepcopy(self.archive)
        original = copy.deepcopy(self.board)
        self.now += dt.timedelta(minutes=1)
        self.reports[0]["predictions"][0]["projection"] = 99
        board, archive, report = self.build()
        self.assertEqual(board, original)
        self.assertEqual(archive, frozen)
        self.assertEqual(report["new_comparisons"], 0)
        self.assertEqual(report["new_prospective_records"], 0)

    def test_no_quotes_is_waiting_only_until_due_window(self):
        self.board["quotes"] = []
        self.schedule["games"][0]["start"] = (self.now + dt.timedelta(hours=7)).isoformat()
        self.assertEqual(self.build()[2]["status"], "WAITING_FOR_CAPTURE")
        self.schedule["games"][0]["start"] = (self.now + dt.timedelta(minutes=30,seconds=1)).isoformat()
        self.assertEqual(self.build()[2]["status"], "WAITING_FOR_CAPTURE")
        self.schedule["games"][0]["start"] = (self.now + dt.timedelta(minutes=30)).isoformat()
        report = self.build()[2]
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["missing_due_games"], [self.quote["canonical_game_id"]])

    def test_one_available_game_does_not_hide_another_due_game(self):
        self.schedule["games"].append({**self.schedule["games"][0], "id": "401910104"})
        report = self.build()[2]
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["missing_due_games"], ["401910104"])

    def test_incomplete_stale_or_wrong_day_schedule_cannot_claim_waiting(self):
        for change in ({"coverage_complete": False}, {"dates_eastern": ["2026-12-12"]},
                {"generated_at": (self.now-dt.timedelta(hours=12, seconds=1)).isoformat()},
                {"generated_at": (self.now+dt.timedelta(seconds=1)).isoformat()}):
            with self.subTest(change=change):
                original = copy.deepcopy(self.schedule)
                self.schedule.update(change)
                with self.assertRaisesRegex(ValueError, "SCHEDULE"):
                    self.build()
                self.schedule = original

    def test_duplicate_or_malformed_fixtures_fail_closed(self):
        self.schedule["games"].append(copy.deepcopy(self.schedule["games"][0]))
        with self.assertRaisesRegex(ValueError, "DUPLICATE"):
            self.build()
        self.schedule["games"].pop()
        self.schedule["games"][0]["game_state"] = "unknown"
        with self.assertRaisesRegex(ValueError, "MALFORMED"):
            self.build()

    def test_mismatched_quote_identity_or_game_is_not_a_preview(self):
        for key, value in (("event_id", "bad"), ("hit_estimate", .8),
                ("matchup", "Sacramento Kings @ New Orleans Pelicans"),
                ("canonical_game_id", "401910999")):
            with self.subTest(key=key):
                original = copy.deepcopy(self.board)
                self.quote[key] = value
                with self.assertRaises(ValueError):
                    self.build()
                self.board = original
                self.quote = self.board["quotes"][0]

    def test_probability_missing_keeps_honest_projection_only_comparison(self):
        self.reports[0]["error_references"] = {}
        board, _, report = self.build()
        self.assertEqual(report["status"], "READY_FOR_RESEARCH")
        self.assertIsNone(board["quotes"][0]["model_attachment"]["probability"])
        self.assertIsNone(board["quotes"][0]["hit_estimate"])

    def test_corrupt_frozen_archive_cannot_be_overwritten(self):
        self.board, self.archive, _ = self.build()
        self.archive["records"][0]["quote"]["line"] += 1
        with self.assertRaisesRegex(ValueError, "Invalid or modified"):
            self.build()

    def test_invalid_source_writes_only_failure_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path, value in ((publisher.BOARD, self.board), (publisher.SCHEDULE, self.schedule),
                    (prospective.ARCHIVE, self.archive)):
                (root/path).parent.mkdir(parents=True, exist_ok=True)
                (root/path).write_text(json.dumps(value))
            original = (root/publisher.BOARD).read_bytes()
            self.schedule["coverage_complete"] = False
            (root/publisher.SCHEDULE).write_text(json.dumps(self.schedule))
            report = publisher.publish(root, self.now)
            self.assertEqual(report["status"], "BLOCKED")
            self.assertEqual((root/publisher.BOARD).read_bytes(), original)
            self.assertEqual(json.loads((root/prospective.ARCHIVE).read_text()), self.archive)

    def test_production_entrypoints_share_one_provider_free_path(self):
        root = Path(__file__).resolve().parents[2]
        names = ("nba-trained-ai-board.yml", "nba-ai-comparisons.yml", "nba-prizepicks-ai-board.yml",
            "nba-live-lagged-challenger.yml", "nba-new-ai-all-markets.yml")
        for name in names:
            workflow = (root/".github/workflows"/name).read_text()
            with self.subTest(workflow=name):
                self.assertIn("uses: ./.github/workflows/nba-current-exact-line-comparisons.yml", workflow)
                self.assertIn("inputs.historical_research != true", workflow)
                self.assertIn("default: false", workflow)
                self.assertIn("inputs.historical_research == true", workflow)
        shared = (root/".github/workflows/nba-current-exact-line-comparisons.yml").read_text()
        self.assertIn("group: nba-current-comparison-publisher", shared)
        self.assertIn("Publish daily NBA AI player projections without paid prop lines", shared)
        self.assertIn("Shared NBA standard prop collector", shared)
        self.assertLess(shared.index("git reset --hard origin/main"),
            shared.index("python -m iphone_bot.publish_current_nba_comparisons --publish"))
        publish = shared.index("python -m iphone_bot.publish_current_nba_comparisons --publish")
        audit = shared.index("python -m iphone_bot.nba_prospective_comparisons --audit")
        stage = shared.index("git add ")
        self.assertLess(publish, audit)
        self.assertLess(audit, stage)
        self.assertLess(stage, shared.index("git commit "))
        staged = shared[stage:].splitlines()[0].split()
        self.assertIn(prospective.ARCHIVE.as_posix(), staged)
        self.assertIn(prospective.REPORT.as_posix(), staged)
        # The audit also rewrites the tracked Results feed when a game settles.
        # Leaving it unstaged makes the clean-tree publication guard return 75.
        from scripts import publish_sports_snapshot as snapshots
        recent = prospective.RECENT_REPORT.as_posix()
        self.assertIn(recent, staged)
        self.assertIn(recent, snapshots.OUTPUTS["comparisons"])
        self.assertCountEqual(staged[2:], snapshots.OUTPUTS["comparisons"])
        self.assertNotIn("ODDS_API_KEY", shared)
        self.assertNotIn("compare_live_models", shared)

    def test_points_challenger_pr_keeps_offline_tests_and_never_runs_live_legacy_pipeline(self):
        root = Path(__file__).resolve().parents[2]
        workflow = (root/".github/workflows/nba-live-lagged-challenger.yml").read_text()
        legacy_steps = (
            "Build model using older seasons only",
            "Crosscheck current player game logs with separate box source",
            "Join only existing authentic PrizePicks provider lines",
            "Generate independent new-model points forecasts",
            "Validate no live board overwrite or fabricated confidence",
            "Freeze original research predictions and grade verified completed games",
            "Preserve report as auditable run artifact",
            "Publish new research sidecar only from default branch",
        )
        for name in legacy_steps:
            with self.subTest(step=name):
                step = workflow.split("- name: "+name, 1)[1].split("\n      - ", 1)[0]
                condition = next(line for line in step.splitlines() if line.strip().startswith("if:"))
                self.assertIn("github.event_name == 'workflow_dispatch'", condition)
                self.assertIn("inputs.historical_research == true", condition)
                self.assertNotIn("continue-on-error", step)
        for name in ("Test strict live score and source matching",
                "Verify 20,000-draw per-line hit chance simulation",
                "Test pretip immutable forecast ledger"):
            step = workflow.split("- name: "+name, 1)[1].split("\n      - ", 1)[0]
            self.assertIn("if: github.event_name == 'pull_request'", step)
            self.assertIn("python -m unittest", step)


if __name__ == "__main__":
    unittest.main()
