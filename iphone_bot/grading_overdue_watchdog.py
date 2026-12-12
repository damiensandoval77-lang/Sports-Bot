"""Independent source-verified NBA grading overdue watchdog.

Never asserts a game finished solely due to elapsed time; it flags overdue
final verification and settlement for investigation. Never grades forecasts.
"""
import datetime as dt
import json
import sys
from collections import Counter, defaultdict
from iphone_bot.reconcile_grading_production import observed_final
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"docs/grading_overdue_health.json"
ET=ZoneInfo("America/New_York")
MAX_DELAY=dt.timedelta(hours=4)

def timestamp(value):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.astimezone(dt.timezone.utc) if t.tzinfo else None
    except (TypeError,ValueError,OverflowError):
        return None

def identity(row):
    return tuple(str(row.get(k) or "") for k in ("player_id","team","game","start","stat"))

def event_key(row):
    start=timestamp(row.get("start"))
    return (row.get("game"),start) if row.get("game") and start else None

def event_day(key):
    return key[1].astimezone(ET).date().isoformat()

def verified_schedule(schedule):
    games=schedule.get("games")
    if not isinstance(games,list):
        return False
    if schedule.get("status")=="THIRD_PARTY_NBA_SCHEDULE_ONLY":
        return schedule.get("coverage_complete") is True
    if not (schedule.get("status")=="VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"
            and schedule.get("season")=="2026-27"
            and schedule.get("coverage")=="PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY"
            and schedule.get("total_games")==len(games)
            and 1200<=len(games)<=1231):
        return False
    # The producer starts with 1,200 fixtures and publishes the remaining
    # regular-season fixtures as assigned. The feed can include the Cup final.
    # Validate the supplied season and unique events, not the opening-day count.
    keys=[event_key(g) if isinstance(g,dict) else None for g in games]
    if None in keys or len(set(keys))!=len(games):
        return False
    ids=[g.get("id") for g in games]
    if any(not x for x in ids) or len(set(ids))!=len(games):
        return False
    counts=Counter(event_day(k) for k in keys)
    return (schedule.get("teams")==30 and dict(counts)==schedule.get("daily_counts")
            and min(counts)==schedule.get("first_day") and max(counts)==schedule.get("last_day")
            and all(event_day(k)==g.get("date_eastern") for k,g in zip(keys,games)))

def assess(schedule,archive,ledger,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    baseline=verified_schedule(schedule)
    if not baseline:
        return {"status":"OVERDUE_MONITOR_SOURCE_ERROR","checked_at":now.isoformat(),
                "errors":["VERIFIED_ROLLING_OR_SEASON_SCHEDULE_REQUIRED"],"games":[]}
    if archive.get("status")!="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE" or not isinstance(archive.get("predictions"),list):
        return {"status":"OVERDUE_MONITOR_SOURCE_ERROR","checked_at":now.isoformat(),
                "errors":["PREGAME_AI_ARCHIVE_UNAVAILABLE"],"games":[]}
    if not isinstance(ledger.get("records"),list):
        return {"status":"OVERDUE_MONITOR_SOURCE_ERROR","checked_at":now.isoformat(),
                "errors":["FORECAST_GRADE_LEDGER_UNAVAILABLE"],"games":[]}
    final_signatures=defaultdict(set)
    for x in ledger["records"]:
        if isinstance(x,dict) and observed_final(x):
            final_signatures[identity(x)].add((x["status"],x.get("actual")))

    scheduled={}
    by_matchup_day=defaultdict(set)
    for g in schedule["games"]:
        k=event_key(g) if isinstance(g,dict) else None
        if k is None or event_day(k)!=g.get("date_eastern"):
            continue
        scheduled[k]=g
        by_matchup_day[(k[0],event_day(k))].add(k)

    forecasts=defaultdict(dict)
    conflict_keys=set()
    unmatched=0
    for p in archive["predictions"]:
        if (not isinstance(p,dict) or p.get("is_pregame_prediction") is not True
            or p.get("line") is not None or p.get("stat") not in ("PTS","REB","AST","PRA")
            or not p.get("player_id") or not p.get("team")):
            continue
        k=event_key(p);captured=timestamp(p.get("captured_at"))
        if not k or not captured or not captured<k[1] or k[1]>now-MAX_DELAY:
            continue
        candidates=[event for event in by_matchup_day[(k[0],event_day(k))]
                    if abs((event[1]-k[1]).total_seconds())<=1800]
        if len(candidates)!=1:
            # The rolling input is intentionally incomplete. The persistent
            # season source, however, must explain every archived prediction.
            if schedule["status"]!="THIRD_PARTY_NBA_SCHEDULE_ONLY":
                unmatched+=1
            continue
        event=candidates[0]
        if event[1]>now-MAX_DELAY:
            continue
        ik=identity(p)
        old=forecasts[event].setdefault(ik,p)
        if old!=p:
            conflict_keys.add(ik)

    scoped=[k for k in scheduled if k[1]<=now-MAX_DELAY and
            (k in forecasts or now-k[1]<=dt.timedelta(days=2))]
    report={"status":"NO_OVERDUE_PENDING","checked_at":now.isoformat(),
            "threshold_minutes":int(MAX_DELAY.total_seconds()/60),"games":[],"issues":[],
            "schedule_source":schedule["status"],"note":"Each meeting is scoped by schedule and start time. Only a trusted final player row settles an archived forecast."}
    if unmatched:
        report["issues"].append(f"{unmatched} ARCHIVED_FORECASTS_WITHOUT_UNIQUE_SCHEDULE_MATCH")
    for k in sorted(scoped,key=lambda v:(v[1],v[0])):
        g=scheduled[k];selected=forecasts[k]
        ambiguous=sum(ik in conflict_keys or len(final_signatures[ik])>1 for ik in selected)
        unresolved=sum(ik in conflict_keys or len(final_signatures[ik])!=1 for ik in selected)
        if not selected:
            report["issues"].append(k[0]+" "+g["start"]+": NO_SAVED_PREGAME_AI_FORECASTS")
        if unresolved:
            report["issues"].append(k[0]+" "+g["start"]+f": {unresolved} FORECASTS_OVERDUE_FINAL_VERIFICATION")
        report["games"].append({"game":k[0],"start":g["start"],"event_id":g.get("id"),
             "eligible_saved_forecasts":len(selected),"settled_verified":len(selected)-unresolved,
             "overdue_unresolved":unresolved,"conflicting_records":ambiguous,
             "status":"OVERDUE_UNGRADED" if unresolved else ("SETTLED" if selected else "NO_SAVED_PREGAME_AI_FORECASTS")})
    report["totals"]={
        "scanned_game_count":len(report["games"]),
        "overdue_game_count":sum(x["overdue_unresolved"]>0 for x in report["games"]),
        "overdue_forecasts":sum(x["overdue_unresolved"] for x in report["games"])+unmatched,
        "unmatched_archived_forecasts":unmatched,
        "settled_forecasts":sum(x["settled_verified"] for x in report["games"])}
    if report["issues"]:
        report["status"]="OVERDUE_UNGRADED"
    return report

def main():
    try:
        data=[json.loads((ROOT/name).read_text()) for name in
            ("docs/nba_season_schedule_2026_27.json",
             "docs/ai_no_line_pregame_archive.json",
             "docs/ai_forecast_actual_ledger.json")]
        result=assess(*data)
    except (OSError,ValueError,TypeError) as exc:
        result={"status":"OVERDUE_MONITOR_SOURCE_ERROR",
                "checked_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                "errors":[type(exc).__name__],"games":[]}
    OUT.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    print("NBA GRADING FINAL-VERIFICATION SLA",json.dumps(result))
    return 0 if result["status"]=="NO_OVERDUE_PENDING" else 1

if __name__=="__main__":sys.exit(main())