"""Dormant seven-slate NBA backup pilot. No provider access without a durable claim."""
import argparse
import datetime as dt
import json
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import urllib.parse
import urllib.request

from iphone_bot import nba_free_backup as backup
from iphone_bot import fetch_prizepicks as provider
from iphone_bot.one_time_prizepicks_recovery import NoRedirect

LIMIT=7
MAX_CREDITS=10
MAX_TOTAL=70
MAX_OBSERVATION=dt.timedelta(minutes=30)
RECEIPT=Path("docs/nba_independent_backup_pilot_ledger.json")
PUBLIC=Path("docs/dames-picks/nba-free-backup.json")
APP_ID="nba-independent-backup-seven-slate-v1"
URL="https://prizepicksapi.com"
MARKETS={"PTS","REB","AST","PRA"}


class Closed(Exception):
    """A redacted guard status; never emits provider messages or tokens."""


def read(path):
    return json.loads(Path(path).read_text())


def day_bounds(now,cfg):
    starts=provider.timeparse(cfg.get("starts_at"))
    expires=provider.timeparse(cfg.get("expires_at"))
    if not starts or not expires or not starts<=now<expires or expires-starts>dt.timedelta(days=14):
        raise Closed("PILOT_OUTSIDE_APPROVED_WINDOW")
    return starts,expires


def authorization(env, now):
    if env.get("NBA_BACKUP_PILOT_APPROVED")!="true":
        raise Closed("DORMANT_APPROVAL_NOT_PRESENT")
    if env.get("GITHUB_RUN_ATTEMPT")!="1" or not re.fullmatch(r"[0-9]+",env.get("GITHUB_RUN_ID","")):
        raise Closed("NO_RETRY_OR_INVALID_RUN")
    try:
        consent=json.loads(env["NBA_BACKUP_PILOT_CONSENT"])
        billing=json.loads(env["NBA_BACKUP_PILOT_BILLING_EVIDENCE"])
    except (ValueError,TypeError,KeyError):
        raise Closed("MISSING_APPROVAL_OR_BILLING_EVIDENCE") from None
    if consent.get("id")!=APP_ID or consent.get("existingPrepaidAllowed") is not True or (
            consent.get("maxSlates"),consent.get("maxPerSlate"),consent.get("maxCredits"))!=(LIMIT,MAX_CREDITS,MAX_TOTAL):
        raise Closed("APPROVAL_NOT_FOR_BOUNDED_EXISTING_BALANCE")
    starts,expires=day_bounds(now,consent)
    checked=provider.timeparse(billing.get("checked_at"))
    valid=provider.timeparse(billing.get("valid_until"))
    if (billing.get("approval_id")!=APP_ID or billing.get("provider")!="prizepicksapi.com"
            or billing.get("plan")!="FREE" or billing.get("overage_enabled") is not False
            or billing.get("auto_topup_enabled") is not False or billing.get("new_charges_disabled") is not True
            or billing.get("providerHardStopWhenBalancesExhausted") is not True
            or type(billing.get("verifiedExistingCredits")) is not int or billing["verifiedExistingCredits"]<MAX_TOTAL
            or not checked or not valid or not starts<=checked<=now<valid<=expires
            or not isinstance(billing.get("keySha256"),str) or not re.fullmatch(r"[a-f0-9]{64}",billing["keySha256"])
            or not isinstance(billing.get("providerEvidenceReference"),str)
            or not billing["providerEvidenceReference"].strip()):
        raise Closed("EXISTING_CREDITS_ONLY_PROVIDER_STOP_NOT_VERIFIED")
    return env["GITHUB_RUN_ID"]


def fixtures(schedule,now):
    games={}
    for g in schedule.get("games",[]):
        start=provider.timeparse(g.get("start"))
        if start and start>now and backup.date(start)==backup.date(now) and g.get("id"):
            if g.get("game") in games and games[g["game"]]!=g:
                raise Closed("SCHEDULE_AMBIGUOUS")
            games[g["game"]]=g
    return games


def native_ready(native, health, games, now):
    # Don't charge the fallback when fresh canonical native quotes already cover all upcoming games.
    if (native.get("status")!="LIVE_NATIVE_PRIZEPICKS_LINES" and
            not (str(native.get("source","")).lower().startswith("native") and native.get("provider_status")=="fresh")):
        return False
    covered=set()
    for o in native.get("board_offers",[]):
        g=games.get(o.get("game"))
        observed=provider.timeparse(o.get("observed_at"))
        tip=provider.timeparse(o.get("starts_at"))
        if g and tip and observed and dt.timedelta(0)<=now-observed<=MAX_OBSERVATION and observed<tip:
            schedule_tip=provider.timeparse(g.get("start"))
            teams={g.get("away_abbreviation"),g.get("home_abbreviation")}
            if (tip==schedule_tip and {o.get("team"),o.get("opponent")}==teams
                    and o.get("more_tier")==o.get("less_tier")=="standard" and o.get("stat") in MARKETS):
                covered.add(g["id"])
    return bool(games) and covered=={g["id"] for g in games.values()}


def check_window(schedule,native,health,injuries,now):
    games=fixtures(schedule,now)
    if not games:
        raise Closed("NO_UPCOMING_ET_SLATE")
    all_tips = [start for g in schedule.get("games", [])
                if (start := provider.timeparse(g.get("start"))) and backup.date(start) == backup.date(now)]
    tip=min(all_tips)
    remaining=tip-now
    if not dt.timedelta(minutes=15)<=remaining<=dt.timedelta(hours=2):
        raise Closed("SLATE_OUTSIDE_BACKUP_WINDOW")
    if native_ready(native,health,games,now):
        raise Closed("NATIVE_FRESH_SKIP")
    checked=provider.timeparse(health.get("checked_at"))
    # A verified access denial remains relevant throughout the native retry pause.
    evidence_age=dt.timedelta(hours=6 if health.get("http_status") in (401,403) else 2)
    if (health.get("status")!="NATIVE_REFRESH_FAILED_PRIOR_SNAPSHOT_PRESERVED"
            or health.get("fresh_quotes_published") is not False or not checked
            or not dt.timedelta(0)<=now-checked<=evidence_age):
        raise Closed("NATIVE_OUTAGE_NOT_RECENTLY_VERIFIED")
    backup.validate_injuries(injuries,now)


def attempts(ledger):
    if ledger.get("scope")!=APP_ID or not isinstance(ledger.get("attempts"),list):
        raise Closed("PILOT_LEDGER_INVALID")
    seen_days=set()
    seen_runs=set()
    for row in ledger["attempts"]:
        day=row.get("date")
        run=row.get("run")
        claim=provider.timeparse(row.get("claimedAt"))
        if (not isinstance(day,str) or not isinstance(run,str) or not re.fullmatch(r"[0-9]+",run)
                or not claim or backup.date(claim)!=day or day in seen_days or run in seen_runs
                or row.get("maxCredits")!=MAX_CREDITS or row.get("status") not in
                ("CLAIMED_NO_RETRY","PUBLISHED_SAMPLE","STOPPED_NO_REQUEST","FAILED_PRIOR_SAMPLE_PRESERVED")):
            raise Closed("PILOT_LEDGER_INVALID")
        seen_days.add(day)
        seen_runs.add(run)
    if len(seen_days)>LIMIT or len(seen_days)*MAX_CREDITS>MAX_TOTAL:
        raise Closed("PILOT_LEDGER_OVER_LIMIT")
    return ledger["attempts"]


def claim(ledger,now,run):
    prior=attempts(ledger)
    if len(prior)>=LIMIT:
        raise Closed("PILOT_SEVEN_SLATES_COMPLETE")
    if any(r["date"]==backup.date(now) or r["run"]==run for r in prior):
        raise Closed("SLATE_ALREADY_RESERVED_NO_RETRY")
    return {**ledger,"attempts":[*prior,
                 dict(date=backup.date(now),run=run,claimedAt=now.isoformat(),maxCredits=MAX_CREDITS,
                      status="CLAIMED_NO_RETRY")]}


def claim_is_remote(ledger):
    # The exact claim must exist on origin/main, not just in a local file or stale run branch.
    try:
        raw=subprocess.check_output(["git","show",f"refs/remotes/origin/main:{RECEIPT}"],
                                    stderr=subprocess.DEVNULL)
        return json.loads(raw)==ledger
    except (OSError,subprocess.SubprocessError,ValueError):
        return False


def supplier_request(key):
    route="/api/v1/projections?"+urllib.parse.urlencode(provider.standard_query(limit=1000))
    opener=urllib.request.build_opener(NoRedirect())
    cost_request=urllib.request.Request(URL+"/api/v1/credit-costs?"+urllib.parse.urlencode({"path":route}))
    with opener.open(cost_request,timeout=8) as reply:
        estimated=json.load(reply).get("quoted_credits")
        if reply.status!=200 or type(estimated) is not int or estimated!=MAX_CREDITS:
            raise Closed("NO_PROVIDER_CALL_PRICE_MISMATCH")
    headers={"Authorization":"Bearer "+key,"Accept":"application/json",
             "X-User-Request":"Owner-approved seven-slate NBA backup, one bounded comparison page"}
    call=urllib.request.Request(URL+route,headers=headers)
    # One call only; no retries for 401/403/429/5xx, timeouts, or invalid payloads.
    with opener.open(call,timeout=28) as reply:
        if (reply.status!=200 or reply.headers.get("X-Usage-Unit")!="credits"
                or int(reply.headers.get("X-Credits-Cost","-1"))!=MAX_CREDITS):
            raise Closed("PROVIDER_CHARGE_RECEIPT_UNEXPECTED")
        raw=reply.read(5000001)
        if len(raw)>5000000:
            raise Closed("PROVIDER_RESPONSE_TOO_LARGE")
        return json.loads(raw)


def files():
    return (read("docs/nba_schedule.json"),read("docs/prizepicks.json"),
            read("docs/prizepicks_refresh_health.json"),
            read(os.environ.get("NBA_BACKUP_INJURY_CONTEXT","docs/injury_context.json")))


def obtain(ledger, run, now):
    prior=attempts(ledger)
    held=prior[-1] if prior else {}
    if (held.get("run")!=run or held.get("date")!=backup.date(now)
            or held.get("status")!="CLAIMED_NO_RETRY" or not claim_is_remote(ledger)):
        raise Closed("NO_DURABLE_EXACT_CLAIM")
    reached=False
    try:
        schedule,native,health,injury=files()
        check_window(schedule,native,health,injury,now)
        key=os.environ.get("PRIZEPICKS_API_KEY","").strip()
        billing=json.loads(os.environ["NBA_BACKUP_PILOT_BILLING_EVIDENCE"])
        if not key or sha256(key.encode()).hexdigest()!=billing["keySha256"]:
            raise Closed("VERIFIED_EXISTING_PROVIDER_KEY_UNAVAILABLE")
        tmp=Path(os.environ["RUNNER_TEMP"])
        try:
            fd=os.open(tmp/f"nba-backup-{run}.spent",os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        except FileExistsError:
            raise Closed("RUN_ALREADY_CONTACTED_PROVIDER_NO_RETRY") from None
        reached=True
        page=supplier_request(key)
        new=backup.build(page,schedule,read("docs/ai_projection_fallback.json"),injury,backup.clock(),
                         slate_day=backup.date(now),max_observation_age=MAX_OBSERVATION)
        if not new["rows"]:
            raise Closed("NO_VERIFIED_FRESH_COMPARISONS")
        with_meta={**new,"scope":"BOUNDED_COMPARISON_SAMPLE_ONLY","approvedWorstCaseCredits":MAX_CREDITS,
                   "lineFreshnessMaxMinutes":30,"verifiedRankedBoard":False}
        backup.write(PUBLIC,with_meta)
        result=dict(status="PUBLISHED_SAMPLE",rowCount=len(new["rows"]),gamesCovered=new["gamesCovered"],
                    eventSourceFreshnessMaxMinutes=30)
    except Exception as exc:
        result=dict(status="FAILED_PRIOR_SAMPLE_PRESERVED" if reached else "STOPPED_NO_REQUEST",
                    reason=str(exc) if isinstance(exc,Closed) else "SOURCE_OR_SAMPLE_CHECK_FAILED")
    return {**ledger,"attempts":[*prior[:-1],{**held,**result}]}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=("claim","fetch"))
    args=ap.parse_args()
    now=backup.clock()
    try:
        run=authorization(os.environ,now)
        ledger=read(RECEIPT)
        if args.mode=="claim":
            # Avoid any credit reservation on unsupported hours, non-game days, or verified native availability.
            check_window(*files(),now)
            result=claim(ledger,now,run)
        else:
            result=obtain(ledger,run,now)
        backup.write(RECEIPT,result)
        print(json.dumps({"status":result["attempts"][-1]["status"],
                          "consumedSlates":len(result["attempts"]),
                          "maximumReservedCredits":len(result["attempts"])*MAX_CREDITS}))
    except Closed as exc:
        print(json.dumps({"status":"BLOCKED_OR_NOT_NEEDED_NO_PROVIDER_CALL","reason":str(exc)}))
        return 2
    except (ValueError,KeyError,TypeError,OSError):
        print(json.dumps({"status":"BLOCKED_OR_NOT_NEEDED_NO_PROVIDER_CALL","reason":"INVALID_OR_MISSING_LOCAL_DATA"}))
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main())
