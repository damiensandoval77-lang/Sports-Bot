import copy
import unittest
from learning import memory, policy
from learning.feeds import dt, stamp


def rows():
    start = stamp("2026-01-01T00:00:00Z")
    return [dict(game=str(i), start=(start + dt.timedelta(days=i)).isoformat(),
                 base=8., actual=10., error=2., sport="NBA", context=dict(starter=1),
                 revision=memory.VERSION, memory=dict(original=8.),
                 models=dict(A=8., B=7., C=6., D=5., E=8.5))
            for i in range(100) for _ in range(10)]


class MemoryTests(unittest.TestCase):
    def test_later_outcomes_can_revoke_but_never_fit(self):
        data = rows()
        before = memory.fit(data, [])["bands"]["0"]
        self.assertEqual(before["shift"], .5)
        for r in data[-40:]:
            r["error"] = -2.
        after = memory.fit(data, [])["bands"]["0"]
        self.assertEqual(after["candidate"], before["candidate"])
        self.assertEqual(after["shift"], 0)
        self.assertEqual(after["reason"], "recent deterioration")
        self.assertEqual(memory.fit(data[::-1], [])["bands"]["0"], after)

    def test_no_reaction_to_one_game_or_giant_miss(self):
        data = rows()
        data[0]["error"] = 1e8
        self.assertEqual(memory.fit_group(data)["shift"], .5)
        self.assertFalse(memory.fit_group(data[:10] * 100)["shift"])
        self.assertEqual(memory.fit([], [])["bands"], {})

    def test_situation_uses_uncorrected_blend_once(self):
        data = rows()
        original = copy.deepcopy(data)
        report = memory.fit(data, data)
        self.assertEqual(original, data)
        models = data[0]["models"].copy()
        receipt = memory.apply(report, "NBA", "PTS", {"starter": 1}, models, .42, 3)
        self.assertEqual(receipt["source"], "context")
        self.assertEqual(models["E"], 9)
        self.assertEqual(models["A"], 8)
        other = memory.apply(report, "NBA", "PTS", {"starter": 0}, models, .42, 3)
        self.assertEqual(other["adjustment"], .21)
        self.assertEqual(other["source"], "band")

    def test_version_and_rollback(self):
        data = rows()
        self.assertEqual(policy.select(data)["selected"], "E")
        self.assertEqual(policy.select(data, False)["selected"], "A")
        for r in data[:-30]:
            r["revision"] = "rotation_2"
        self.assertEqual(policy.select(data)["selected"], "A")

    def test_unadjusted_blend_must_also_be_beaten(self):
        data = rows()
        for r in data:
            r["memory"]["original"] = 9
        self.assertEqual(policy.select(data)["selected"], "A")

    def test_wind_and_indoor_games_are_distinct(self):
        data = rows()
        for r in data:
            r.update(sport="NFL", context=dict(roof="outdoors", wind_mph=15))
        report = memory.fit([], data)
        for roof, wind, expected in [("closed", 20, 0), ("outdoors", 3, 0),
                                     ("outdoors", 15, .5)]:
            receipt = memory.apply(report, "NFL", "REC_YDS", dict(roof=roof, wind_mph=wind),
                                   data[0]["models"].copy(), .42, 3)
            self.assertEqual(receipt["adjustment"], expected)
