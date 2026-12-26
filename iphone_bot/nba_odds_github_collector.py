"""Shared manual/scheduled NBA prop collector; uses the exact proven Python transport.
GitHub stores cutover observations and credit reservations independently of D1.
Only standard two-sided lines. Existing model comparisons remain separate from
provider provenance. A single late refresh shares the normal credit limits.
"""
import argparse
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
from iphone_bot.nba_odds_standard_source_probe import request, when, NoRedirect, evaluate
from iphone_bot.nba_market_projection_join import attach_published_models, player_key
from iphone_bot.nba_prospective_comparisons import freeze_board
from iphone_bot.nba_standard_quote_archive import archive_quotes, retain_for_public_board, ET, PARTNER, BOARD_SOURCE, valid_quote
from iphone_bot.odds_credit_policy import base_daily_limit, DAILY_LIMIT, POLICY_ID, LEGACY_DAY, MONTHLY_LIMIT
from iphone_bot.market_quote_producer import (
    BOOKMAKERS, PRICE_FORMAT, COST_DOC, identity_pool, normalize_response,
    read_frozen_identity_rows, read_nfl_context, match_nfl_events, save_collections, collection_status,
    reference_core_budget, STATUS_PATH)

ROOT=Path(__file__).resolve().parents[1]
BOARD=ROOT/"docs/nba_odds_github_board.json"
SCHEDULE=ROOT/"docs/nba_schedule.json"
WORKER="https://dames-picks-staging.damiensandoval77.workers.dev"
UTC=dt.timezone.utc
MIN=dt.timedelta(minutes=1)
MAX_MONTH=MONTHLY_LIMIT
# Historical disabled-Worker handoff proof and dated approvals remain 12.
MAX_DAY=LEGACY_DAY
# Explicit owner approval on Dec 14: two additional credits, two named games,
# no permanent cap change, no change to the disabled Worker's handoff proof.
APPROVED_EXTRA_DAY=dt.date(2026,12,14)
APPROVED_EXTRA_GAMES=frozenset(('401910113','401910114'))
APPROVED_EXTRA_CREDITS=2

# Owner-approved one-time recovery on Dec 19. The ordinary 12-credit limit,
# 4-credit unresolved liability, and up to 4 new one-market attempts are
# separately accounted for. Never erase the uncertain historical claim.
RECOVERY_DAY=dt.date(2026,12,19)
RECOVERY_GAMES=frozenset(("401910145","401910146","401910147","401910148"))
RECOVERY_AUTH="owner-approved-2026-12-19-four-credit-recovery"
RECOVERY_INCIDENT_EVENT="d635602acc416b9ef25bd0c0fa032440"
RECOVERY_INCIDENT_CLAIM="2026-12-19T00:39:27.272124+00:00"
RECOVERY_LIABILITY_BOUND=16
RECOVERY_NEW_CREDITS=4
RECOVERY_CAP=RECOVERY_LIABILITY_BOUND+RECOVERY_NEW_CREDITS

def recovery_extension(state,now):
    """Return authorized already-attempted game IDs, or None if unverified."""
    if now.astimezone(UTC).date()!=RECOVERY_DAY or not isinstance(state,dict) or state.get("budget_halt"):
        return None
    try:
        ledger=state["provider_ledger"]["2026-12"]
        observed=when(ledger["last_observed_at"])
        if (not observed or observed.date()!=RECOVERY_DAY or observed>now
                or ledger["daily_baselines"].get("2026-12-19")!=57
                or not number(ledger["last_used"]) or ledger["last_used"]<69
                or ledger["last_remaining"]!=500-ledger["last_used"]):
            return None
        attempts=state["attempts"]
        incident,=[a for a in attempts if a.get("event_id")==RECOVERY_INCIDENT_EVENT
                    and a.get("claimed_at")==RECOVERY_INCIDENT_CLAIM]
        if (incident.get("canonical_id")!="401910141" or incident.get("outcome")!="claimed"
                or "credits" in incident or incident.get("maximum_reserved")!=4
                or incident.get("provider_used_before")!=65
                or incident.get("requested_markets")!=list(STANDARD_MARKETS)):
            return None
        used_games=set()
        for a in attempts:
            at=when(a["claimed_at"])
            if not at or at>now:
                return None
            if at.date()!=RECOVERY_DAY or at<=when(RECOVERY_INCIDENT_CLAIM):
                continue
            gid=a.get("canonical_id")
            if (a.get("budget_authorization")!=RECOVERY_AUTH or a.get("sport")!="NBA"
                    or gid not in RECOVERY_GAMES or gid in used_games
                    or a.get("purpose")=="market_reference" or a.get("late_refresh")
                    or a.get("early_gap") or a.get("early_market_gap")
                    or type(a.get("maximum_reserved")) is not int or a["maximum_reserved"]!=1
                    or not isinstance(a.get("requested_markets"),list)
                    or len(a["requested_markets"])!=1 or a["requested_markets"][0] not in STANDARD_MARKETS
                    or ("credits" in a and (type(a["credits"]) is not int or a["credits"] not in (0,1)))):
                return None
            used_games.add(gid)
        return used_games
    except (KeyError,TypeError,ValueError,AttributeError):
        return None

def effective_daily_cap(now,state=None):
    if now.astimezone(UTC).date()==APPROVED_EXTRA_DAY:
        return MAX_DAY+APPROVED_EXTRA_CREDITS
    return RECOVERY_CAP if recovery_extension(state,now) is not None else base_daily_limit(now)

def authorized_extra_games(state,now):
    recovery=recovery_extension(state,now)
    if recovery is not None:
        return RECOVERY_GAMES-recovery
    return APPROVED_EXTRA_GAMES if now.astimezone(UTC).date()==APPROVED_EXTRA_DAY else frozenset()

STANDARD_MARKETS=("player_points","player_rebounds","player_assists","player_points_rebounds_assists")
HANDOFF_MODE="github-shared-nba-v1"
WORKER_USER_AGENT="DamesPicksCollector/1.0 (+https://github.com/damiensandoval77-lang/Sports-Bot)"
TEAM_ALIASES={"LA Clippers":"Los Angeles Clippers"}
HANDOFF_GRACE=20*MIN
COLLECTION_LOOKAHEAD=6*60*MIN
GAP_LOOKAHEAD=24*60*MIN
GAP_RESERVE=4
MIN_REQUEST_LEAD=2*MIN
EMPTY_RETRY_COOLDOWN=15*MIN
MAX_EMPTY_ATTEMPTS=3
REFRESH_WINDOW=45*MIN
REFRESH_MIN_AGE=90*MIN
REFERENCE_DAILY_CAP=2
REFERENCE_CORE_RESERVE=8
REFERENCE_CLOSE_WINDOW=15*MIN
EXPECTED_STOPS={"no_eligible_pregame_event","internal_budget_blocked","worker_handoff_waiting_for_elapsed_time",
                "reference_budget_protected","reference_daily_limit","reference_later_sport_reserved","workflow_deadline_reserve"}

# Reserve time for the paid response and durable debit publication.
PAID_COMPLETION_RESERVE=2*MIN
GIT_COMMAND_TIMEOUT=60

def deadline_allows(now,deadline):
    return deadline is None or deadline-now>=PAID_COMPLETION_RESERVE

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

def disabled_health(health):
    proof=health.get("github_handoff") or {}
    return (health.get("paid_provider_calls")=="disabled" and health.get("provider_collection_configured") is False
        and proof.get("enabled") is True and isinstance(proof.get("worker_version"),str)
        and bool(proof["worker_version"]) and proof.get("receipt_mode")==HANDOFF_MODE
        and proof.get("credit_caps")=={"monthly":MAX_MONTH,"daily":MAX_DAY})

def handoff(health,observation,now):
    first=when(observation.get("first_observed_at"))
    last=when(observation.get("last_observed_at"))
    return (disabled_health(health) and observation.get("method")=="http_disabled_observations"
        and observation.get("mode")==HANDOFF_MODE and first is not None and last is not None
        and first<=last<=now and now-first>=HANDOFF_GRACE and now-last<=60*MIN)

def observe_handoff(state,persist,worker=read_worker,now_fn=clock):
    # Two real HTTP observations, never fabricated Cron receipts. Twenty minutes
    # exceeds the modern Cloudflare scheduled-invocation 15-minute wall limit.
    health=worker("/healthz")
    now=now_fn()
    old=state.get("handoff_observation") or {}
    if not disabled_health(health):
        state["handoff_observation"]={}
        state["status"]="worker_collection_not_disabled"
        persist(state)
        return state["status"]
    first,last=when(old.get("first_observed_at")),when(old.get("last_observed_at"))
    continuing=(old.get("method")=="http_disabled_observations" and old.get("mode")==HANDOFF_MODE
        and old.get("credit_caps")=={"monthly":MAX_MONTH,"daily":MAX_DAY}
        and isinstance(old.get("first_worker_version"),str) and bool(old["first_worker_version"])
        and first is not None and last is not None and first<=last<=now and now-last<=60*MIN)
    proof=health["github_handoff"]
    observation={"method":"http_disabled_observations","mode":HANDOFF_MODE,
        "first_observed_at":first.isoformat() if continuing else now.isoformat(),
        "last_observed_at":now.isoformat(),
        "first_worker_version":old["first_worker_version"] if continuing else proof["worker_version"],
        "last_worker_version":proof["worker_version"],"credit_caps":proof["credit_caps"],
        "required_elapsed_minutes":20}
    state["handoff_observation"]=observation
    state["status"]="worker_handoff_verified" if handoff(health,observation,now) else "worker_handoff_waiting_for_elapsed_time"
    persist(state)
    return state["status"]

def previous_claims(attempts,event_id,canonical_id):
    # Optional research receipts still count fully in the shared credit ledger,
    # but cannot consume or block the independent core PrizePicks retry ladder.
    return [a for a in attempts if a.get("purpose")!="market_reference" and (
            (event_id is not None and a.get("event_id")==event_id) or a.get("canonical_id")==canonical_id)]

def early_empty(previous):
    # Only a metered, zero-credit empty response can leave the normal
    # six-hour retry ladder intact. Never discard it from the actual ledger.
    return bool(previous and previous[0].get("early_gap") is True
                and previous[0].get("outcome")=="no_verified_rows"
                and number(previous[0].get("credits")) and previous[0]["credits"]==0
                and previous[0].get("rows")==0)


def retryable_empty_claims(previous):
    # A positive or uncertain charge is never repurchased automatically.
    return (0<len(previous)<MAX_EMPTY_ATTEMPTS+int(early_empty(previous)) and all(
        a.get("outcome")=="no_verified_rows" and a.get("credits")==0 for a in previous))

def retryable_no_request_claims(previous):
    # This outcome is written exclusively BEFORE any paid request.
    # Do not retry transport failures, uncertain claims or a paid empty response.
    return (0<len(previous)<MAX_EMPTY_ATTEMPTS and all(
        a.get("outcome")=="cutoff_or_handoff_changed_before_request"
        and type(a.get("credits")) is int and a["credits"]==0 for a in previous))


def retryable_claims(previous):
    return retryable_empty_claims(previous) or retryable_no_request_claims(previous)

def late_refresh(previous,now,cutoff):
    """Only a settled early success can fund one distinct pretip snapshot."""
    if not previous or not MIN_REQUEST_LEAD<=cutoff-now<=REFRESH_WINDOW:
        return False
    first=previous[-1]
    stamp=when(first.get("claimed_at"))
    return bool(first.get("outcome")=="verified" and not first.get("late_refresh")
        and (len(previous)==1 or retryable_claims(previous[:-1]))
        and stamp and stamp<=now-(60*MIN if base_daily_limit(now)==DAILY_LIMIT else REFRESH_MIN_AGE)
        and when(first.get("cutoff"))==cutoff
        and number(first.get("rows")) and first["rows"]>0
        and number(first.get("credits")) and first["credits"]<=first.get("maximum_reserved",0)
        and number(first.get("provider_used_before")) and number(first.get("provider_used_after"))
        and first["provider_used_after"]>=first["provider_used_before"]+first["credits"])


def claim_blocks(previous,now,cutoff):
    if not previous:
        return False
    if not retryable_claims(previous):
        return True
    latest=max(when(a["claimed_at"]) for a in previous)
    if retryable_no_request_claims(previous):
        # Every retry still needs current handoff, quota and durable claim gates.
        return now<latest+2*MIN
    # Early empty responses get a later chance at 90m and then 20m before tip.
    # These are new, separately reserved calls, only after a verified zero bill.
    regular=len(previous)-int(early_empty(previous))
    next_window=COLLECTION_LOOKAHEAD if regular==0 else 90*MIN if regular==1 else 20*MIN
    return now<max(latest+EMPTY_RETRY_COOLDOWN,cutoff-next_window)

def early_gaps(state,schedule,now):
    """An early check is for absent games on a partially published slate only."""
    board=state.get("partner_coverage",{})
    stamp=when(board.get("checked_at"))
    if (board.get("status")!="observed" or not stamp or not now-35*MIN<=stamp<=now
            or not number(board.get("pages")) or not 1<=board["pages"]<=6):
        return set()
    saved={q.get("canonical_game_id") for q in state["quotes"] if isinstance(q,dict)}
    # The partner collector only carries empty_since across separate
    # successful responses for the same tip. Replaying one receipt never counts twice.
    published=set()
    gaps={}
    for g in schedule.get("games",[]):
        if not isinstance(g,dict) or g.get("game_state")!="pre":continue
        gid=str(g.get("id",""))
        tip=when(g.get("start"))
        info=board.get("games",{}).get(gid,{})
        if not tip or tip!=when(info.get("start")):continue
        day=tip.astimezone(ET).date()
        if gid in saved:
            if len(info.get("teams",[]))==2 and any(info.get("markets",{}).values()):
                published.add(day)
            continue
        since=when(info.get("empty_since"))
        if (COLLECTION_LOOKAHEAD+15*MIN<tip-now<=GAP_LOOKAHEAD and since and since<stamp
                and info.get("teams")==[] and info.get("markets")==dict.fromkeys(STANDARD_MARKETS,0)
                and not previous_claims(state["attempts"],None,gid)):
            gaps[gid]=day
    return {gid for gid,day in gaps.items() if day in published}


def early_market_gaps(state,schedule,now,covered):
    """Only back up repeated zeros on a verified, two-team partial board."""
    receipt=state.get("partner_coverage",{})
    checked=when(receipt.get("checked_at"))
    if (receipt.get("status")!="observed" or not checked or not now-35*MIN<=checked<=now
            or not number(receipt.get("pages")) or not 1<=receipt["pages"]<=6):
        return {}
    targets={}
    for game in schedule["games"]:
        gid=str(game.get("id"))
        tip=when(game.get("start"))
        info=receipt.get("games",{}).get(gid,{})
        counts=info.get("markets",{})
        if (game.get("game_state")!="pre" or not tip or tip!=when(info.get("start"))
                or not COLLECTION_LOOKAHEAD+15*MIN<tip-now<=GAP_LOOKAHEAD
                or not covered.get(gid) or previous_claims(state["attempts"],None,gid)
                or set(counts)!=set(STANDARD_MARKETS)
                or any(type(n) is not int or n<0 for n in counts.values())
                or {m for m,n in counts.items() if n}!=covered[gid]):
            continue
        missing=tuple(m for m in STANDARD_MARKETS if counts[m]==0
                      and (since:=when(info.get("missing_market_since",{}).get(m))) and since<checked)
        if missing:
            targets[gid]=missing
    return targets


def match(events,schedule,now,attempts,early=()):
    stamp=when(schedule.get("generated_at"))
    if not stamp or not stamp<=now<=stamp+12*60*MIN or schedule.get("coverage_complete") is not True:
        return []
    if not isinstance(events,list) or not isinstance(schedule.get("games"),list):
        return []
    result=[]
    for e in events:
        if not isinstance(e,dict) or e.get("sport_key")!="basketball_nba":
            continue
        eid=e.get("id")
        start=when(e.get("commence_time"))
        if not isinstance(eid,str) or not re.fullmatch(r"[a-f0-9]{32}",eid) or not start:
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
        if g.get("game_state")!="pre" or not re.fullmatch(r"(?:401\d{6}|002\d{7})",gid):
            continue
        cutoff=min(start,when(g["start"]))
        prior=previous_claims(attempts,eid,gid)
        refresh=late_refresh(prior,now,cutoff) and all(
            a.get("event_id")==eid and a.get("canonical_id")==gid for a in prior)
        horizon=GAP_LOOKAHEAD if gid in early and not prior else COLLECTION_LOOKAHEAD
        if (MIN_REQUEST_LEAD<=cutoff-now<=horizon
                and (refresh or not claim_blocks(prior,now,cutoff))):
            result.append((e,gid,cutoff))
    # First captures take priority, even when a refresh tips sooner.
    return sorted(result,key=lambda x:(late_refresh(previous_claims(attempts,x[0]["id"],x[1]),now,x[2]),
                                        x[2],x[0]["id"]))

def eligible_rows(data,event,canonical_id,cutoff,now,market_key="player_points"):
    if market_key not in STANDARD_MARKETS or now>=cutoff or evaluate(data,event,now,market_key)["status"]!="source_sample_verified":
        return []
    market=next(m for b in data["bookmakers"] if b.get("key")=="prizepicks"
        for m in b["markets"] if m.get("key")==market_key)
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
        "bookmaker":"prizepicks","market_key":market_key,"player":names[key],"line":key[1],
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

def legacy_usage(state,now):
    legacy=state.get("legacy_budget") or {}
    observed=when(legacy.get("observed_at"))
    try:
        day=dt.date.fromisoformat(legacy.get("day_utc",""))
        month=dt.date.fromisoformat(legacy.get("month_utc","")+"-01")
    except (TypeError,ValueError):
        return None
    if (legacy.get("status")!="verified_cutover_budget" or legacy.get("source")!="cloudflare_d1_audit"
        or not observed or observed>now or not isinstance(legacy.get("evidence_url"),str)
        or not legacy["evidence_url"].startswith("https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/")
        or not re.fullmatch(r"\d{4}-\d{2}",str(legacy.get("month_utc","")))
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",str(legacy.get("day_utc","")))
        or day.strftime("%Y-%m")!=legacy["month_utc"] or day>observed.date() or month>observed.date()
        or not all(number(legacy.get(k)) for k in ("used_credits","daily_used","reserved_credits","daily_reserved"))
        or legacy["reserved_credits"] or legacy["daily_reserved"]):
        return None
    return (legacy["used_credits"] if legacy["month_utc"]==now.strftime("%Y-%m") else 0,
            legacy["daily_used"] if legacy["day_utc"]==now.date().isoformat() else 0)

def observe_quota(state,used,remaining,now):
    # Retain each UTC month's history. The provider documents resets on the
    # first of the month; a decrease within a month is never a fresh allowance.
    month,day=now.strftime("%Y-%m"),now.date().isoformat()
    ledger=state.setdefault("provider_ledger",{})
    previous=ledger.get(month)
    if previous is None:
        previous={"last_used":used,"last_remaining":remaining,"last_observed_at":now.isoformat(),
            "daily_baselines":{day:0}}
        ledger[month]=previous
    else:
        old_time=when(previous.get("last_observed_at"))
        if (not number(previous.get("last_used")) or not old_time or old_time>now
            or not isinstance(previous.get("daily_baselines"),dict)
            or not all(number(v) for v in previous["daily_baselines"].values())):
            raise ValueError("invalid provider credit ledger")
        if used<previous["last_used"]:
            state["budget_halt"]="provider_counter_regressed"
            return state["budget_halt"]
        if day not in previous["daily_baselines"]:
            # The last previous-day observation is a LOWER bound at midnight.
            # Late unobserved usage is therefore counted against today too.
            previous["daily_baselines"][day]=previous["last_used"] if old_time.date()<now.date() else 0
        previous.update(last_used=used,last_remaining=remaining,last_observed_at=now.isoformat())
    return "quota_observed"

def credit_upper_bounds(state,used,now):
    legacy=legacy_usage(state,now)
    if legacy is None:
        return None
    month,day=now.strftime("%Y-%m"),now.date().isoformat()
    baseline=state["provider_ledger"][month]["daily_baselines"][day]
    if baseline>used:
        raise ValueError("invalid daily quota baseline")
    def reserved(a):
        return a.get("maximum_reserved",1)
    def actual(a):
        used_credit=a.get("credits")
        return used_credit if number(used_credit) and used_credit<=reserved(a) else reserved(a)
    unresolved=[a for a in state["attempts"] if not number(a.get("credits")) or a["credits"]>reserved(a)]
    # If a request might have run, charge its entire reservation conservatively.
    pending=sum(reserved(a) for a in unresolved)
    claimed_month=sum(actual(a) for a in state["attempts"] if when(a["claimed_at"]).strftime("%Y-%m")==month)
    claimed_day=sum(actual(a) for a in state["attempts"] if when(a["claimed_at"]).date().isoformat()==day)
    prior_pending_month=sum(reserved(a) for a in unresolved if when(a["claimed_at"]).strftime("%Y-%m")!=month)
    prior_pending_day=sum(reserved(a) for a in unresolved if when(a["claimed_at"]).date().isoformat()!=day)
    return (legacy[0]+max(used+pending,claimed_month+prior_pending_month),
            legacy[1]+max(used-baseline+pending,claimed_day+prior_pending_day))

def refresh_rolled_quota(state,key,get,now_fn,persist,job_deadline):
    """Refresh an old daily receipt on a no-collection run after UTC rollover.

    Use only the existing zero-credit event-discovery transport. Keep every
    unresolved reservation in the original ledger and upper-bound formula.
    Never manufacture a new baseline or change the owner's caps.
    """
    now=now_fn()
    caps=state.get("credit_upper_bounds")
    if not isinstance(caps,dict) or not caps.get("day_utc"):
        return None
    prior=dt.date.fromisoformat(caps["day_utc"])
    if prior>now.date():
        return save_status(state,"starter_quota_not_verified_or_capped",persist)
    if prior==now.date() and caps.get("daily_cap")==effective_daily_cap(now,state):
        return None
    if not deadline_allows(now,job_deadline):
        return save_status(state,"workflow_deadline_reserve",persist)
    try:
        _,headers=get("/events",{},key)
    except HTTPError as exc:
        return save_status(state,"event_discovery_http_"+str(exc.code),persist)
    except (OSError,ValueError,TypeError) as exc:
        return save_status(state,"event_discovery_failed_"+type(exc).__name__,persist)
    allowance=quota(headers)
    observed=now_fn()
    if allowance is None or observed.date()!=now.date():
        return save_status(state,"starter_quota_not_verified_or_capped",persist)
    status=observe_quota(state,*allowance,observed)
    if status!="quota_observed":
        return save_status(state,status,persist)
    upper=credit_upper_bounds(state,allowance[0],observed)
    if upper is None:
        return save_status(state,"legacy_budget_not_verified",persist)
    state["credit_upper_bounds"]={"month_utc":observed.strftime("%Y-%m"),"day_utc":observed.date().isoformat(),
        "monthly":upper[0],"daily":upper[1],"monthly_cap":MAX_MONTH,"daily_cap":effective_daily_cap(observed,state)}
    if upper[0]>=MAX_MONTH or upper[1]>=effective_daily_cap(observed,state):
        return save_status(state,"internal_budget_blocked",persist)
    return None


def partner_markets(state,schedule,now):
    """Only a recent complete page sequence with saved evidence can reduce fallback spend."""
    receipt=state.get("partner_coverage",{})
    stamp=when(receipt.get("checked_at"))
    if receipt.get("status")!="observed" or not stamp or not now-35*MIN<=stamp<=now:
        return {}
    observed=defaultdict(set)
    saved=defaultdict(set)
    for q in state["quotes"]:
        if q.get("source")!=PARTNER:continue
        captured=when(q.get("captured_at"))
        if not captured or not now-90*MIN<=captured<=now or not valid_quote(q,captured):continue
        tip=when(q["event_start"])
        if tip-now<=REFRESH_WINDOW and captured<tip-REFRESH_WINDOW:continue
        key=(q["canonical_game_id"],tip)
        saved[key].add(q["market_key"])
        observed[key].add(q["provider_team"])
    covered={}
    for g in schedule["games"]:
        if not isinstance(g,dict) or g.get("game_state")!="pre":continue
        gid=str(g.get("id"))
        tip=when(g.get("start"))
        detail=receipt.get("games",{}).get(gid,{})
        teams={g.get("away_abbreviation"),g.get("home_abbreviation")}
        if (tip and tip==when(detail.get("start")) and len(teams)==2 and
            set(detail.get("teams",[]))==teams==observed[gid,tip]):
            covered[gid]={m for m in saved[gid,tip] if detail["markets"].get(m,0)>0}
    return covered


def allocate_markets(schedule,attempts,now,available,target_start=None,covered=None,gid=None):
    # A longer collection window crosses UTC midnight. Reserve a first market
    # for every still-unserved game on the selected Eastern slate, including
    # later tips, before using spare credits for additional categories.
    target_day=(target_start or now).astimezone(ET).date()
    claimed={a.get("canonical_id") for a in attempts if a.get("purpose")!="market_reference"
             if not retryable_claims(previous_claims(attempts,None,a.get("canonical_id")))}
    upcoming={str(g["id"]) for g in schedule["games"] if isinstance(g,dict)
        and re.fullmatch(r"(?:401\d{6}|002\d{7})",str(g.get("id","")))
        and str(g["id"]) not in claimed and g.get("game_state")=="pre"
        and (tip:=when(g.get("start"))) and tip-now>=MIN_REQUEST_LEAD
        and tip.astimezone(ET).date()==target_day}
    covered=covered or {}
    unserved=[game for game in upcoming if len(covered.get(game,()))<len(STANDARD_MARKETS)]
    share=max(1,available//max(1,len(unserved)))
    gaps=tuple(m for m in STANDARD_MARKETS if m not in covered.get(gid,()))
    return gaps[:min(available,share)]

def core_first_pass_reserve(schedule,state,now,cutoff,covered=None):
    covered=covered or {}
    # Leave at least one credit per unserved game on this slate and for
    # fixtures due before the next UTC reset plus a 45-minute runner buffer.
    reset=dt.datetime.combine(now.date()+dt.timedelta(days=1),dt.time(),UTC)
    reserved=set()
    for game in schedule["games"]:
        if not isinstance(game,dict) or game.get("game_state")!="pre":continue
        tip=when(game.get("start"))
        other=str(game.get("id",""))
        prior=previous_claims(state["attempts"],None,other)
        if (tip and tip-now>=MIN_REQUEST_LEAD and (not prior or retryable_claims(prior))
                and (tip<=reset+REFRESH_WINDOW or tip.astimezone(ET).date()==cutoff.astimezone(ET).date())):
            if len(covered.get(other,()))<len(STANDARD_MARKETS):reserved.add(other)
    return reserved


def refresh_markets(schedule,state,now,available,gid,cutoff,covered=None):
    covered=covered or {}
    reserved=core_first_pass_reserve(schedule,state,now,cutoff,covered)
    counts=Counter(q["market_key"] for q in state["quotes"]
                   if q.get("canonical_game_id")==gid and when(q.get("event_start"))==cutoff)
    if not counts:return ()
    # Fill wholly absent markets first, then prioritize sparse markets.
    return tuple(sorted((m for m in STANDARD_MARKETS if m not in covered.get(gid,())),key=lambda m:counts[m])[:max(0,available-len(reserved))])

def snapshot_key(q):
    return (q["canonical_game_id"],when(q["event_start"]),player_key(q),q["market_key"])


def merge_snapshot(previous,rows,now):
    """Keep one current observation per player and market, even across feeds."""
    merged={snapshot_key(q):q for q in retain_for_public_board(previous,now)}
    for row in rows:
        old=merged.get(snapshot_key(row))
        if not old or when(row["observed_at"])>when(old["observed_at"]):
            merged[snapshot_key(row)]=row
    return list(merged.values())

def safe_state(state):
    if state.get("schema")!=1 or not isinstance(state.get("attempts"),list) or not isinstance(state.get("quotes"),list):
        raise ValueError("invalid durable collector ledger")
    for a in state["attempts"]:
        if (not isinstance(a,dict) or not when(a.get("claimed_at"))
            or not re.fullmatch(r"[a-f0-9]{32}",str(a.get("event_id","")))
            or not number(a.get("maximum_reserved",1)) or not 1<=a.get("maximum_reserved",1)<=len(STANDARD_MARKETS)
            or ("credits" in a and (not number(a["credits"]) or a["credits"]>a.get("maximum_reserved",1)))):
            raise ValueError("invalid persisted claim")
    return state

def save_status(state,status,persist):
    state["status"]=status
    persist(state)
    return status


def reference_note(state,now,status,reason,sport="NBA",**fields):
    if not isinstance(state.get("market_reference_collection"),dict):state["market_reference_collection"]={}
    if not isinstance(state["market_reference_collection"].get(sport),dict):state["market_reference_collection"][sport]={}
    info=state["market_reference_collection"][sport]
    info.update(status=status,reason=reason,checked_at=now.isoformat(),**fields)


def reference_core_fulfilled(state,schedule,now,covered):
    """Optional spending waits until every current core game has real lines."""
    saved=defaultdict(set)
    for q in state["quotes"]:
        if isinstance(q,dict) and valid_quote(q,now):
            saved[str(q.get("canonical_game_id")),when(q.get("event_start"))].add(q.get("market_key"))
    for g in schedule["games"]:
        if not isinstance(g,dict) or g.get("game_state")!="pre":continue
        tip=when(g.get("start"));gid=str(g.get("id",""))
        if tip and MIN_REQUEST_LEAD<=tip-now<=COLLECTION_LOOKAHEAD+15*MIN:
            # The existing NBA provider adapter records the conservative earlier
            # tip. Never reuse another fixture's/rescheduled game's coverage.
            known=set().union(*(markets for (saved_gid,saved_tip),markets in saved.items()
                if saved_gid==gid and saved_tip and saved_tip<=tip<=saved_tip+15*MIN))
            if len(set(covered.get(gid,())) | known)<len(STANDARD_MARKETS):
                return False
    return True


def reference_candidates(state,schedule,now,identities,events=None,sport="NBA"):
    """One initial request per sport, with a shared two-attempt daily ceiling.

    A closing receipt requires source timestamps inside the final 15 minutes;
    calling near tip alone never labels stale prices a close.
    """
    market="player_points" if sport=="NBA" else "player_reception_yds"
    eligible={key[0] for key in identity_pool(identities,schedule,now,sport) if key[1]==market}
    attempts=state["attempts"]
    today=[a for a in attempts if a.get("purpose")=="market_reference"
           and when(a["claimed_at"]).date()==now.date()]
    # Two reserved attempts is stronger than a credits-only cap: even free empty
    # responses cannot cause an unbounded request loop.
    if sum(a.get("maximum_reserved",1) for a in today)>=REFERENCE_DAILY_CAP:
        return [],"reference_daily_limit"
    games={str(g.get("id")):g for g in schedule["games"] if isinstance(g,dict)}
    if events is None:
        choices=[(None,gid,when(games[gid].get("start"))) for gid in eligible if gid in games]
    else:
        choices=match(events,schedule,now,[]) if sport=="NBA" else match_nfl_events(events,schedule,now)
    result=[]
    for event,gid,cutoff in choices:
        if gid not in eligible or not cutoff or not MIN_REQUEST_LEAD<=cutoff-now<=COLLECTION_LOOKAHEAD:
            continue
        tip=when(games[gid].get("start"))
        previous=[a for a in attempts if a.get("canonical_id")==gid and when(a.get("cutoff"))==cutoff]
        if event and any(a.get("event_id")!=event["id"] for a in previous):
            continue
        close=MIN_REQUEST_LEAD<=tip-now<=REFERENCE_CLOSE_WINDOW
        if close:
            if any(a.get("reference_stage")=="close" or a.get("reference_closing_counts_by_market",{}).get(market,0)>0 for a in previous):
                continue
            stage="close"
        else:
            if (any(a.get("reference_counts_by_market",{}).get(market,0)>0 or a.get("purpose")=="market_reference" for a in previous)
                    or any(a.get("reference_stage")=="initial" and a.get("sport","NBA")==sport for a in today)):
                continue
            stage="initial"
        result.append((event,gid,cutoff,stage))
    result.sort(key=lambda x:(x[3]!="close",x[2],x[1]))
    return result,"ready" if result else "reference_not_due"


def later_reference_windows(schedule,now,identities,sport):
    """Plan only from currently verified identities; never create a quote or debit."""
    now=now.astimezone(UTC)
    if not isinstance(schedule,dict) or schedule.get("coverage_complete") is not True:
        return []
    generated=when(schedule.get("generated_at"))
    if not generated or not generated<=now<=generated+dt.timedelta(hours=24 if sport=="NFL" else 12):
        return []
    market="player_points" if sport=="NBA" else "player_reception_yds"
    eligible={key[0] for key in identity_pool(identities,schedule,now,sport) if key[1]==market}
    windows=[]
    for game in schedule.get("games",[]):
        if not isinstance(game,dict) or str(game.get("id")) not in eligible:
            continue
        tip=when(game.get("start"))
        opening=tip.astimezone(UTC)-COLLECTION_LOOKAHEAD if tip else None
        if opening and now<opening and opening.date()==now.date():
            windows.append(dict(sport=sport,game=str(game["id"]),opens_at=opening.isoformat()))
    return sorted(windows,key=lambda row:(row["opens_at"],row["game"]))


def nfl_request(path,params,key):
    return request(path,params,key,sport_key="americanfootball_nfl")


def once(key,state,schedule,persist,get=request,worker=read_worker,now_fn=clock,identity_rows=None,
         nfl_context=None,nfl_get=nfl_request,job_deadline=None):
    # Record source-grounded decisions at existing durable checkpoints.
    # No additional provider calls or invented observation timestamps.
    from iphone_bot.nba_collection_diagnostics import record_decisions
    raw_persist,raw_clock=persist,now_fn
    observed=None
    events_observed=None
    selected=None
    restricted=False
    def now_fn():
        nonlocal observed
        observed=raw_clock()
        return observed
    def persist(current):
        if observed is not None:
            record_decisions(current,schedule,observed,events_observed,selected,restricted)
        raw_persist(current)
    if state.get("budget_halt"):
        now_fn()
        return save_status(state,state["budget_halt"],persist)
    try:
        cutover=observe_handoff(state,persist,worker,now_fn)
    except (OSError,ValueError) as exc:
        now_fn()
        # A failed health read is not a verified disabled worker.
        return save_status(state,"worker_health_unavailable_"+type(exc).__name__,persist)
    if cutover!="worker_handoff_verified":
        return cutover
    now=now_fn()
    if not deadline_allows(now,job_deadline):
        return save_status(state,"workflow_deadline_reserve",persist)
    legacy=legacy_usage(state,now)
    if legacy is None:
        return save_status(state,"legacy_budget_not_verified",persist)
    if legacy[0]>=MAX_MONTH or legacy[1]>=effective_daily_cap(now,state):
        return save_status(state,"internal_budget_blocked",persist)
    stamp=when(schedule.get("generated_at"))
    if not stamp or not stamp<=now<=stamp+12*60*MIN or schedule.get("coverage_complete") is not True:
        return save_status(state,"trusted_schedule_stale_or_invalid",persist)
    covered=partner_markets(state,schedule,now)
    identities=list(identity_rows or [])+state["quotes"]
    whole=early_gaps(state,schedule,now)
    targeted=early_market_gaps(state,schedule,now,covered)
    early=whole | set(targeted)
    # A delayed runner has hours to cover the slate, rather than a 30m window.
    # Discovery is free. Allow for a provider start up to 15 minutes earlier.
    core_due=bool(early) or any(g.get("game_state")=="pre" and (t:=when(g.get("start"))) and
        len(covered.get(str(g.get("id")),()))<len(STANDARD_MARKETS) and
        MIN_REQUEST_LEAD<=t-now<=COLLECTION_LOOKAHEAD+15*MIN
        and (not claim_blocks(prior:=previous_claims(state["attempts"],None,str(g.get("id",""))),now,t)
             or (prior and (cutoff:=when(prior[-1].get("cutoff"))) and cutoff<=t<=cutoff+15*MIN
                 and late_refresh(prior,now,cutoff)))
        for g in schedule.get("games",[]) if isinstance(g,dict))
    reference_due,reference_reason=reference_candidates(state,schedule,now,identities)
    reference_note(state,now,"ready" if reference_due else "skipped",reference_reason)
    nfl_due=[]
    if isinstance(nfl_context,dict):
        if not isinstance(state.get("reference_inputs"),dict):state["reference_inputs"]={}
        state.setdefault("reference_inputs",{})["NFL"]={k:nfl_context.get(k) for k in ("status","reason")}
        if nfl_context.get("status")=="ready":
            nfl_due,nfl_reason=reference_candidates(state,nfl_context["schedule"],now,nfl_context["identities"],sport="NFL")
            reference_note(state,now,"ready" if nfl_due else "skipped",nfl_reason,sport="NFL")
        else:
            reference_note(state,now,nfl_context.get("status","unavailable_inputs"),
                nfl_context.get("reason","Verified NFL schedule and identities unavailable"),sport="NFL")
    core_fulfilled=reference_core_fulfilled(state,schedule,now,covered)
    if core_due:
        reference_note(state,now,"skipped","Core PrizePicks capture has priority; references can piggyback this request")
        if nfl_due:reference_note(state,now,"skipped","Core NBA PrizePicks capture has priority",sport="NFL")
    elif not core_fulfilled:
        reference_due=[]
        reference_note(state,now,"skipped","Core line coverage remains incomplete; optional research credits are protected")
        if nfl_due:reference_note(state,now,"skipped","Core NBA line coverage remains incomplete; research credits are protected",sport="NFL")
        nfl_due=[]
    if not core_due and not reference_due and not nfl_due:
        rollover=refresh_rolled_quota(state,key,get,now_fn,persist,job_deadline)
        if rollover is not None:
            return rollover
        if core_fulfilled:
            reference_note(state,now,"skipped",reference_reason)
        if core_fulfilled and reference_reason=="reference_daily_limit":
            return save_status(state,reference_reason,persist)
        return save_status(state,"no_eligible_pregame_event",persist)
    attempts=state["attempts"]
    events=[]
    nfl_events=[]
    try:
        if core_due or reference_due:
            events,headers=get("/events",{},key)
            events_observed=events
            if quota(headers) is None:
                return save_status(state,"starter_quota_not_verified_or_capped",persist)
        # Both discovery endpoints are free. They are only reached for verified
        # identities in a current window, after all core work is fulfilled.
        if not core_due and core_fulfilled and nfl_due:
            nfl_events,nfl_headers=nfl_get("/events",{},key)
            nfl_allowance=quota(nfl_headers)
            if (nfl_allowance is None or ((reference_due or core_due) and nfl_allowance[0]<quota(headers)[0])):
                return save_status(state,"starter_quota_not_verified_or_capped",persist)
            headers=nfl_headers
    except HTTPError as exc:
        now_fn()
        return save_status(state,"event_discovery_http_"+str(exc.code),persist)
    except (OSError,ValueError,TypeError) as exc:
        now_fn()
        return save_status(state,"event_discovery_failed_"+type(exc).__name__,persist)
    allowance=quota(headers)
    if allowance is None:
        return save_status(state,"starter_quota_not_verified_or_capped",persist)
    now=now_fn()
    if not deadline_allows(now,job_deadline):
        return save_status(state,"workflow_deadline_reserve",persist)
    quota_status=observe_quota(state,*allowance,now)
    if quota_status!="quota_observed":
        state["status"]=quota_status
        persist(state)
        return quota_status
    upper=credit_upper_bounds(state,allowance[0],now)
    daily_cap=effective_daily_cap(now,state)
    recovery=recovery_extension(state,now)
    state["credit_upper_bounds"]={"month_utc":now.strftime("%Y-%m"),"day_utc":now.date().isoformat(),
        "monthly":upper[0],"daily":upper[1],"monthly_cap":MAX_MONTH,"daily_cap":daily_cap}
    ordinary_cap=base_daily_limit(now)
    extra_only=upper[1]>=ordinary_cap and daily_cap>ordinary_cap
    # Do not let the temporary extension fund additional markets or another game.
    # Before ordinary budget is exhausted use only the ordinary allowance.
    available=min(MAX_MONTH-upper[0],(daily_cap if extra_only else ordinary_cap)-upper[1],allowance[1]-1)
    if recovery is not None:
        # Unattributed new counter increments cannot be treated as authorized.
        # Reserve at most one new attempt per named game, even for zero bills.
        if upper[1]>RECOVERY_LIABILITY_BOUND+len(recovery):
            return save_status(state,"internal_budget_blocked",persist)
        available=min(available,RECOVERY_NEW_CREDITS-len(recovery))
    if available<1:
        state["status"]="internal_budget_blocked"
        persist(state)
        return state["status"]
    candidates=match(events,schedule,now,attempts,early)
    candidates=[c for c in candidates if len(covered.get(c[1],()))<len(STANDARD_MARKETS)]
    # Keep first captures ahead of refreshes and prioritize games with no coverage.
    candidates.sort(key=lambda c:(c[1] in early,late_refresh(previous_claims(attempts,c[0]["id"],c[1]),now,c[2]),
                                  bool(covered.get(c[1]))))
    if extra_only:
        restricted=True
        candidates=[c for c in candidates if c[1] not in early and c[1] in authorized_extra_games(state,now)
                    and not late_refresh(previous_claims(attempts,c[0]["id"],c[1]),now,c[2])]
        if recovery is not None:
            # Require a fresh returned-scope observation of the exact fixture
            # and an actual missing standard market; do not buy on stale data.
            partner=state.get("partner_coverage",{})
            stamp=when(partner.get("checked_at"))
            def missing_recovery_markets(gid,tip):
                info=partner.get("games",{}).get(gid,{})
                counts=info.get("markets",{})
                return tuple(m for m in STANDARD_MARKETS if counts.get(m)==0) if (
                    partner.get("status")=="observed" and stamp and now-35*MIN<=stamp<=now
                    and when(info.get("start"))==tip and set(counts)==set(STANDARD_MARKETS)
                    and all(number(n) for n in counts.values())) else ()
            candidates=[c for c in candidates if MIN_REQUEST_LEAD<=c[2]-now<=COLLECTION_LOOKAHEAD
                        and missing_recovery_markets(c[1],c[2])]
    optional=False
    reference_stage=None
    selected_sport="NBA"
    reference_schedule=schedule
    reference_identities=identities
    selected_get=get
    if not candidates:
        if core_due or not core_fulfilled:
            return save_status(state,"no_eligible_pregame_event",persist)
        nba_options,reason=reference_candidates(state,schedule,now,identities,events)
        options=[(*c,"NBA") for c in nba_options]
        if nfl_due:
            nfl_options,nfl_reason=reference_candidates(state,nfl_context["schedule"],now,nfl_context["identities"],nfl_events,"NFL")
            reference_note(state,now,"ready" if nfl_options else "skipped",nfl_reason,sport="NFL")
            options.extend((*c,"NFL") for c in nfl_options)
        # Serve each due sport before buying a second optional observation for
        # one sport. A real core piggyback counts as service, never as a debit
        # against the shared optional-attempt limit.
        served={a.get("sport","NBA") for a in attempts
            if (at:=when(a.get("claimed_at"))) and at<=now and at.date()==now.date()
            and (a.get("purpose")=="market_reference" or
                 (number(a.get("reference_quote_count")) and a["reference_quote_count"]>0))}
        options.sort(key=lambda c:(c[4] in served,c[3]!="close",c[2],c[4],c[1]))
        if not options:
            reference_note(state,now,"skipped",reason)
            return save_status(state,reason if reason in EXPECTED_STOPS else "no_eligible_pregame_event",persist)
        # A known later window needs a chance at the shared daily pilot budget,
        # even when the first sport reaches its closing window earlier.
        later=[]
        contexts=[("NBA",schedule,identities)]
        if isinstance(nfl_context,dict) and nfl_context.get("status")=="ready":
            contexts.append(("NFL",nfl_context["schedule"],nfl_context["identities"]))
        for sport,future_schedule,future_identities in contexts:
            if sport not in served:
                windows=later_reference_windows(future_schedule,now,future_identities,sport)
                if windows:later.append(windows[0])
        reserved=sum(a.get("maximum_reserved",1) for a in attempts
            if a.get("purpose")=="market_reference" and (at:=when(a.get("claimed_at")))
            and at<=now and at.date()==now.date())
        if options[0][4] in served and REFERENCE_DAILY_CAP-reserved-1<len(later):
            waiting=sorted(later,key=lambda row:(row["opens_at"],row["sport"]))[0]
            reason="Last optional attempt reserved for "+waiting["sport"]+" capture window at "+waiting["opens_at"]
            reference_note(state,now,"skipped",reason,sport=options[0][4])
            reference_note(state,now,"awaiting_window",reason,sport=waiting["sport"])
            return save_status(state,"reference_later_sport_reserved",persist)
        first_pass_reserve=len(core_first_pass_reserve(schedule,state,now,options[0][2],covered))
        core_budget=reference_core_budget(state,now)
        if (extra_only or ordinary_cap-upper[1]-1<core_budget["protected_remaining_core_credits"]
                or available-1<first_pass_reserve):
            reason="Optional request would reduce the remaining 8-credit daily core allocation or a larger scheduled first-pass reserve"
            reference_note(state,now,"skipped",reason)
            if nfl_due:reference_note(state,now,"skipped",reason,sport="NFL")
            return save_status(state,"reference_budget_protected",persist)
        event,gid,cutoff,reference_stage,selected_sport=options[0]
        if selected_sport=="NFL":
            reference_schedule=nfl_context["schedule"]
            reference_identities=nfl_context["identities"]
            selected_get=nfl_get
        optional=True
    else:
        event,gid,cutoff=candidates[0]
    selected=gid
    refresh=late_refresh(previous_claims(attempts,event["id"],gid),now,cutoff)
    if optional:
        markets=("player_points",) if selected_sport=="NBA" else ("player_reception_yds",)
    elif gid in early:
        # Keep one full four-market request for closer to tip, and at least
        # one market for each other unserved game when possible.
        room=available-GAP_RESERVE
        if room<1:return save_status(state,"internal_budget_blocked",persist)
        if gid in targeted:
            # Never let a partial-market probe consume the first chance
            # for a game with no lines or the regular-window reserve.
            room-=len(whole)
            if room<1:return save_status(state,"internal_budget_blocked",persist)
            markets=targeted[gid][:max(1,room-len(targeted)+1)]
        else:
            markets=STANDARD_MARKETS[:max(1,room-len(whole)+1)]
    elif refresh:
        markets=refresh_markets(schedule,state,now,available,gid,cutoff,covered)
        if not markets:return save_status(state,"internal_budget_blocked",persist)
    else:
        markets=(missing_recovery_markets(gid,cutoff)[:1] if recovery is not None else ('player_points',)) if extra_only else allocate_markets(schedule,attempts,now,available,cutoff,covered,gid)
    if not markets:
        return save_status(state,"no_eligible_pregame_event",persist)
    # Persist the full maximum cost BEFORE calling props. A crash or uncertain
    # response retains the reservation and cannot retry that event.
    claim={"event_id":event["id"],"canonical_id":gid,"claimed_at":now.isoformat(),"sport":selected_sport,
        "cutoff":cutoff.isoformat(),"outcome":"claimed","maximum_reserved":len(markets),
        "requested_markets":list(markets),
        "requested_bookmakers":list(BOOKMAKERS),"odds_format":PRICE_FORMAT,
        "maximum_region_groups":1,"cost_contract_source":COST_DOC,
        "provider_used_before":allowance[0]}
    if optional:
        claim.update(purpose="market_reference",reference_stage=reference_stage,
            protected_daily_credits=REFERENCE_CORE_RESERVE,protected_scheduled_first_pass_credits=first_pass_reserve,
            **core_budget)
    if gid in early:
        claim["early_gap"]=True
        if gid in targeted:
            claim["early_market_gap"]=True
    if refresh:
        claim["late_refresh"]=True
    if not extra_only and ordinary_cap==DAILY_LIMIT:
        claim["budget_policy_id"]=POLICY_ID
    if extra_only:
        claim["budget_authorization"]=RECOVERY_AUTH if recovery is not None else "owner-approved-2026-12-14-two-game-extension"
    attempts.append(claim)
    # Publish the liability and the corresponding bounds atomically. A runner
    # canceled immediately after this checkpoint must not leave a pre-claim
    # allowance visible beside an unresolved paid reservation.
    reserved_upper=credit_upper_bounds(state,allowance[0],now)
    state["credit_upper_bounds"].update(monthly=reserved_upper[0],daily=reserved_upper[1])
    if reserved_upper[0]>MAX_MONTH or reserved_upper[1]>daily_cap:
        # No upstream call has occurred; close only this unspent reservation.
        claim["credits"]=0
        claim["outcome"]="internal_budget_blocked_before_request"
        state["credit_upper_bounds"].update(monthly=upper[0],daily=upper[1])
        return save_status(state,"internal_budget_blocked",persist)
    state["status"]="claimed"
    persist(state)
    try:
        latest_health=worker("/healthz")
    except (OSError,ValueError,TypeError) as exc:
        # No odds request has been attempted. Close this claim durably as a
        # known pre-request cancellation, not an uncertain provider charge.
        claim["outcome"]="cutoff_or_handoff_changed_before_request"
        claim["credits"]=0
        state["credit_upper_bounds"].update(monthly=upper[0],daily=upper[1])
        claim["pre_request_health_error"]=type(exc).__name__
        state["handoff_observation"]={}
        state["status"]=claim["outcome"]
        persist(state)
        return claim["outcome"]
    before_request=now_fn()
    midnight=dt.datetime.combine(before_request.date()+dt.timedelta(days=1),dt.time(),UTC)
    deadline_blocked=not deadline_allows(before_request,job_deadline)
    if (before_request>=cutoff or before_request.date()!=now.date() or midnight-before_request<=MIN
        or not disabled_health(latest_health) or deadline_blocked):
        claim["outcome"]="cutoff_or_handoff_changed_before_request"
        claim["credits"]=0
        state["credit_upper_bounds"].update(monthly=upper[0],daily=upper[1])
        if deadline_blocked:
            claim["pre_request_deadline_exceeded"]=True
        # A witnessed re-enabled Worker breaks continuous disabled evidence.
        if not disabled_health(latest_health):
            state["handoff_observation"]={}
        state["status"]=claim["outcome"]
        persist(state)
        return claim["outcome"]
    try:
        data,receipt=selected_get("/events/"+event["id"]+"/odds",{
            "bookmakers":",".join(BOOKMAKERS),"markets":",".join(markets),"oddsFormat":PRICE_FORMAT},key)
        captured=now_fn()
        charge=int(receipt.get("x-requests-last","-1"))
        remaining=int(receipt.get("x-requests-remaining","-1"))
        used=int(receipt.get("x-requests-used","-1"))
        if (not 0<=charge<=len(markets) or used<allowance[0]+charge or remaining<0 or used+remaining!=500
            or captured.date()!=now.date()):
            claim["outcome"]="quota_receipt_uncertain"
            state["budget_halt"]=claim["outcome"]
        else:
            # A runner may be canceled while Git is publishing this response.
            # Retain credential-free, exact debit evidence before downstream
            # parsing or Git operations; never automatically release a claim.
            print("NBA_DEBIT_RECEIPT",json.dumps({
                "schema":"NBA_PAID_DEBIT_RECEIPT_V1",
                "event_id":claim["event_id"],"canonical_id":claim["canonical_id"],
                "claimed_at":claim["claimed_at"],"captured_at":captured.isoformat(),
                "sport":selected_sport,"requested_markets":list(markets),
                "maximum_reserved":len(markets),"provider_used_before":allowance[0],
                "credits":charge,"provider_used_after":used,"provider_remaining":remaining,
                "provider_plan_total":500
            },sort_keys=True),flush=True)
            observe_quota(state,used,remaining,captured)
            claim["credits"]=charge
            claim["provider_used_after"]=used
            upper=credit_upper_bounds(state,used,captured)
            state["credit_upper_bounds"].update(monthly=upper[0],daily=upper[1])
            if upper[0]>MAX_MONTH or upper[1]>(daily_cap if extra_only else ordinary_cap):
                claim["outcome"]="unexpected_external_credit_usage"
                state["budget_halt"]=claim["outcome"]
            else:
                rows=[row for market in markets for row in eligible_rows(data,event,gid,cutoff,captured,market)] if selected_sport=="NBA" else []
                rows=attach_published_models(rows,schedule,captured) if selected_sport=="NBA" else []
                claim["model_comparisons"]=sum(bool(row.get("model_attachment")) for row in rows)
                counts=Counter(row["market_key"] for row in rows)
                claim["verified_rows_by_market"]={market:counts[market] for market in STANDARD_MARKETS}
                claim["market_outcomes"]={market:evaluate(data,event,captured,market)["status"] for market in markets} if selected_sport=="NBA" else {}
                claim["source_pairs_by_market"]={market:evaluate(data,event,captured,market)["fresh_standard_pairs"]
                                                 for market in markets} if selected_sport=="NBA" else {}
                claim["unrequested_markets"]=[market for market in STANDARD_MARKETS if market not in markets]
                claim["outcome"]="verified" if rows else "no_verified_rows"
                claim["rows"]=len(rows)
                # Preserve original earlier-game quotes on Today and Live. The
                # UI labels aged observations saved/archived, never current.
                state["quotes"]=merge_snapshot(state["quotes"],rows,captured)
                # Reference parsing has its own failure boundary. A malformed
                # sportsbook payload never discards valid purchased PP lines.
                try:
                    batch=normalize_response(data,event,gid,reference_schedule,reference_identities+rows,captured,markets,
                        receipt,purpose="market_reference" if optional else "core",stage=reference_stage,sport=selected_sport)
                    state.setdefault("_market_reference_batches",[]).append(batch)
                    refs=batch["quotes"]
                    claim["reference_quote_count"]=len(refs)
                    claim["reference_counts_by_market"]=dict(Counter(q["provider_market"] for q in refs))
                    claim["reference_capture_at"]=captured.isoformat()
                    claim["reference_closing_quotes"]=sum(q["closing_window_observation"] for q in refs)
                    claim["reference_closing_counts_by_market"]=dict(Counter(q["provider_market"] for q in refs if q["closing_window_observation"]))
                    if optional and ordinary_cap-upper[1]<core_budget["protected_remaining_core_credits"]:
                        claim["core_reserve_reduced_by_concurrent_provider_usage"]=True
                    reference_note(state,captured,batch["status"],batch["reason"],
                        sport=selected_sport,
                        last_capture_at=captured.isoformat(),rejected=batch["rejected"],
                        last_observation_at=max((q["observed_at"] for q in refs),default=None))
                    if optional:
                        claim["outcome"]="reference_collected" if refs else "no_reference_rows"
                except (ValueError,TypeError,KeyError,AttributeError) as exc:
                    claim["reference_error"]="normalization_"+type(exc).__name__
                    reference_note(state,captured,"no_verified_pairs",claim["reference_error"],sport=selected_sport)
                    if optional:claim["outcome"]="no_reference_rows"
    except HTTPError as e:
        claim["outcome"]="provider_http_"+str(e.code)
    except Exception as e:
        claim["outcome"]="transport_or_payload_"+type(e).__name__
    state["status"]=claim["outcome"]
    state["generated_at"]=now_fn().isoformat()
    persist(state)
    return claim["outcome"]

def git(*args,check=True):
    try:
        result=subprocess.run(["git",*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              text=True,timeout=GIT_COMMAND_TIMEOUT)
    except subprocess.TimeoutExpired:
        # Never emit the timed-out process's potentially sensitive raw output.
        result=subprocess.CompletedProcess(["git",args[0]],124,stdout="",
            stderr="git command timed out after "+str(GIT_COMMAND_TIMEOUT)+" seconds")
    if check and result.returncode:
        raise RuntimeError("git operation failed: "+args[0]+": "+git_failure_detail(result))
    return result

def git_failure_detail(result):
    """Keep the remote rejection visible without exposing credential strings."""
    value=str(result.stderr or result.stdout or "No Git diagnostic returned")
    value=re.sub(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^\s/@]+(?::[^\s/@]*)?@",r"\1[redacted]@",value)
    value=re.sub(r"(?i)(\b[a-z][a-z0-9+.-]*://[^\s?#]+)[?#][^\s]*",r"\1?[redacted]",value)
    value=re.sub(r"(?im)(authorization\s*[:=]\s*)[^\r\n]+",r"\1[redacted]",value)
    value=re.sub(r"(?i)\b(basic|bearer)\s+[^\s]+",r"\1 [redacted]",value)
    value=re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+)\b","[redacted]",value)
    return value[-1600:].strip()

def persist(state):
    now=clock()
    state["quote_sources"]=sorted({q["source"] for q in state["quotes"]})
    if PARTNER in state["quote_sources"]:state["source"]=BOARD_SOURCE
    archive_path=freeze_board(state["quotes"],now,root=ROOT)
    quote_paths=archive_quotes(state["quotes"],now,root=ROOT)
    try:
        reference_paths=save_collections(ROOT,state,now)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        reference_note(state,now,"storage_unavailable","Reference archive could not be saved: "+type(exc).__name__)
        reference_note(state,now,"storage_unavailable","Reference archive could not be saved: "+type(exc).__name__,sport="NFL")
        # Keep the core capture and debit receipt publishable. Do not serialize
        # raw response bodies into the live PrizePicks board as a fallback.
        state.pop("_market_reference_batches",None)
        status=ROOT/STATUS_PATH
        status.parent.mkdir(parents=True,exist_ok=True)
        status.write_text(json.dumps(collection_status(state,now),indent=2)+"\n")
        reference_paths=[status]
    BOARD.write_text(json.dumps(state,indent=2,ensure_ascii=False)+"\n")
    git("add",BOARD.relative_to(ROOT).as_posix(),archive_path.relative_to(ROOT).as_posix(),
        *(path.relative_to(ROOT).as_posix() for path in quote_paths+reference_paths))
    git("commit","-m","Publish guarded NBA standard prop collector receipt")
    # Three successful rebases permit four pushes. The former loop performed
    # its last rebase then discarded that publishable snapshot without a push.
    # Retry publication only: the provider response and debit stay unchanged.
    for attempt in range(4):
        pushed=git("push","origin","HEAD:main",check=False)
        if pushed.returncode==0:
            return
        print("NBA_PUBLICATION",json.dumps(dict(operation="push",attempt=attempt+1,
              exit_code=pushed.returncode,detail=git_failure_detail(pushed))),flush=True)
        if attempt==3:
            break
        git("fetch","origin","main")
        rebased=git("rebase","origin/main",check=False)
        if rebased.returncode:
            print("NBA_PUBLICATION",json.dumps(dict(operation="rebase",attempt=attempt+1,
                  exit_code=rebased.returncode,detail=git_failure_detail(rebased))),flush=True)
            git("rebase","--abort",check=False)
            raise RuntimeError("snapshot publication conflict; no retry of provider")
    raise RuntimeError("snapshot publication failed after four pushes; no retry of provider")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observe-handoff",action="store_true",help="Record real disabled Worker health only; no API key or provider request")
    args=parser.parse_args()
    try:
        state=safe_state(json.loads(BOARD.read_text()))
        if args.observe_handoff:
            status=observe_handoff(state,persist)
            print("NBA GitHub handoff:",status,flush=True)
            return 0 if status in ("worker_handoff_verified","worker_handoff_waiting_for_elapsed_time") else 1
        key=os.getenv("ODDS_API_KEY","").strip()
        if not key:
            print("missing_key")
            return 1
        raw_deadline=os.getenv("COLLECTOR_PAID_DEADLINE","")
        deadline=when(raw_deadline) if raw_deadline else None
        if raw_deadline and not deadline:
            raise ValueError("invalid collector deadline")
        schedule=json.loads(SCHEDULE.read_text())
        identities=read_frozen_identity_rows(ROOT,clock())
        nfl_context=read_nfl_context(ROOT,clock())
        for _ in range(4):
            status=once(key,state,schedule,persist,identity_rows=identities,nfl_context=nfl_context,job_deadline=deadline)
            print("NBA GitHub collector:",status,flush=True)
            if status not in ("verified","no_verified_rows","reference_collected","no_reference_rows"):
                return 0 if status in EXPECTED_STOPS else 1
        return 0
    except HTTPError as e:
        print("HTTP error:",e.code)
    except Exception as e:
        print("Collector failed:",type(e).__name__)
    return 1

if __name__=="__main__":
    raise SystemExit(main())
