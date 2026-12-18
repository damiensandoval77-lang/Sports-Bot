"""Replayable longest-completion finals from complete, reconciled passing plays.

Passing yards belong to the entire completed pass play. Receiving yardage can
be split by a lateral and is never used as a substitute here.
"""
import datetime as dt
import hashlib
import json
import math
import re
from collections import defaultdict
from zoneinfo import ZoneInfo

SCHEMA = "NFL_RECONCILED_PASSING_FINAL_V1"
ET = ZoneInfo("America/New_York")
IDENTITY = ("game_id", "season", "week", "game_date", "home_team", "away_team", "home_score", "away_score")
PLAY = IDENTITY + ("play_id", "qtr", "game_seconds_remaining", "posteam", "defteam", "play_type",
                   "pass_attempt", "complete_pass", "incomplete_pass", "interception", "pass_touchdown",
                   "passing_yards", "sack", "two_point_attempt", "passer_player_id")
WEEK = ("game_id", "season", "week", "team", "opponent_team", "player_id", "attempts", "completions",
        "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered")


def stamp(value):
    try:
        result = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except (ValueError, TypeError):
        return None


def integer(value, minimum=None, maximum=None):
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError("Missing explicit passing component")
    result = float(value)
    if not math.isfinite(result) or not result.is_integer():
        raise ValueError("Invalid passing component")
    result = int(result)
    if (minimum is not None and result < minimum) or (maximum is not None and result > maximum):
        raise ValueError("Passing component outside contract")
    return result


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def identity(row, game):
    tip = stamp(game.get("kickoff_utc"))
    if (not tip or game.get("status") != "final"
            or row.get("game_id") != game.get("game_id")
            or row.get("home_team") != game.get("home") or row.get("away_team") != game.get("away")
            or integer(row.get("season")) != integer(game.get("season", 2026))
            or integer(row.get("week")) != integer(game.get("week"))
            or row.get("game_date") != tip.astimezone(ET).date().isoformat()
            or integer(row.get("home_score"), 0) != integer(game.get("home_score"), 0)
            or integer(row.get("away_score"), 0) != integer(game.get("away_score"), 0)):
        raise ValueError("Passing final fixture mismatch")


def replay(receipt, game):
    if not isinstance(game, dict) or receipt.get("schema") != SCHEMA:
        raise ValueError("Unsupported passing final receipt")
    if any(not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get(key, ""))) for key in ("weekly_sha256", "plays_sha256")):
        raise ValueError("Missing passing source hashes")
    first, last = receipt["first"], receipt["last"]
    identity(first, game); identity(last, game)
    final_period = integer(last.get("qtr"), 4, 5)
    remaining = integer(last.get("game_seconds_remaining"), 0, 600 if final_period == 5 else 0)
    if (integer(first.get("qtr")) != 1 or integer(first.get("game_seconds_remaining")) != 3600
            or (game["home_score"] == game["away_score"] and (final_period != 5 or remaining != 0))
            or str(last.get("desc", "")).strip().upper() not in ("END GAME", "END OF GAME")
            or integer(last.get("total_home_score"), 0) != integer(game.get("home_score"), 0)
            or integer(last.get("total_away_score"), 0) != integer(game.get("away_score"), 0)):
        raise ValueError("Incomplete passing final game")
    first_id, last_id = integer(first.get("play_id"), 0), integer(last.get("play_id"), 1)
    totals = defaultdict(lambda: dict(attempts=0, completions=0, passing_yards=0,
                                      passing_tds=0, passing_interceptions=0, sacks_suffered=0))
    longest, seen, previous = {}, set(), first_id
    for row in receipt["plays"]:
        identity(row, game)
        play_id = integer(row.get("play_id"), 1)
        if play_id in seen or not previous < play_id < last_id:
            raise ValueError("Duplicate or unordered passing play")
        seen.add(play_id); previous = play_id
        team, pid = row.get("posteam"), row.get("passer_player_id")
        if (team not in (game["home"], game["away"]) or row.get("defteam") not in (game["home"], game["away"])
                or row.get("defteam") == team):
            raise ValueError("Passing team identity mismatch")
        two = integer(row.get("two_point_attempt"), 0, 1)
        attempt = integer(row.get("pass_attempt"), 0, 1)
        if two:
            continue  # These attempts do not contribute to ordinary passing totals.
        if not attempt or not re.fullmatch(r"00-\d+", str(pid)):
            raise ValueError("Passing attempt identity unavailable")
        key = (team, pid)
        sack = integer(row.get("sack"), 0, 1)
        complete = integer(row.get("complete_pass"), 0, 1)
        incomplete = integer(row.get("incomplete_pass"), 0, 1)
        interception = integer(row.get("interception"), 0, 1)
        touchdown = integer(row.get("pass_touchdown"), 0, 1)
        if sack:
            if complete or incomplete or interception or touchdown:
                raise ValueError("Sack conflicts with passing outcome")
            totals[key]["sacks_suffered"] += 1
            continue
        if complete + incomplete + interception != 1 or touchdown > complete:
            raise ValueError("Ambiguous passing outcome")
        value = integer(row.get("passing_yards"), -99, 99) if complete else 0
        if not complete and row.get("passing_yards") not in (None, "", "0", 0, "0.0"):
            raise ValueError("Noncompletion carries passing yards")
        totals[key]["attempts"] += 1
        totals[key]["completions"] += complete
        totals[key]["passing_yards"] += value
        totals[key]["passing_tds"] += touchdown
        totals[key]["passing_interceptions"] += interception
        if complete:
            longest[key] = max(longest.get(key, value), value)
    boxes, player_ids = {}, set()
    for row in receipt["passers"]:
        team, pid = row.get("team"), row.get("player_id")
        key = (team, pid)
        if (row.get("game_id") != game["game_id"] or key in boxes or pid in player_ids
                or integer(row.get("season")) != integer(game.get("season", 2026))
                or integer(row.get("week")) != integer(game["week"])
                or {team, row.get("opponent_team")} != {game["home"], game["away"]}
                or not re.fullmatch(r"00-\d+", str(pid))):
            raise ValueError("Passing final box identity mismatch")
        player_ids.add(pid)
        boxes[key] = {field: integer(row.get(field), -99 if field == "passing_yards" else 0)
                      for field in ("attempts", "completions", "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered")}
    if not totals or dict(totals) != boxes:
        raise ValueError("Passing plays do not reconcile to the complete final box")
    return [{"team": team, "player_id": pid, "actual": value} for (team, pid), value in sorted(longest.items())]


def build(weekly, plays, games, weekly_sha256, plays_sha256):
    by_game, boxes, output, errors = defaultdict(list), defaultdict(list), {}, {}
    for row in weekly:
        if row.get("game_id") not in games:
            continue
        try:
            if integer(row.get("attempts"), 0) > 0 or integer(row.get("sacks_suffered"), 0) > 0:
                boxes[row["game_id"]].append({k: row.get(k) for k in WEEK})
        except (ValueError, TypeError):
            errors[row["game_id"]] = "missing_passing_box_component"
    for row in plays:
        if row.get("game_id") in games:
            fields = PLAY + ("desc", "total_home_score", "total_away_score")
            by_game[row["game_id"]].append({key: row.get(key) for key in fields})
    for gid, rows in by_game.items():
        if gid in errors:
            continue
        try:
            for row in rows:
                identity(row, games[gid])
            ids = [integer(r.get("play_id"), 0) for r in rows]
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate game plays")
            # Source rows sometimes place a timeout before the lower-numbered
            # play it follows. Canonical play IDs, not CSV row order, identify it.
            rows = sorted(rows, key=lambda row: integer(row.get("play_id"), 0))
            boundary = IDENTITY + ("play_id", "qtr", "game_seconds_remaining", "desc", "total_home_score", "total_away_score")
            receipt = {"schema": SCHEMA, "weekly_sha256": weekly_sha256, "plays_sha256": plays_sha256,
                       "first": {k: rows[0].get(k) for k in boundary},
                       "last": {k: rows[-1].get(k) for k in boundary}, "passers": boxes[gid],
                       "plays": [{k: r.get(k) for k in PLAY} for r in rows if r.get("pass_attempt") == "1"
                                 or r.get("complete_pass") == "1" or r.get("play_type") in ("pass", "qb_spike")]}
            receipt["actuals"] = replay(receipt, games[gid])
            receipt["digest"] = digest(receipt)
            output[gid] = receipt
        except (ValueError, TypeError, KeyError) as exc:
            errors[gid] = str(exc)
    return {"version": 1, "games": output, "unavailable": errors}


def verified(receipt, game):
    body = {k: v for k, v in receipt.items() if k != "digest"}
    if digest(body) != receipt.get("digest"):
        raise ValueError("Passing final receipt changed")
    rows = replay(receipt, game)
    if rows != receipt.get("actuals"):
        raise ValueError("Passing final outcome changed")
    return rows


def final_actuals(state, games, now):
    feed = state.get("football", {})
    observed = stamp(feed.get("observed"))
    if not observed or observed > now:
        return {}
    result = {}
    for gid, receipt in feed.get("data", {}).get("passing_finals", {}).get("games", {}).items():
        game = games.get(gid)
        tip = stamp((game or {}).get("kickoff_utc"))
        if not tip or not tip < observed <= now:
            continue
        try:
            for row in verified(receipt, game):
                result["NFL", gid, tip, row["team"], row["player_id"], "Longest Completion"] = row["actual"]
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return result


def refresh_needed(state, games, now, held, references):
    """A known verified final can trigger at most one extra free refresh/hour."""
    from .nfl_final_markets import reference_valid
    observed = stamp(state.get("football", {}).get("observed"))
    last = stamp(state.get("football_passing_attempt_at"))
    if last and dt.timedelta() <= now - last < dt.timedelta(hours=1):
        return False
    if observed and dt.timedelta() <= now - observed < dt.timedelta(hours=1):
        return False
    available = final_actuals(state, games, now)
    refs = defaultdict(list)
    for row in references:
        refs[row.get("game_id")].append(row)
    for row in held:
        gid = row.get("game")
        game = games.get(gid)
        start = stamp(row.get("start"))
        if (row.get("sport") != "NFL" or row.get("stat") != "Longest Completion" or not game
                or start != stamp(game.get("kickoff_utc")) or row.get("team") not in (game.get("home"), game.get("away"))
                or not start or not dt.timedelta() < now - start <= dt.timedelta(days=7) or len(refs[gid]) != 1):
            continue
        if ("NFL", gid, start, row.get("team"), row.get("pid"), "Longest Completion") in available:
            continue
        try:
            reference_valid(refs[gid][0], game, now)
        except (ValueError, TypeError, KeyError):
            continue
        state["football_passing_attempt_at"] = now.isoformat()
        return True
    return False
