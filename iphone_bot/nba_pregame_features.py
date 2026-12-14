"""The same prior-game feature definitions for NBA training and live inference.

Training cohorts use player/team/season histories, matching the no-line
publisher. Actual target-game minutes never select a >=10-minute cohort.
Zero-minute DNPs remain outside the played-game forecasting target.
"""
from datetime import datetime
import numpy as np
import pandas as pd

STATS = ("PTS", "REB", "AST", "MIN", "FGA", "FG3A", "TOV")
BASE = ("MIN_L5", "MIN_L10", "MIN_Season", "DAYS_REST", "IS_HOME",
        "IS_B2B", "IS_FRESH", "GAMES_7D", "IS_4_IN_6")
FEATURES = BASE + tuple(f"{s}_{w}" for s in STATS if s != "MIN"
                       for w in ("L5", "L10", "Season"))
SCHEMA = "NBA_PRIOR_PLAYER_TEAM_SEASON_FEATURES_V2"


def predict_features(game_rows, game_date, home):
    prior = sorted((row for row in game_rows
                    if datetime.fromisoformat(row["date"]).date() < game_date),
                   key=lambda row: row["date"])
    if not prior:
        return None
    features = {}
    for stat in STATS:
        values = [float(row[stat]) for row in prior if row.get(stat) is not None]
        if len(values) < 5 or not np.isfinite(values).all():
            return None
        features[stat + "_L5"] = float(np.mean(values[-5:]))
        features[stat + "_L10"] = float(np.mean(values[-10:]))
        features[stat + "_Season"] = float(pd.Series(values).ewm(span=30, adjust=False).mean().iloc[-1])
    dates = [datetime.fromisoformat(row["date"]).date() for row in prior]
    gap = (game_date - dates[-1]).days
    if gap < 1 or gap > 9:
        return None
    features.update({"DAYS_REST": min(gap, 7), "IS_HOME": int(home),
        "IS_B2B": int(gap == 1), "IS_FRESH": int(gap >= 3),
        "GAMES_7D": sum(0 < (game_date - day).days <= 7 for day in dates),
        "IS_4_IN_6": int(sum(0 < (game_date - day).days <= 6 for day in dates) >= 3)})
    return features


def build_training_frame(raw):
    required = {"PLAYER_ID", "SEASON_ID", "TEAM_ABBREVIATION", "GAME_DATE", "MATCHUP", *STATS}
    missing = required - set(raw.columns)
    if missing:
        raise ValueError("Missing raw training fields: " + ", ".join(sorted(missing)))
    frame = raw.copy()
    frame["GAME_DATE"] = pd.to_datetime(frame["GAME_DATE"], errors="raise").dt.normalize()
    if frame.duplicated(["PLAYER_ID", "GAME_DATE"]).any():
        raise ValueError("Ambiguous duplicate player/date histories")
    for stat in STATS:
        frame[stat] = pd.to_numeric(frame[stat], errors="raise")
    if not np.isfinite(frame[list(STATS)].to_numpy()).all():
        raise ValueError("Nonfinite observed box-score values")
    frame = frame.loc[frame["MIN"] >= 1].copy()
    frame = frame.sort_values(["PLAYER_ID", "SEASON_ID", "TEAM_ABBREVIATION", "GAME_DATE"]).reset_index(drop=True)
    frame["PRA"] = frame["PTS"] + frame["REB"] + frame["AST"]
    groups = frame.groupby(["PLAYER_ID", "SEASON_ID", "TEAM_ABBREVIATION"], sort=False)
    features = {}
    for stat in STATS:
        features[stat + "_L5"] = groups[stat].transform(lambda x: x.shift(1).rolling(5, min_periods=5).mean())
        features[stat + "_L10"] = groups[stat].transform(lambda x: x.shift(1).rolling(10, min_periods=5).mean())
        features[stat + "_Season"] = groups[stat].transform(lambda x: x.shift(1).ewm(span=30, adjust=False).mean())
    gap = groups["GAME_DATE"].diff().dt.days
    features["DAYS_REST"] = gap.clip(upper=7)
    features["IS_HOME"] = frame["MATCHUP"].str.contains("vs.", regex=False).astype(int)
    features["IS_B2B"] = (gap == 1).astype(int)
    features["IS_FRESH"] = (gap >= 3).astype(int)
    counts7 = np.zeros(len(frame), dtype=int)
    counts6 = np.zeros(len(frame), dtype=int)
    for _, group in groups:
        days = group["GAME_DATE"].to_numpy(dtype="datetime64[D]").astype(np.int64)
        position = np.arange(len(days))
        counts7[group.index] = position - np.searchsorted(days, days - 7, side="left")
        counts6[group.index] = position - np.searchsorted(days, days - 6, side="left")
    features["GAMES_7D"] = counts7
    features["IS_4_IN_6"] = (counts6 >= 3).astype(int)
    result = pd.concat([frame, pd.DataFrame(features, index=frame.index)], axis=1)
    # Eligibility matches live inference and uses only history/date context.
    eligible = gap.between(1, 9) & result[list(FEATURES)].notna().all(axis=1)
    return result.loc[eligible].sort_values(["GAME_DATE", "PLAYER_ID"]).reset_index(drop=True)
