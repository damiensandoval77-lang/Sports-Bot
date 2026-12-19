"""Tier-neutral research selection: pure selection and actual settlement checks."""
import copy
import unittest
from iphone_bot import hit_rate_selection as policy


def record(tier, probability, line=10.5, side="More", **changes):
    c = dict(sport="NBA", game_id="401910145", start="2026-12-19T23:00:00Z", player_id="1",
             team="POR", stat="PTS", tier=tier, line=line, side=side,
             probability={"value":probability}, captured_at="2026-12-19T22:00:00Z",
             id=tier+str(line))
    c.update(changes)
    return dict(candidate=c, model_evidence=dict(model_reference="model", forecast_captured_at="2026-12-19T21:00:00Z",
          projection=12, probability=dict(reference_id="ref", reference_sha256="digest", method="same", sample_size=1000)))


class HitRateSelectionTests(unittest.TestCase):
    def test_standard_can_beat_goblin(self):
        s, g = record("standard",.82), record("goblin",.72,8.5)
        self.assertIs(policy.select(s,[g]),s)

    def test_goblin_can_beat_standard(self):
        s, g = record("standard",.61), record("goblin",.81,8.5)
        self.assertIs(policy.select(s,[g]),g)

    def test_pass_without_evidence(self):
        self.assertIsNone(policy.select(record("standard",.60),[record("goblin",.64,8.5)]))

    def test_different_forecast_or_capture_is_not_comparable(self):
        s, g = record("standard",.70), record("goblin",.90,8.5)
        g["model_evidence"]["model_reference"]="other"
        self.assertIs(policy.select(s,[g]),s)
        g = record("goblin",.90,8.5,captured_at="2026-12-19T22:01:00Z")
        self.assertIs(policy.select(s,[g]),s)

    def test_different_player_is_not_comparable(self):
        s, g = record("standard",.70), record("goblin",.90,8.5,player_id="2")
        self.assertIs(policy.select(s,[g]),s)

    def test_tie_prefers_standard_and_does_not_modify_inputs(self):
        s, g = record("standard",.75), record("goblin",.75,8.5)
        original=copy.deepcopy([s,g])
        self.assertIs(policy.select(s,[g]),s)
        self.assertEqual([s,g],original)

    def test_push_void_pending_not_decisions(self):
        rows=[{"status":x} for x in ["win","loss","win","push","void","pending"]]
        self.assertAlmostEqual(policy.summarize(rows)["hit_rate"],2/3)
        self.assertIsNone(policy.summarize([{"status":"pending"}])["hit_rate"])
