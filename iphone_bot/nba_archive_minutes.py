"""Resolve the known historical archive's mixed minute units without guessing.

The Sangameshsb 2022-26 archive is mixed: older games have whole-minute
precision, most 2024-26 games encode MM.SS as numbers, and some are already
decimal minutes. Official NBA box scores independently confirm each form.
Only a full reciprocal game's common regulation/overtime clock can select a
conversion. This is input normalization, never an outcome/model-score filter.
"""
from collections import Counter
from datetime import date
import math
from numbers import Integral
import re

import pandas as pd

METHOD = "ARCHIVE_RECIPROCAL_GAME_MINUTE_UNITS_V1"
SOURCE = "https://huggingface.co/datasets/Sangameshsb/nba-game-logs"
SOURCE_RECEIPT = "docs/nba_archive_minutes_source_audit.json"
SUPPORTED_SEASONS = {"2022-23", "2023-24", "2024-25", "2025-26"}
CLOCK_SEASONS = {"2024-25", "2025-26"}
SOURCE_COLUMN = "MIN_SOURCE_VALUE"
STATUS_COLUMN = "MIN_NORMALIZATION_STATUS"
REQUIRED = {"SEASON_ID", "GAME_ID", "GAME_DATE", "PLAYER_ID",
            "TEAM_ABBREVIATION", "MATCHUP", "MIN"}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and 0 <= value <= 60 else None


def _game_id(value):
    # pandas normally reads this numeric source column as int and removes its
    # leading zeros. Restore only the known ten-digit NBA regular-season ID.
    if isinstance(value, bool):
        return None
    if isinstance(value, Integral):
        value = str(value).zfill(10)
    return value if isinstance(value, str) and re.fullmatch(r"002\d{7}", value) else None


def _valid_day(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _clock_candidate(value):
    """Keep genuine decimal precision; allow an observed :60 carry.

    The NBA page itself can report 34:60. This is 35 minutes, not 34.6.
    Long decimal values, e.g. 12.816666666666666, are already decimal minutes
    and must not be decoded as a clock. Whole-game consistency is still
    required before any candidate value can replace the source observation.
    """
    hundredths = round(value * 100)
    if abs(value * 100 - hundredths) > 1e-7:
        return value
    seconds = hundredths % 100
    if seconds > 60:
        return None
    return hundredths // 100 + seconds / 60


def _common_clock(totals, sizes):
    # Rounding each player's clock to a whole second introduces at most
    # half a second per player. The bound is fixed from source precision,
    # never selected against any projection or outcome score.
    return [float(240 + 25 * overtime) for overtime in range(7)
            if all(abs(total - (240 + 25 * overtime)) * 60
                   <= max(1.0, size * 0.5) + 1e-6
                   for total, size in zip(totals, sizes))]


def normalize_archive_minutes(raw):
    """Return a copied DataFrame and deterministic, explicit unit audit.

    Raw source values are retained in MIN_SOURCE_VALUE. Every row receives
    MIN_NORMALIZATION_STATUS. Unknown, incomplete, ambiguous, and coarse
    records keep their original MIN; missing precision is never invented.
    All other original columns and the input frame remain untouched.
    """
    if not isinstance(raw, pd.DataFrame):
        raise TypeError("Historical minute input must be a DataFrame")
    missing = REQUIRED - set(raw.columns)
    if missing:
        raise ValueError("Missing historical minute identity fields: " + ", ".join(sorted(missing)))
    if SOURCE_COLUMN in raw.columns or STATUS_COLUMN in raw.columns:
        raise ValueError("Minute normalization metadata already exists; refusing a second normalization")
    frame = raw.copy(deep=True)
    frame[SOURCE_COLUMN] = raw["MIN"].copy(deep=True)
    # Source fields may be strings or numeric, and unresolved values keep the
    # original value. Object storage avoids silently truncating a conversion.
    frame["MIN"] = frame["MIN"].astype(object)
    frame[STATUS_COLUMN] = "UNRESOLVED_IDENTITY"
    groups = Counter()
    rows = Counter()
    by_season = {}
    unresolved = []
    changed_rows = 0

    for (season, game_id), positions in frame.groupby(
            ["SEASON_ID", "GAME_ID"], sort=True, dropna=False).indices.items():
        group = frame.iloc[positions]
        status = "UNRESOLVED_IDENTITY"
        source_values = [_number(value) for value in group["MIN"]]
        canonical_game_id = _game_id(game_id)
        identity_ok = (isinstance(season, str) and canonical_game_id is not None
                       and group["GAME_DATE"].nunique(dropna=False) == 1
                       and _valid_day(group["GAME_DATE"].iloc[0])
                       and group["PLAYER_ID"].notna().all()
                       and group["PLAYER_ID"].astype(str).str.fullmatch(r"[1-9]\d*").all()
                       and not group["PLAYER_ID"].astype(str).duplicated().any())
        team_names = sorted(str(value) for value in group["TEAM_ABBREVIATION"].drop_duplicates())
        reciprocal = identity_ok and len(team_names) == 2 and all(
            re.fullmatch(r"[A-Z]{2,3}", name)
            and sum(group["TEAM_ABBREVIATION"] == name) >= 5 for name in team_names)
        if reciprocal:
            for _, record in group.iterrows():
                match = re.fullmatch(r"([A-Z]{2,3}) (vs\.|@) ([A-Z]{2,3})", str(record["MATCHUP"]))
                if (not match or match[1] != record["TEAM_ABBREVIATION"]
                        or match[1] == match[3] or sorted((match[1], match[3])) != team_names):
                    reciprocal = False
                    break
            # All rows from each team must agree on the scheduled home/away
            # assignment, and the other side must declare the reverse.
            descriptors = {team: set(group.loc[group["TEAM_ABBREVIATION"] == team, "MATCHUP"])
                           for team in team_names}
            reciprocal = reciprocal and all(len(value) == 1 for value in descriptors.values())
            if reciprocal:
                markers = [next(iter(descriptors[team])).split()[1] for team in team_names]
                reciprocal = sorted(markers) == ["@", "vs."]

        if not identity_ok or not reciprocal:
            status = "UNRESOLVED_IDENTITY"
        elif season not in SUPPORTED_SEASONS:
            status = "UNSUPPORTED_SOURCE_SEASON"
        elif any(value is None for value in source_values):
            status = "UNRESOLVED_INVALID_MINUTES"
        elif all(value.is_integer() for value in source_values):
            status = "COARSE_WHOLE_MINUTE_SOURCE_UNCHANGED"
        elif season not in CLOCK_SEASONS:
            status = "UNRESOLVED_SOURCE_PRECISION"
        else:
            side_indices = [[i for i, team in enumerate(group["TEAM_ABBREVIATION"]) if team == name]
                            for name in team_names]
            sizes = [len(indices) for indices in side_indices]
            raw_totals = [sum(source_values[i] for i in indices) for indices in side_indices]
            candidates = [_clock_candidate(value) for value in source_values]
            raw_clock = _common_clock(raw_totals, sizes)
            candidate_totals = ([sum(candidates[i] for i in indices) for indices in side_indices]
                                if all(value is not None for value in candidates) else None)
            candidate_clock = _common_clock(candidate_totals, sizes) if candidate_totals is not None else []
            different = any(candidate is None or abs(candidate - original) > 1e-10
                            for candidate, original in zip(candidates, source_values))
            if raw_clock and candidate_clock and different:
                status = "AMBIGUOUS_MINUTE_UNITS_UNCHANGED"
            elif raw_clock:
                status = "VERIFIED_DECIMAL_MINUTES_UNCHANGED"
            elif len(candidate_clock) == 1:
                status = "VERIFIED_MMSS_TO_DECIMAL_MINUTES"
                frame.iloc[positions, frame.columns.get_loc("MIN")] = candidates
                changed_rows += sum(abs(a-b) > 1e-10 for a, b in zip(candidates, source_values))
            else:
                status = "UNRESOLVED_GAME_CLOCK_UNCHANGED"
        frame.iloc[positions, frame.columns.get_loc(STATUS_COLUMN)] = status
        groups[status] += 1
        rows[status] += len(positions)
        season_count = by_season.setdefault(str(season), {"games": Counter(), "rows": Counter()})
        season_count["games"][status] += 1
        season_count["rows"][status] += len(positions)
        if status.startswith(("UNRESOLVED", "AMBIGUOUS", "UNSUPPORTED")):
            unresolved.append({"season": str(season), "game_id": canonical_game_id or str(game_id),
                               "rows": len(positions), "status": status})
    audit = {"method": METHOD, "source": SOURCE, "source_receipt": SOURCE_RECEIPT,
             "input_rows": len(raw), "games": sum(groups.values()),
             "changed_minute_rows": changed_rows, "games_by_status": dict(groups),
             "rows_by_status": dict(rows),
             "by_season": {season: {key: dict(value) for key, value in counts.items()}
                           for season, counts in by_season.items()},
             "unresolved_games": unresolved,
             "selection_uses_model_scores": False,
             "whole_minute_precision_restored": False,
             "rule": "Both reciprocal teams must match one common 240+25*OT total; tolerance is half a second per player. Preserve source values for coarse, unsupported, or ambiguous games."}
    return frame, audit
