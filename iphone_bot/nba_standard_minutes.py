"""Versioned NBA Standard minutes-only model; never modifies saved inputs."""
from collections import defaultdict
from datetime import date
import hashlib
import math
from statistics import mean

from iphone_bot.verified_final_cache import verified_row

MODEL = "NBA_STANDARD_MINUTES_ONLY_V1"
REFERENCE = hashlib.sha256(MODEL.encode("ascii")).hexdigest()
MARKETS = frozenset(("PTS", "AST", "PRA"))
FIELDS = ("MIN", "PTS", "REB", "AST", "PRA")


def index_history(rows):
    """Match the tested model: exact NBA ID/team, unique verified date vectors."""
    grouped = defaultdict(lambda: defaultdict(set))
    for row in rows:
        if not verified_row(row) or row.get("dnp_final_verified"):
            continue
        player_id = str(row.get("nba_person_id") or "")
        if not player_id.isascii() or not player_id.isdecimal():
            continue
        grouped[(player_id, row["team"])][row["date"]].add(tuple(float(row[k]) for k in FIELDS))
    return {
        identity: [(day, dict(zip(FIELDS, next(iter(values)))))
                   for day, values in sorted(days.items()) if len(values) == 1]
        for identity, days in grouped.items()
    }


def forecast(history, player_id, team, market, cutoff):
    if market not in MARKETS:
        return None
    prior = [(day, row) for day, row in history.get((str(player_id), team), ()) if day < cutoff][-10:]
    if len(prior) < 8:
        return None
    recent, older = prior[-5:], prior[:-5]
    minutes = .7 * mean(row["MIN"] for _, row in recent) + .3 * mean(row["MIN"] for _, row in older)
    rate = sum(row[market] for _, row in prior) / sum(row["MIN"] for _, row in prior)
    projected = round(minutes * rate, 4)
    if not math.isfinite(projected) or not 0 <= projected < 200:
        return None
    return {"model": MODEL, "projection": projected, "history_games": len(prior),
            "latest_history_date": prior[-1][0]}


def selected_candidate(prediction, cutoff):
    """Accept only the same forecast's versioned, supported prequote candidate."""
    candidate = prediction.get("nba_standard_candidate")
    if prediction.get("stat") not in MARKETS or not isinstance(candidate, dict) or candidate.get("model") != MODEL:
        return None
    games, prior, projected = (candidate.get(k) for k in ("history_games", "latest_history_date", "projection"))
    if (type(games) is not int or not 8 <= games <= 10 or type(projected) not in (int, float)
            or not math.isfinite(projected) or not 0 <= projected < 200):
        return None
    try:
        if date.fromisoformat(prior).isoformat() != prior or prior >= cutoff:
            return None
    except (TypeError, ValueError):
        return None
    return candidate
