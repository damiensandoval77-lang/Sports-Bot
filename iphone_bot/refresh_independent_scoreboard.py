#!/usr/bin/env python3
"""Independent, public NBA scoreboard snapshot; no paid API or Replit required.

Snapshots are labeled as schedule/score observations, never sportsbook lines.
On an upstream failure we retain the last good snapshot rather than replacing
it with an empty one falsely marked fresh.
"""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from iphone_bot.fetch_nba_schedule import collect, read_schedule, nba_season_schedule, parse_nba_game, request_json
from iphone_bot.official_game_id_index import update_index

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/nba_scoreboard_independent.json"
EASTERN = ZoneInfo("America/New_York")
NBA_LIVE_URLS = (
    "https://nba-prod-us-east-1-mediaops-stats.s3.amazonaws.com/NBA/liveData/scoreboard/todaysScoreboard_00.json",
    "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json",
)

def observation_day(previous, now):
    """Finish a verified in-progress Eastern slate before starting the new one."""
    today = now.astimezone(EASTERN).date()
    yesterday = today - dt.timedelta(days=1)
    if not isinstance(previous, dict) or previous.get("status") not in {
        "OBSERVED_NBA_LIVE_SCOREBOARD", "OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES",
        "OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES", "PARTIAL_NBA_PLAYER_BOXSCORES",
    }:
        return today
    for game in previous.get("games") or ():
        if not isinstance(game, dict) or game.get("game_state", game.get("state")) != "in":
            continue
        if not game.get("id") or not game.get("game"):
            continue
        if any(type(game.get(side)) is not int or game[side] < 0 for side in ("away_score", "home_score")):
            continue
        try:
            start = dt.datetime.fromisoformat(str(game.get("start") or game["game_start"]).replace("Z", "+00:00"))
            observed_at = dt.datetime.fromisoformat(str(game.get("observed_at") or
                previous.get("generated_at") or previous["captured_at"]).replace("Z", "+00:00"))
            if (start.tzinfo is not None and observed_at.tzinfo is not None
                    and start.astimezone(EASTERN).date() == yesterday
                    and start <= observed_at <= now
                    and now - start <= dt.timedelta(hours=5)
                    and now - observed_at <= dt.timedelta(minutes=25)):
                return yesterday
        except (KeyError, TypeError, ValueError):
            continue
    return today


def lagging_start(raw, parsed, now):
    """A scheduled start can trigger a lookup. Only an official box proves play."""
    tip = dt.datetime.fromisoformat(parsed["start"])
    return (dt.timedelta(minutes=5) <= now-tip <= dt.timedelta(hours=6)
            and (parsed["game_state"] == "pre" or
                 (parsed["game_state"] == "in" and parsed.get("period") == 1
                  and raw.get("gameClock") in ("PT12M000.00S", "PT12M00.00S", "PT12M00S")
                  and parsed.get("home_score") == parsed.get("away_score") == 0)))


def recover_delayed_score(raw, parsed, fetch, now):
    from iphone_bot.refresh_nba_player_boxscores import collect_game_boxscore
    if not lagging_start(raw, parsed, now):
        return parsed
    box, _ = collect_game_boxscore(raw, parsed, fetch, now)
    if not box or box["home_score"] is None or box["away_score"] is None:
        return parsed
    return dict(parsed, game_state=box["state"], period=box["period"],
                home_score=box["home_score"], away_score=box["away_score"],
                source_url=box["source_url"], observed_at=box["observed_at"],
                clock=box["clock"], shortDetail=box["shortDetail"])


def nba_live_scoreboard(days, requester=request_json, validate_rows=None, allow_partial=False, check_boxes_at=None):
    """Fetch live NBA scoreboard via CDN or original mediaops S3 source."""
    failures = []
    partial = None
    partial_score_count = 0
    for url in NBA_LIVE_URLS:
        try:
            result = requester(url)
            scoreboard = result["scoreboard"]
            raw = scoreboard["games"]
            if not isinstance(raw, list):
                raise ValueError("NBA live games missing")
            rows = []
            seen = set()
            late = []
            for game in raw:
                parsed = parse_nba_game(game, set(days))
                if parsed is not None and parsed["id"] not in seen:
                    seen.add(parsed["id"])
                    if check_boxes_at and lagging_start(game, parsed, check_boxes_at):
                        late.append((len(rows), game, parsed))
                    rows.append(parsed)
            if late:
                if len(late) > 15:
                    raise ValueError("Too many delayed fixtures")
                with ThreadPoolExecutor(max_workers=min(5, len(late))) as pool:
                    checks = [(idx, pool.submit(recover_delayed_score, game, parsed, requester,
                                                check_boxes_at)) for idx, game, parsed in late]
                    for idx, future in checks:
                        rows[idx] = future.result()
            candidate = {"events": sorted(rows, key=lambda g:g["start"]),
                         "source": "NBA official liveData scoreboard via "+
                                   ("mediaops S3" if "s3.amazonaws.com" in url else "NBA CDN"),
                         "rejected": len(raw)-len(rows)}
            if validate_rows is not None and not validate_rows(rows):
                # Keep only this newly fetched official payload, never cached rows.
                verified_partial = (salvage_current_scores(
                    {"games": rows}, days, None, dt.datetime.now(dt.timezone.utc)) if allow_partial else None)
                if verified_partial:
                    score_count = sum(g.get("home_score") is not None and g.get("away_score") is not None
                                      for g in verified_partial["games"])
                    if score_count > partial_score_count:
                        partial, partial_score_count = candidate, score_count
                raise ValueError("Incomplete or stale live scoreboard; try next endpoint")
            return {"events": sorted(rows, key=lambda g:g["start"]),
                    "source": "NBA official liveData scoreboard via "+
                              ("mediaops S3" if "s3.amazonaws.com" in url else "NBA CDN"),
                    "rejected": len(raw)-len(rows)}
        except (OSError, ValueError, TypeError, KeyError, RuntimeError, TimeoutError) as e:
            failures.append(type(e).__name__)
    if partial is not None:
        return partial
    raise RuntimeError("All NBA live scoreboard endpoints failed: "+", ".join(failures))


def expected_matchups(schedule, days):
    """Only trust an explicitly complete schedule for the same requested dates."""
    if not isinstance(schedule, dict) or schedule.get("coverage_complete") is not True:
        return set()
    requested = {d.isoformat() for d in days}
    covered_dates = set(schedule.get("dates_eastern") or [])
    if not requested.issubset(covered_dates):
        return set()
    return {(str(g.get("date_eastern")), str(g.get("game", "")).strip().casefold())
            for g in schedule.get("games", [])
            if g.get("date_eastern") in requested and g.get("game")}

def started_games_missing_scores(rows, schedule, days, now, grace_minutes=10):
    """Do not treat an all-pregame schedule as live after verified tipoff.

    The fixture start is only a signal to re-query an independent source,
    never permission to invent a score or assume play is underway.
    """
    if not isinstance(schedule,dict) or schedule.get("coverage_complete") is not True:
        return False
    requested={d.isoformat() for d in days}
    if not requested.issubset(set(schedule.get("dates_eastern") or [])):
        return False
    observed={(g.get("date_eastern"),g.get("game")):g
              for g in rows if isinstance(g,dict)}
    for game in schedule.get("games",[]):
        if not isinstance(game,dict) or game.get("date_eastern") not in requested:
            continue
        try:
            tip=dt.datetime.fromisoformat(str(game["start"]).replace("Z","+00:00"))
            if tip.tzinfo is None or now < tip.astimezone(dt.timezone.utc)+dt.timedelta(minutes=grace_minutes):
                continue
        except (KeyError,ValueError,TypeError):
            continue
        observed_game=observed.get((game.get("date_eastern"),game.get("game")),{})
        if (observed_game.get("game_state")=="pre" or
            observed_game.get("home_score") is None or
            observed_game.get("away_score") is None):
            return True
    return False

def salvage_current_scores(report, days, schedule, now):
    """Preserve fresh valid peers, never restamp old scores after a partial outage.

    A missing/delayed fixture remains absent or explicitly unknown. The error
    marker keeps the workflow/recovery unhealthy while peers stay observable.
    """
    if not isinstance(report, dict) or len(days) != len(set(days)):
        return None
    rows = report.get("games")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        return None
    keys = [(r.get("date_eastern"), r.get("game")) for r in rows]
    ids = [r.get("id") for r in rows]
    if len(set(keys)) != len(keys) or len(set(ids)) != len(ids):
        return None
    dates = {d.isoformat() for d in days}
    clean = []
    valid_scores = 0
    for raw in rows:
        if not isinstance(raw, dict) or raw.get("date_eastern") not in dates:
            return None
        row = dict(raw)
        scores = [row.get("away_score"), row.get("home_score")]
        valid = (row.get("game_state") in ("in", "post") and
                 all(isinstance(v, (int, float)) and not isinstance(v, bool)
                     and 0 <= v <= 300 and v == int(v) for v in scores))
        if valid:
            valid_scores += 1
        else:
            row["away_score"] = row["home_score"] = None
            if row.get("game_state") != "pre" or started_games_missing_scores(
                    [row], {**(schedule or {}), "games": [g for g in (schedule or {}).get("games", [])
                            if (g.get("date_eastern"), g.get("game")) == (row.get("date_eastern"), row.get("game"))]},
                    days, now):
                row["game_state"] = "unknown"
        clean.append(row)
    if not valid_scores:
        return None
    return {"generated_at": now.isoformat(),
            "status": ("OBSERVED_NBA_LIVE_SCOREBOARD" if report.get("status")=="OBSERVED_NBA_LIVE_SCOREBOARD"
                       else "OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES"),
            "source": report.get("source", "ESPN public scoreboard") + " (partial current observations)",
            "is_live_score_source": True, "dates_eastern": sorted(dates),
            "total_games": len(clean), "games": clean,
            "source_records_rejected": report.get("source_records_rejected", 0),
            "is_sportsbook_feed": False, "is_prizepicks_feed": False,
            "error": "PARTIAL_CURRENT_SCOREBOARD", "coverage_complete": False}

def snapshot(days, reader=read_schedule, now=None, previous=None, schedule=None, fallback=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    dates = [d.isoformat() for d in days]
    primary_report = None
    fallback_report = None
    try:
        try:
            report = collect(days, reader=reader)
            primary_report = report
            rows = report.get("games", [])
            expected = expected_matchups(schedule, days)
            primary_matchups={(str(g.get("date_eastern")),str(g.get("game","")).strip().casefold())
                              for g in rows if g.get("game")}
            if expected and not expected.issubset(primary_matchups):
                # ESPN returned HTTP 200, but dropped one or more verified
                # NBA fixtures; do not let that masquerade as full coverage.
                raise ValueError("Incomplete ESPN slate; invoke independent NBA fallback")
            if started_games_missing_scores(rows,schedule,days,now):
                raise ValueError("ESPN returned stale pretip schedule after official game start")
            source = "ESPN public scoreboard (not sportsbook or player prop data)"
            status = "OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES"
        except (OSError, TimeoutError, RuntimeError, ValueError, KeyError, TypeError) as primary_error:
            if fallback is None:
                raise
            backup = fallback(days)
            if not isinstance(backup, dict) or not isinstance(backup.get("events"), list):
                raise ValueError("Malformed independent NBA schedule fallback")
            rows = backup["events"]
            report = {"source_records_rejected": backup.get("rejected", 0)}
            source = backup.get("source") or "NBA public CDN season schedule"
            status = ("OBSERVED_NBA_LIVE_SCOREBOARD" if source.startswith("NBA official liveData")
                      else "NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE")
            if status == "OBSERVED_NBA_LIVE_SCOREBOARD":
                fallback_report = {**report, "games": rows, "source": source, "status": status}
        if not isinstance(rows, list):
            raise ValueError("Scoreboard games must be a list")
        if started_games_missing_scores(rows,schedule,days,now):
            raise ValueError("No live scoreboard scores after scheduled tipoff on any validated source")
        expected = expected_matchups(schedule, days)
        observed = {(str(g.get("date_eastern")), str(g.get("game", "")).strip().casefold())
                    for g in rows if g.get("game")}
        if expected and not expected.issubset(observed):
            raise ValueError("Incomplete scoreboard response relative to verified scheduled slate")
        if len(dates) != len(set(dates)):
            raise ValueError("Duplicate requested dates")
        if len({str(g.get("id")) for g in rows}) != len(rows):
            raise ValueError("Duplicate game identifiers")
        return {
            "generated_at": now.isoformat(),
            "status": status,
            "source": source,
            "is_live_score_source": status in ("OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES","OBSERVED_NBA_LIVE_SCOREBOARD"),
            "dates_eastern": dates,
            "total_games": len(rows),
            "games": rows,
            "source_records_rejected": report.get("source_records_rejected", 0),
            "is_sportsbook_feed": False,
            "is_prizepicks_feed": False,
            "error": None,
        }
    except (OSError, TimeoutError, RuntimeError, ValueError, KeyError, TypeError) as e:
        candidates = [salvage_current_scores(r, days, schedule, now)
                      for r in (fallback_report, primary_report)]
        partial = max((r for r in candidates if r is not None),
                      key=lambda r: sum(g.get("home_score") is not None and g.get("away_score") is not None
                                        for g in r["games"]), default=None)
        if partial is not None:
            return partial
        # A stale snapshot remains stale; do not update its generated_at field.
        old = dict(previous or {})
        if old.get("games") and old.get("generated_at"):
            old["status"] = "STALE_UPSTREAM_ERROR"
            old["last_attempt_at"] = now.isoformat()
            old["error"] = type(e).__name__
            return old
        return {
            "generated_at": None,
            "last_attempt_at": now.isoformat(),
            "status": "UNAVAILABLE_UPSTREAM_ERROR",
            "source": "ESPN public scoreboard (not sportsbook)",
            "dates_eastern": dates,
            "total_games": 0,
            "games": [],
            "error": type(e).__name__,
            "is_sportsbook_feed": False,
            "is_prizepicks_feed": False,
        }

def supplement_partial_scoreboard(report, tracker, now):
    """Complete only missing scores with newer, exact official boxscore receipts.

    Preserve original scoreboard clock and error: the scoreboard source itself
    is still partial. Each supplemental score retains its own source and clock.
    """
    if (not isinstance(report, dict) or not isinstance(tracker, dict)
            or report.get("status") != "OBSERVED_NBA_LIVE_SCOREBOARD"
            or report.get("error") != "PARTIAL_CURRENT_SCOREBOARD"
            or tracker.get("status") not in ("OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES",
                                              "PARTIAL_NBA_PLAYER_BOXSCORES")
            or report.get("dates_eastern") != [tracker.get("date_eastern")]
            or not isinstance(report.get("games"), list)
            or not isinstance(tracker.get("games"), list)):
        return report
    from iphone_bot.refresh_nba_player_boxscores import BOX_BASES, boxscore_time
    def stamp(value):
        try:
            result = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return result if result.tzinfo else None
        except (TypeError, ValueError):
            return None
    generated = stamp(report.get("generated_at"))
    captured = stamp(tracker.get("captured_at"))
    if not (generated and captured and generated <= captured <= now
            and now-captured <= dt.timedelta(minutes=5)):
        return report
    by_id = {}
    too_many = set()
    for box in tracker["games"]:
        if not isinstance(box, dict):
            continue
        gid = str(box.get("id", ""))
        if gid in by_id:
            too_many.add(gid)
        by_id[gid] = box
    rows, supplemented = [], 0
    for original in report["games"]:
        rows.append(original)
        if not isinstance(original, dict):
            continue
        gid = original.get("id")
        if (not isinstance(gid, str) or not gid.isascii() or not gid.isdigit()
                or len(gid) != 10 or gid in too_many
                or sum(isinstance(r,dict) and r.get("id")==gid for r in report["games"]) != 1
                or original.get("game_state") not in ("unknown", "pre", "in")
                or all(original.get(k) is not None for k in ("home_score","away_score"))):
            continue
        box = by_id.get(gid, {})
        tip, seen = stamp(original.get("start")), stamp(box.get("observed_at"))
        previous = stamp(original.get("observed_at")) if original.get("observed_at") else generated
        if not (tip and seen and previous and tip <= seen <= captured and previous < seen
                and now-seen <= dt.timedelta(minutes=5)
                and tip.astimezone(EASTERN).date().isoformat() == tracker["date_eastern"]
                and original.get("date_eastern") == tracker["date_eastern"]
                and box.get("game") == original.get("game")
                and stamp(box.get("game_start")) == tip
                and box.get("source_url") in [base+gid+".json" for base in BOX_BASES]):
            continue
        scores = {k: box.get(k) for k in ("home_score","away_score")}
        if any(type(v) is not int or not 0 <= v <= 300
               or original.get(k) not in (None,v) for k,v in scores.items()):
            continue
        if box.get("state") not in ("in","post"):
            continue
        try:
            boxscore_time({"gameTimeUTC": box["game_start"],
                "gameStatus": 2 if box["state"]=="in" else 3,
                "period":box.get("period"),"gameClock":box.get("clock")},
                {"start":original["start"],"game_state":original["game_state"]})
        except (KeyError,ValueError,TypeError):
            continue
        rows[-1] = dict(original, **scores, game_state=box["state"],
            period=box["period"],clock=box["clock"],shortDetail=box.get("shortDetail"),
            observed_at=box["observed_at"],source_url=box["source_url"],
            scoreboard_supplement="EXACT_OFFICIAL_PLAYER_BOXSCORE")
        supplemented += 1
    return (dict(report,games=rows,supplemented_score_count=supplemented)
            if supplemented else report)


def main():
    now=dt.datetime.now(dt.timezone.utc)
    previous = None
    if OUTPUT.exists():
        try:
            previous=json.loads(OUTPUT.read_text())
        except (OSError,ValueError):
            pass
    days=[observation_day(previous, now)]
    baseline = None
    baseline_path = ROOT / "docs/nba_schedule.json"
    if baseline_path.exists():
        try:
            baseline = json.loads(baseline_path.read_text())
        except (OSError, ValueError):
            pass
    def alternative(dates):
        expected = expected_matchups(baseline, dates)
        try:
            def valid_live_rows(rows):
                actual={(str(g.get("date_eastern")),str(g.get("game","")).strip().casefold())
                        for g in rows}
                return ((not expected or expected.issubset(actual)) and
                        not started_games_missing_scores(rows,baseline,dates,
                                                         dt.datetime.now(dt.timezone.utc)))
            observed = nba_live_scoreboard(dates, validate_rows=valid_live_rows, allow_partial=True,
                                           check_boxes_at=dt.datetime.now(dt.timezone.utc))
            actual = {(str(g.get("date_eastern")), str(g.get("game", "")).strip().casefold())
                      for g in observed["events"]}
            # NBA liveData can still carry yesterday's games before its date rollover.
            # Do not report an empty/previous-day result as today's live scoreboard.
            if (not expected or expected.issubset(actual) or
                salvage_current_scores({"games":observed["events"]}, dates, baseline, dt.datetime.now(dt.timezone.utc))):
                return observed
        except RuntimeError:
            pass
        try:
            season=nba_season_schedule(dates)
            season_matchups={(str(g.get("date_eastern")),str(g.get("game","")).strip().casefold())
                             for g in season.get("events",[]) if g.get("game")}
            if expected and not expected.issubset(season_matchups):
                raise RuntimeError("NBA season schedule omitted officially verified game")
            return season
        except (RuntimeError,ValueError):
            # Last resort: a separately validated existing dated schedule.
            # This is useful for matchup tabs but never a fresh LIVE scoreboard.
            if expected and baseline and baseline.get("coverage_complete") is True:
                rows = [dict(g) for g in baseline.get("games", [])
                        if g.get("date_eastern") in {d.isoformat() for d in dates}]
                for row in rows:
                    row["away_score"] = None
                    row["home_score"] = None
                    if row.get("game_state") == "in":
                        row["game_state"] = "unknown"
                return {"events": rows,
                        "source": "Previously verified NBA schedule cache (NOT live scores)",
                        "rejected": 0}
            raise
    result=snapshot(days,now=now,previous=previous,schedule=baseline,fallback=alternative)
    try:
        tracker=json.loads((ROOT / "docs/nba_player_tracking_independent.json").read_text())
        result=supplement_partial_scoreboard(result,tracker,dt.datetime.now(dt.timezone.utc))
    except (OSError,ValueError):
        pass
    OUTPUT.write_text(json.dumps(result,indent=2)+"\n")
    # Game IDs come only from observed official NBA liveData, not ESPN IDs or
    # third-party schedule guesses. Preserve them across daily rollover.
    known=update_index(ROOT/"docs/official_nba_game_ids.json",result)
    print("Saved verified official NBA game IDs:",known)
    print(json.dumps({"status":result["status"],"total_games":result["total_games"],
                      "generated_at":result["generated_at"],"error":result.get("error")}))
    if result.get("error") or result["status"] not in ("OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES", "OBSERVED_NBA_LIVE_SCOREBOARD", "NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE"):
        raise SystemExit(1)

if __name__=="__main__":
    main()
