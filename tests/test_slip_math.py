"""Regression and independent-oracle tests for payout and settlement arithmetic."""

import itertools
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from learning.slip_math import (
    BASE_PAYOUTS, PAYOUT_VERSION, break_even, evaluate, evaluate_joint,
    evaluate_states, hit_distribution, settle,
)


def brute_force(probabilities, payouts):
    """Independent reference: enumerate every binary vector, not a convolution."""
    counts = [0.0] * (len(probabilities) + 1)
    observations = []
    for bits in itertools.product((0, 1), repeat=len(probabilities)):
        probability = math.prod(p if bit else 1 - p for bit, p in zip(bits, probabilities))
        counts[sum(bits)] += probability
        observations.append((probability, payouts[sum(bits)]))
    gross = sum(probability * value for probability, value in observations)
    return {
        "counts": counts,
        "gross": gross,
        "variance": sum(probability * (value - gross) ** 2 for probability, value in observations),
        "profit": sum(probability for probability, value in observations if value > 1),
        "partial": sum(probability for probability, value in observations if 0 < value < 1),
        "loss": sum(probability for probability, value in observations if value < 1),
    }


class PayoutArithmeticTests(unittest.TestCase):
    def test_screenshot_equal_probability_roi_regressions(self):
        expected = {
            .50: (-.25, -.25, -.25, -.328125),
            .54: (-.1252, -.055216, -.0164168704, -.018713325376),
            .55: (-.0925, -.00175, .04982625, .074969671875),
            .56: (-.0592, .053696, .1194466304, .176048369664),
            .57: (-.0253, .111158, .1925688428, .284992557691),
            .58: (.0092, .170672, .2693206272, .402294918336),
            .60: (.08, .296, .43424, .664064),
        }
        for probability, values in expected.items():
            for format_key, expected_roi in zip(("2_power", "3_power", "5_flex", "6_flex"), values):
                with self.subTest(probability=probability, format=format_key):
                    result = evaluate([probability] * int(format_key[0]), BASE_PAYOUTS[format_key])
                    self.assertAlmostEqual(result["expected_net_return"], expected_roi, places=10)

    def test_all_exact_break_even_roots_and_rounded_threshold_error(self):
        expected = {
            "2_power": .577350269190, "3_power": .550321208149,
            "4_power": .562341325190, "5_power": .549280271653,
            "6_power": .546589714902, "2_flex": .618033988750,
            "3_flex": .577350269190, "4_flex": .550321208149,
            "5_flex": .542525377736, "6_flex": .542059699707,
        }
        self.assertEqual(PAYOUT_VERSION, "prizepicks-standard-2026-12-10")
        for format_key, probability in expected.items():
            with self.subTest(format=format_key):
                root = break_even(format_key)
                self.assertAlmostEqual(root, probability, places=11)
                result = evaluate([root] * int(format_key[0]), BASE_PAYOUTS[format_key])
                self.assertAlmostEqual(result["expected_net_return"], 0, places=12)
        for format_key in ("5_flex", "6_flex"):
            self.assertLess(evaluate([.542] * int(format_key[0]), BASE_PAYOUTS[format_key])["expected_net_return"], 0)

    def test_unequal_guide_example_and_best_two_loss(self):
        probabilities = [.58, .57, .56, .55, .57]
        result = evaluate(probabilities, BASE_PAYOUTS["5_flex"])
        self.assertAlmostEqual(result["expected_net_return"], .162425512)
        self.assertAlmostEqual(result["outcome_probabilities"][5], .058040136)
        self.assertAlmostEqual(result["outcome_probabilities"][4], .22268874)
        self.assertAlmostEqual(result["outcome_probabilities"][3], .34161668)
        self.assertAlmostEqual(evaluate([.58, .57], BASE_PAYOUTS["2_power"])["expected_net_return"], -.0082)

    def test_random_unequal_probabilities_against_full_vector_oracle(self):
        rng = random.Random(82931)
        for format_key, payouts in BASE_PAYOUTS.items():
            for case in range(8):
                probabilities = [rng.random() for _ in range(len(payouts) - 1)]
                expected = brute_force(probabilities, payouts)
                actual = evaluate(probabilities, payouts)
                with self.subTest(format=format_key, case=case):
                    self.assertAlmostEqual(actual["expected_gross_return"], expected["gross"], places=12)
                    self.assertAlmostEqual(actual["variance"], expected["variance"], places=11)
                    self.assertAlmostEqual(actual["profit_probability"], expected["profit"], places=12)
                    self.assertAlmostEqual(actual["partial_return_probability"], expected["partial"], places=12)
                    self.assertAlmostEqual(actual["loss_probability"], expected["loss"], places=12)
                    for mass, oracle_mass in zip(actual["outcome_probabilities"], expected["counts"]):
                        self.assertAlmostEqual(mass, oracle_mass, places=12)

    def test_partial_payout_is_a_net_loss_and_cash_is_not_profit(self):
        expected = {
            "5_flex": (.6114246656, .2714320896, .339992576),
            "6_flex": (.46182793216, .17623416832, .28559376384),
        }
        for format_key, (cash, profit, partial) in expected.items():
            result = evaluate([.56] * int(format_key[0]), BASE_PAYOUTS[format_key])
            self.assertAlmostEqual(result["any_return_probability"], cash)
            self.assertAlmostEqual(result["profit_probability"], profit)
            self.assertAlmostEqual(result["partial_return_probability"], partial)
            self.assertAlmostEqual(result["loss_probability"], 1 - profit)
            self.assertAlmostEqual(sum(row["probability"] for row in result["return_distribution"]), 1)

    def test_correlated_distribution_is_used_without_independence(self):
        # Perfectly linked two-leg Bernoulli outcomes: same marginals, other EV.
        result = evaluate_joint([.44, 0, .56], BASE_PAYOUTS["2_power"])
        self.assertAlmostEqual(result["expected_net_return"], .68)
        self.assertAlmostEqual(result["profit_probability"], .56)
        self.assertEqual(result["dependence_assumption"], "provided_joint_hit_count_distribution")
        self.assertNotAlmostEqual(result["expected_net_return"], evaluate([.56, .56], BASE_PAYOUTS["2_power"])["expected_net_return"])

    def test_boundaries_permutations_and_quote_change(self):
        self.assertEqual(hit_distribution([]), [1.0])
        self.assertEqual(hit_distribution([1, 0, 1]), [0.0, 0.0, 1.0, 0.0])
        probabilities = [.08, .96, .64, .21, .77]
        for left, right in zip(hit_distribution(probabilities), hit_distribution(reversed(probabilities))):
            self.assertAlmostEqual(left, right)
        certain = evaluate([1, 1], [0, 0, 2.5])
        self.assertEqual(certain["expected_net_return"], 1.5)
        self.assertEqual(certain["variance"], 0)
        self.assertLess(evaluate([.58, .58], [0, 0, 2.5])["expected_net_return"], 0)
        self.assertGreater(evaluate([.58, .58], BASE_PAYOUTS["2_power"])["expected_net_return"], 0)

    def test_bad_numeric_inputs_are_rejected(self):
        for invalid in (float("nan"), float("inf"), -.01, 1.01, True, "0.5", None):
            with self.subTest(probability=invalid), self.assertRaises(ValueError):
                evaluate([.5, invalid], BASE_PAYOUTS["2_power"])
        for invalid in (float("nan"), float("inf"), -1, True, "3", None):
            with self.subTest(payout=invalid), self.assertRaises(ValueError):
                evaluate([.5, .5], [0, 0, invalid])
        for probabilities, payouts in (([], [1]), ([.5, .5], [0, 3]), ("0.5", [0, 1]), ([.5], "0,3")):
            with self.subTest(probabilities=probabilities), self.assertRaises(ValueError):
                evaluate(probabilities, payouts)
        for distribution in ([.1, .2, .3], [0, 0, 0], [0, 0, 1.1], [1]):
            with self.assertRaises(ValueError):
                evaluate_joint(distribution, [0] * len(distribution))
        with self.assertRaises(ValueError):
            evaluate([.5, .5], [0, 0, 1e308])


class SettlementTests(unittest.TestCase):
    def test_binary_settlement_matches_every_payout_cell(self):
        for format_key, vector in BASE_PAYOUTS.items():
            count = len(vector) - 1
            for wins, gross in enumerate(vector):
                with self.subTest(format=format_key, wins=wins):
                    result = settle(["win"] * wins + ["loss"] * (count - wins), format_key)
                    self.assertEqual(result["status"], "settled")
                    self.assertEqual(result["gross_return"], gross)
                    self.assertEqual(result["net_return"], gross - 1)
                    self.assertEqual(result["refunded"], False)
        partial = settle(["win"] * 3 + ["loss"] * 2, "5_flex")
        self.assertEqual(partial["classification"], "partial_loss")
        self.assertEqual(partial["net_return"], -.6)
        self.assertEqual(settle(["win", "win", "loss"], "3_flex")["classification"], "break_even")

    def test_two_leg_ties_and_push_alias_are_exact(self):
        for format_key in ("2_power", "2_flex"):
            for state in ("tie", "push"):
                self.assertEqual(settle(["win", state], format_key)["gross_return"], 1.5)
                self.assertEqual(settle([state, "loss"], format_key)["gross_return"], 0)
            self.assertEqual(settle(["tie", "tie"], format_key)["status"], "unresolved")

    def test_flex_reversion_chain_ends_in_two_power(self):
        for count in (3, 4, 5, 6):
            states = ["win", "win"] + ["dnp"] * (count - 2)
            teams = ["A", "B"] + ["C"] * (count - 2)
            result = settle(states, f"{count}_flex", teams)
            self.assertEqual(result["effective_format_key"], "2_power")
            self.assertEqual(result["gross_return"], 3)
        self.assertEqual(settle(["win", "win", "tie"], "3_flex")["gross_return"], 3)

    def test_void_and_reboot_refunds_and_minimum_team_rules(self):
        for format_key in ("2_power", "2_flex"):
            for other in ("win", "loss", "tie", "dnp", "reboot"):
                result = settle(["dnp", other], format_key, ["A", "B"])
                self.assertEqual(result["gross_return"], 1)
                self.assertTrue(result["refunded"])
        for void in ("dnp", "reboot"):
            result = settle(["win", "loss", void], "3_power", ["A", "A", "B"])
            self.assertEqual(result["reason"], "void_leaves_only_one_team")
            self.assertEqual(result["gross_return"], 1)
            result = settle(["win", "win", void], "3_power", ["A", "B", "B"])
            self.assertEqual(result["gross_return"], 3)

    def test_tie_still_counts_for_teams_but_void_requires_known_teams(self):
        tied = settle(["win", "win", "tie"], "3_power", ["A", "A", "B"])
        self.assertEqual(tied["gross_return"], 3)
        unknown = settle(["win", "win", "dnp"], "3_power")
        self.assertEqual(unknown["status"], "unresolved")
        self.assertEqual(unknown["reason"], "surviving_team_eligibility_unknown")
        invalid = settle(["win", "win"], "2_power", ["a", " A "])
        self.assertEqual(invalid["status"], "unresolved")
        self.assertIsNone(invalid["gross_return"])

    def test_mixed_void_and_single_tie_use_final_applicable_format(self):
        result = settle(["win", "tie", "dnp"], "3_flex", ["A", "B", "C"])
        self.assertEqual(result["gross_return"], 1.5)
        self.assertEqual(result["effective_format_key"], "2_power:tie")
        result = settle(["win", "win", "tie", "dnp"], "4_flex", ["A", "A", "B", "C"])
        self.assertEqual(result["gross_return"], 3)

    def test_custom_quote_never_assumes_standard_reversion(self):
        quote = [0, 0, 0, 8]
        states, teams = ["win", "win", "dnp"], ["A", "B", "C"]
        result = settle(states, "3_power", teams, quote)
        self.assertEqual(result["status"], "unresolved")
        self.assertIsNone(result["net_return"])
        result = settle(states, "3_power", teams, quote, {"2_power": [0, 0, 4]})
        self.assertEqual(result["gross_return"], 4)
        result = settle(states, "3_power", teams, quote, {
            "2_power": [0, 0, 4], "2_power@0,1": [0, 0, 3.25],
        })
        self.assertEqual(result["gross_return"], 3.25)
        self.assertEqual(settle(["win", "win", "win"], "3_power", payout_vector=quote)["gross_return"], 8)

    def test_custom_two_leg_tie_requires_its_own_verified_quote(self):
        quote = [0, 0, 2.5]
        unknown = settle(["win", "tie"], "2_power", payout_vector=quote)
        self.assertEqual(unknown["status"], "unresolved")
        known = settle(["win", "tie"], "2_power", payout_vector=quote,
                       reverted_payouts={"2_power:tie@0": [0, 1.25]})
        self.assertEqual(known["gross_return"], 1.25)
        refund = settle(["loss", "dnp"], "2_power", ["A", "B"], quote)
        self.assertEqual(refund["gross_return"], 1)

    def test_pending_and_multiple_ties_are_not_fabricated_results(self):
        for states in (["pending", "win"], ["win", "pending"]):
            result = settle(states, "2_power")
            self.assertEqual(result["status"], "pending")
            self.assertIsNone(result["gross_return"])
        for states in (["tie", "tie", "win"], ["tie", "tie", "tie"]):
            result = settle(states, "3_power")
            self.assertEqual(result["reason"], "multiple_tie_settlement_not_verified")
            self.assertIsNone(result["net_return"])

    def test_malformed_settlement_input_fails_loudly(self):
        cases = [
            lambda: settle(["win"], "2_power"),
            lambda: settle(["win", "unknown"], "2_power"),
            lambda: settle(["win", "win"], "2_weird"),
            lambda: settle(["win", "win"], "2_power", ["A"]),
            lambda: settle(["win", "win"], "2_power", ["A", None]),
            lambda: settle(["win", "win"], "2_power", payout_vector=[0, 3]),
            lambda: settle(["win", "win"], "2_power", reverted_payouts=[]),
            lambda: settle(["win", "win", "dnp"], "3_power", reverted_payouts={"2_power@0,0": [0, 0, 3]}),
            lambda: settle(["win", "win", "dnp"], "3_power", reverted_payouts={"2_power@0,3": [0, 0, 3]}),
            lambda: settle(["win", "win", "dnp"], "3_power", reverted_payouts={"2_power": [0, 0, float("nan")]}),
        ]
        for index, operation in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError):
                operation()


class StateEvaluationTests(unittest.TestCase):
    def test_binary_state_engine_matches_binary_exact_evaluation(self):
        probabilities = [.58, .57, .56, .55, .57]
        states = [{"win": p, "loss": 1 - p} for p in probabilities]
        result = evaluate_states(states, "5_flex")
        reference = evaluate(probabilities, BASE_PAYOUTS["5_flex"])
        self.assertEqual(result["status"], "evaluated")
        for key in ("expected_net_return", "profit_probability", "variance", "partial_return_probability", "loss_probability"):
            self.assertAlmostEqual(result[key], reference[key], places=11)

    def test_known_push_mass_uses_special_tie_settlement_without_normalization(self):
        states = [{"win": .5, "loss": .4, "push": .1}, {"win": .6, "loss": .4}]
        result = evaluate_states(states, "2_power", teams=["A", "B"])
        self.assertEqual(result["status"], "evaluated")
        self.assertAlmostEqual(result["expected_gross_return"], 3 * .5 * .6 + 1.5 * .1 * .6)
        self.assertAlmostEqual(result["expected_net_return"], -.01)
        self.assertAlmostEqual(result["profit_probability"], .36)
        self.assertNotAlmostEqual(result["expected_net_return"], evaluate([.5, .6], BASE_PAYOUTS["2_power"])["expected_net_return"])

    def test_positive_unresolved_mass_prevents_full_ev_even_when_tiny(self):
        states = [{"win": .5, "loss": .4, "tie": .1}] * 2
        result = evaluate_states(states, "2_power")
        self.assertEqual(result["status"], "unresolved")
        self.assertAlmostEqual(result["unresolved_probability"], .01)
        self.assertAlmostEqual(result["settled_probability"], .99)
        self.assertIsNone(result["expected_net_return"])
        self.assertIsNone(result["profit_probability"])
        tiny = evaluate_states([{"tie": 1e-10, "win": 1 - 1e-10}] * 2, "2_power")
        self.assertEqual(tiny["status"], "unresolved")
        self.assertGreater(tiny["unresolved_probability"], 0)

    def test_void_refund_probability_and_quote_iterators_are_preserved(self):
        states = [{"win": 1}, {"win": 1}, {"dnp": .2, "win": .8}]
        result = evaluate_states(states, "3_power", teams=iter(["A", "A", "B"]),
                                 payout_vector=iter([0, 0, 0, 6]))
        self.assertEqual(result["status"], "evaluated")
        self.assertAlmostEqual(result["expected_gross_return"], .2 + .8 * 6)
        self.assertAlmostEqual(result["break_even_probability"], .2)
        self.assertAlmostEqual(result["profit_probability"], .8)

    def test_pending_unknown_custom_quotes_and_zero_mass_states(self):
        pending = evaluate_states([{"pending": .1, "win": .9}, {"win": 1}], "2_power")
        self.assertEqual(pending["status"], "pending")
        self.assertIsNone(pending["expected_net_return"])
        ignored = evaluate_states([{"pending": 0, "win": 1}, {"win": 1}], "2_power")
        self.assertEqual(ignored["status"], "evaluated")
        custom = evaluate_states([{"tie": .1, "win": .9}, {"win": 1}], "2_power", payout_vector=[0, 0, 2.5])
        self.assertEqual(custom["status"], "unresolved")
        self.assertAlmostEqual(custom["unresolved_probability"], .1)

    def test_state_maps_must_cover_all_mass_and_use_one_tie_name(self):
        invalid = [
            [{"win": .5, "tie": .1}, {"win": 1}],
            [{"win": .5, "loss": .4, "push": .1, "tie": 0}, {"win": 1}],
            [{"win": float("nan"), "loss": .5}, {"win": 1}],
            [{"win": 1.1, "loss": -.1}, {"win": 1}],
            [{"unknown": 1}, {"win": 1}],
            [{"win": 1}],
        ]
        for states in invalid:
            with self.subTest(states=states), self.assertRaises(ValueError):
                evaluate_states(states, "2_power")


if __name__ == "__main__":
    unittest.main()
