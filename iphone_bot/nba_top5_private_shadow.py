"""Read-only readiness and private append-only NBA pre-slate Top 5 research locks."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata
from zoneinfo import ZoneInfo

from iphone_bot.prizepicks_provenance import SOURCES

ET = ZoneInfo("America/New_York")
SCHEMA = "NBA_TOP5_PRIVATE_PRE_SLATE_LOCK_V1"
METHOD = "JOINT_2024_25_VALIDATION_RESIDUALS_20K_UNCALIBRATED"
ACTIVE_MODEL = "LAGGED_MATCHUP_2022_24_THREE_MODELS_PRA_SUM"
AGE = timedelta(minutes=90)
FILES = ("nba_season_schedule_2026_27.json", "nba_schedule.json", "prizepicks_model_input.json",
         "lagged_matchup_live_all_markets.json")
STATS = {"PTS": "Points", "REB": "Rebounds", "AST": "Assists", "PRA": "Points Rebounds Assists"}


def instant(x):
    if not isinstance(x, str):
        return None
    try:
        v = datetime.fromisoformat(x.replace("Z", "+00:00"))
        return v.astimezone(timezone.utc) if v.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def number(x):
    return float(x) if type(x) in (int, float) and math.isfinite(x) else None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pack(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                       allow_nan=False) + "\n").encode()


def name_key(x):
    if not isinstance(x, str):
        return ""
    value = unicodedata.normalize("NFKD", x.casefold())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in value if not unicodedata.combining(c)))


def event_index(doc, day):
    out, ids = {}, set()
    for g in doc["games"]:
        if g.get("date_eastern") != day:
            continue
        start = instant(g.get("start"))
        label, a, h, sid = (g.get(k) for k in ("game", "away_abbreviation", "home_abbreviation", "id"))
        if (not start or start.astimezone(ET).date().isoformat() != day
                or not all(isinstance(v, str) and v for v in (label, a, h, sid)) or a == h
                or label in out or sid in ids):
            raise ValueError("AMBIGUOUS_SCHEDULE")
        ids.add(sid)
        out[label] = (start, a, h, sid)
    return out


def census(obj, field, count):
    return isinstance(obj.get(field), list) and obj.get(count) == len(obj[field])


def selected_probability(pick):
    if not isinstance(pick, dict) or pick.get("method") != METHOD or pick.get("calibrated") is not False:
        return None
    side = str(pick.get("modeled_direction") or "").upper()
    a, b, c, selected = [number(pick.get(k)) for k in (
        "modeled_more_probability", "modeled_less_probability", "modeled_push_probability",
        "modeled_selected_probability")]
    if (side not in {"MORE", "LESS"} or any(v is None or not 0 <= v <= 1 for v in (a, b, c, selected))
            or abs(a+b+c-1) > .0002 or (a if side == "MORE" else b) != selected):
        return None
    return side, selected, c


def offers_index(feed, fixtures, now, updated):
    markets = defaultdict(lambda: defaultdict(set))
    seen = defaultdict(set)
    for r in feed["picks"]:
        title, team, start, quote, stat_name, odds = r.get("game"), r.get("team"), instant(r.get("start")), instant(r.get("market_updated")), r.get("stat"), number(r.get("line"))
        player, source, side = name_key(r.get("player")), r.get("source"), r.get("direction")
        ev = fixtures.get(title)
        if (not ev or ev[0] != start or team not in ev[1:3] or not player
                or stat_name not in STATS.values() or odds is None or not 0 <= odds <= 200
                or not quote or not now-AGE <= quote <= updated or source not in SOURCES
                or r.get("pickem_tier") != "standard" or side not in {"More", "Less"}):
            continue
        key = title, team, player, stat_name
        seen[key].add(odds)
        markets[key][(odds, quote, source)].add(side)
    return {(key, line, observed): source
            for key, values in markets.items() if len(seen[key]) == 1
            for (line, observed, source), sides in values.items() if sides == {"More", "Less"}
            and sum(ol == line and oq == observed for ol, oq, _ in values) == 1}


def plan(season, schedule, feed, model, now, hashes):
    now = now.astimezone(timezone.utc)
    day = now.astimezone(ET).date().isoformat()
    result = {"schema": SCHEMA, "date_eastern": day, "status": "BLOCKED", "provider_requests": 0,
              "production_changed": False, "grades_changed": False}
    def block(code):
        return {**result, "reason": code}, None

    schedule_stamp, baseline_stamp = instant(schedule.get("generated_at")), instant(season.get("generated_at"))
    if (season.get("status") != "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"
            or not census(season, "games", "total_games") or not baseline_stamp or baseline_stamp > now
            or schedule.get("status") != "THIRD_PARTY_NBA_SCHEDULE_ONLY"
            or schedule.get("coverage_complete") is not True or not census(schedule, "games", "total_games")
            or day not in (schedule.get("dates_eastern") or ())
            or not schedule_stamp or not now-timedelta(hours=24) <= schedule_stamp <= now):
        return block("VERIFIED_SCHEDULE_CACHE_UNAVAILABLE")
    try:
        baseline, fixtures = event_index(season, day), event_index(schedule, day)
    except (ValueError, TypeError, KeyError, AttributeError):
        return block("AMBIGUOUS_SCHEDULE")
    if fixtures != baseline:
        return block("CURRENT_AND_SEASON_SCHEDULE_DISAGREE")
    if not fixtures:
        return block("NO_LEAGUE_GAMES_TODAY")
    first_tip = min(g[0] for g in fixtures.values())
    result.update(first_tip_utc=first_tip.isoformat(), scheduled_games=len(fixtures))
    if now >= first_tip or schedule_stamp >= first_tip or baseline_stamp >= first_tip:
        return block("FIRST_LEAGUE_GAME_ALREADY_STARTED")
    if any(x.get("date_eastern") == day and x.get("game_state") != "pre" for x in schedule["games"]):
        return block("LIVE_SCHEDULE_HAS_NON_PREGAME_EVENT")
    updated, provider = instant(feed.get("updated_at")), instant(feed.get("source_generated_at"))
    if (feed.get("source") != "AUTHENTIC_PRIZEPICKS_PICKEM_NO_ODDS"
            or feed.get("status") != "FRESH_AUTHENTIC_PRIZEPICKS_LINES"
            or feed.get("is_live") is not True or not isinstance(feed.get("picks"), list)
            or not feed["picks"] or not updated or not provider or not now-AGE <= provider <= updated <= now):
        return block("NO_FRESH_VERIFIED_STANDARD_QUOTE_CACHE")
    generated = instant(model.get("generated_at"))
    if (model.get("status") != "LIVE_ALL_MARKET_NEW_AI_UNCALIBRATED"
            or model.get("model") != ACTIVE_MODEL or model.get("probability_method") != METHOD
            or model.get("market_line_policy") != "STANDARD_ONLY_BOTH_SIDES_VERIFIED_NO_ALTERNATES"
            or model.get("calibrated") is not False or model.get("production_replaced") is not False
            or not census(model, "predictions", "published_projections")
            or not generated or not updated <= generated <= now
            or instant(model.get("source_model_input_generated_at")) != updated
            or instant(model.get("source_provider_generated_at")) != provider):
        return block("NO_MATCHING_FRESH_NATIVE_PROBABILITY_CACHE")
    offers = offers_index(feed, fixtures, now, updated)
    reasons = Counter()
    candidates, conflicts = {}, set()
    for row in model["predictions"]:
        title, t, o, player_id, market = (row.get(k) for k in ("game", "team", "opponent", "player_id", "stat"))
        capture, quote, start = (instant(row.get(k)) for k in ("captured_at", "market_updated", "start"))
        line, projection = number(row.get("line")), number(row.get("projection"))
        event = fixtures.get(title)
        if (not event or start != event[0] or {t, o} != set(event[1:3])
                or not isinstance(player_id, str) or not player_id.isdigit() or market not in STATS
                or line is None or not 0 <= line <= 200 or projection is None or projection < 0):
            reasons["fixture_or_identity_or_values_mismatch"] += 1
            continue
        if (not capture or not quote or not now-AGE <= quote <= updated <= capture <= generated
                or row.get("pickem_tier") != "standard" or row.get("standard_line_two_sided_verified") is not True):
            reasons["not_exact_fresh_standard_pretip"] += 1
            continue
        offer_key = (title, t, name_key(row.get("player")), STATS[market])
        offer_sig = (offer_key, line, quote)
        if offer_sig not in offers:
            reasons["no_exact_two_sided_offer_in_current_cache"] += 1
            continue
        probability = selected_probability(row.get("estimated_hit_chance"))
        if probability is None:
            reasons["no_coherent_versioned_native_probability"] += 1
            continue
        side, p, push = probability
        market_key = (event[3], player_id, market)
        identity = [*market_key, line, side, quote.isoformat(), capture.isoformat()]
        item = {"id": sha(pack(identity)), "game_id": event[3], "game": title, "start_utc": start.isoformat(),
                "player_id": player_id, "player": row["player"], "team": t, "opponent": o,
                "market": market, "line": line, "side": side, "projection": projection,
                "unconditional_win_probability": p, "push_probability": push, "quote_source": offers[offer_sig],
                "quoted_at": quote.isoformat(), "forecast_captured_at": capture.isoformat()}
        prior = candidates.setdefault(market_key, item)
        if prior != item:
            conflicts.add(market_key)
    for key in conflicts:
        candidates.pop(key, None)
    if conflicts:
        reasons["conflicting_same_game_player_market"] += len(conflicts)
    ranked = sorted(candidates.values(), key=lambda x: (-x["unconditional_win_probability"],
                                                      x["start_utc"], tuple(sorted((x["team"], x["opponent"]))),
                                                      x["player_id"], x["market"], x["line"], x["side"]))
    result["rejected"] = dict(reasons)
    if not ranked:
        return block("NO_EXACT_RANKABLE_CURRENT_LINES")
    by_player = {}
    for item in ranked:
        by_player.setdefault(item["player_id"], item)
    unique = list(by_player.values())
    # Full fixed lists reference identical immutable candidate receipts.
    lists = {"full": [x["id"] for x in ranked], "original_top5": [x["id"] for x in ranked[:5]],
             "one_per_player_full": [x["id"] for x in unique], "one_per_player_top5": [x["id"] for x in unique[:5]]}
    document = {**result, "status": "LOCK_READY", "locked_at_utc": now.isoformat(), "probability_method": METHOD,
                "rank_policy": "DESC_UNCONDITIONAL_WIN_THEN_EXACT_ID_V1", "research_only": True,
                "input_sha256": hashes, "lists": lists, "candidate_receipts": ranked}
    return redacted(document), document


def redacted(document):
    out = {k: document[k] for k in ("schema", "date_eastern", "status", "first_tip_utc", "scheduled_games",
                                    "rejected", "provider_requests", "production_changed", "grades_changed")}
    out["counts"] = {k: len(v) for k, v in document["lists"].items()}
    out["games_with_candidates"] = len({r["game_id"] for r in document["candidate_receipts"]})
    out["lock_sha256"] = sha(pack(document))
    return out


def private_path(path, root):
    if os.getenv("GITHUB_ACTIONS") == "true":
        raise PermissionError("Never persist per-player lists in a public Actions runner")
    if path.is_symlink():
        raise PermissionError("Private directory cannot be a symlink")
    path = path.resolve()
    root = root.resolve()
    if path == root or root in path.parents:
        raise PermissionError("Private locks must stay outside the repository")
    # Also reject any other Git tree, even when --source-root points elsewhere.
    if any((p / ".git").exists() for p in (path, *path.parents)):
        raise PermissionError("Private locks must stay outside Git")
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Need an owner-only private directory")
    return path


def existing(path, day):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Unsafe existing lock")
            value = json.load(f)
    except FileNotFoundError:
        return None
    first_tip, locked_at = instant(value.get("first_tip_utc")), instant(value.get("locked_at_utc"))
    if (value.get("schema") != SCHEMA or value.get("date_eastern") != day
            or value.get("status") != "LOCK_READY" or not first_tip or not locked_at or locked_at >= first_tip):
        raise ValueError("Existing lock failed validation")
    return {**redacted(value), "status": "ALREADY_LOCKED"}


def lock_once(directory, target, document, *, wall=lambda: datetime.now(timezone.utc)):
    """Atomic create, never replace; enforce cutoff at publication too."""
    stamp = instant(document["first_tip_utc"])
    fd, temp = tempfile.mkstemp(prefix=".nba-shadow-pending-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pack(document))
            f.flush()
            os.fsync(f.fileno())
        if wall() >= stamp:
            return "FIRST_LEAGUE_GAME_ALREADY_STARTED"
        try:
            os.link(temp, target)
        except FileExistsError:
            return "ALREADY_LOCKED"
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
        return "LOCKED"
    finally:
        os.unlink(temp)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-root", type=Path, default=Path("."))
    p.add_argument("--private-dir", type=Path, help="Owner-only persistent location outside all checkouts. Omit for dry-run.")
    args = p.parse_args(argv)
    day = datetime.now(timezone.utc).astimezone(ET).date().isoformat()
    try:
        directory = private_path(args.private_dir, args.source_root) if args.private_dir is not None else None
        target = directory / (day + ".json") if directory is not None else None
        old = existing(target, day) if target is not None else None
        if old is not None:
            print(json.dumps(old, sort_keys=True))
            return
        blobs = [(args.source_root / "docs" / f).read_bytes() for f in FILES]
        now = datetime.now(timezone.utc)
        summary, document = plan(*(json.loads(raw) for raw in blobs), now, dict(zip(FILES, map(sha, blobs))))
        if document is not None and target is not None:
            if summary["date_eastern"] != day:
                summary["status"] = "DATE_ROLLED_DURING_READ"
            else:
                outcome = lock_once(directory, target, document)
                summary = existing(target, day) if outcome == "ALREADY_LOCKED" else {**summary, "status": outcome}
        elif document is not None:
            summary["status"] = "DRY_RUN_READY"
        print(json.dumps(summary, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        print(json.dumps({"schema": SCHEMA, "status": "BLOCKED", "reason": "LOCAL_INPUT_OR_STORAGE_VALIDATION_FAILED",
                          "date_eastern": day, "provider_requests": 0, "production_changed": False, "grades_changed": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
