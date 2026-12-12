import unittest
from iphone_bot.pra_component_trial import variants,direction_if_crossed

class PraTrialTests(unittest.TestCase):
    def test_rebound_only_keeps_points_and_assists_unchanged(self):
        baseline={"PTS":22,"REB":8,"AST":5}
        hist=[dict(MIN=30,PTS=22,REB=11,AST=5,PRA=38)]*8
        est=variants(35,baseline,hist)
        self.assertEqual(est["frozen"],35)
        self.assertAlmostEqual(est["rebound_only"],36)
        self.assertIsNone(variants(35,{"PTS":22,"REB":8},hist))

    def test_guard_rejects_unsupported_direction_change(self):
        self.assertEqual(direction_if_crossed(False,7.647,7.565,7.5),False)
        self.assertEqual(direction_if_crossed(True,8.2,7.3,7.5),False)
        self.assertEqual(direction_if_crossed(True,8.2,7.5,7.5),True)
