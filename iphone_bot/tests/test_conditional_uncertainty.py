import unittest

import numpy as np

from iphone_bot.evaluate_conditional_uncertainty import conditional_bins, discrete_scores


class ConditionalUncertaintyTests(unittest.TestCase):
    def test_discrete_crps_matches_independent_pairwise_definition(self):
        residuals = np.array([-8.5, -2, -.5, 0, .5, 2, 4.5])
        predicted = np.array([0, .5, 2.5, 8.0])
        actual = np.array([0, 0, 3, 12])
        result, _ = discrete_scores(predicted, actual, residuals)
        expected = []
        for p, y in zip(predicted, actual):
            outcomes = np.maximum(0, np.floor(p + residuals + .5))
            expected.append(np.abs(outcomes - y).mean() - np.abs(outcomes[:, None] - outcomes[None, :]).mean() / 2)
        np.testing.assert_allclose(result, expected, atol=1e-12)

    def test_quartiles_partition_real_residuals_once_and_select_upper_bin_at_cut(self):
        predicted = np.arange(8000, dtype=float) / 100
        residuals = predicted / 20 - 2
        definition = conditional_bins(predicted, residuals)
        self.assertEqual([b["sample_size"] for b in definition["bins"]], [2000] * 4)
        combined = np.sort(np.concatenate([b["sorted_residuals"] for b in definition["bins"]]))
        np.testing.assert_array_equal(combined, np.sort(residuals))
        self.assertEqual(np.searchsorted(definition["cuts"], definition["cuts"][0], side="right"), 1)

    def test_small_or_degenerate_bins_cannot_claim_conditional_evidence(self):
        self.assertIsNone(conditional_bins(np.ones(8000), np.zeros(8000)))
        self.assertIsNone(conditional_bins(np.arange(3999), np.zeros(3999)))
        self.assertIsNone(conditional_bins(np.arange(8000), [float("nan")] * 8000))

    def test_zero_outcomes_and_invalid_observations_are_distinct(self):
        scores, intervals = discrete_scores([0], [0], [-5, -1, 0])
        self.assertEqual(scores[0], 0)
        self.assertTrue(intervals["0.8"]["covered"][0])
        with self.assertRaises(ValueError):
            discrete_scores([0], [.5], [-5, -1, 0])


if __name__ == "__main__":
    unittest.main()
