"""Independent examples, edge cases and mathematical identities for pricing."""

import datetime as dt
import json
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from learning import market_math as mm
from learning import market_reference as mr
from learning.slip_math import BASE_PAYOUTS, hit_distribution


NOW = dt.datetime(2026, 12, 18, 1, tzinfo=dt.timezone.utc)


def candidate(**updates):
    result = dict(sport="NBA", game="g1", pid="p1", team="BOS", stat="PTS",
                  start="2026-12-18T02:00:00Z", observed="2026-12-18T00:50:00Z",
                  capture="2026-12-18T00:51:00Z", line=25.5, side=1, period="full_game")
    result.update(updates)
    return result


def receipt(**updates):
    result = dict(sport="NBA", game="g1", pid="p1", team="BOS", stat="PTS",
                  start="2026-12-18T02:00:00Z", line=25.5, period="full_game",
                  bookmaker="Book A", source="authorized_saved_receipt", quote_id="q1",
                  identity_verified=True, observed_at="2026-12-18T00:50:00Z",
                  captured_at="2026-12-18T00:51:00Z", over_odds=-130, under_odds=105)
    result.update(updates)
    return result


class DevigTests(unittest.TestCase):
    def test_guide_reference_case_and_old_api_shape(self):
        result = mm.devig_probabilities([2.05, 1.8])
        self.assertAlmostEqual(result["probabilities"][0], 36/77, places=14)
        self.assertAlmostEqual(result["overround"], 16/369, places=14)
        self.assertFalse(result["is_known_true_probability"])
        self.assertEqual(set(mr.devig(-130, 105)), {"more", "less", "overround"})
        self.assertAlmostEqual(mr.devig(-130, 105)["more"], 533/993, places=14)

    def test_two_outcome_shin_matches_independent_additive_identity(self):
        for odds in ([1.4, 3.3], [1.7692307692307692, 2.05], [1.01, 1.9]):
            raw = [1/value for value in odds]
            result = mm.devig_probabilities(odds, "shin")
            expected = [value-(sum(raw)-1)/2 for value in raw]
            self.assertEqual(result["status"], "estimated")
            for actual, target in zip(result["probabilities"], expected):
                self.assertAlmostEqual(actual, target, places=13)

    def test_multistate_shin_satisfies_original_equilibrium_equation(self):
        for odds in ([1.5, 3, 6], [1.01, 1.02, 50], [2.3, 2.7, 3.1, 20]):
            result = mm.devig_probabilities(odds, "shin")
            z = result["parameter"]["insider_fraction"]
            q = [1/value for value in odds]
            self.assertAlmostEqual(sum(result["probabilities"]), 1)
            for p, raw in zip(result["probabilities"], q):
                self.assertAlmostEqual((1-z)*p*p+z*p, raw*raw/sum(q), places=13)

    def test_power_identity_and_symmetric_closed_form(self):
        odds = [21/11, 21/11]
        result = mm.devig_probabilities(odds, "power")
        self.assertAlmostEqual(result["parameter"]["power_exponent"], math.log(.5)/math.log(11/21), places=13)
        self.assertAlmostEqual(result["probabilities"][0], .5)
        asymmetric = mm.devig_probabilities([1.6, 2.7], "power")
        k = asymmetric["parameter"]["power_exponent"]
        for p, price in zip(asymmetric["probabilities"], [1.6, 2.7]):
            self.assertAlmostEqual(p, (1/price)**k, places=13)

    def test_underround_shin_is_unavailable_without_method_cherry_picking(self):
        for method in ("proportional", "power"):
            result = mm.devig_probabilities([2.2, 2.2], method)
            self.assertTrue(result["input_is_underround"])
            self.assertAlmostEqual(result["probabilities"][0], .5)
        self.assertEqual(mm.devig_probabilities([2.2, 2.2], "shin")["status"], "unavailable")
        with self.assertRaises(ValueError):
            mr.devig(120, 120, method="shin")

    def test_random_market_permutation_and_probability_invariants(self):
        rng = random.Random(1513)
        for _ in range(15):
            odds = [rng.uniform(1.01, 3.5) for _ in range(4)]
            for method in mm.DEVIG_METHODS:
                result = mm.devig_probabilities(odds, method)
                reverse = mm.devig_probabilities(list(reversed(odds)), method)
                if result["status"] == "estimated":
                    self.assertAlmostEqual(sum(result["probabilities"]), 1, places=13)
                    self.assertTrue(all(0 <= p <= 1 for p in result["probabilities"]))
                    for actual, other in zip(result["probabilities"], reversed(reverse["probabilities"])):
                        self.assertAlmostEqual(actual, other, places=12)

    def test_invalid_odds_and_unknown_method_fail(self):
        for invalid in (True, "2.0", None, 1, .9, float("nan"), float("inf")):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                mm.devig_probabilities([invalid, 2])
        for invalid in (True, "-110", 99, -99, float("nan"), float("inf")):
            with self.subTest(american=invalid), self.assertRaises(ValueError):
                mm.decimal_from_american(invalid)
        with self.assertRaises(ValueError):
            mm.devig_probabilities([2])
        with self.assertRaises(ValueError):
            mm.devig_probabilities([2, 2], "best_ev")


class MarketSensitivityTests(unittest.TestCase):
    def test_primary_probability_stays_proportional_and_both_uncertainties_are_named(self):
        quotes = [receipt(), receipt(bookmaker="Book B", quote_id="q2", over_odds=-110, under_odds=-110)]
        result = mr.match(candidate(), dict(schema=mr.SCHEMA, quotes=quotes), NOW)
        self.assertEqual(result["status"], "matched")
        self.assertAlmostEqual(result["probability"], (533/993+.5)/2)
        self.assertEqual(result["primary_method"], "proportional")
        self.assertEqual(result["book_dispersion"]["count"], 2)
        self.assertGreater(result["book_dispersion"]["span"], 0)
        self.assertGreater(result["method_sensitivity"]["span"], 0)
        self.assertFalse(result["sensitivity_is_confidence_interval"])
        self.assertLessEqual(result["sensitivity_range"][0], result["probability"])
        self.assertGreaterEqual(result["sensitivity_range"][1], result["probability"])
        self.assertAlmostEqual(result["books"][0]["decimal_odds"], 1+100/130)
        self.assertEqual(set(result["books"][0]["methods"]), set(mm.DEVIG_METHODS))
        opposite = mr.match(candidate(side=-1), dict(schema=mr.SCHEMA, quotes=quotes), NOW)
        self.assertAlmostEqual(opposite["books"][0]["decimal_odds"], 2.05)
        for method in mm.DEVIG_METHODS:
            self.assertAlmostEqual(result["books"][0]["methods"][method]["probability"]+
                                   opposite["books"][0]["methods"][method]["probability"], 1)
        json.dumps(result, allow_nan=False)

    def test_every_method_preserves_integer_and_nfl_fantasy_push_mass(self):
        for updates in (dict(line=25), dict(sport="NFL", stat="FPTS", line=20.04, scoring_rules="prizepicks-nfl")):
            c, q = candidate(**updates), receipt(**updates)
            self.assertEqual(mr.match(c, dict(schema=mr.SCHEMA, quotes=[q]), NOW)["status"], "unavailable")
            q["push_probability"] = .1
            result = mr.match(c, dict(schema=mr.SCHEMA, quotes=[q]), NOW)
            self.assertEqual(result["status"], "matched")
            for evidence in result["books"][0]["methods"].values():
                self.assertAlmostEqual(evidence["probability"], evidence["conditional_probability"]*.9)

    def test_unknown_stat_does_not_silently_assume_integer_grid(self):
        c, q = candidate(stat="Unspecified fractional statistic"), receipt(stat="Unspecified fractional statistic")
        self.assertEqual(mr.match(c, dict(schema=mr.SCHEMA, quotes=[q]), NOW)["status"], "unavailable")
        q["push_probability"] = 0
        self.assertEqual(mr.match(c, dict(schema=mr.SCHEMA, quotes=[q]), NOW)["status"], "matched")

    def test_missing_provenance_and_bad_capture_do_not_become_sensitivity_evidence(self):
        for change in (dict(bookmaker=None), dict(source=True), dict(quote_id={})):
            with self.subTest(change=change):
                self.assertEqual(mr.match(candidate(), dict(schema=mr.SCHEMA, quotes=[receipt(**change)]), NOW)["status"], "unavailable")
        self.assertEqual(mr.match(candidate(capture="2026-12-18T01:01:00Z"), dict(schema=mr.SCHEMA, quotes=[receipt()]), NOW)["status"], "unavailable")
        self.assertEqual(mr.match(candidate(), {}, NOW.replace(tzinfo=None))["status"], "unavailable")

    def test_envelope_times_cannot_supply_future_reference_evidence(self):
        for field in ("generated", "generated_at"):
            for invalid in ("2026-12-18T01:01:00Z", "2026-12-18T00:59:00", None, "bad"):
                saved = dict(schema=mr.SCHEMA, quotes=[receipt()])
                saved[field] = invalid
                with self.subTest(field=field, value=invalid):
                    self.assertEqual(mr.match(candidate(), saved, NOW)["status"], "unavailable")
        valid = dict(schema=mr.SCHEMA, quotes=[receipt()], generated_at=NOW.isoformat())
        self.assertEqual(mr.match(candidate(), valid, NOW)["status"], "matched")


class PayoffTests(unittest.TestCase):
    def test_binary_guide_cases_and_standard_deviation(self):
        result = mm.binary_ev(.575, 1.8)
        self.assertAlmostEqual(result["expected_net_return"], .035)
        self.assertAlmostEqual(result["stddev"], .8898173969978336)
        case = mm.binary_ev(36/77, 2.3)
        self.assertAlmostEqual(case["expected_net_return"], .07532467532467524)
        self.assertFalse(case["execution_enabled"])

    def test_pushes_and_costs_are_real_payoff_states(self):
        result = mm.binary_ev(.55, 2, .1)
        self.assertAlmostEqual(result["expected_net_return"], .2)
        costs = mm.binary_ev(.55, 2, .1, commission=.05, fee=.02, probability_floor=.5)
        expected = (.55*1.95+.1-1.02)/1.02
        self.assertAlmostEqual(costs["expected_net_return"], expected)
        self.assertAlmostEqual(costs["expected_return_at_floor"], (.5*1.95+.1-1.02)/1.02)
        self.assertFalse(costs["floor_is_confidence_bound"])
        self.assertGreaterEqual(mm.binary_ev(.8, 2, .2)["outcome_probabilities"]["loss"], 0)

    def test_binary_inconsistent_or_missing_probabilities_fail(self):
        for operation in (
            lambda: mm.binary_ev(.9, 2, .2), lambda: mm.binary_ev(.6, 2, None),
            lambda: mm.binary_ev(True, 2), lambda: mm.binary_ev(.6, 2, commission=1.01),
            lambda: mm.binary_ev(.6, 2, fee=-.1), lambda: mm.binary_ev(.6, 2, probability_floor=.7),
            lambda: mm.binary_ev(.6, 1e308),
        ):
            with self.assertRaises(ValueError):
                operation()

    def test_arbitrage_requires_complete_outcomes_and_explicit_feasibility(self):
        missing = mm.arbitrage([2.1, 2.1])
        self.assertEqual(missing["status"], "unavailable")
        self.assertIsNone(missing["allocations"])
        scenario = mm.arbitrage([2.1, 2.1], complete_outcomes=True)
        self.assertEqual(scenario["status"], "unverified_paper_candidate")
        self.assertAlmostEqual(scenario["expected_net_return"], .05)
        assertions = dict(quotes_verified=True, simultaneous=True, settlement_compatible=True, limits_verified=True)
        known = mm.arbitrage([2.1, 2.1], complete_outcomes=True, feasibility=assertions, total_stake=10)
        self.assertEqual(known["status"], "paper_candidate")
        self.assertFalse(known["execution_enabled"])
        self.assertFalse(known["guaranteed_profit"])
        self.assertEqual(known["allocations"], [5, 5])
        self.assertAlmostEqual(known["net_profit_each_outcome"], .5)

    def test_arbitrage_allocation_identity_fees_and_limits(self):
        odds = [2.2, 3.6, 4.2]
        result = mm.arbitrage(odds, complete_outcomes=True, total_stake=12, commission_rates=[.01, .02, .03])
        self.assertAlmostEqual(sum(result["allocations"]), 12)
        for amount, price in zip(result["allocations"], result["effective_decimal_odds"]):
            self.assertAlmostEqual(amount*price, result["gross_return_each_outcome"])
        self.assertEqual(mm.arbitrage([2.1, 2.1], complete_outcomes=True, fee_rate=.06)["status"], "no_arbitrage")
        blocked = mm.arbitrage([2.1, 2.1], complete_outcomes=True, max_stakes=[.1, 1])
        self.assertIn("stake_exceeds_verified_limit", blocked["feasibility_blockers"])
        self.assertEqual(mm.arbitrage([2, 2], complete_outcomes=True)["status"], "no_arbitrage")

    def test_middle_guide_example_is_correct_per_two_units(self):
        odds = 1+100/105
        unknown = mm.middle(48.5, 51.5, odds, odds)
        self.assertEqual(unknown["status"], "unavailable")
        self.assertIsNone(unknown["expected_net_return"])
        self.assertEqual(unknown["range_inclusive"], [49, 51])
        self.assertAlmostEqual(unknown["net_profit_by_region"]["below"], -1/21)
        self.assertAlmostEqual(unknown["net_profit_by_region"]["middle"], 40/21)
        self.assertAlmostEqual(unknown["roi_by_region"]["below"], -1/42)
        self.assertAlmostEqual(unknown["break_even_middle_probability"], 1/41)
        result = mm.middle(48.5, 51.5, odds, odds, middle_probability=.025)
        self.assertAlmostEqual(result["expected_net_return"], (41*.025-1)/42)
        at_threshold = mm.middle(48.5, 51.5, odds, odds, middle_probability=1/41)
        self.assertAlmostEqual(at_threshold["expected_net_return"], 0)

    def test_asymmetric_middle_needs_outside_region_probability(self):
        result = mm.middle(48.5, 51.5, 1.9, 2.0, middle_probability=.1)
        self.assertEqual(result["status"], "range_only")
        self.assertIsNone(result["expected_net_return"])
        complete = mm.middle(48.5, 51.5, 1.9, 2, middle_probability=.1, below_probability=.5)
        expected = (.1*1.9+.5*0+.4*(-.1))/2
        self.assertAlmostEqual(complete["expected_net_return"], expected)
        self.assertLessEqual(result["expected_return_range"][0], expected)
        self.assertGreaterEqual(result["expected_return_range"][1], expected)
        self.assertEqual(mm.middle(51.5, 48.5, 2, 2)["status"], "unavailable")
        with self.assertRaises(ValueError):
            mm.middle(48, 51.5, 2, 2)
        with self.assertRaises(ValueError):
            mm.middle(48.5, 51.5, 2, 2, middle_probability=.8, below_probability=.3)


class GrowthAndEvidenceTests(unittest.TestCase):
    def test_binary_kelly_closed_form_pushes_and_caps(self):
        result = mm.binary_kelly(.575, 1.8, max_fraction=.1)
        self.assertAlmostEqual(result["full_kelly_fraction"], .04375, places=12)
        self.assertAlmostEqual(result["allocated_fraction"], .0109375, places=12)
        pushed = mm.binary_kelly(.55, 2, .1, max_fraction=.1)
        self.assertAlmostEqual(pushed["full_kelly_fraction"], 2*.55/.9-1, places=12)
        guide = mm.binary_kelly(36/77, 2.3, max_fraction=.1)
        self.assertAlmostEqual(guide["allocated_fraction"], .01448551448551447)
        capped = mm.payout_growth([.425, .575], [0, 1.8], fraction=.25, cap=.0025)
        self.assertEqual(capped["allocated_fraction"], .0025)
        self.assertTrue(capped["capped"])
        self.assertEqual(capped["live_fraction"], 0)
        self.assertFalse(capped["execution_enabled"])

    def test_multi_payout_optimum_has_zero_growth_derivative(self):
        masses, payouts = hit_distribution([.56]*5), BASE_PAYOUTS["5_flex"]
        result = mm.payout_growth(masses, payouts, kelly_fraction=1, max_fraction=.9)
        f = result["full_kelly_fraction"]
        derivative = sum(p*(value-1)/(1+f*(value-1)) for p, value in zip(masses, payouts))
        self.assertAlmostEqual(derivative, 0, places=12)
        def growth(fraction):
            return sum(p*math.log1p(fraction*(value-1)) for p, value in zip(masses, payouts))
        self.assertGreater(growth(f), growth(f*.9))
        self.assertGreater(growth(f), growth(f*1.1))
        self.assertAlmostEqual(result["expected_log_growth"], growth(f), places=13)

    def test_negative_ev_passes_and_neutral_states_do_not_create_allocation(self):
        self.assertEqual(mm.binary_kelly(.5, 1.8)["allocated_fraction"], 0)
        self.assertEqual(mm.payout_growth([1], [1])["status"], "pass")
        certain = mm.payout_growth([0, 1], [0, 2], fraction=1, cap=.5)
        self.assertEqual(certain["full_kelly_fraction"], 1)
        self.assertEqual(certain["allocated_fraction"], .5)
        self.assertAlmostEqual(certain["expected_log_growth"], math.log(1.5))
        self.assertEqual(mm.binary_kelly(.575, 1.8, fee=.05)["status"], "pass")

    def test_growth_invalid_or_conflicting_arguments_fail(self):
        operations = [
            lambda: mm.payout_growth([.4, .5], [0, 2]),
            lambda: mm.payout_growth([.4, .6], [0]),
            lambda: mm.payout_growth([.4, .6], [0, -1]),
            lambda: mm.payout_growth([.4, .6], [0, 2], cap=1.1),
            lambda: mm.payout_growth([.4, .6], [0, 2], fraction=2),
            lambda: mm.payout_growth([.4, .6], [0, 2], fraction=.5, kelly_fraction=.1),
            lambda: mm.payout_growth([.4, .6], [0, 2], cap=.1, max_fraction=.2),
        ]
        for operation in operations:
            with self.assertRaises(ValueError):
                operation()

    def test_portfolio_counts_entire_entry_against_every_shared_identity(self):
        rows = [dict(id="a", fraction=.008, game_ids=["g1", "g2"], player_ids=["p1", "p2"]),
                dict(id="b", fraction=.008, game_ids=["g1", "g3"], player_ids=["p1", "p3"])]
        result = mm.portfolio_exposure(rows)
        self.assertEqual(result["total_fraction"], .016)
        self.assertEqual(result["game_exposure"]["g1"], .016)
        self.assertEqual(result["player_exposure"]["p1"], .016)
        self.assertTrue(result["dependence_present"])
        self.assertFalse(result["covariance_estimated"])
        self.assertFalse(result["within_limits"])
        self.assertIn("player_limit", [v["code"] for v in result["violations"]])
        with self.assertRaises(ValueError):
            mm.portfolio_exposure([rows[0], rows[0]])
        with self.assertRaises(ValueError):
            mm.portfolio_exposure([dict(id="missing", fraction=.01)])
        self.assertTrue(mm.portfolio_exposure([])["within_limits"])

    def test_normal_planning_corrects_one_sided_z_and_includes_power(self):
        expected = {.01:48973, .02:12244, .03:5442, .05:1959}
        for edge, count in expected.items():
            result = mm.sample_size(edge, .89)
            self.assertEqual(result["minimum_independent_observations"], count)
            self.assertAlmostEqual(result["z_critical"], 1.6448536269514715)
            self.assertFalse(result["is_validation_result"])
        self.assertAlmostEqual(mm.sample_size(.02, .89, alpha=.01)["z_critical"], 2.3263478740408408)
        base = mm.sample_size(.02, .89)
        dependent = mm.sample_size(.02, .89, design_effect=2)
        self.assertEqual(dependent["planned_observations"], math.ceil(2*base["unrounded_independent"]))
        self.assertGreater(mm.sample_size(.02, .89, power=.9)["planned_observations"], base["planned_observations"])
        self.assertGreater(mm.sample_size(.02, .89, two_sided=True)["planned_observations"], base["planned_observations"])

    def test_invalid_planning_inputs_fail(self):
        for updates in (dict(edge=0), dict(sigma=0), dict(alpha=0), dict(alpha=.5),
                        dict(power=1), dict(power=.5), dict(design_effect=.5), dict(two_sided=1)):
            args = dict(edge=.02, sigma=.89)
            args.update(updates)
            with self.subTest(args=args), self.assertRaises(ValueError):
                mm.sample_size(**args)


if __name__ == "__main__":
    unittest.main()
