"""Publish verified ESPN player stats for live-tracker browser fallback.

The client attempts ESPN live every 45s. This no-cost, time-stamped backup
supports browsers where ESPN direct requests fail. Never claims 45s freshness,
never stores model forecasts, and never invents player totals.
"""
import json
import math
import re
import urllib.request
from datetime import datetime,timezone,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from .capture_live_research import players,matchup,get as fetch_espn
except ImportError:
    from capture_live_research import players,matchup,get as fetch_espn

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/"docs/live_player_tracking.json"
BASE="https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ET=ZoneInfo("America/New_York")

def scoreboard_dates(now):
    """Keep the preceding NBA gameday through the overnight live window."""
    local=now.astimezone(ET)
    days=[local.date()]
    if local.hour<6:days.insert(0,local.date()-timedelta(days=1))
    return days

def capture_due(now,daily,season):
    """Bound the independent wake to verified fixture windows, without odds."""
    try:
        from iphone_bot.season_schedule_baseline import validate
        schedule=validate(season)
    except (ValueError,KeyError,TypeError):
        # An unknown calendar cannot prove there is no live game. Permit a
        # free source observation while the independent schedule recovers.
        if not isinstance(daily,dict) or daily.get("coverage_complete") is not True:return True
        dates=set(daily.get("dates_eastern") or [])
        if not {day.isoformat() for day in scoreboard_dates(now)}.issubset(dates):return True
        schedule=daily
    for game in schedule.get("games",[]):
        start=event_start({"date":game.get("start")})
        if start and -timedelta(minutes=30)<=now-start<=timedelta(hours=6):return True
    return False

def event_start(event):
    try:
        value=datetime.fromisoformat(str(event.get("date")).replace("Z","+00:00"))
        return value.astimezone(timezone.utc) if value.tzinfo else None
    except (TypeError,ValueError):
        return None

def collect_scoreboard(now,fetch):
    """A missing/foreign-date response cannot become a fresh empty slate."""
    found={}
    days=scoreboard_dates(now)
    for day in days:
        board=fetch("/scoreboard?dates="+day.strftime("%Y%m%d")+"&limit=100")
        if not isinstance(board,dict) or not isinstance(board.get("events"),list):
            raise ValueError("SCOREBOARD_EVENTS_MISSING")
        for event in board["events"]:
            if not isinstance(event,dict):raise ValueError("INVALID_SCOREBOARD_EVENT")
            start=event_start(event);ident=str(event.get("id") or "")
            if start is None or not ident.isdecimal():raise ValueError("INVALID_SCOREBOARD_IDENTITY")
            if start.astimezone(ET).date()!=day:raise ValueError("SCOREBOARD_DATE_MISMATCH")
            contests=event.get("competitions")
            if not isinstance(contests,list) or len(contests)!=1 or not matchup(contests[0].get("competitors")):
                raise ValueError("INVALID_SCOREBOARD_FIXTURE")
            if ident in found and found[ident]!=event:raise ValueError("CONFLICTING_SCOREBOARD_EVENT")
            found[ident]=event
    return {"events":list(found.values()),"dates_eastern":[day.isoformat() for day in days]}

def get(path):
    # Share JSON validation / retry behavior with immutable research capture.
    # A broken ESPN scoreboard must not overwrite the last verified snapshot.
    return fetch_espn(path)

def summary_observation(event, summary):
    """Identity, scores and clock belong to the exact summary carrying totals."""
    header=summary.get("header",{})
    comps=header.get("competitions") or []
    if len(comps)!=1:raise ValueError("DIFFERENT_EVENT")
    comp=comps[0]; ident=str(event.get("id",""))
    if str(header.get("id",""))!=ident or str(comp.get("id",""))!=ident:
        raise ValueError("DIFFERENT_EVENT")
    if comp.get("date") is not None and event_start({"date":comp["date"]})!=event_start(event):
        raise ValueError("DIFFERENT_START")
    competitors=comp.get("competitors") or []
    if len(competitors)!=2 or {c.get("homeAway") for c in competitors}!={"home","away"}:
        raise ValueError("DIFFERENT_GAME")
    status=comp.get("status") or {}; state=(status.get("type") or {}).get("state")
    if state not in ("in","post"):raise ValueError("NON_LIVE_SUMMARY")
    if event.get("status",{}).get("type",{}).get("state")=="post" and state!="post":
        raise ValueError("FINAL_STATE_REGRESSION")
    # A missing or malformed clock never inherits an older scoreboard clock.
    period=status.get("period"); display=status.get("displayClock")
    match=re.fullmatch(r"(\d{1,2}):(\d{2})(?:\.(\d+))?",display or "") if isinstance(display,str) else None
    clock=None
    if type(period) is int and 1<=period<=20 and match:
        minutes,seconds=int(match[1]),int(match[2]); clock=minutes*60+seconds
        if match[3]:clock+=float("0."+match[3])
        if seconds>=60 or clock>(720 if period<=4 else 300):clock=None
    if state=="post" and (type(period) is not int or period<4 or clock!=0):clock=None
    scores={}
    for c in competitors:
        value=c.get("score")
        try:n=float(value)
        except (ValueError,TypeError):n=float("nan")
        scores[c["homeAway"]+"_score"]=(int(n) if not isinstance(value,bool) and math.isfinite(n) and 0<=n<=300 and n.is_integer() else None)
    return {"state":state,"period":period if clock is not None else None,
            "displayClock":display if clock is not None else None,"clock":clock,
            "shortDetail":status.get("type",{}).get("shortDetail"),**scores,
            "source_url":BASE+"/summary?event="+ident,
            "source_label":"ESPN exact verified game summary (server fallback)"}


def build(now,scoreboard,summaries,previous=None):
    data={"status":"OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK",
          "captured_at":now.isoformat(),
          "date_eastern":now.astimezone(ET).date().isoformat(),
          "source":"ESPN game scoreboard + exact verified game summary",
          "games":[],"errors":[],"player_totals_are_observations":True,
          "not_live_sportsbook_odds":True,"not_ai_predictions":True}
    for event in scoreboard.get("events",[]):
        state=event.get("status",{}).get("type",{}).get("state")
        if state not in ("in","post"):continue
        event_id=str(event.get("id",""))
        if not event_id.isdecimal():continue
        comp=event.get("competitions",[])
        expected=matchup(comp[0].get("competitors",[])) if comp else None
        summary=summaries.get(event_id)
        if not expected or not summary:
            data["errors"].append({"event_id":event_id,"reason":"MISSING_SOURCE"})
            continue
        headers=summary.get("header",{}).get("competitions",[])
        if not headers or matchup(headers[0].get("competitors",[]))!=expected:
            data["errors"].append({"event_id":event_id,"reason":"DIFFERENT_GAME"})
            continue
        try:
            observation=summary_observation(event,summary)
        except (ValueError,TypeError,KeyError,AttributeError) as error:
            data["errors"].append({"event_id":event_id,"reason":str(error)})
            continue
        rows=players(summary)
        if not rows:
            data["errors"].append({"event_id":event_id,"reason":"NO_VERIFIED_STATS"})
            continue
        start=event_start(event)
        data["games"].append({"game":expected,"event_id":event_id,
            **observation,
            **({"start":start.isoformat(),"date_eastern":start.astimezone(ET).date().isoformat()} if start else {}),
            "player_rows":rows,"observed_at":now.isoformat(),"stale":False})
    active={}
    for event in scoreboard.get("events",[]):
        if event.get("status",{}).get("type",{}).get("state")!="in":continue
        comps=event.get("competitions",[])
        name=matchup(comps[0].get("competitors",[])) if comps else None
        ident=str(event.get("id",""))
        if name and ident.isdecimal():active[name]=ident
    observed={g["game"] for g in data["games"] if g["state"] in ("in","post") and g["game"] in active}
    missing=sorted(set(active)-observed)
    old=previous or {}
    if old.get("status")==data["status"]:
        current={str(g["event_id"]) for g in data["games"]}
        for prior in old.get("games",[]):
            ident=str(prior.get("event_id",""))
            stamp=prior.get("observed_at") or old.get("captured_at")
            try:age=now-datetime.fromisoformat(str(stamp).replace("Z","+00:00"))
            except (ValueError,TypeError):continue
            if age<timedelta(0) or age>timedelta(minutes=30):continue
            name=prior.get("game")
            if name in missing and ident==active[name] and ident not in current:
                data["games"].append({**prior,"observed_at":stamp,"stale":True})
                current.add(ident)
    data["coverage"]={"active_matchups":sorted(active),
        "fresh_active_matchups":sorted(observed),
        "missing_fresh_matchups":missing,
        "retained_stale_matchups":sorted(g["game"] for g in data["games"] if g.get("stale")),
        "complete":not missing}
    data["coverage_status"]="COMPLETE" if not missing else "PARTIAL_LIVE_DATA"
    return data

def main():
    now=datetime.now(timezone.utc)
    board=collect_scoreboard(now,get)
    summaries={}
    for event in board.get("events",[]):
        if event.get("status",{}).get("type",{}).get("state") not in ("in","post"):continue
        ident=str(event.get("id",""))
        if not ident.isdecimal():continue
        try:summaries[ident]=get("/summary?event="+ident)
        except Exception as error:print("Summary unavailable",ident,type(error).__name__)
    previous={}
    if OUTPUT.exists():
        try:previous=json.loads(OUTPUT.read_text())
        except (OSError,ValueError):pass
    data=build(now,board,summaries,previous)
    data["dates_eastern"]=board["dates_eastern"]
    print("LIVE TRACKER COVERAGE:",json.dumps(data["coverage"],sort_keys=True),flush=True)
    # Publish data even when one game is missing; never let the dashboard
    # confuse retained observations with current player totals.
    OUTPUT.write_text(json.dumps(data,separators=(",",":"),ensure_ascii=False)+"\n")
    print("ESPN LIVE FALLBACK:",len(data["games"]),"games",
          sum(len(g["player_rows"]) for g in data["games"]),
          "verified player rows, errors",len(data["errors"]),
          "coverage",data["coverage_status"],flush=True)

if __name__=="__main__":main()
