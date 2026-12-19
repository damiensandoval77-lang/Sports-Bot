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


    def test_actual_same_capture_and_frozen_grading(self):
        import datetime as dt
        from iphone_bot.tests import test_goblin_candidates as fixtures
        f = fixtures.GoblinTests()
        f.setUp()
        f.a["line_score"] = .5
        standard = copy.deepcopy(f.fixture.row)
        standard["id"] = "1003"
        standard["attributes"].update(odds_type="standard", allowed_wager_types="under_or_over", line_score=10.5)
        f.fixture.body["data"].append(standard)
        board = f.board()
        result, ledger = f.build(board=board)
        paper = result["hit_rate_selection"]
        self.assertEqual(paper["trials"], 1)
        self.assertEqual(paper["current"][0]["selected"]["tier"], "goblin")
        self.assertEqual(paper["current"][0]["baseline_side"], "Less")
        self.assertEqual(paper["baseline_all"]["pending"], 1)
        self.assertEqual(paper["selected_all"]["pending"], 1)
        frozen = copy.deepcopy(ledger["hit_rate_trials"])
        again, next_ledger = f.build(ledger, board=board)
        self.assertEqual(next_ledger["hit_rate_trials"], frozen)
        self.assertEqual(again["hit_rate_selection"]["trials"], 1)
        finished, next_ledger = f.build(ledger, board=board,
            now=f.now+dt.timedelta(hours=4), finals=[f.final(11)])
        self.assertEqual(next_ledger["hit_rate_trials"], frozen)
        self.assertEqual(finished["hit_rate_selection"]["paired_baseline"]["losses"],1)
        self.assertEqual(finished["hit_rate_selection"]["paired_selected"]["wins"],1)

    def test_future_or_missing_source_never_freezes(self):
        from iphone_bot.tests import test_goblin_candidates as fixtures
        f = fixtures.GoblinTests()
        f.setUp()
        report, ledger = f.build()
        self.assertEqual(report["hit_rate_selection"]["trials"], 0)
        self.assertNotIn("hit_rate_trials", ledger)
