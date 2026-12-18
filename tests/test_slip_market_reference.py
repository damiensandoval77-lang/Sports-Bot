"""Economic and provenance examples for the saved sportsbook benchmark."""
import copy
import datetime as dt
import math
import unittest

from learning import market_reference as market


NOW = dt.datetime(2026, 12, 18, 1, tzinfo=dt.timezone.utc)


def candidate(**changes):
    row = dict(sport="NBA", game="nba-1", pid="player-7", team="BOS", stat="PTS",
               start="2026-12-18T02:00:00Z", observed="2026-12-18T00:50:00Z",
               capture="2026-12-18T00:51:00Z", line=25.5, side=1, period="full_game")
    row.update(changes)
    return row


def quote(**changes):
    row = dict(sport="NBA", game="nba-1", pid="player-7", team="BOS", stat="PTS",
               start="2026-12-18T02:00:00Z", line=25.5, period="full_game",
               bookmaker="Book A", source="authorized_saved_feed", quote_id="receipt-a",
               identity_verified=True, observed_at="2026-12-18T00:50:00Z",
               captured_at="2026-12-18T00:51:00Z", over_odds=-130, under_odds=105)
    row.update(changes)
    return row


def saved(*rows):
    return dict(schema=market.SCHEMA, quotes=list(rows))


def scored(**changes):
    row = dict(candidate_id="case-a", sport="NBA", game="game-a", won=1,
               frozen_at="2026-12-17T23:00:00Z", start="2026-12-18T00:00:00Z",
               settled_at="2026-12-18T03:00:00Z", model_probability=.6, market_probability=.5)
    row.update(changes)
    return row


class SavedMarketReferenceTests(unittest.TestCase):
    def test_exact_two_sided_prices_remove_margin_without_claiming_truth(self):
        # -130 implies 13/23, +105 implies 20/41; normalization yields 533/993.
        expected = 533 / 993
        result = market.match(candidate(), saved(quote()), NOW)
        self.assertEqual(result["status"], "matched")
        self.assertTrue(result["exact_line"])
        self.assertAlmostEqual(result["probability"], expected, places=14)
        self.assertFalse(result["is_known_true_probability"])
        self.assertEqual(len(result["books"]), 1)
        opposite = market.match(candidate(side=-1), saved(quote()), NOW)
        self.assertAlmostEqual(opposite["probability"], 460 / 993, places=14)
        self.assertAlmostEqual(result["probability"] + opposite["probability"], 1)
        self.assertAlmostEqual(market.devig(-110, -110)["more"], .5)

    def test_wrong_player_game_threshold_period_and_fantasy_scoring_stay_out(self):
        changes = [dict(pid="another-player"), dict(game="another-game"), dict(team="NYK"),
                   dict(sport="NFL"), dict(stat="REB"), dict(line=26.5),
                   dict(period="first_half"), dict(start="2026-12-18T03:00:00Z")]
        for change in changes:
            with self.subTest(change=change):
                result = market.match(candidate(), saved(quote(**change)), NOW)
                self.assertEqual(result["status"], "unavailable")
                self.assertIsNone(result["probability"])
        fantasy = candidate(stat="FPTS", line=45.5, scoring_rules="prizepicks-nba-v1")
        prices = quote(stat="FPTS", line=45.5, scoring_rules="different-nba-rules", push_probability=.01)
        self.assertEqual(market.match(fantasy, saved(prices), NOW)["status"], "unavailable")
        prices["scoring_rules"] = fantasy["scoring_rules"]
        self.assertEqual(market.match(fantasy, saved(prices), NOW)["status"], "matched")
        fantasy.pop("scoring_rules")
        self.assertEqual(market.match(fantasy, saved(prices), NOW)["status"], "unavailable")

    def test_incomplete_or_malformed_identity_cannot_match_even_if_equal(self):
        for field in ("game", "pid", "team"):
            missing = quote()
            del missing[field]
            self.assertEqual(market.match(candidate(**{field: ""}), saved(missing), NOW)["status"], "unavailable")
            for value in ("", " \t", None, False, True, 0, -1, 2.5, ["id"], {"id": 1}):
                with self.subTest(field=field, value=value):
                    change = {field: value}
                    result = market.match(candidate(**change), saved(quote(**change)), NOW)
                    self.assertEqual(result["status"], "unavailable")
                    self.assertIsNone(result["probability"])

        # Numeric provider IDs and their canonical string representation still match.
        result = market.match(candidate(game="123", pid=456), saved(quote(game=123, pid="456")), NOW)
        self.assertEqual(result["status"], "matched")

    def test_quote_age_capture_order_and_decision_alignment(self):
        changes = [
            dict(observed_at="2026-12-18T00:30:00Z", captured_at="2026-12-18T00:31:00Z"),
            dict(observed_at="2026-12-18T01:01:00Z", captured_at="2026-12-18T01:01:00Z"),
            dict(captured_at="2026-12-18T01:01:00Z"),
            dict(observed_at="2026-12-18T00:45:00Z", captured_at="2026-12-18T00:44:00Z"),
            dict(observed_at="2026-12-18T00:34:00Z", captured_at="2026-12-18T00:35:00Z"),
            dict(observed_at="2026-12-18T00:50:00"),
        ]
        for change in changes:
            with self.subTest(change=change):
                self.assertEqual(market.match(candidate(), saved(quote(**change)), NOW)["status"], "unavailable")
        for change in [dict(observed="2026-12-18T00:30:00Z"), dict(observed="2026-12-18T01:01:00Z"),
                       dict(start="2026-12-18T01:00:00Z"), dict(period="first_half")]:
            with self.subTest(candidate=change):
                self.assertEqual(market.match(candidate(**change), saved(quote()), NOW)["status"], "unavailable")

    def test_book_duplicates_count_once_latest_observation_wins_and_conflicts_block(self):
        original = quote()
        result = market.match(candidate(), saved(original, copy.deepcopy(original)), NOW)
        self.assertEqual(len(result["books"]), 1)
        newer = quote(quote_id="receipt-b", observed_at="2026-12-18T00:55:00Z",
                      captured_at="2026-12-18T00:56:00Z", over_odds=-110, under_odds=-110)
        for rows in [(original, newer), (newer, original)]:
            with self.subTest(order=[q["quote_id"] for q in rows]):
                result = market.match(candidate(), saved(*rows), NOW)
                self.assertEqual(len(result["books"]), 1)
                self.assertAlmostEqual(result["probability"], .5)
        conflict = quote(quote_id="conflicting-receipt", over_odds=-190, under_odds=150)
        self.assertEqual(market.match(candidate(), saved(original, conflict), NOW)["status"], "unavailable")
        independent = quote(bookmaker="Book B", quote_id="second-book", over_odds=-110, under_odds=-110)
        result = market.match(candidate(), saved(original, conflict, independent), NOW)
        self.assertEqual([r["bookmaker"] for r in result["books"]], ["book b"])
        self.assertAlmostEqual(result["probability"], .5)
        result = market.match(candidate(), saved(original, independent), NOW)
        self.assertAlmostEqual(result["probability"], ((533 / 993) + .5) / 2)

    def test_integer_line_requires_explicit_push_and_unconditional_win_adjustment(self):
        result = market.match(candidate(line=25), saved(quote(line=25)), NOW)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("push", result["reason"])
        result = market.match(candidate(line=25), saved(quote(line=25, push_probability=.10)), NOW)
        self.assertAlmostEqual(result["probability"], .90 * 533 / 993)
        self.assertAlmostEqual(result["books"][0]["conditional_probability"], 533 / 993)
        self.assertEqual(result["books"][0]["push_probability"], .10)
        for push in [None, True, "0.1", -.1, 1.1, float("inf"), float("nan")]:
            with self.subTest(push=push):
                self.assertEqual(market.match(candidate(line=25), saved(quote(line=25, push_probability=push)), NOW)["status"], "unavailable")

    def test_nonfinite_values_numeric_strings_and_enum_coercion_are_rejected(self):
        for odds in [None, True, False, "-130", .5, -99, float("inf"), float("-inf"), float("nan")]:
            with self.subTest(odds=odds):
                with self.assertRaises(ValueError):
                    market.devig(odds, 105)
                self.assertEqual(market.match(candidate(), saved(quote(over_odds=odds)), NOW)["status"], "unavailable")
        for line in [True, "25.5", float("inf"), float("nan")]:
            with self.subTest(line=line):
                self.assertEqual(market.match(candidate(line=line), saved(quote(line=line)), NOW)["status"], "unavailable")
        for side in [True, False, 1.0, -1.0, "1", .5, float("nan")]:
            with self.subTest(side=side):
                self.assertEqual(market.match(candidate(side=side), saved(quote()), NOW)["status"], "unavailable")

    def test_unverified_or_one_sided_receipts_are_not_market_confirmation(self):
        for change in [dict(identity_verified=False), dict(identity_verified=1), dict(source=""),
                       dict(quote_id=""), dict(bookmaker="PrizePicks"), dict(bookmaker="Mock book"),
                       dict(bookmaker=""), dict(under_odds=None)]:
            with self.subTest(change=change):
                self.assertEqual(market.match(candidate(), saved(quote(**change)), NOW)["status"], "unavailable")
        self.assertEqual(market.match(candidate(), {"schema":"unknown", "quotes":[quote()]}, NOW)["status"], "unavailable")


class PairedScoresTests(unittest.TestCase):
    def test_same_case_pool_hand_calculated_scores_and_earliest_snapshot(self):
        first = scored()
        second = scored(candidate_id="case-b", game="game-b", won=0,
                        model_probability=.25, market_probability=.4)
        later_duplicate = scored(frozen_at="2026-12-17T23:30:00Z", model_probability=.99)
        missing_market = scored(candidate_id="missing-market", market_probability=None)
        result = market.paired_scores([later_duplicate, second, missing_market, first, copy.deepcopy(first)])
        self.assertEqual(result["samples"], 2)
        self.assertEqual(result["games"], 2)
        self.assertAlmostEqual(result["model"]["brier"], (.4 ** 2 + .25 ** 2) / 2)
        self.assertAlmostEqual(result["market"]["brier"], (.5 ** 2 + .4 ** 2) / 2)
        self.assertAlmostEqual(result["model"]["log_loss"], -(math.log(.6) + math.log(.75)) / 2)
        self.assertAlmostEqual(result["market"]["log_loss"], -(math.log(.5) + math.log(.6)) / 2)
        self.assertFalse(result["automatically_promoted"])
        self.assertEqual(result["status"], "diagnostic_only")

    def test_incomplete_score_identity_stays_out_of_samples(self):
        for key, value in (("game", None), ("game", " "), ("game", ["missing"]),
                           ("candidate_id", ["not-a-key"]), ("candidate_id", " "),
                           ("sport", None), ("sport", "unknown")):
            with self.subTest(key=key, value=value):
                self.assertEqual(market.paired_scores([scored(**{key: value})])["samples"], 0)

    def test_numeric_and_string_fixture_ids_do_not_inflate_independent_games(self):
        rows = [scored(candidate_id=7, game=123), scored(candidate_id="7", game="123"),
                scored(candidate_id="case-b", game="123"),
                scored(candidate_id="case-c", sport="NFL", game="123")]
        result = market.paired_scores(rows)
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["games"], 2)

    def test_predictions_and_settlements_require_correct_chronology(self):
        for change in [dict(frozen_at="2026-12-18T00:00:00Z"),
                       dict(frozen_at="2026-12-18T01:00:00Z"),
                       dict(settled_at="2026-12-17T23:59:00Z"),
                       dict(start="bad"), dict(frozen_at=None), dict(frozen_at="2026-12-17T23:00:00")]:
            with self.subTest(change=change):
                result = market.paired_scores([scored(**change)])
                self.assertEqual(result["samples"], 0)
                self.assertIsNone(result["model"]["brier"])
                self.assertIsNone(result["market"]["log_loss"])

    def test_conflicting_frozen_records_are_withheld_regardless_of_row_order(self):
        first = scored()
        contradictory = scored(model_probability=.9)
        for rows in [[first, contradictory], [contradictory, first]]:
            self.assertEqual(market.paired_scores(rows)["samples"], 0)

    def test_outcome_types_and_probability_ranges_do_not_coerce(self):
        for won in [True, False, 1.0, 0.0, .5, "1", None, float("nan")]:
            with self.subTest(won=won):
                self.assertEqual(market.paired_scores([scored(won=won)])["samples"], 0)
        for key in ["model_probability", "market_probability"]:
            for value in [True, False, "0.5", -.01, 1.01, float("inf"), float("nan"), None]:
                with self.subTest(key=key, value=value):
                    self.assertEqual(market.paired_scores([scored(**{key:value})])["samples"], 0)


if __name__ == "__main__":
    unittest.main()
