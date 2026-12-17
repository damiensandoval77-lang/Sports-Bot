import copy
import datetime as dt
import json
import unittest
from pathlib import Path

from iphone_bot.automatic_line_coverage import build, coverage_schedule
from iphone_bot.nba_standard_quote_archive import freeze, digest, identity
from scripts.nfl_quote_only import SCHEMA as NFL_SCHEMA

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
TIP = NOW+dt.timedelta(minutes=20)
CAPTURE = NOW-dt.timedelta(minutes=10)


def fixtures():
    nba_schedule = {"generated_at": NOW.isoformat(), "coverage_complete": True,
        "games": [{"id": "401910098", "start": TIP.isoformat(),
                   "away": "Boston Celtics", "home": "Brooklyn Nets"}]}
    quote = {"league": "NBA", "source": "the_odds_api", "bookmaker": "prizepicks",
        "event_id": "a"*32, "canonical_game_id": "401910098", "event_start": TIP.isoformat(),
        "matchup": "Boston Celtics @ Brooklyn Nets", "is_standard": True,
        "player": "Source Player", "market_key": "player_points", "line": 20.5,
        "observed_at": CAPTURE.isoformat(), "captured_at": CAPTURE.isoformat(),
        "player_identity_verified": False, "model_projection": None, "hit_estimate": None, "grade": None}
    board = {"schema": 1, "source": "the_odds_api", "quotes": [quote], "status": "verified"}
    archive = freeze([quote], TIP.astimezone(dt.timezone(dt.timedelta(hours=-5))).date().isoformat(), CAPTURE)
    nfl_schedule = {"generated_at": NOW.isoformat(), "season": 2026,
        "games": [{"game_id": "2026_15_NYJ_BUF", "kickoff_utc": TIP.isoformat(), "away": "NYJ", "home": "BUF"}]}
    modeled = {"captured_at": CAPTURE.isoformat(), "game_id": "2026_15_NYJ_BUF", "player_id": "00-123",
        "player": "Modeled Player", "team": "BUF", "opponent": "NYJ", "stat": "Rush Yards",
        "target": "RUSH_YDS", "line": "55.5", "odds_type": "standard", "proj": "60.1"}
    unmodeled = {"captured_at": CAPTURE.isoformat(), "game_id": "2026_15_NYJ_BUF", "provider_projection_id": "provider1",
        "provider_game_id": "event1", "provider_start_time": TIP.isoformat(), "player": "Unmodeled Player",
        "team": "NYJ", "opponent": "BUF", "stat": "Rush+Rec Yds", "target": "RUSH_REC_YDS", "line": 42.5,
        "odds_type": "standard", "quote_only": True, "projection": None, "model_estimate": None,
        "source": "PrizePicks", "source_commit": "b"*40, "reason": "no_trained_target_model",
        "verification": "PINNED_PROVIDER_RECEIPT_AND_EXACT_SCHEDULE"}
    quotes = {"schema": NFL_SCHEMA, "season": 2026, "captured_at": CAPTURE.isoformat(),
        "records": [unmodeled], "frozen_records": [unmodeled],
        "coverage": {"provider_standard_offers": 2, "observed_standard_offers_accounted_for": 2,
            "excluded_unmatched_offers": 0, "provider_board_complete": False}}
    return [nba_schedule, board, [archive], nfl_schedule, [modeled], [modeled], quotes]


class AutomaticLineCoverageTests(unittest.TestCase):
    def test_season_calendar_preserves_yesterday_when_rolling_schedule_moves_on(self):
        root = Path(__file__).resolve().parents[2]
        season = json.loads((root/"docs/nba_season_schedule_2026_27.json").read_text())
        # This is a synthetic historical test snapshot, not a production receipt.
        # Pin its clock to the simulated date; the live calendar is refreshed independently.
        season["generated_at"] = (NOW-dt.timedelta(hours=1)).isoformat()
        rolling = {"generated_at": NOW.isoformat(), "coverage_complete": True,
            "dates_eastern": ["2026-12-14", "2026-12-15"],
            "games": [{**row, "game_state": "pre"} for row in season["games"]
                      if row["date_eastern"] in ("2026-12-14", "2026-12-15")]}
        merged = coverage_schedule(rolling, season, {}, NOW)
        yesterday = [row for row in merged["games"] if row["date_eastern"] == "2026-12-13"]
        self.assertEqual(len(yesterday), 6)
        self.assertEqual(merged["generated_at"], rolling["generated_at"])
        data = fixtures()
        data[0] = merged
        data[1]["quotes"] = []
        data[2] = []
        report = build(*data, now=NOW)
        due_nba = [row for row in report["games"] if row["sport"] == "NBA" and row["capture_due"]]
        self.assertEqual(len(due_nba), 6)
        self.assertTrue(all(not row["game_has_capture_proof"] for row in due_nba))
        self.assertEqual(report["status"], "CAPTURE_GAPS")

    def test_invalid_calendar_cannot_silently_shrink_coverage_and_daily_corrections_win(self):
        root = Path(__file__).resolve().parents[2]
        season = json.loads((root/"docs/nba_season_schedule_2026_27.json").read_text())
        # This is a synthetic historical test snapshot, not a production receipt.
        # Pin its clock to the simulated date; the live calendar is refreshed independently.
        season["generated_at"] = (NOW-dt.timedelta(hours=1)).isoformat()
        row = next(row for row in season["games"] if row["date_eastern"] == "2026-12-14")
        correction = {**row, "game_state": "pre", "start": "2026-12-15T00:15:00+00:00"}
        rolling = {"generated_at": NOW.isoformat(), "games": [correction]}
        merged = coverage_schedule(rolling, season, {}, NOW)
        self.assertEqual(next(g for g in merged["games"] if g["id"] == row["id"])["start"], correction["start"])
        with self.assertRaisesRegex(ValueError, "timestamp invalid"):
            coverage_schedule(rolling, {**season, "generated_at": (NOW+dt.timedelta(seconds=1)).isoformat()}, {}, NOW)
        season["total_games"] -= 1
        with self.assertRaises(ValueError):
            coverage_schedule(rolling, season, {}, NOW)

    def test_current_shared_board_and_nfl_quote_only_both_count_without_model_invention(self):
        report = build(*fixtures(), now=NOW)
        self.assertEqual(report["status"], "OBSERVED_CAPTURE_RECEIPT")
        self.assertEqual(report["games_with_capture_proof"], 2)
        self.assertFalse(report["all_players_and_lines_verified"])
        nba, nfl = sorted(report["games"], key=lambda g:g["sport"])
        self.assertEqual(nba["provider_quotes_observed"], 1)
        self.assertEqual(nba["quotes_with_model_projection"], 0)
        self.assertEqual(nfl["provider_quotes_observed"], 2)
        self.assertEqual(nfl["quotes_with_model_projection"], 1)
        self.assertEqual(nfl["quotes_without_model_projection"], 1)
        self.assertFalse(report["provider_coverage"]["NFL"]["fresh_current_provider_receipt_complete"])

    def test_missing_game_keeps_independent_schedule_denominator_and_failure(self):
        data = fixtures()
        data[0]["games"].append({"id": "401910099", "start": TIP.isoformat(), "away": "Toronto Raptors", "home": "Chicago Bulls"})
        report = build(*data, now=NOW)
        self.assertEqual(report["scheduled_games"], 3)
        self.assertEqual(report["capture_due_games_missing"], 1)
        self.assertEqual(report["status"], "CAPTURE_GAPS")
        missing = next(g for g in report["games"] if g["game_id"] == "401910099")
        self.assertIn("NO_VERIFIED_STANDARD_QUOTES_OBSERVED", missing["missing_reasons"])

    def test_documented_clippers_alias_matches_both_schedule_spellings(self):
        data = fixtures()
        data[0]["games"][0]["away"] = "LA Clippers"
        data[1]["quotes"][0]["matchup"] = "Los Angeles Clippers @ Brooklyn Nets"
        quote = data[1]["quotes"][0]
        data[2] = [freeze([quote], TIP.date().isoformat(), CAPTURE)]
        result = build(*data, now=NOW)
        self.assertEqual(result["capture_due_games_missing"], 0)
        self.assertFalse(result["excluded_quote_reasons"])

    def test_started_board_rows_do_not_replace_original_archive_proof(self):
        data = fixtures()
        data[2] = []
        report = build(*data, now=TIP+dt.timedelta(minutes=5))
        game = next(g for g in report["games"] if g["sport"] == "NBA")
        self.assertEqual(game["provider_quotes_observed"], 1)
        self.assertEqual(game["current_fresh_quotes"], 0)
        self.assertEqual(game["originally_saved_pretip_quotes"], 0)
        self.assertFalse(game["game_has_capture_proof"])
        self.assertEqual(report["status"], "CAPTURE_GAPS")

    def test_delayed_historical_fixture_needs_original_calendar_and_final_id(self):
        data = fixtures()
        revised = TIP+dt.timedelta(minutes=17)
        after = revised+dt.timedelta(hours=1)
        data[0]["games"][0]["start"] = revised.isoformat()
        record = dict(game_id="401910098", official_game_id="0022600001",
            date_eastern="2026-12-14", away="Boston Celtics", home="Brooklyn Nets",
            away_abbreviation="BOS", home_abbreviation="BKN",
            original_start=TIP.isoformat(), revised_start=revised.isoformat(),
            original_observed_at=(NOW-dt.timedelta(days=1)).isoformat(),
            revised_observed_at=after.isoformat(), original_commit="a"*40,
            revised_commit="b"*40, original_blob="c"*40, revised_blob="d"*40,
            source_path="docs/nba_season_schedule_2026_27.json",
            source="sportsdataverse hoopR 2026-27 ESPN-sourced regular-season schedule")
        proof = dict(schema="NBA_VERIFIED_HISTORICAL_START_REVISIONS_V1", revisions=[record])
        official = dict(games=[dict(date="2026-12-14",away="BOS",home="BKN",game_id="0022600001")])
        report = build(*data, now=after, revisions=proof, official=official)
        nba = next(g for g in report["games"] if g["sport"]=="NBA")
        self.assertTrue(nba["game_has_capture_proof"])
        self.assertEqual(nba["first_source_capture"], CAPTURE.isoformat())
        self.assertEqual(nba["verified_historical_start_revision"], record)
        self.assertEqual(report["capture_due_games_missing"],0)
        for bad in ({}, {**proof,"revisions":[{**record,"official_game_id":"0022600002"}]},
                    {**proof,"revisions":[{**record,"original_observed_at":after.isoformat()}]},
                    {**proof,"revisions":[{**record,"revised_start":TIP.isoformat()}]},
                    {**proof,"revisions":[{**record,"away":"New York Knicks"}]}):
            result = build(*data, now=after, revisions=bad, official=official)
            self.assertEqual(result["capture_due_games_missing"],1)
            self.assertIn("NBA_EXACT_FIXTURE_MISMATCH", result["excluded_quote_reasons"])
        self.assertEqual(data[1]["quotes"][0]["event_start"], TIP.isoformat())

    def test_future_posttip_and_fixture_mismatches_excluded(self):
        for mutation, reason in [
            ({"captured_at": (NOW+dt.timedelta(minutes=1)).isoformat()}, "NBA_INVALID_FUTURE_OR_POSTTIP_QUOTE"),
            ({"event_start": CAPTURE.isoformat()}, "NBA_INVALID_FUTURE_OR_POSTTIP_QUOTE"),
            ({"matchup": "Boston Celtics @ Chicago Bulls"}, "NBA_EXACT_FIXTURE_MISMATCH"),
        ]:
            with self.subTest(reason=reason):
                data = fixtures()
                data[1]["quotes"][0].update(mutation)
                data[2] = []
                result = build(*data, now=NOW)
                self.assertIn(reason, result["excluded_quote_reasons"])
                self.assertEqual(next(g for g in result["games"] if g["sport"] == "NBA")["provider_quotes_observed"], 0)

    def test_nfl_exact_team_kickoff_and_no_model_in_quote_only_are_required(self):
        for changes in [{"opponent": "NE"}, {"provider_start_time": (TIP+dt.timedelta(hours=1)).isoformat()}, {"projection": 42}]:
            with self.subTest(changes=changes):
                data = fixtures()
                data[6]["records"][0].update(changes)
                result = build(*data, now=NOW)
                nfl = next(g for g in result["games"] if g["sport"] == "NFL")
                self.assertEqual(nfl["provider_quotes_observed"], 1)
                self.assertEqual(nfl["quotes_without_model_projection"], 0)

    def test_duplicate_observations_are_not_extra_players_or_offers(self):
        data = fixtures()
        data[1]["quotes"] *= 3
        data[4] *= 3
        result = build(*data, now=NOW)
        self.assertEqual([g["provider_quotes_observed"] for g in sorted(result["games"], key=lambda g:g["sport"])], [1, 2])

    def test_v2_unsupported_raw_nfl_market_still_counts_as_real_quote_without_model(self):
        data = fixtures()
        data[6]["records"][0].update(stat="Kicking Points", target=None,
            reason="provider_stat_not_modeled", provider_player_id="provider-player-9", provider_is_pregame=True)
        data[6]["coverage"].update(provider_board_complete=True, source_scope="all_standard_raw_provider_stats")
        result = build(*data, now=NOW)
        nfl = next(g for g in result["games"] if g["sport"] == "NFL")
        self.assertEqual(nfl["markets"]["Kicking Points"], 1)
        self.assertEqual(nfl["quotes_without_model_projection"], 1)
        self.assertTrue(result["provider_coverage"]["NFL"]["fresh_current_provider_receipt_complete"])
        self.assertFalse(result["all_players_and_lines_verified"])

    def test_complete_raw_response_with_explicit_combo_exclusions_preserves_strict_and_due_gates(self):
        data = fixtures()
        data[6]["coverage"].update(provider_board_complete=True,
            source_scope="all_observed_nfl_provider_standard_offers",
            provider_standard_offers=17, observed_standard_offers_accounted_for=2,
            excluded_unmatched_offers=15, excluded_reasons={"multi_player_combo_offer": 15})
        data[0]["games"].append({"id": "401910099", "start": TIP.isoformat(),
                                "away": "Toronto Raptors", "home": "Chicago Bulls"})
        result = build(*data, now=NOW)
        nfl = result["provider_coverage"]["NFL"]
        self.assertTrue(nfl["fresh_current_raw_provider_response_complete"])
        self.assertFalse(nfl["fresh_current_provider_receipt_complete"])
        self.assertEqual(nfl["capture_counts"]["excluded_reasons"], {"multi_player_combo_offer": 15})
        self.assertEqual(result["capture_due_games_missing"], 1)
        self.assertEqual(result["status"], "CAPTURE_GAPS")
        self.assertFalse(result["all_players_and_lines_verified"])

    def test_recovered_proof_keeps_original_commit_time_and_detects_changed_quote(self):
        data = fixtures()
        quote = data[1]["quotes"][0]
        archive = {"schema": "NBA_ORIGINAL_PRETIP_QUOTE_RECOVERY_V1", "recovered_at": NOW.isoformat(),
            "original_snapshots": [{"commit_sha": "c"*40, "blob_sha": "d"*40,
                "event_id": quote["event_id"], "committed_at": CAPTURE.isoformat(), "path": "docs/nba_odds_github_board.json"}],
            "records": [{"quote_id": identity(quote), "source_sha256": digest(quote), "original_commit_sha": "c"*40, "quote": copy.deepcopy(quote)}]}
        data[2] = [archive]
        result = build(*data, now=TIP+dt.timedelta(hours=1))
        game = next(g for g in result["games"] if g["sport"] == "NBA")
        self.assertEqual(game["originally_saved_pretip_quotes"], 1)
        self.assertEqual(game["first_source_capture"], CAPTURE.isoformat())
        archive["records"][0]["quote"]["line"] = 99.5
        result = build(*data, now=TIP+dt.timedelta(hours=1))
        self.assertIn("NBA_PRETIP_ARCHIVE_INVALID", result["input_errors"])

    def test_missing_or_stale_inputs_cannot_create_a_ready_receipt(self):
        data = fixtures()
        data[0]["generated_at"] = (NOW-dt.timedelta(days=3)).isoformat()
        data[6] = {}
        result = build(*data, now=NOW)
        self.assertEqual(result["status"], "INPUT_INVALID")
        self.assertIn("NBA_SCHEDULE_TIMESTAMP_STALE_OR_FUTURE", result["input_errors"])
        self.assertIn("NFL_QUOTE_ONLY_RECEIPT_MISSING_OR_INVALID", result["input_errors"])


if __name__ == "__main__":
    unittest.main()
