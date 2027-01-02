import unittest
from collections import defaultdict
from iphone_bot.points_shot_trial import candidate, shot_row

class PointsTest(unittest.TestCase):
    def test_shot_components_reject_inconsistent_real_box(self):
        x=dict(minutes=30,field_goals_made=5,field_goals_attempted=10,three_point_field_goals_made=2,
               three_point_field_goals_attempted=4,free_throws_made=4,free_throws_attempted=5,points=16,
               rebounds=5,assists=2)
        self.assertEqual(shot_row(x)[2],(6,4,5))
        self.assertIsNone(shot_row({**x,"points":17}))
        self.assertIsNone(shot_row({**x,"did_not_play":"true"}))

    def test_requires_pretip_identity_evidence_and_ignores_future_records(self):
        proof={"p":{"e":{"2026-12-01","2026-12-02"}}}
        value=(30,(3,2,4),(6,4,5))
        data={("e","BOS"):{f"2026-12-{i:02}":{value} for i in range(1,9)}}
        estimate=candidate("p","BOS","2026-12-09",proof,data)
        self.assertIsNotNone(estimate)
        data[("e","BOS")]["2026-12-09"]={(60,(30,30,30),(35,35,35))}
        self.assertEqual(estimate,candidate("p","BOS","2026-12-09",proof,data))
        self.assertIsNone(candidate("p","BOS","2026-12-09",{"p":{"e":{"2026-12-01","2026-12-09"}}},data))
