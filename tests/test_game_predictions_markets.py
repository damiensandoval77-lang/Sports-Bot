from copy import deepcopy
import unittest

from game_predictions import markets


def fixture(sport="NBA", game_id="g1", start="2026-12-20T00:00:00+00:00", captured="2026-12-19T20:00:00+00:00"):
    return dict(sport=sport, game_id=game_id, start=start, home="BOS" if sport == "NBA" else "NE",
                away="MIA", captured_at=captured, status="ready", model=sport + "_GAME_V1",
                projection=dict(home_score=105.2, away_score=102.8, total=208.0, home_margin=2.4),
                distribution=dict(draws=100, margin_counts={"-2": 40, "3": 40, "10": 20},
                                  total_counts={"200": 40, "210": 40, "220": 20}))


def quote(forecast, market="moneyline", line=None, sides=None):
    result = {key: forecast[key] for key in ("sport", "game_id", "start", "home", "away")}
    result.update(market=market, line=line, sides=sides if sides is not None else {"home": 2.0, "away": 1.8},
                  book="Example Book", source="https://example.test/source", observed_at=forecast["captured_at"],
                  captured_at=forecast["captured_at"], period="full_game", includes_overtime=True, draw_rule="push")
    return result


class FullGameMarkets(unittest.TestCase):
    def test_same_simulation_prices_and_no_vig(self):
        f = fixture()
        case = markets.compare(f, quote(f))
        self.assertEqual(case["selected_side"], "home")
        self.assertEqual(case["outcomes"]["home"]["win_probability"], .6)
        self.assertAlmostEqual(case["outcomes"]["home"]["market_no_vig_probability"], .47368421)
        self.assertEqual(case["outcomes"]["home"]["expected_profit_per_unit"], .2)
        self.assertFalse(case["calibrated"])
        self.assertFalse(case["recommended"])
        self.assertEqual(sum(row["win_probability"] for row in case["outcomes"].values()), 1)

    def test_integer_spread_push_and_actual_payout(self):
        f = fixture()
        case = markets.compare(f, quote(f, "spread", -3, {"home": 2.2, "away": 1.8}))
        self.assertEqual(case["selected_side"], "away")
        self.assertEqual(case["outcomes"]["away"]["win_probability"], .4)
        self.assertEqual(case["outcomes"]["away"]["push_probability"], .4)
        self.assertAlmostEqual(case["outcomes"]["away"]["conditional_win_probability"], 2 / 3, places=7)
        self.assertEqual(case["outcomes"]["away"]["expected_profit_per_unit"], .12)
        self.assertEqual(markets.grade(case, dict(home_score=103, away_score=100))["outcome"], "push")
        self.assertEqual(markets.grade(case, dict(home_score=102, away_score=100))["profit_per_unit"], .8)
        self.assertEqual(markets.grade(case, dict(home_score=104, away_score=100))["profit_per_unit"], -1)

    def test_total_uses_same_scores_and_half_line_has_no_push(self):
        f = fixture()
        case = markets.compare(f, quote(f, "total", 210.5, {"over": 2, "under": 2}))
        self.assertEqual(case["outcomes"]["under"]["win_probability"], .8)
        self.assertEqual(case["outcomes"]["under"]["push_probability"], 0)
        self.assertEqual(markets.grade(case, dict(home_score=104, away_score=106))["outcome"], "win")

    def test_quote_only_has_no_market_probability_or_return(self):
        f = fixture()
        q = quote(f, "total", 210)
        q["sides"] = None
        case = markets.compare(f, q)
        self.assertFalse(case["paired_prices"])
        for outcome in case["outcomes"].values():
            self.assertIsNone(outcome["expected_profit_per_unit"])
            self.assertIsNone(outcome["market_no_vig_probability"])
        self.assertIsNone(markets.grade(case, dict(home_score=105, away_score=105))["profit_per_unit"])

    def test_one_price_only_can_price_ev_but_not_no_vig(self):
        f = fixture()
        case = markets.compare(f, quote(f, sides={"home": 2.1}))
        self.assertFalse(case["paired_prices"])
        self.assertEqual(case["outcomes"]["home"]["expected_profit_per_unit"], .26)
        self.assertIsNone(case["outcomes"]["away"]["expected_profit_per_unit"])
        self.assertIsNone(case["outcomes"]["home"]["market_no_vig_probability"])

    def test_nfl_ties_are_explicit_push_and_nba_ties_rejected(self):
        f = fixture("NFL")
        f["distribution"]["margin_counts"] = {"-2": 40, "0": 10, "3": 50}
        case = markets.compare(f, quote(f))
        self.assertEqual(case["outcomes"]["home"]["push_probability"], .1)
        self.assertEqual(markets.grade(case, dict(home_score=21, away_score=21))["outcome"], "push")
        q = quote(f)
        q.pop("draw_rule")
        with self.assertRaisesRegex(ValueError, "draw rule"):
            markets.compare(f, q)
        f["sport"] = "NBA"
        with self.assertRaisesRegex(ValueError, "overtime ties"):
            markets.validate_forecast(f)

    def test_fixture_time_and_settlement_are_exact(self):
        f = fixture()
        mutations = [dict(home="LAL"), dict(start="2026-12-20T01:00:00+00:00"), dict(sport="NFL"),
                     dict(period="first_half"), dict(includes_overtime=False), dict(source=""),
                     dict(observed_at="2026-12-19T21:00:00+00:00"), dict(sides={"home": .5, "away": 2})]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                markets.compare(f, {**quote(f), **mutation})
        with self.assertRaisesRegex(ValueError, "before game start"):
            markets.compare(f, quote(f), f["start"])
        with self.assertRaisesRegex(ValueError, "stale"):
            markets.compare(f, quote(f), "2026-12-19T23:00:00+00:00")

    def test_bad_distribution_and_incoherent_projection_fail(self):
        f = fixture()
        f["distribution"]["margin_counts"]["3"] = 41
        with self.assertRaisesRegex(ValueError, "counts"):
            markets.validate_forecast(f)
        f = fixture()
        f["projection"]["total"] = 999
        with self.assertRaisesRegex(ValueError, "total"):
            markets.validate_forecast(f)

    def test_closing_line_movement_not_price_clv_when_threshold_moves(self):
        f = fixture()
        case = markets.compare(f, quote(f, "spread", -3.5, {"home": 10, "away": 1.2}))
        self.assertEqual(case["selected_side"], "home")
        later = quote(f, "spread", -5.5, {"home": 9, "away": 1.2})
        later.update(observed_at="2026-12-19T21:00:00+00:00", captured_at="2026-12-19T21:00:00+00:00")
        clv = markets.closing_value(case, later, f)
        self.assertEqual(clv["line_movement"], 2)
        self.assertIsNone(clv["price_clv"])
        self.assertFalse(clv["verified_final_close"])
        later["line"] = -3.5
        self.assertAlmostEqual(markets.closing_value(case, later, f)["price_clv"], 10 / 9 - 1, places=7)
        later["book"] = "Different Book"
        with self.assertRaisesRegex(ValueError, "different contract"):
            markets.closing_value(case, later, f)

    def test_spread_pickem_is_supported(self):
        f = fixture()
        case = markets.compare(f, quote(f, "spread", 0, {"home": 2, "away": 2}))
        self.assertEqual(case["outcomes"]["home"]["win_probability"], .6)


if __name__ == "__main__":
    unittest.main()
