"""Prior-only NBA box-derived opportunity, efficiency and matchup features.

These are reconstructible from observed player box scores. Possessions and
offensive-action shares are explicitly box-score proxies, not tracking-derived
potential assists, rebound chances, on-court usage or inferred injury effects.
Historical and current inference share the same formulae and team-box checks.
"""
from bisect import bisect_left
from collections import defaultdict
from datetime import date
import math

import numpy as np
import pandas as pd

try:
    from .nba_pregame_features import FEATURES as BASE_FEATURES, build_training_frame, predict_features
except ImportError:
    from nba_pregame_features import FEATURES as BASE_FEATURES, build_training_frame, predict_features

SCHEMA = "NBA_PRIOR_OPPORTUNITY_EFFICIENCY_MATCHUP_V3"
BOX = ("PTS", "REB", "AST", "MIN", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "OREB", "DREB", "TOV")
RATE_STATS = ("PTS", "REB", "AST", "FGA", "FG3A", "FTA", "OREB", "DREB", "TOV")
PLAYER_FEATURES = ("MIN_L3", "MIN_SD_L10", "MIN_TREND_L3_L10", "PRIOR_MIN_BLEND") + tuple(
    f"{stat}_PER_MIN_{window}" for stat in RATE_STATS for window in ("L5", "L10")) + (
    "EFG_L10", "TS_L10", "FG3_ATTEMPT_SHARE_L10", "FT_ATTEMPT_RATE_L10",
    "BOX_ACTION_SHARE_L5", "BOX_ACTION_SHARE_L10", "TEAM_REB_SHARE_L10", "TEAM_AST_SHARE_L10",
    "PTS_OPPORTUNITY_BASE", "REB_OPPORTUNITY_BASE", "AST_OPPORTUNITY_BASE")
CONTEXT_FEATURES = ("TEAM_BOX_CONTEXT_GAMES", "OPP_BOX_CONTEXT_GAMES", "TEAM_POSS_PROXY_L10",
    "OPP_POSS_PROXY_L10", "MATCHUP_POSS_PROXY", "TEAM_POINTS_PER100_L10",
    "OPP_PTS_ALLOWED_PER100_L10", "OPP_REB_ALLOWED_PER100_L10", "OPP_AST_ALLOWED_PER100_L10",
    "OPP_FGA_ALLOWED_PER100_L10", "OPP_FG3A_ALLOWED_PER100_L10", "OPP_FTA_ALLOWED_PER100_L10",
    "OPP_OREB_SHARE_L10", "TEAM_DAYS_REST", "OPP_DAYS_REST", "OPP_GAMES_7D")
FEATURES = BASE_FEATURES + PLAYER_FEATURES + CONTEXT_FEATURES


def season_for(day):
    day = date.fromisoformat(str(day)[:10]) if not isinstance(day, date) else day
    start = day.year if day.month >= 7 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def ratio(numerator, denominator):
    return float(numerator / denominator) if np.isfinite(numerator) and np.isfinite(denominator) and denominator > 0 else np.nan


def canonical_games(games):
    """Current public box rows to the same names used by archived training."""
    rows = []
    for item in games:
        if not isinstance(item, dict):
            continue
        try:
            day = date.fromisoformat(item["date"])
            team, opponent = str(item["team"]), str(item["opponent"])
            if not item.get("id") or not team or not opponent or team == opponent:
                continue
            rows.append({"PLAYER_ID": str(item["id"]), "GAME_DATE": day.isoformat(),
                "SEASON_ID": season_for(day), "TEAM_ABBREVIATION": team, "OPPONENT": opponent,
                **{stat: item.get(stat, np.nan) for stat in BOX}})
        except (ValueError, TypeError, KeyError):
            continue
    return pd.DataFrame(rows)


def _valid_box(group):
    if len(group) < 5 or group["PLAYER_ID"].duplicated().any():
        return False
    try:
        x = group[list(BOX)].apply(pd.to_numeric, errors="raise")
    except (ValueError, TypeError):
        return False
    if not np.isfinite(x.to_numpy()).all() or (x < 0).any().any() or (x.MIN > 60).any():
        return False
    counts = [stat for stat in BOX if stat != "MIN"]
    if not np.allclose(x[counts], np.round(x[counts]), atol=1e-8):
        return False
    return bool(((x.REB == x.OREB + x.DREB) & (x.PTS == 2*x.FGM + x.FG3M + x.FTM)
        & (x.FGM <= x.FGA) & (x.FTM <= x.FTA) & (x.FG3M <= x.FG3A)
        & (x.FG3M <= x.FGM) & (x.FG3A <= x.FGA)
        & (x.FGM-x.FG3M <= x.FGA-x.FG3A)).all())


class TeamContext:
    """Verified reciprocal observed boxes, queried strictly before a fixture."""
    def __init__(self, frame):
        self.histories = defaultdict(list)
        self.by_box = {}
        self.days = {}
        self.audit = {"team_boxes": 0, "accepted_team_boxes": 0, "rejected_team_boxes": 0}
        if frame.empty:
            return
        data = frame.copy()
        data[list(BOX)] = data[list(BOX)].apply(pd.to_numeric, errors="coerce")
        data["GAME_DATE"] = pd.to_datetime(data["GAME_DATE"], errors="raise").dt.strftime("%Y-%m-%d")
        if "OPPONENT" not in data:
            data["OPPONENT"] = data["MATCHUP"].str.split().str[-1]
        boxes = {(str(season), str(day), str(team)): group for (season, day, team), group in
            data.groupby(["SEASON_ID", "GAME_DATE", "TEAM_ABBREVIATION"], sort=True)}
        self.audit["team_boxes"] = len(boxes)
        valid_boxes = {key: _valid_box(group) for key, group in boxes.items()}
        for key, own in boxes.items():
            season, day, team = key
            if own.OPPONENT.nunique() != 1 or not valid_boxes[key]:
                continue
            opponent = str(own.OPPONENT.iloc[0])
            other = boxes.get((season, day, opponent))
            if other is None or other.OPPONENT.nunique() != 1 or str(other.OPPONENT.iloc[0]) != team or not valid_boxes[(season, day, opponent)]:
                continue
            if set(own.PLAYER_ID.astype(str)) & set(other.PLAYER_ID.astype(str)):
                continue
            # Older archive minutes are integer truncated; current boxes are
            # rounded. Both sides must admit ONE common regulation/OT total.
            totals = [sum(pd.to_numeric(g.MIN)) for g in (own, other)]
            possible = [240 + 25*overtime for overtime in range(4) if all(
                target-len(g)-1e-6 <= total <= target+max(1, len(g)*.5)+1e-6
                for g, total in zip((own, other), totals)
                for target in [240 + 25*overtime])]
            if len(possible) != 1:
                continue
            a = own[list(BOX)].sum().to_dict()
            b = other[list(BOX)].sum().to_dict()
            pa = a["FGA"] + .44*a["FTA"] - a["OREB"] + a["TOV"]
            pb = b["FGA"] + .44*b["FTA"] - b["OREB"] + b["TOV"]
            if not (60 <= pa <= 150 and 60 <= pb <= 150 and abs(pa-pb) <= 15):
                continue
            record = {"date": day, "team": team, "opponent": opponent,
                "poss": (pa+pb)/2, "own": a, "allowed": b,
                "actions": a["FGA"]+.44*a["FTA"]+a["TOV"]}
            self.histories[(season, team)].append(record)
            self.by_box[key] = record
        self.audit["accepted_team_boxes"] = len(self.by_box)
        self.audit["rejected_team_boxes"] = len(boxes)-len(self.by_box)
        for rows in self.histories.values():
            rows.sort(key=lambda item: item["date"])
        self.days = {key: [row["date"] for row in rows] for key, rows in self.histories.items()}

    def prior(self, season, team, day):
        key = (season, team)
        stop = bisect_left(self.days.get(key, []), day)
        return self.histories.get(key, [])[:stop]

    def features(self, season, team, opponent, day):
        result = {key: np.nan for key in CONTEXT_FEATURES}
        histories = [self.prior(season, club, day) for club in (team, opponent)]
        attack, defense = (history[-10:] for history in histories)
        result["TEAM_BOX_CONTEXT_GAMES"] = len(attack)
        result["OPP_BOX_CONTEXT_GAMES"] = len(defense)
        for prefix, history in zip(("TEAM", "OPP"), histories):
            if history:
                result[prefix+"_DAYS_REST"] = min(14, (date.fromisoformat(day)-date.fromisoformat(history[-1]["date"])).days)
        result["OPP_GAMES_7D"] = sum(0 < (date.fromisoformat(day)-date.fromisoformat(row["date"])).days <= 7 for row in histories[1])
        if len(attack) >= 3:
            possessions = sum(row["poss"] for row in attack)
            result["TEAM_POSS_PROXY_L10"] = possessions / len(attack)
            result["TEAM_POINTS_PER100_L10"] = 100*sum(row["own"]["PTS"] for row in attack)/possessions
        if len(defense) >= 3:
            possessions = sum(row["poss"] for row in defense)
            result["OPP_POSS_PROXY_L10"] = possessions / len(defense)
            for stat in ("PTS", "REB", "AST", "FGA", "FG3A", "FTA"):
                result[f"OPP_{stat}_ALLOWED_PER100_L10"] = 100*sum(row["allowed"][stat] for row in defense)/possessions
            result["OPP_OREB_SHARE_L10"] = ratio(sum(row["allowed"]["OREB"] for row in defense),
                sum(row["allowed"]["OREB"]+row["own"]["DREB"] for row in defense))
        if len(attack) >= 3 and len(defense) >= 3:
            result["MATCHUP_POSS_PROXY"] = math.sqrt(result["TEAM_POSS_PROXY_L10"]*result["OPP_POSS_PROXY_L10"])
        return result


def player_features(prior, context, season, team):
    result = {key: np.nan for key in PLAYER_FEATURES}
    minutes = np.asarray([float(row["MIN"]) for row in prior], dtype=float)
    if len(minutes) < 5 or not np.isfinite(minutes).all() or (minutes < 1).any():
        return result
    last = minutes[-10:]
    result.update({"MIN_L3": float(minutes[-3:].mean()), "MIN_SD_L10": float(last.std(ddof=0)),
        "MIN_TREND_L3_L10": float(minutes[-3:].mean()-last.mean()),
        "PRIOR_MIN_BLEND": float(.5*minutes[-3:].mean()+.3*minutes[-5:].mean()+.2*last.mean())})
    sums = {}
    for window in (5, 10):
        history = prior[-window:]
        sums[window] = {}
        for stat in BOX:
            try:
                values = np.asarray([float(row[stat]) for row in history])
                sums[window][stat] = float(values.sum()) if np.isfinite(values).all() else np.nan
            except (TypeError, ValueError, KeyError):
                sums[window][stat] = np.nan
        for stat in RATE_STATS:
            result[f"{stat}_PER_MIN_L{window}"] = ratio(sums[window][stat], sums[window]["MIN"])
        boxes = [context.by_box.get((season, row["date"], team)) for row in history]
        if all(boxes):
            actions = sums[window]["FGA"]+.44*sums[window]["FTA"]+sums[window]["TOV"]
            result[f"BOX_ACTION_SHARE_L{window}"] = ratio(actions, sum(box["actions"] for box in boxes))
            if window == 10:
                for stat in ("REB", "AST"):
                    result[f"TEAM_{stat}_SHARE_L10"] = ratio(sums[window][stat], sum(box["own"][stat] for box in boxes))
    totals = sums[10]
    result["EFG_L10"] = ratio(totals["FGM"]+.5*totals["FG3M"], totals["FGA"])
    result["TS_L10"] = ratio(totals["PTS"], 2*(totals["FGA"]+.44*totals["FTA"]))
    result["FG3_ATTEMPT_SHARE_L10"] = ratio(totals["FG3A"], totals["FGA"])
    result["FT_ATTEMPT_RATE_L10"] = ratio(totals["FTA"], totals["FGA"])
    for stat in ("PTS", "REB", "AST"):
        result[f"{stat}_OPPORTUNITY_BASE"] = result["PRIOR_MIN_BLEND"]*result[f"{stat}_PER_MIN_L10"]
    return result


def advanced_predict_features(prior, game_date, home, team, opponent, context):
    season = season_for(game_date)
    prior = sorted([row for row in prior if row.get("team") == team and row.get("date", "") < game_date.isoformat()
        and season_for(row["date"]) == season], key=lambda row: row["date"])
    base = predict_features(prior, game_date, home)
    if base is None:
        return None
    return {**base, **player_features(prior, context, season, team),
        **context.features(season, team, opponent, game_date.isoformat())}


def advanced_training_frame(raw):
    """Vectorized player windows, with the same reciprocal context as live."""
    base = build_training_frame(raw)
    frame = raw.copy()
    frame["GAME_DATE"] = pd.to_datetime(frame["GAME_DATE"], errors="raise").dt.normalize()
    frame = frame.loc[frame.MIN >= 1].sort_values(["PLAYER_ID", "SEASON_ID", "TEAM_ABBREVIATION", "GAME_DATE"]).reset_index(drop=True)
    for stat in BOX:
        frame[stat] = pd.to_numeric(frame[stat], errors="coerce").replace([np.inf, -np.inf], np.nan)
    context = TeamContext(raw)
    box_keys = list(zip(frame.SEASON_ID.astype(str), frame.GAME_DATE.dt.strftime("%Y-%m-%d"), frame.TEAM_ABBREVIATION.astype(str)))
    for name, getter in {"TEAM_ACTIONS": lambda b: b["actions"], "TEAM_REB": lambda b: b["own"]["REB"],
                         "TEAM_AST": lambda b: b["own"]["AST"]}.items():
        frame[name] = [getter(context.by_box[key]) if key in context.by_box else np.nan for key in box_keys]
    groups = frame.groupby(["PLAYER_ID", "SEASON_ID", "TEAM_ABBREVIATION"], sort=False)
    window_observations = {window: groups.MIN.transform(
        lambda x: x.shift(1).rolling(window, min_periods=5).count()) for window in (5, 10)}
    def roll(stat, window, operation="sum", minimum=5):
        result = groups[stat].transform(lambda x: getattr(x.shift(1).rolling(window, min_periods=minimum), operation)())
        if operation == "sum":
            known = groups[stat].transform(lambda x: x.shift(1).rolling(window, min_periods=minimum).count())
            # Live inference requires every observation in the recent window.
            # Never let a missing optional field silently shorten its total
            # while minutes and attempts retain the full denominator.
            result = result.where(known == window_observations[window])
        return result
    features = {}
    min3 = roll("MIN", 3, "mean", 3)
    min5 = roll("MIN", 5, "mean")
    min10 = roll("MIN", 10, "mean")
    features["MIN_L3"] = min3
    features["MIN_SD_L10"] = groups.MIN.transform(lambda x: x.shift(1).rolling(10, min_periods=5).std(ddof=0))
    features["MIN_TREND_L3_L10"] = min3-min10
    features["PRIOR_MIN_BLEND"] = .5*min3+.3*min5+.2*min10
    sums = {}
    for window in (5, 10):
        sums[window] = {stat: roll(stat, window) for stat in BOX}
        for stat in RATE_STATS:
            features[f"{stat}_PER_MIN_L{window}"] = sums[window][stat]/sums[window]["MIN"].where(sums[window]["MIN"] > 0)
        # A missing team box invalidates the whole recent share window, not
        # merely its denominator. No partial-team totals stand in for usage.
        observed_count = groups.MIN.transform(lambda x: x.shift(1).rolling(window, min_periods=5).count())
        team_count = groups.TEAM_ACTIONS.transform(lambda x: x.shift(1).rolling(window, min_periods=5).count())
        complete = observed_count == team_count
        actions = sums[window]["FGA"]+.44*sums[window]["FTA"]+sums[window]["TOV"]
        denominator = roll("TEAM_ACTIONS", window)
        features[f"BOX_ACTION_SHARE_L{window}"] = (actions/denominator.where(denominator > 0)).where(complete)
        if window == 10:
            for stat in ("REB", "AST"):
                denominator = roll("TEAM_"+stat, window)
                features[f"TEAM_{stat}_SHARE_L10"] = (sums[window][stat]/denominator.where(denominator > 0)).where(complete)
    t = sums[10]
    features["EFG_L10"] = (t["FGM"]+.5*t["FG3M"])/t["FGA"].where(t["FGA"] > 0)
    denom = 2*(t["FGA"]+.44*t["FTA"])
    features["TS_L10"] = t["PTS"]/denom.where(denom > 0)
    features["FG3_ATTEMPT_SHARE_L10"] = t["FG3A"]/t["FGA"].where(t["FGA"] > 0)
    features["FT_ATTEMPT_RATE_L10"] = t["FTA"]/t["FGA"].where(t["FGA"] > 0)
    for stat in ("PTS", "REB", "AST"):
        features[f"{stat}_OPPORTUNITY_BASE"] = features["PRIOR_MIN_BLEND"]*features[f"{stat}_PER_MIN_L10"]
    extra = pd.concat([frame[["PLAYER_ID", "GAME_DATE"]], pd.DataFrame(features)], axis=1)
    result = base.merge(extra, on=["PLAYER_ID", "GAME_DATE"], how="left", validate="one_to_one")
    fixtures = result[["SEASON_ID", "GAME_DATE", "TEAM_ABBREVIATION", "MATCHUP"]].drop_duplicates()
    records = []
    for row in fixtures.itertuples(index=False):
        records.append({"SEASON_ID": row.SEASON_ID, "GAME_DATE": row.GAME_DATE, "TEAM_ABBREVIATION": row.TEAM_ABBREVIATION,
            **context.features(str(row.SEASON_ID), str(row.TEAM_ABBREVIATION), str(row.MATCHUP).split()[-1], row.GAME_DATE.date().isoformat())})
    result = result.merge(pd.DataFrame(records), on=["SEASON_ID", "GAME_DATE", "TEAM_ABBREVIATION"], how="left", validate="many_to_one")
    result[list(FEATURES)] = result[list(FEATURES)].replace([np.inf, -np.inf], np.nan)
    return result, context.audit
