"""No-network preflight for the scheduled free NBA PrizePicks collector."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from iphone_bot.prizepicks_provenance import NATIVE

ET = ZoneInfo("America/New_York")
WINDOW = timedelta(hours=6)
DENIAL_HOLD = timedelta(hours=6)
SCHEMAS = ("THIRD_PARTY_NBA_SCHEDULE_ONLY", "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE")
FILES = ("nba_schedule.json", "nba_season_schedule_2026_27.json", "prizepicks_refresh_health.json")


def stamp(value):
    if not isinstance(value, str):
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t.astimezone(timezone.utc) if t.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def games(document, dates):
    values = {}
    ordered_names = set()
    for row in document["games"]:
        if row.get("date_eastern") not in dates:
            continue
        start = stamp(row.get("start"))
        label, away, home, event_id = [row.get(k) for k in
                                       ("game", "away_abbreviation", "home_abbreviation", "id")]
        day = row.get("date_eastern")
        if (not start or start.astimezone(ET).date().isoformat() != day
                or not all(isinstance(x, str) and x for x in (label, away, home, event_id)) or away == home
                or event_id in values or (label, start) in ordered_names):
            raise ValueError("AMBIGUOUS_FIXTURES")
        values[event_id] = (start, label, away, home)
        ordered_names.add((label, start))
    return values


def decide(schedule, season, health, clock):
    def result(reason, eligible=False, **extra):
        return {"request_allowed": eligible, "reason": reason, "checked_at": clock.isoformat(),
                "provider_requests_made_by_gate": 0, "paid_fallback": False, **extra}
    active, baseline = stamp(schedule.get("generated_at")), stamp(season.get("generated_at"))
    dates = {clock.astimezone(ET).date().isoformat(),
             (clock+WINDOW).astimezone(ET).date().isoformat()}
    if (schedule.get("status") != SCHEMAS[0] or schedule.get("coverage_complete") is not True
            or not dates.issubset(set(schedule.get("dates_eastern") or []))
            or not active or not clock-timedelta(hours=24) <= active <= clock
            or season.get("status") != SCHEMAS[1] or not baseline or baseline > clock
            or not isinstance(schedule.get("games"), list) or not isinstance(season.get("games"), list)
            or schedule.get("total_games") != len(schedule["games"])
            or season.get("total_games") != len(season["games"])):
        return result("VERIFIED_SCHEDULE_CACHE_UNAVAILABLE")
    try:
        actual, expected = games(schedule, dates), games(season, dates)
    except (ValueError, TypeError, AttributeError):
        return result("AMBIGUOUS_FIXTURES")
    if actual != expected:
        return result("CURRENT_AND_SEASON_SCHEDULE_DISAGREE")
    active_ids = {r["id"] for r in schedule["games"] if r.get("game_state") == "pre"}
    eligible = [start for sid, (start, _, _, _) in actual.items() if sid in active_ids and clock < start <= clock+WINDOW]
    if not eligible:
        return result("NO_VERIFIED_GAME_IN_NEXT_SIX_HOURS", games_in_window=0)
    context = {"games_in_window": len(eligible), "next_tip_utc": min(eligible).isoformat()}
    if health is not None:
        if not isinstance(health, dict) or health.get("source") != NATIVE:
            return result("UNRECOGNIZED_NATIVE_HEALTH_RECEIPT", **context)
        checked = stamp(health.get("checked_at"))
        if not checked or checked > clock:
            return result("INVALID_NATIVE_HEALTH_TIMESTAMP", **context)
        if health.get("http_status") in (401, 403) and health.get("status") == "NATIVE_REFRESH_FAILED_PRIOR_SNAPSHOT_PRESERVED":
            resume = checked + DENIAL_HOLD
            if clock < resume:
                return result("EXPLICIT_PROVIDER_DENIAL_COOLDOWN", **context,
                              last_denial_http_status=health["http_status"], last_denial_at=checked.isoformat(),
                              earliest_normal_retry_at=resume.isoformat())
    return result("ALLOW_ONE_EXISTING_FREE_NATIVE_REQUEST", True, **context)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("."))
    args = p.parse_args(argv)
    clock = datetime.now(timezone.utc)
    try:
        folder = args.root / "docs"
        s, b = (json.loads((folder / f).read_text()) for f in FILES[:2])
        health = folder / FILES[2]
        out = decide(s, b, json.loads(health.read_text()) if health.exists() else None, clock)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        out = {"request_allowed": False, "reason": "PREFLIGHT_INPUT_INVALID", "checked_at": clock.isoformat(),
               "provider_requests_made_by_gate": 0, "paid_fallback": False}
    print(json.dumps(out, sort_keys=True))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("request_allowed=" + str(out["request_allowed"]).lower() + "\n")


if __name__ == "__main__":
    main()
