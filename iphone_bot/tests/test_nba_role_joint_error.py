import unittest

import numpy as np

from iphone_bot.nba_role_joint_error import (
    HIGH_UNKNOWN, MISSING, NEW, STABLE_START, VOLATILE, draw_stats,
    exact_archive_audit, residual_pool, role_for, shadow_line_probabilities,
)


def history(values, starters=None):
    return [{"day": f"2025-01-{i+1:02}", "minutes": minutes,
             "starter": starters[i] if starters is not None else None}
            for i, minutes in enumerate(values)]


class RoleDistTests(unittest.TestCase):
    def test_future_and_target_roles_do_not_leak(self):
        rows = history([30]*8+[2, 2], [True]*8+[False, False])
        self.assertEqual(role_for(rows, "2025-01-09"), STABLE_START)
        self.assertEqual(role_for(rows, "2025-01-03"), MISSING)

    def test_fallback_not_a_synthetic_starter(self):
        self.assertEqual(role_for(history([30]*8), "2025-01-09"), HIGH_UNKNOWN)
        self.assertEqual(role_for(history([10,30,10,30,10,30,10,30]), "2025-01-09"), VOLATILE)
        self.assertEqual(role_for(history([10]*5+[30]*3), "2025-01-09"), NEW)

    def test_ambiguous_prior_role_falls_back(self):
        rows = history([30]*6)
        rows.append(dict(rows[-1], minutes=3))
        self.assertEqual(role_for(rows, "2025-01-09"), MISSING)

    def test_pool_requires_pretarget_reference_and_distinct_player_games(self):
        a = ("2024-02-02","g1","p1",HIGH_UNKNOWN,(4., 3., 2.),(12, 3, 2))
        b = ("2025-02-02","g2","p1",HIGH_UNKNOWN,(4., 3., 2.),(4, 3, 2))
        r, labels = residual_pool([a], [b], min_total=1, min_local=2, min_games=1)
        self.assertTrue(np.array_equal(r, [[8., 0., 0.]]))
        self.assertEqual(labels[HIGH_UNKNOWN]["weight"], 0)
        for fake in ([b], [a,a]):
            with self.assertRaises(ValueError):
                residual_pool(fake, [b], min_total=1)

    def test_joint_pra_and_push_never_resample_independent_dimensions(self):
        # Anti-correlated PTS and REB should produce an exact invariant PRA.
        joint = np.array([[2, -2, 0], [-2, 2, 0]])
        d = draw_stats((8, 5, 1), joint)
        self.assertEqual(d[-1].tolist(), [14,14])
        info = {"mask": np.array([True, False]), "weight": .65}
        a = shadow_line_probabilities((8,5,1), 14, "PRA", joint, info)
        self.assertEqual(a["role_conditioned"], {"more":0., "less":0., "push":1.})
        b = shadow_line_probabilities((8,5,1), 8.5, "PTS", joint, info)
        self.assertAlmostEqual(b["role_conditioned"]["more"], .825)
        self.assertEqual(b["role_conditioned"]["push"], 0.)
        self.assertFalse(b["promotion_eligible"])

    def test_exact_flag_without_prior_role_is_never_backfilled(self):
        a = exact_archive_audit({"records":[{"pickem_tier":"standard",
            "standard_line_two_sided_verified":True}]})
        self.assertEqual(a["no_pretip_role_attestation"], 1)
        self.assertEqual(a["replayed"], 0)
        self.assertFalse(a["promotion_eligible"])


if __name__ == "__main__":
    unittest.main()
