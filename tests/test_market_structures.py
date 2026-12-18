"""Structural pricing stays exact, current, bounded, and explicitly research."""

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from learning import market_reference as mr
from learning import market_structures as structures


NOW = dt.datetime(2026, 12, 18, 1, tzinfo=dt.timezone.utc)


def card(**updates):
    row = dict(sport="NBA", game="g1", pid="p1", player="Example Player", team="BOS", stat="PTS",
               start="2026-12-18T02:00:00Z", observed="2026-12-18T00:50:00Z",
               capture="2026-12-18T00:51:00Z", line=25.5, side=1, period="full_game",
               is_standard=True, bookmaker="prizepicks")
    row.update(updates)
    return row


def quote(**updates):
    row = dict(sport="NBA", game="g1", pid="p1", team="BOS", stat="PTS",
               start="2026-12-18T02:00:00Z", line=25.5, period="full_game",
               bookmaker="Book A", source="authorized_saved_feed", quote_id="qa",
               identity_verified=True, observed_at="2026-12-18T00:50:00Z",
               captured_at="2026-12-18T00:51:00Z", over_odds=120, under_odds=-150,
               scoring_rules="NBA_OFFICIAL_COUNTING_STATS")
    row.update(updates)
    return row


def saved(*quotes, **updates):
    row = dict(schema=mr.SCHEMA, quotes=list(quotes), generated=NOW.isoformat())
    row.update(updates)
    return row


class MarketStructureTests(unittest.TestCase):
    def test_leave_one_book_out_excludes_the_target_and_never_recommends(self):
        result = structures.diagnose(saved(quote(), quote(bookmaker="Book B", quote_id="qb", over_odds=-110, under_odds=-110)), [card()], NOW)
        nba = result["sports"]["NBA"]
        row = next(r for r in nba["quote_gaps"] if r["target"]["bookmaker"] == "book a" and r["side"] == "More")
        self.assertEqual(row["reference_books"], ["book b"])
        self.assertAlmostEqual(row["benchmark_probability"], .5)
        self.assertAlmostEqual(row["expected_net_return"], .1)
        self.assertEqual(row["benchmark_method"], "proportional_leave_one_book_out")
        self.assertFalse(row["recommendation"])
        self.assertFalse(result["execution_enabled"])
        self.assertEqual(result["recommendations"], [])
        json.dumps(result, allow_nan=False)

    def test_arbitrage_is_conditional_arithmetic_with_unverified_execution(self):
        result = structures.diagnose(saved(quote(), quote(bookmaker="Book B", quote_id="qb", over_odds=-110, under_odds=-110)), [card()], NOW)
        nba = result["sports"]["NBA"]
        row = nba["arbitrage"][0]
        self.assertEqual(row["status"], "unverified_paper_candidate")
        self.assertGreater(row["expected_net_return"], 0)
        self.assertEqual(nba["counts"]["positive_arbitrage_arithmetic"], 1)
        self.assertFalse(row["calculation"]["guaranteed_profit"])
        for guard in ("simultaneous", "settlement_compatible", "limits_verified"):
            self.assertIn(guard, row["calculation"]["feasibility_blockers"])

    def test_integer_push_prevents_incomplete_two_state_arbitrage_claim(self):
        quotes = [quote(line=25, push_probability=.1),
                  quote(line=25, push_probability=.1, bookmaker="Book B", quote_id="qb", over_odds=-110, under_odds=-110)]
        nba = structures.diagnose(saved(*quotes), [card(line=25)], NOW)["sports"]["NBA"]
        self.assertEqual(nba["arbitrage"][0]["status"], "unavailable")
        self.assertIsNone(nba["arbitrage"][0]["expected_net_return"])
        self.assertTrue(nba["arbitrage"][0]["push_settlement_unresolved"])
        self.assertEqual(nba["counts"]["positive_arbitrage_arithmetic"], 0)

    def test_zero_push_estimate_does_not_remove_possible_integer_tie_settlement(self):
        quotes = [quote(line=25, push_probability=0.),
                  quote(line=25, push_probability=0., bookmaker="Book B", quote_id="qb", over_odds=-110, under_odds=-110)]
        nba = structures.diagnose(saved(*quotes), [card(line=25)], NOW)["sports"]["NBA"]
        self.assertEqual(nba["arbitrage"][0]["status"], "unavailable")
        self.assertIsNone(nba["arbitrage"][0]["expected_net_return"])
        self.assertTrue(nba["arbitrage"][0]["push_settlement_unresolved"])

    def test_middle_uses_real_saved_thresholds_without_borrowing_model_probability(self):
        quotes = [quote(line=48.5, over_odds=-105, under_odds=-105),
                  quote(line=51.5, quote_id="qb", over_odds=-105, under_odds=-105)]
        nba = structures.diagnose(saved(*quotes), [card(line=50.5, p=.999)], NOW)["sports"]["NBA"]
        self.assertEqual(len(nba["middles"]), 1)
        row = nba["middles"][0]
        self.assertEqual(row["range_inclusive"], [49, 51])
        self.assertEqual(row["current_candidate_line"], 50.5)
        self.assertAlmostEqual(row["break_even_middle_probability"], 1/41)
        self.assertIsNone(row["middle_probability"])
        self.assertIsNone(row["expected_net_return"])
        self.assertEqual(row["status"], "range_probability_missing")

    def test_mismatched_player_time_period_and_source_are_not_analysed(self):
        for change in (dict(pid="wrong"), dict(game="wrong"), dict(period="first_half"),
                       dict(observed_at="2026-12-18T01:01:00Z", captured_at="2026-12-18T01:01:00Z"),
                       dict(captured_at="2026-12-18T01:01:00Z"), dict(identity_verified=False)):
            with self.subTest(change=change):
                result = structures.diagnose(saved(quote(**change)), [card()], NOW)
                self.assertEqual(result["status"], "unavailable")
                self.assertFalse(result["sports"]["NBA"]["arbitrage"])
        for envelope in (saved(quote(), schema="wrong"), saved(quote(), generated="2027-01-01T00:00:00Z"),
                         saved(quote(), generated_at="2026-12-18T00:55:00")):
            self.assertEqual(structures.diagnose(envelope, [card()], NOW)["status"], "unavailable")

    def test_stale_current_card_cannot_resurrect_prices_and_duplicates_do_not_add_books(self):
        stale = card(observed="2026-12-18T00:20:00Z")
        self.assertEqual(structures.diagnose(saved(quote()), [stale], NOW)["status"], "unavailable")
        result = structures.diagnose(saved(quote(), quote()), [card(), card()], NOW)
        nba = result["sports"]["NBA"]
        self.assertEqual(nba["counts"]["matched_book_pairs"], 1)
        self.assertFalse(nba["quote_gaps"])

    def test_bounds_apply_to_results_and_line_expansion(self):
        quotes = [quote(line=20.5+i, quote_id=f"q{i}-{book}", bookmaker=f"Book {book}")
                  for i in range(15) for book in ("A", "B", "C")]
        nba = structures.diagnose(saved(*quotes), [card()], NOW)["sports"]["NBA"]
        self.assertEqual(nba["counts"]["matched_line_levels"], structures.MAX_LINE_LEVELS)
        self.assertEqual(nba["counts"]["line_levels_limited"], 3)
        self.assertGreater(nba["counts"]["leave_one_book_out_cases"], structures.MAX_RESULTS)
        for field in ("arbitrage", "quote_gaps", "middles"):
            self.assertLessEqual(len(nba[field]), structures.MAX_RESULTS)

    def test_fantasy_rules_must_match_and_integer_middle_does_not_cover_fractional_grid(self):
        c = card(stat="FPTS", scoring_rules="NBA_FPTS_V1")
        wrong = quote(stat="FPTS", scoring_rules="OTHER", push_probability=.1)
        self.assertEqual(structures.diagnose(saved(wrong), [c], NOW)["status"], "unavailable")
        qs = [quote(stat="FPTS", scoring_rules="NBA_FPTS_V1", line=x, quote_id=str(x), push_probability=.1) for x in (24.5, 25.5)]
        result = structures.diagnose(saved(*qs), [c], NOW)["sports"]["NBA"]
        self.assertEqual(result["counts"]["matched_line_levels"], 2)
        self.assertFalse(result["middles"])


if __name__ == "__main__":
    unittest.main()
