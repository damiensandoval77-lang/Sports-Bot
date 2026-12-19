"""Bounded free ESPN scoreboard observations for full-game research.

No sportsbook API key, paid odds request, player-prop mutation or browser polling.
The official team/date schedule supplies canonical fixture identity. Prices are
two-sided standard DraftKings full-game quotes as observed through ESPN; a
provider's field called 'close' is its current quote, NOT proof of a closing line.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import UTC, canonical_team, digest, finite, read, save, stamp

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
PATH = "data/game_predictions/observations.json"
BASE = "https://site.api.espn.com/apis/site/v2/sports/"
SPORT_PATHS = {"NBA": "basketball/nba", "NFL": "football/nfl"}
MAX_REQUESTS = 12
MAX_BYTES = 6_000_000
RULES = {
    "NBA": "https://sportsbook.draftkings.com/help/sport-rules/basketball",
    "NFL": "https://sportsbook.draftkings.com/help/sport-rules/football",
}


def _schedule_row(raw, sport, generated, source):
    start = stamp(raw.get("start") if sport == "NBA" else raw.get("kickoff_utc"))
    gid = raw.get("id") if sport == "NBA" else raw.get("game_id")
    home = canonical_team(sport, raw.get("home_abbreviation") if sport == "NBA" else raw.get("home"))
    away = canonical_team(sport, raw.get("away_abbreviation") if sport == "NBA" else raw.get("away"))
    if not start or not gid or not re.fullmatch(r"[A-Z]{2,4}", home) or not re.fullmatch(r"[A-Z]{2,4}", away) or home == away:
        return None
    status = raw.get("status", raw.get("game_state", "scheduled"))
    state = {"pre": "scheduled", "in": "live", "post": "final"}.get(status, status)
    return {"sport": sport, "game_id": str(gid), "start": start.isoformat(), "home": home, "away": away,
            "status": state, "home_name": raw.get("home") if sport == "NBA" else home,
            "away_name": raw.get("away") if sport == "NBA" else away,
            "source": source, "observed_at": generated, "home_score": raw.get("home_score"), "away_score": raw.get("away_score"),
            "game_type": raw.get("game_type", "REG"), "neutral_site": raw.get("neutral_site", raw.get("location") == "Neutral")}


def schedules(root=ROOT, now=None):
    """The refreshed daily NBA schedule supersedes its season baseline."""
    root = Path(root)
    now = stamp(now) or dt.datetime.now(UTC)
    found = {}
    sources = [("NBA", "docs/nba_season_schedule_2026_27.json"), ("NBA", "docs/nba_schedule.json"),
               ("NFL", "docs/nfl/data/schedule_2026.json")]
    for sport, path in sources:
        report = read(root / path, {})
        generated = stamp(report.get("generated_at"))
        if not generated or generated > now:
            continue
        for raw in report.get("games", []):
            row = _schedule_row(raw, sport, generated.isoformat(), report.get("source") or path)
            if row:
                key = sport, row["game_id"]
                old = found.get(key)
                if not old or stamp(old["observed_at"]) <= generated:
                    found[key] = row
    return sorted(found.values(), key=lambda g: (g["start"], g["sport"], g["game_id"]))


def decimal_odds(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if not finite(x) or not x.is_integer() or not 100 <= abs(x) <= 100000:
        return None
    return round(1 + (x / 100 if x > 0 else 100 / -x), 8)


def number(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        n = float(value)
        return n if finite(n) else None
    except (TypeError, ValueError):
        return None


def _quote_lines(quote, game, provider_teams, when, source):
    if str(quote.get("provider", {}).get("id")) != "100" or quote.get("provider", {}).get("name") != "DraftKings":
        return []
    for side in ("home", "away"):
        supplied = quote.get(side + "TeamOdds", {}).get("team", {})
        if str(supplied.get("id", "")) != provider_teams[side]:
            return []
        if canonical_team(game["sport"], supplied.get("abbreviation")) != game[side]:
            return []
    base = {key: game[key] for key in ("sport", "game_id", "start", "home", "away")}
    base.update(book="DraftKings", source=source, observed_at=when, captured_at=when,
                period="full_game", includes_overtime=True, draw_rule="push",
                rules_source=RULES[game["sport"]], rules_version="draftkings_standard_full_game_20261218",
                quote_role="observed_pregame", provider_timestamp_available=False)
    result = []

    def close(group, side):
        v = quote.get(group, {}).get(side, {}).get("close", {})
        return v if isinstance(v, dict) else {}

    ml = {s: decimal_odds(close("moneyline", s).get("odds", quote.get(s + "TeamOdds", {}).get("moneyLine"))) for s in ("home", "away")}
    if all(ml.values()):
        result.append(dict(base, market="moneyline", line=None, sides=ml))
    spread = {s: number(close("pointSpread", s).get("line")) for s in ("home", "away")}
    if all(v is not None for v in spread.values()) and abs(spread["home"] + spread["away"]) < 1e-9 and abs(spread["home"]) < 100:
        odds = {s: decimal_odds(close("pointSpread", s).get("odds")) for s in ("home", "away")}
        result.append(dict(base, market="spread", line=spread["home"], sides=odds if all(odds.values()) else None))
    totals = {}
    for side, prefix in (("over", "o"), ("under", "u")):
        value = close("total", side).get("line")
        if isinstance(value, str) and value.lower().startswith(prefix):
            value = value[1:]
        totals[side] = number(value)
    if all(v is not None for v in totals.values()) and totals["over"] == totals["under"] and 0 < totals["over"] <= 400:
        odds = {s: decimal_odds(close("total", s).get("odds")) for s in ("over", "under")}
        result.append(dict(base, market="total", line=totals["over"], sides=odds if all(odds.values()) else None))
    elif all(v is None for v in totals.values()) and number(quote.get("overUnder")) is not None and 0 < number(quote["overUnder"]) <= 400:
        # A source total with missing prices is useful context, never priced EV.
        result.append(dict(base, market="total", line=number(quote["overUnder"]), sides=None))
    for row in result:
        row["source_digest"] = digest({"event": game["game_id"], "quote": quote, "observed_at": when})
    return result


def parse_scoreboard(body, sport, fixtures, now, source):
    now = stamp(now)
    if not now or sport not in SPORT_PATHS or not isinstance(body, dict) or not isinstance(body.get("events"), list):
        raise ValueError("Invalid scoreboard response")
    observations, quotes, rejected = [], [], []
    seen = set()
    for event in body["events"]:
        event_id = str(event.get("id", ""))
        comps = event.get("competitions", [])
        if not event_id.isdigit() or event_id in seen or len(comps) != 1:
            rejected.append({"event_id": event_id, "reason": "ambiguous_event"})
            continue
        seen.add(event_id)
        comp = comps[0]
        if str(comp.get("id", "")) != event_id:
            rejected.append({"event_id": event_id, "reason": "different_competition"})
            continue
        teams = comp.get("competitors", [])
        sides = {x.get("homeAway"): x for x in teams}
        if len(teams) != 2 or set(sides) != {"home", "away"}:
            continue
        start = stamp(event.get("date"))
        names = {k: canonical_team(sport, v.get("team", {}).get("abbreviation")) for k, v in sides.items()}
        matches = [g for g in fixtures if g["sport"] == sport and g["home"] == names["home"] and g["away"] == names["away"]
                   and start and stamp(g["start"]) == start and (sport != "NBA" or g["game_id"] == event_id)]
        if len(matches) != 1:
            rejected.append({"event_id": event_id, "reason": "no_unique_exact_fixture"})
            continue
        game = dict(matches[0])
        kind = event.get("status", {}).get("type", {})
        comp_kind = comp.get("status", {}).get("type", kind)
        if comp_kind.get("state") != kind.get("state") or comp_kind.get("completed") != kind.get("completed"):
            rejected.append({"event_id": event_id, "reason": "conflicting_game_state"})
            continue
        state = kind.get("state")
        status = "final" if state == "post" and kind.get("completed") is True else "live" if state == "in" else "scheduled" if state == "pre" and kind.get("name") == "STATUS_SCHEDULED" else "unavailable"
        if status == "unavailable":
            rejected.append({"event_id": event_id, "reason": "unsupported_or_postponed_status"})
            game.update(status="unavailable", reason=kind.get("description", "unavailable"))
        else:
            game["status"] = status
        game.update(source=source, observed_at=now.isoformat(), provider_event_id=event_id,
                    neutral_site=comp.get("neutralSite") is True, venue=comp.get("venue", {}),
                    game_type="POST" if event.get("season", {}).get("type") == 3 else "REG",
                    source_digest=digest(event), is_final=status == "final", verified=True)
        if status == "final":
            hs, aws = (number(sides[s].get("score")) for s in ("home", "away"))
            if not start < now or any(x is None or not x.is_integer() or not 0 <= x <= 250 for x in (hs, aws)) or (sport == "NBA" and hs == aws):
                rejected.append({"event_id": event_id, "reason": "invalid_final_score"})
                continue
            game.update(home_score=int(hs), away_score=int(aws))
        else:
            game.update(home_score=None, away_score=None)
        observations.append(game)
        if status == "scheduled" and now < start:
            ids = {k: str(v.get("team", {}).get("id", "")) for k, v in sides.items()}
            if ids["home"] and ids["away"] and ids["home"] != ids["away"]:
                for quote in comp.get("odds", []):
                    quotes.extend(_quote_lines(quote, game, ids, now.isoformat(), source))
    return observations, quotes, rejected


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "DamesPicks-game-research/1.0 (free public scoreboard)", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=18) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize scoreboard response")
    return json.loads(raw)


def refresh(root=ROOT, now=None, fetch=get):
    root = Path(root)
    fixed_clock = now is not None
    now = stamp(now) or dt.datetime.now(UTC)
    old = read(root / PATH, {"schema": "DAMES_GAME_OBSERVATIONS_V1", "games": {}, "quotes": [], "requests": {}})
    if old.get("schema") != "DAMES_GAME_OBSERVATIONS_V1":
        raise ValueError("Unrecognized full-game observation state")
    fixtures = schedules(root, now)
    today = now.astimezone(ET).date()
    due = set()
    for g in fixtures:
        day = stamp(g["start"]).astimezone(ET).date()
        if today - dt.timedelta(days=1) <= day <= today + dt.timedelta(days=2):
            due.add((g["sport"], day.isoformat()))
    # Older unresolved frozen games receive priority for recovery, bounded to
    # 14 days so this never becomes an unbounded historic polling loop.
    ledger = read(root / "data/game_predictions/evidence.json", {})
    unresolved = {(e.get("forecast", {}).get("sport"), str(e.get("forecast", {}).get("game_id")))
                  for e in ledger.get("entries", {}).values() if not e.get("final_original")}
    for g in fixtures:
        day = stamp(g["start"]).astimezone(ET).date()
        current = old.get("games", {}).get(g["sport"] + ":" + g["game_id"], {})
        if today - dt.timedelta(days=14) <= day < today - dt.timedelta(days=1) and (g["sport"], g["game_id"]) in unresolved and current.get("status") != "final":
            due.add((g["sport"], day.isoformat()))
    requests = dict(old.get("requests", {}))
    tasks = []
    normal = sorted((x for x in due if dt.date.fromisoformat(x[1]) >= today - dt.timedelta(days=1)), key=lambda x: (x[1], x[0]))
    recovery = sorted((x for x in due if x not in normal), key=lambda x: (x[1], x[0]))[:4]
    for sport, day in normal + recovery:
        key = sport + ":" + day
        last = stamp(requests.get(key, {}).get("at"))
        # Repeated publication attempts reuse the same receipt, never refresh
        # its observation time or issue another provider request.
        if last and dt.timedelta(0) <= now - last < dt.timedelta(minutes=20):
            continue
        tasks.append((sport, day, BASE + SPORT_PATHS[sport] + "/scoreboard?dates=" + day.replace("-", "") + "&limit=100"))
    recent_requests = sum(1 for r in requests.values() if stamp(r.get("at")) and
                          dt.timedelta(0) <= now - stamp(r["at"]) < dt.timedelta(minutes=20))
    tasks = tasks[:max(0, MAX_REQUESTS - recent_requests)]
    errors, rejected, observations, quotes = [], [], [], []

    def obtain(task):
        sport, day, url = task
        try:
            response = fetch(url)
            received = now if fixed_clock else dt.datetime.now(UTC)
            games, found, bad = parse_scoreboard(response, sport, fixtures, received, url)
            return sport, day, games, found, bad, None, received
        except (OSError, ValueError, TypeError, KeyError) as error:
            return sport, day, [], [], [], type(error).__name__ + ": " + str(error)[:160], now if fixed_clock else dt.datetime.now(UTC)

    with ThreadPoolExecutor(max_workers=3) as pool:
        for sport, day, games, found, bad, error, received in pool.map(obtain, tasks):
            key = sport + ":" + day
            requests[key] = {"at": received.isoformat(), "status": "error" if error else "observed", "games": len(games), "quotes": len(found)}
            if error:
                requests[key]["error"] = error
            observations.extend(games)
            quotes.extend(found)
            rejected.extend(bad)
    errors = [{"sport": sport, "date": day, "error": requests[sport + ":" + day].get("error", "Previous collection failed")}
              for sport, day in sorted(due) if requests.get(sport + ":" + day, {}).get("status") == "error"]
    games = dict(old.get("games", {}))
    for game in observations:
        games[game["sport"] + ":" + game["game_id"]] = game
    retained = [q for q in old.get("quotes", []) if stamp(q.get("observed_at")) and dt.timedelta(0) <= now - stamp(q["observed_at"]) <= dt.timedelta(days=14)]
    # Exact receipt digests keep repeat execution idempotent.
    combined = {digest(q): q for q in retained + quotes}
    generated = now if fixed_clock else dt.datetime.now(UTC)
    report = {"schema": "DAMES_GAME_OBSERVATIONS_V1", "generated": generated.isoformat(), "games": games,
              "quotes": sorted(combined.values(), key=lambda q: (q["observed_at"], q["sport"], q["game_id"], q["market"])),
              "requests": requests, "errors": errors, "rejected": rejected[:80], "request_count": len(tasks),
              "paid_requests": 0, "source": "ESPN public scoreboard / DraftKings displayed full-game prices"}
    save(root / PATH, report)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    report = refresh(args.root)
    print(json.dumps({k: report[k] for k in ("generated", "request_count", "paid_requests", "errors")}))


if __name__ == "__main__":
    main()
