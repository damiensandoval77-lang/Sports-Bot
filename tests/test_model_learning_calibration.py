import datetime as dt
import unittest

from learning import policy


def panel():
    start = dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc)
    # Early inverse order disappears on later development games.
    return [dict(game=str(i), start=(start+dt.timedelta(days=i)).isoformat(),
                 p=p, win=int(j < ((9 if p==.65 else 1) if i < 45 else 5)))
            for i in range(80) for p in (.65, .85) for j in range(10)]


class CalibrationTests(unittest.TestCase):
    def test_monotone_respects_support(self):
        f=policy.monotone_fit(panel()[:400])
        self.assertEqual(f(.65), f(.85))
        self.assertIsNone(f(.75))
        self.assertIsNone(policy.monotone_fit(panel()[:10])(.65))

    def test_holdout_can_block_but_never_select_or_refit(self):
        rows=panel()
        report, f=policy.calibration(rows)
        self.assertEqual(report["method"],"monotone")
        self.assertLess(report["adjusted_brier"],report["incumbent_brier"])
        self.assertTrue(report["validated"])
        self.assertEqual(f(.65), policy.monotone_fit(rows[:1200])(.65))
        for r in rows[1200:]:
            r["win"]=1
        changed, blocked=policy.calibration(rows)
        self.assertEqual(report["development"],changed["development"])
        self.assertEqual(report["method"],changed["method"])
        self.assertIsNone(blocked)

    def test_fixture_leakage_and_invalid_inputs(self):
        for change in (dict(game="0"), dict(p=float("nan")),dict(win=None),dict(start="bad")):
            rows=panel()
            rows[-1].update(change)
            self.assertIsNone(policy.calibration(rows)[1])

    def test_overlap_buffer_and_unsorted_data(self):
        rows=panel()
        rows[1180:1200]=[dict(r,start="2026-10-30T22:00:00Z") for r in rows[1180:1200]]
        report, _=policy.calibration(rows[::-1])
        self.assertEqual(report["embargoed"],20)
        self.assertLess(report["train_through"], report["holdout_from"])
