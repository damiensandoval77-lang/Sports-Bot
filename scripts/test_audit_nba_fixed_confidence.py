import copy
import unittest

from audit_nba_fixed_confidence import build, shrink
from test_audit_nba_frozen_misses import native_row, native_ledger


def dated(day, pid, **extras):
    date = f"2026-11-{day:02d}"
    return native_row(start=f"{date}T23:00:00Z", captured_at=f"{date}T22:00:00Z",
                      market_updated=f"{date}T21:00:00Z", player_id=pid, **extras)


class FixedConfidenceTests(unittest.TestCase):
    def test_push_mass_is_preserved(self):
        self.assertAlmostEqual(shrink(.7, .2, .5), .55)
        self.assertAlmostEqual(shrink(.7, .2, 1.), .7)
        with self.assertRaises(ValueError):
            shrink(.95, .2, .5)

    def test_strict_later_slice_without_fit(self):
        a, b, c = dated(12, "1"), dated(13, "2"), dated(16, "3")
        original = build(native_ledger(a, b, c))
        edit = {**a, "actual": 19, "direction_hit": True}
        modified = build(native_ledger(edit, b, c))
        self.assertEqual(original["later_slice_dates"], ["2026-11-13"])
        self.assertEqual(original["held_out"], modified["held_out"])
        self.assertNotEqual(original["context_before_test"], modified["context_before_test"])
        self.assertFalse(original["learned"])

    def test_push_is_not_loss_and_alternate_is_excluded(self):
        a = dated(13, "1", line=16, actual=16, direction_hit=None)
        b = dated(13, "2", pickem_tier="goblin")
        out = build(native_ledger(a, b))
        integer = out["held_out"]["PTS"]["INTEGER"]["1.0"]
        self.assertEqual(integer["all"]["pushes"], 1)
        self.assertEqual(integer["all"]["losses"], 0)
        self.assertAlmostEqual(integer["brier"]["date_game_weighted"], .75**2)
        self.assertEqual(out["exclusions"]["not_exact_standard"], 1)

    def test_pass_coverage_keeps_missing_final_visible(self):
        a = dated(13, "1", grade="PENDING", actual=None)
        out = build(native_ledger(a))["held_out"]["PTS"]["ALL"]
        weak = out["0.25"]["pass"][2]
        strong = out["1.0"]["pass"][2]
        self.assertEqual(weak["kept_coverage"], 0.)
        self.assertEqual(weak["passed"]["pending"], 1)
        self.assertEqual(strong["kept_coverage"], 1.)
        self.assertEqual(strong["retained"]["pending"], 1)
        self.assertIsNone(strong["retained"]["hit_rate"])

    def test_replay_does_not_mutate_frozen_rows(self):
        ledger = native_ledger(dated(13, "1"))
        old = copy.deepcopy(ledger)
        build(ledger)
        self.assertEqual(ledger, old)


if __name__ == "__main__":
    unittest.main()
