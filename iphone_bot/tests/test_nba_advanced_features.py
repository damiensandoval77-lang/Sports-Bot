import unittest
from datetime import date, timedelta
import numpy as np
import pandas as pd
from iphone_bot.nba_advanced_features import (FEATURES, TeamContext, advanced_predict_features,
    advanced_training_frame, canonical_games, season_for)


def boxes():
    rows = []
    for season, year in [("2024-25", 2024), ("2025-26", 2025)]:
        for game in range(13):
            day = (date(year, 11, 1)+timedelta(days=2*game)).isoformat()
            for club, (team, opponent) in enumerate([("BOS", "NYK"), ("NYK", "BOS")]):
                for player in range(10):
                    fgm = 4+player%2
                    minutes = 24+(player%5-2)*2+(game%3)*(1 if player%2 else -1)
                    rows.append({"PLAYER_ID": club*10+player+1, "GAME_ID": f"{year}-{game}",
                        "SEASON_ID": season, "GAME_DATE": day, "TEAM_ABBREVIATION": team,
                        "MATCHUP": team+(" vs. " if club else " @ ")+opponent,
                        "MIN": minutes, "PTS": 2*fgm+2+2, "REB": 5+player%3, "AST": 2+player%4,
                        "FGM": fgm, "FGA": 9+player%2, "FG3M": 2, "FG3A": 4,
                        "FTM": 2, "FTA": 3, "OREB": 1, "DREB": 4+player%3, "TOV": 1})
    return pd.DataFrame(rows)


def current_rows(raw):
    return [{**row, "id": str(row["PLAYER_ID"]), "date": row["GAME_DATE"],
        "team": row["TEAM_ABBREVIATION"], "opponent": row["MATCHUP"].split()[-1]}
        for row in raw.to_dict("records")]


class AdvancedFeatureTests(unittest.TestCase):
    def test_training_and_live_inputs_match_every_feature(self):
        raw = boxes()
        training, audit = advanced_training_frame(raw)
        current = current_rows(raw)
        context = TeamContext(canonical_games(current))
        self.assertEqual(audit["accepted_team_boxes"], 52)
        self.assertEqual(context.audit, audit)
        for row in training.iloc[::7].itertuples(index=False):
            history = [r for r in current if r["id"] == str(row.PLAYER_ID)]
            live = advanced_predict_features(history, row.GAME_DATE.date(), "vs." in row.MATCHUP,
                row.TEAM_ABBREVIATION, row.MATCHUP.split()[-1], context)
            for feature in FEATURES:
                a, b = live[feature], getattr(row, feature)
                if np.isnan(a) and np.isnan(b):
                    continue
                self.assertAlmostEqual(a, b, places=10, msg=feature)

    def test_target_and_future_player_opponent_results_do_not_enter_features(self):
        raw = boxes()
        first, _ = advanced_training_frame(raw)
        day = "2025-11-15"
        raw.loc[raw.GAME_DATE >= day, ["PTS", "MIN", "FGA", "TOV"]] = [999, 3, 999, 99]
        changed, _ = advanced_training_frame(raw)
        a = first[first.GAME_DATE == day].sort_values("PLAYER_ID")
        b = changed[changed.GAME_DATE == day].sort_values("PLAYER_ID")
        np.testing.assert_allclose(a[list(FEATURES)], b[list(FEATURES)], equal_nan=True, atol=1e-10)

    def test_partial_incoherent_and_nonreciprocal_boxes_cannot_supply_context(self):
        raw = boxes()
        raw["MIN"] = raw["MIN"].astype(float)
        day = "2025-11-03"
        partial = raw.drop(raw[(raw.GAME_DATE == day)&(raw.TEAM_ABBREVIATION == "BOS")].index[:3])
        context = TeamContext(partial)
        self.assertNotIn(("2025-26", day, "BOS"), context.by_box)
        self.assertNotIn(("2025-26", day, "NYK"), context.by_box)
        bad = raw.copy()
        bad.loc[(bad.GAME_DATE == day)&(bad.TEAM_ABBREVIATION == "BOS"), "PTS"] += 1
        self.assertNotIn(("2025-26", day, "BOS"), TeamContext(bad).by_box)
        bad = raw.copy()
        bad.loc[(bad.GAME_DATE == day)&(bad.TEAM_ABBREVIATION == "BOS"), "MATCHUP"] = "BOS @ LAL"
        self.assertNotIn(("2025-26", day, "BOS"), TeamContext(bad).by_box)

    def test_floor_minutes_supported_but_inconsistent_game_totals_withheld(self):
        raw = boxes()
        raw["MIN"] = raw["MIN"].astype(float)
        day = "2025-11-03"
        floor = raw.copy()
        floor.loc[floor.GAME_DATE == day, "MIN"] -= .5
        self.assertIn(("2025-26", day, "BOS"), TeamContext(floor).by_box)
        bad = raw.copy()
        bad.loc[(bad.GAME_DATE == day)&(bad.TEAM_ABBREVIATION == "BOS"), "MIN"] += .3
        bad.loc[(bad.GAME_DATE == day)&(bad.TEAM_ABBREVIATION == "NYK"), "MIN"] += 1.1
        self.assertNotIn(("2025-26", day, "BOS"), TeamContext(bad).by_box)

    def test_zero_attempts_missing_context_are_missing_not_fake_tracking(self):
        raw = boxes()
        current = current_rows(raw)
        history = [r for r in current if r["id"] == "1" and r["date"] < "2025-11-15"]
        for row in history:
            row.update(FGA=0, FGM=0, FG3A=0, FG3M=0, FTA=0, FTM=0)
        result = advanced_predict_features(history, date(2025, 11, 15), False, "BOS", "NYK", TeamContext(pd.DataFrame()))
        self.assertTrue(np.isnan(result["TS_L10"]))
        self.assertTrue(np.isnan(result["BOX_ACTION_SHARE_L10"]))
        self.assertEqual(result["TEAM_BOX_CONTEXT_GAMES"], 0)
        self.assertNotIn("POTENTIAL_AST", result)
        self.assertEqual(season_for("2026-01-02"), "2025-26")

    def test_missing_optional_box_value_has_identical_full_window_semantics(self):
        for missing in (np.nan, np.inf, -np.inf):
            with self.subTest(missing=missing):
                raw = boxes()
                raw["FTA"] = raw["FTA"].astype(float)
                raw.loc[(raw.PLAYER_ID == 1)&(raw.GAME_DATE == "2025-11-03"), "FTA"] = missing
                training, _ = advanced_training_frame(raw)
                current = current_rows(raw)
                context = TeamContext(canonical_games(current))
                for day in ("2025-11-11", "2025-11-15", "2025-11-23"):
                    row = training[(training.PLAYER_ID == 1)&(training.GAME_DATE == day)].iloc[0]
                    live = advanced_predict_features([item for item in current if item["id"] == "1"],
                        date.fromisoformat(day), False, "BOS", "NYK", context)
                    self.assertTrue(np.isnan(live["FTA_PER_MIN_L10"]))
                    self.assertTrue(np.isnan(row.FTA_PER_MIN_L10))
                    np.testing.assert_allclose([live[name] for name in FEATURES], row[list(FEATURES)].to_numpy(dtype=float),
                        equal_nan=True, atol=1e-10)


if __name__ == "__main__":
    unittest.main()
