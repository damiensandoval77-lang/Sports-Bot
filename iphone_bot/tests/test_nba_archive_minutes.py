"""Mixed source units must be resolved by complete game identity and clocks."""
import unittest

import pandas as pd
from pandas.testing import assert_frame_equal

from iphone_bot.nba_archive_minutes import normalize_archive_minutes


def game(values=None, season="2024-25"):
    values = values or [30.30] * 4 + [29.30] * 4
    return pd.DataFrame([
        {"SEASON_ID": season, "GAME_ID": "0022400062", "GAME_DATE": "2024-10-22",
         "PLAYER_ID": str(1000+offset+i), "TEAM_ABBREVIATION": team,
         "MATCHUP": matchup, "MIN": value, "PTS": 10+i}
        for team, matchup, offset in [("LAL", "LAL vs. MIN", 0), ("MIN", "MIN @ LAL", 100)]
        for i, value in enumerate(values)])


class ArchiveMinuteTests(unittest.TestCase):
    def test_complete_reciprocal_clock_converts_and_preserves_input(self):
        source = game()
        original = source.copy(deep=True)
        normalized, audit = normalize_archive_minutes(source)
        assert_frame_equal(source, original)
        assert_frame_equal(normalized.drop(columns=["MIN", "MIN_SOURCE_VALUE", "MIN_NORMALIZATION_STATUS"]),
                           original.drop(columns="MIN"))
        self.assertEqual(normalized["MIN_SOURCE_VALUE"].tolist(), original["MIN"].tolist())
        self.assertAlmostEqual(sum(normalized.loc[normalized.TEAM_ABBREVIATION == "LAL", "MIN"]), 240)
        self.assertEqual(normalized.MIN.iloc[0], 30.5)
        self.assertEqual(audit["changed_minute_rows"], 16)
        self.assertEqual(audit["games_by_status"], {"VERIFIED_MMSS_TO_DECIMAL_MINUTES": 1})

    def test_true_decimal_minutes_are_not_decoded_again(self):
        source = game([30.25]*4+[29.75]*4)
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertIn("VERIFIED_DECIMAL_MINUTES_UNCHANGED", audit["games_by_status"])

    def test_default_pandas_numeric_game_id_keeps_exact_identity(self):
        source = game()
        source["GAME_ID"] = 22400062
        _, audit = normalize_archive_minutes(source)
        self.assertEqual(audit["changed_minute_rows"], 16)

    def test_both_plausible_interpretations_are_explicitly_ambiguous(self):
        source = game([30.01]+[30.0]*7)
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertIn("AMBIGUOUS_MINUTE_UNITS_UNCHANGED", audit["games_by_status"])

    def test_long_decimal_source_precision_is_preserved(self):
        source = game([30+1/3]*4+[29+2/3]*4)
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertEqual(audit["changed_minute_rows"], 0)
        self.assertIn("VERIFIED_DECIMAL_MINUTES_UNCHANGED", audit["games_by_status"])

    def test_observed_sixty_second_carry_requires_full_game_support(self):
        source = game([29.60]+[30.0]*7)
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.iloc[0], 30.0)
        self.assertEqual(audit["changed_minute_rows"], 2)
        source.loc[source.TEAM_ABBREVIATION == "MIN", "MIN"] = 29.0
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertIn("UNRESOLVED_GAME_CLOCK_UNCHANGED", audit["games_by_status"])

    def test_older_whole_minutes_never_gain_invented_seconds(self):
        for season in ("2022-23", "2023-24", "2024-25"):
            source = game([30.0]*7+[23.0], season)
            normalized, audit = normalize_archive_minutes(source)
            self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
            self.assertIn("COARSE_WHOLE_MINUTE_SOURCE_UNCHANGED", audit["games_by_status"])

    def test_incomplete_or_conflicting_game_identity_blocks_conversion(self):
        cases = []
        missing_side = game().iloc[:8].copy()
        cases.append(missing_side)
        duplicate = game()
        duplicate.loc[1, "PLAYER_ID"] = duplicate.loc[0, "PLAYER_ID"]
        cases.append(duplicate)
        wrong_date = game()
        wrong_date.loc[0, "GAME_DATE"] = "2024-10-23"
        cases.append(wrong_date)
        bad_opponent = game()
        bad_opponent.loc[0, "MATCHUP"] = "LAL vs. SAC"
        cases.append(bad_opponent)
        bad_day = game()
        bad_day["GAME_DATE"] = "2024-99-22"
        cases.append(bad_day)
        bad_player = game()
        bad_player.loc[0, "PLAYER_ID"] = "unverified"
        cases.append(bad_player)
        for source in cases:
            normalized, audit = normalize_archive_minutes(source)
            self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
            self.assertIn("UNRESOLVED_IDENTITY", audit["games_by_status"])

    def test_same_overtime_clock_required_on_both_sides(self):
        source = game([35.30]*4+[30.45]*4)
        normalized, audit = normalize_archive_minutes(source)
        self.assertAlmostEqual(sum(normalized.MIN.iloc[:8]), 265.0)
        self.assertIn("VERIFIED_MMSS_TO_DECIMAL_MINUTES", audit["games_by_status"])
        source.loc[source.TEAM_ABBREVIATION == "MIN", "MIN"] = game().MIN.iloc[:8].to_numpy()
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertIn("UNRESOLVED_GAME_CLOCK_UNCHANGED", audit["games_by_status"])

    def test_unknown_source_season_is_not_guessed(self):
        source = game(season="2026-27")
        normalized, audit = normalize_archive_minutes(source)
        self.assertEqual(normalized.MIN.tolist(), source.MIN.tolist())
        self.assertIn("UNSUPPORTED_SOURCE_SEASON", audit["games_by_status"])

    def test_rejects_bad_input_and_second_normalization(self):
        with self.assertRaises(TypeError):
            normalize_archive_minutes([])
        with self.assertRaises(ValueError):
            normalize_archive_minutes(game().drop(columns="GAME_ID"))
        normalized, _ = normalize_archive_minutes(game())
        with self.assertRaises(ValueError):
            normalize_archive_minutes(normalized)


if __name__ == "__main__":
    unittest.main()
