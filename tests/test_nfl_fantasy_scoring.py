"""Source-component settlement: exact rules, identity and missing-data gates."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from nfl_fantasy_scoring import REQUIRED_FIELDS, attach_source_receipt, exact_score
from reconcile_nfl_picks import exact_fantasy_score


def quarterback():
    row = {key: 0 for key in REQUIRED_FIELDS}
    row.update(player_id="00-TEST", player="Quarterback", team="BUF", position="QB",
               attempts=30, carries=3, targets=0, passing_yards=250,
               passing_tds=2, passing_interceptions=1, rushing_yards=20,
               sack_fumbles_lost=1, fumbles_lost_total=1, passing_2pt_conversions=1)
    attach_source_receipt(row, "2026_14_BUF_GB")
    return row


class TestExactFantasyScoring(unittest.TestCase):
    def test_prizepicks_turnover_penalties_and_conversion(self):
        # 10 passing yards + 8 pass TD - 1 INT + 2 rush yards - 1 fumble + 2 conversion.
        self.assertEqual(exact_score(quarterback(), "2026_14_BUF_GB"), 20.0)

    def test_return_td_and_all_conversion_categories(self):
        p = quarterback()
        p.update(special_teams_tds=1, rushing_2pt_conversions=1,
                 receiving_2pt_conversions=1)
        self.assertEqual(exact_score(p, "2026_14_BUF_GB"), 30.0)

    def test_negative_yardage_and_decimal_line_do_not_round_into_false_push(self):
        p = {key: 0 for key in REQUIRED_FIELDS}
        p.update(player_id="r", player="Receiver", team="BUF", position="WR",
                 attempts=0, carries=1, targets=1, rushing_yards=-5,
                 receptions=1, receiving_yards=4)
        attach_source_receipt(p, "g")
        self.assertEqual(exact_score(p, "g"), .9)

    def test_every_component_is_required(self):
        for key in REQUIRED_FIELDS:
            with self.subTest(key=key):
                p = quarterback()
                p.pop(key)
                self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))

    def test_nonfinite_boolean_fractional_and_negative_counts_rejected(self):
        for value in (None, float("nan"), float("inf"), True, -.1, .5, -1):
            with self.subTest(value=value):
                p = quarterback()
                p["receiving_tds"] = value
                self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))

    def test_no_receipt_or_unmatched_game_player_or_team(self):
        self.assertIsNone(exact_score(quarterback(), "2026_13_BUF_NE"))
        for key, value in (("schema", "unknown"), ("source_url", "https://example.com"),
                           ("player_id", "another-player"), ("team", "GB")):
            p = quarterback()
            p["fantasy_components"][key] = value
            self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))
        p = quarterback()
        del p["fantasy_components"]
        self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))

    def test_ambiguous_recovery_td_or_other_unit_fumble_stays_pending(self):
        p = quarterback()
        p["fumble_recovery_tds"] = 1
        self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))
        p = quarterback()
        p["fumbles_lost_total"] = 2
        self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))

    def test_defensive_stats_or_no_offensive_participation_do_not_qualify(self):
        p = quarterback()
        p["position"] = "CB"
        self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))
        p = quarterback()
        p.update(attempts=0, carries=0, targets=0)
        self.assertIsNone(exact_score(p, "2026_14_BUF_GB"))

    def test_public_grader_accepts_complete_source_only_for_exact_game(self):
        p = quarterback()
        self.assertEqual(exact_fantasy_score(p, None, "2026_14_BUF_GB"), 20.0)
        self.assertIsNone(exact_fantasy_score(p, None, "wrong-game"))
        incomplete = copy.deepcopy(p)
        incomplete.pop("passing_2pt_conversions")
        self.assertIsNone(exact_fantasy_score(incomplete, None, "2026_14_BUF_GB"))


if __name__ == "__main__":
    unittest.main()
