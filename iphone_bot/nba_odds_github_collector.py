"""Shared manual/scheduled NBA points collector; uses the exact proven Python transport.
No upstream requests until the live Worker confirms two disabled Cron receipts.
Only standard two-sided lines, no projections, grades, native source relabeling or purchases.
"""
import datetime as dt
import json
import math
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from iphone_bot.nba_odds_standard_source_probe import request, when, NoRedirect, MARKET, evaluate

ROOT=Path(__file__).resolve().parents[1]
BOARD=ROOT/"docs/nba_odds_github_board.json"
SCHEDULE=ROOT/"docs/nba_schedule.json"
WORKER="https://dames-picks-staging.damiensandoval77.workers.dev"
UTC=dt.timezone.utc
MIN=dt.timedelta(minutes=1)
MAX_MONTH=100
MAX_DAY=12
HANDOFF_MODE="github-shared-nba-v1"
WORKER_USER_AGENT="DamesPicksCollector/1.0 (+https://github.com/damiensandoval77-lang/Sports-Bot)"
TEAM_ALIASES={"LA Clippers":"Los Angeles Clippers"}

def clock():
    return dt.datetime.now(UTC)

def read_worker(path):
    # Read-only persisted diagnostics, never an upstream provider request.
    # Cloudflare rejects the default urllib agent; identify this application honestly.
    headers={"Cache-Control":"no-cache","Accept":"application/json","User-Agent":WORKER_USER_AGENT}
    with build_opener(NoRedirect()).open(Request(WORKER+path,headers=headers),timeout=15) as response:
        raw=response.read(250_001)
        if len(raw)>250_000:
            raise ValueError("worker response limit")
        return json.loads(raw)

def number(x):
    return type(x) is int and x>=0

def team_name(value):
    # One documented provider/schedule alias, never fuzzy player or team matching.
    return TEAM_ALIASES.get(value,value) if isinstance(value,str) else None

def handoff(health,budget,now):
    proof=health.get("github_handoff") or {}
    stamps=[when(x) for x in proof.get("cron_disabled_receipts",[])]
    versions=proof.get("cron_worker_versions",[])
    if (health.get("paid_provider_calls")!="disabled" or health.get("provider_collection_configured") is not False
        or proof.get("enabled") is not True or not proof.get("worker_version")
        or proof.get("receipt_mode")!=HANDOFF_MODE or not isinstance(versions,list)
        or len(versions)!=2 or not all(isinstance(v,str) and v for v in versions)
        or len(stamps)!=2 or not all(stamps) or not stamps[1]+10*MIN<=stamps[0]<=now
        or now-stamps[0]>35*MIN or now-stamps[1]>50*MIN):
        return None
    config=budget.get("config") or {}
    usage=budget.get("usage") or {}
    if (budget.get("status")!="ok" or config.get("collection_enabled") is not False
        or config.get("monthly_cap")!=MAX_MONTH or config.get("daily_cap")!=MAX_DAY
        or usage.get("month_utc")!=now.strftime("%Y-%m")
        or not all(number(usage.get(k)) for k in ("used_credits","daily_used","reserved_credits","daily_reserved"))
        or usage["reserved_credits"]!=0 or usage["daily_reserved"]!=0):
        return None
    return usage

def match(events,schedule,now,attempts):
    stamp=when(schedule.get("generated_at"))
    if not stamp or not stamp<=now<=stamp+12*60*MIN or schedule.get("coverage_complete") is not True:
        return []
    if not isinstance(events,list) or not isinstance(schedule.get("games"),list):
        return []
    result=[]
    claimed={a.get("event_id") for a in attempts}
    canonical_claimed={a.get("canonical_id") for a in attempts}
    for e in events:
        if not isinstance(e,dict) or e.get("sport_key")!="basketball_nba":
            continue
        eid=e.get("id")
        start=when(e.get("commence_time"))
        if not isinstance(eid,str) or not re.fullmatch(r"[a-f0-9]{32}",eid) or not start or eid in claimed:
            continue
        if sum(isinstance(x,dict) and x.get("id")==eid for x in events)!=1:
            continue
        home,away=team_name(e.get("home_team")),team_name(e.get("away_team"))
        if not home or not away or home==away:
            continue
        matches=[g for g in schedule["games"] if isinstance(g,dict) and
            team_name(g.get("home"))==home and team_name(g.get("away"))==away
            and (tip:=when(g.get("start"))) and abs(tip-start)<=15*MIN]
        if len(matches)!=1:
            continue
        g=matches[0]
        gid=str(g.get("id",""))
        if g.get("game_state")!="pre" or not re.fullmatch(r"(?:401\d{6}|002\d{7})",gid) or gid in canonical_claimed:
            continue
        cutoff=min(start,when(g["start"]))
        if 10*MIN<=cutoff-now<=40*MIN:
            result.append((e,gid,cutoff))
    return sorted(result,key=lambda x:(x[2],x[0]["id"]))

def eligible_rows(data,event,canonical_id,cutoff,now):
    if now>=cutoff or evaluate(data,event,now)["status"]!="source_sample_verified":
        return []
    market=next(m for b in data["bookmakers"] if b.get("key")=="prizepicks"
        for m in b["markets"] if m.get("key")==MARKET)
    observed=when(market["last_update"])
    if not observed or not now-30*MIN<=observed<=now<cutoff:
        return []
    pairs=defaultdict(Counter)
    names={}
    for o in market["outcomes"]:
        name,point=o.get("description"),o.get("point")
        side=str(o.get("name","")).strip().lower()
        if (not isinstance(name,str) or not name.strip() or side not in ("over","under")
            or type(point) not in (int,float) or not math.isfinite(point) or not 0<=point<200
            or o.get("is_alternate") is True or o.get("is_promo") is True
            or o.get("multiplier",o.get("mult")) not in (None,1,"1","1.0")):
            continue
        key=(name.strip().casefold(),point)
        pairs[key][side]+=1
        names[key]=name.strip()
    grouped=defaultdict(list)
    for key,sides in pairs.items():
        grouped[key[0]].append((key,sides))
    return [{"league":"NBA","event_id":event["id"],"canonical_game_id":canonical_id,
        "event_start":cutoff.isoformat(),"matchup":event["away_team"]+" @ "+event["home_team"],
        "bookmaker":"prizepicks","market_key":MARKET,"player":names[key],"line":key[1],
        "observed_at":observed.isoformat(),"captured_at":now.isoformat(),
        "source":"the_odds_api","is_standard":True,"player_identity_verified":False,
        "model_projection":None,"hit_estimate":None,"grade":None}
        for group in grouped.values() if len(group)==1 for key,sides in group
        if sides=={"over":1,"under":1}]

def quota(headers):
    try:
        used,remaining,last=[int(headers.get("x-requests-"+k,"-1")) for k in ("used","remaining","last")]
    except (ValueError,TypeError,AttributeError):
        return None
    return (used,remaining) if used>=0 and remaining>=2 and used+remaining==500 and last==0 else None

def safe_state(state):
    if state.get("schema")!=1 or not isinstance(state.get("attempts"),list) or not isinstance(state.get("quotes"),list):
        raise ValueError("invalid durable collector ledger")
    for a in state["attempts"]:
        if not isinstance(a,dict) or not when(a.get("claimed_at")) or not re.fullmatch(r"[a-f0-9]{32}",str(a.get("event_id",""))):
            raise ValueError("invalid persisted claim")
    return state

def once(key,state,schedule,persist,get=request,worker=read_worker,now_fn=clock):
    now=now_fn()
    usage=handoff(worker("/healthz"),worker("/api/v1/odds/budget"),now)
    if usage is None:
        return "worker_handoff_not_verified"
    stamp=when(schedule.get("generated_at"))
    if not stamp or not stamp<=now<=stamp+12*60*MIN or schedule.get("coverage_complete") is not True:
        return "trusted_schedule_stale_or_invalid"
    # Skip without provider contact if no nearby verified fixture.
    if not any(g.get("game_state")=="pre" and (t:=when(g.get("start"))) and
        10*MIN<=t-now<=55*MIN for g in schedule.get("games",[]) if isinstance(g,dict)):
        return "no_eligible_pregame_event"
    attempts=state["attempts"]
    month,day=now.strftime("%Y-%m"),now.date()
    local_month=sum(when(a["claimed_at"]).strftime("%Y-%m")==month for a in attempts)
    local_day=sum(when(a["claimed_at"]).date()==day for a in attempts)
    old_day=usage["daily_used"] if usage.get("day_utc")==day.isoformat() else 0
    if usage["used_credits"]+local_month>=MAX_MONTH or old_day+local_day>=MAX_DAY:
        return "internal_budget_blocked"
    events,headers=get("/events",{},key)
    allowance=quota(headers)
    if allowance is None or allowance[0]>=MAX_MONTH:
        return "starter_quota_not_verified_or_capped"
    now=now_fn()
    candidates=match(events,schedule,now,attempts)
    if not candidates:
        return "no_eligible_pregame_event"
    event,gid,cutoff=candidates[0]
    # Reserve one full credit BEFORE calling props. A crash/uncertain response
    # consumes the durable claim and cannot retry that event.
    claim={"event_id":event["id"],"canonical_id":gid,"claimed_at":now.isoformat(),
        "cutoff":cutoff.isoformat(),"outcome":"claimed"}
    attempts.append(claim)
    state["status"]="claimed"
    persist(state)
    if now_fn()>=cutoff:
        claim["outcome"]="cutoff_elapsed"
        state["status"]=claim["outcome"]
        persist(state)
        return claim["outcome"]
    try:
        data,receipt=get("/events/"+event["id"]+"/odds",{"bookmakers":"prizepicks","markets":MARKET},key)
        captured=now_fn()
        charge=int(receipt.get("x-requests-last","-1"))
        remaining=int(receipt.get("x-requests-remaining","-1"))
        used=int(receipt.get("x-requests-used","-1"))
        if charge not in (0,1) or used<0 or remaining<0 or used+remaining!=500 or used>MAX_MONTH:
            claim["outcome"]="quota_receipt_uncertain"
        else:
            rows=eligible_rows(data,event,gid,cutoff,captured)
            claim["outcome"]="verified" if rows else "no_verified_rows"
            claim["credits"]=charge
            claim["rows"]=len(rows)
            # Never change historic grading files. Keep only current, fresh rows here.
            state["quotes"]=[q for q in state["quotes"] if q.get("event_id")!=event["id"]
                and (tip:=when(q.get("event_start"))) and tip>captured
                and (obs:=when(q.get("observed_at"))) and captured-30*MIN<=obs<=captured]+rows
    except HTTPError as e:
        claim["outcome"]="provider_http_"+str(e.code)
    except Exception as e:
        claim["outcome"]="transport_or_payload_"+type(e).__name__
    state["status"]=claim["outcome"]
    state["generated_at"]=now_fn().isoformat()
    persist(state)
    return claim["outcome"]

def git(*args,check=True):
    result=subprocess.run(["git",*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if check and result.returncode:
        raise RuntimeError("git operation failed: "+args[0])
    return result

def persist(state):
    BOARD.write_text(json.dumps(state,indent=2,ensure_ascii=False)+"\n")
    git("add",str(BOARD.relative_to(ROOT)))
    git("commit","-m","Publish guarded NBA standard points collector receipt")
    for _ in range(3):
        if git("push","origin","HEAD:main",check=False).returncode==0:
            return
        git("fetch","origin","main")
        if git("rebase","origin/main",check=False).returncode:
            git("rebase","--abort",check=False)
            raise RuntimeError("snapshot publication conflict; no retry of provider")
    raise RuntimeError("snapshot publication failed")

def main():
    key=os.getenv("ODDS_API_KEY","").strip()
    if not key:
        print("missing_key")
        return 1
    try:
        state=safe_state(json.loads(BOARD.read_text()))
        schedule=json.loads(SCHEDULE.read_text())
        for _ in range(4):
            status=once(key,state,schedule,persist)
            print("NBA GitHub collector:",status,flush=True)
            if status!="verified":
                return 0 if status=="no_eligible_pregame_event" else 1
        return 0
    except HTTPError as e:
        print("HTTP error:",e.code)
    except Exception as e:
        print("Collector failed:",type(e).__name__)
    return 1

if __name__=="__main__":
    raise SystemExit(main())
