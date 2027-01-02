import unittest
from iphone_bot.rebound_line_replay import check_earliest

def q(timestamp, line, side="More"):
    return {"captured_at":timestamp,"line":line,
            "estimated_hit_chance":{"modeled_direction":side}}

class ExactQuoteReplayTests(unittest.TestCase):
    def test_never_selects_later_line_move(self):
        old=q("2026-12-12T12:00:00Z",8.5)
        new=q("2026-12-12T14:00:00Z",9.5)
        self.assertEqual(check_earliest([new,old]),old)

    def test_conflicts_with_same_timestamp_remain_ungraded(self):
        t="2026-12-12T12:00:00Z"
        self.assertIsNone(check_earliest([q(t,8.5),q(t,9.5)]))
        self.assertIsNone(check_earliest([q(t,8.5),q(t,8.5,"Less")]))
        self.assertEqual(check_earliest([q(t,8.5),q(t,8.5)]),q(t,8.5))
