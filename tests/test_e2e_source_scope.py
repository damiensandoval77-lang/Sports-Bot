"""The public canary must see saved current quotes without inventing models."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

from scripts.e2e_live_site import captured_game_keys

ROOT = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 12, 14, 1, 42, tzinfo=dt.timezone.utc)


class CapturedSourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.board = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
        self.game = json.loads((ROOT / "tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())["games"][0]
        self.key = (self.game["game"], dt.datetime.fromisoformat(self.game["start"]))

    def keys(self, board=None, schedule=None, now=NOW):
        return captured_game_keys([], self.board if board is None else board,
                                  [self.game] if schedule is None else schedule, now)

    def test_authentic_quote_only_capture_counts_without_a_model(self):
        self.board["quotes"] = [self.board["quotes"][0]]
        self.assertIsNone(self.board["quotes"][0]["model_projection"])
        self.assertEqual(self.keys(), {self.key})

    def test_later_check_preserves_original_pretip_capture(self):
        self.assertEqual(self.keys(now=NOW + dt.timedelta(hours=8)), {self.key})

    def test_missing_or_ambiguous_canonical_fixture_cannot_prove_coverage(self):
        self.assertEqual(self.keys(schedule=[]), set())
        self.assertEqual(self.keys(schedule=[self.game, copy.deepcopy(self.game)]), set())

    def test_matching_id_with_wrong_teams_or_tip_is_not_the_saved_fixture(self):
        for updates in ({"game": "Sacramento Kings @ New Orleans Pelicans"},
                        {"game": "Boston Celtics @ Sacramento Kings"},
                        {"start": "2026-12-14T03:00:00+00:00"}):
            with self.subTest(updates=updates):
                self.assertEqual(self.keys(schedule=[dict(self.game, **updates)]), set())

    def test_provider_tip_may_precede_official_tip_by_known_allowance(self):
        adjusted = dict(self.game, start="2026-12-14T02:05:00+00:00")
        self.assertEqual(self.keys(schedule=[adjusted]), {
            (adjusted["game"], dt.datetime.fromisoformat(adjusted["start"]))})

    def test_invalid_or_future_quote_cannot_pass_capture_check(self):
        for updates in ({"is_standard": False}, {"bookmaker": "other"},
                        {"observed_at": "2026-12-14T02:01:00+00:00", "captured_at": "2026-12-14T02:01:01+00:00"},
                        {"captured_at": "2026-12-14T01:50:00+00:00"},
                        {"line": None}, {"line": True}, {"event_id": "unverified"}):
            with self.subTest(updates=updates):
                board = dict(self.board, quotes=[dict(self.board["quotes"][0], **updates)])
                self.assertEqual(self.keys(board=board), set())

    def test_unproven_legacy_rows_remain_rejected(self):
        row = {"game": self.game["game"], "start": self.game["start"], "line": 3.5,
               "captured_at": "2026-12-14T01:31:00+00:00", "pickem_tier": "standard",
               "standard_line_two_sided_verified": True}
        self.assertEqual(captured_game_keys([row], {}, [self.game], NOW), {self.key})
        for change in ({"standard_line_two_sided_verified": False},
                       {"captured_at": "2026-12-14T02:01:00+00:00"},
                       {"line": float("nan")}, {"pickem_tier": "goblin"}):
            self.assertEqual(captured_game_keys([dict(row, **change)], {}, [self.game], NOW), set())


if __name__ == "__main__":
    unittest.main()
