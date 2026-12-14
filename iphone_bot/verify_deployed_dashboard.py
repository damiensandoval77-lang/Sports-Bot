"""Read-only public GitHub Pages deployment canary.

Runs on an independent GitHub runner, never uses provider API credits, and
does not treat repository files or passing unit tests as proof of deployment.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo

from iphone_bot.current_standard_source_health import check as check_standard_source

DEFAULT_SITE="https://damiensandoval77-lang.github.io/Sports-Bot/"
ROOT=Path(__file__).resolve().parents[1]
STATUS=ROOT/"docs/deployed_dashboard_probe.json"
UTC=dt.timezone.utc
NON_FAILURE_STATES={"READY","WAITING_FOR_CAPTURE"}

def fetch(url,timeout=15):
    request=urllib.request.Request(
        url,headers={"User-Agent":"SportsBot-Deployment-Canary/1.0",
                     "Accept":"text/html,application/json","Cache-Control":"no-cache"})
    with urllib.request.urlopen(request,timeout=timeout) as response:
        # Public static files only; never retrieve sensitive endpoints.
        if response.status != 200:
            raise ValueError("Unexpected HTTP status "+str(response.status))
        payload=response.read(9_000_001)
        if len(payload)>9_000_000:
            raise ValueError("Public response exceeds 9 MB safety limit")
        return payload.decode("utf-8")

def evaluate(site,html,board,now=None,*,classic_html="",schedule=None,coverage=None):
    now=now or dt.datetime.now(UTC)
    failed=[]
    def check(ok,reason):
        if not ok:failed.append(reason)
    check('data-app-shell="simple"' in html and
          'simple-app.js?' in html and 'simple-today.js?' in html,
          "DEPLOYED_HTML_MISSING_CURRENT_APP_SHELL")
    # Cards are rendered by the lazy classic frame; the public shell has its
    # own assets and must not be mistaken for the retired inline dashboard.
    check('feeds.js?bundle=' in classic_html,
          "DEPLOYED_HTML_MISSING_NEW_PRIZEPICKS_HANDOFF")
    check("m.nba(" in classic_html,
          "DEPLOYED_HTML_MISSING_VERIFIED_CARD_CONVERTER")
    check('id="cards"' in classic_html,"DEPLOYED_HTML_MISSING_AI_BOARD")
    check('m.nbaStandardQuotes(' in classic_html and 'nba_odds_github_board.json' in classic_html,
          "DEPLOYED_HTML_MISSING_CURRENT_STANDARD_SOURCE")
    html_verified=not failed
    today=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    schedule_valid=(isinstance(schedule,dict) and isinstance(schedule.get("games"),list)
                    and schedule.get("coverage_complete") is True
                    and isinstance(schedule.get("dates_eastern"),list)
                    and today in schedule["dates_eastern"])
    check(schedule_valid,"PUBLIC_OFFICIAL_SCHEDULE_UNVERIFIED")
    source=check_standard_source(board,schedule if schedule_valid else {"games":[]},coverage,now)
    failed.extend(source["errors"])
    check(source["missing_due_games"]==0,"PUBLIC_STANDARD_CAPTURE_MISSING_DUE_GAME")
    model_gaps=[g["game_id"] for g in source["games"]
                if g["capture_due"] and not g["frozen_research_comparisons"]]
    check(not model_gaps,"PUBLIC_RESEARCH_COMPARISONS_MISSING_DUE_GAME")
    waiting=source["status"]=="WAITING_FOR_CAPTURE"
    return {"status":"DEGRADED" if failed else "WAITING_FOR_CAPTURE" if waiting else "READY",
            "reasons":failed,"matched_offers":source["frozen_research_comparisons"],
            "matched_by_game":{g["game"]:g["frozen_research_comparisons"] for g in source["games"]
                               if g["frozen_research_comparisons"]},
            "standard_source":source,"html_deployment_verified":html_verified,
            "research_model_missing_due_games":model_gaps,
            "provider_board_complete":False,"all_players_and_lines_verified":False,
            "calibrated_probability_available":False,
            "model_certification_state":"NOT_CERTIFIED",
            "html_handoff_present":'feeds.js?bundle=' in classic_html,
            "scope":"Current public shell and renderer, independent upcoming NBA schedule, shared saved standard quotes and exact frozen research comparisons.",
            "note":"Waiting is not complete capture. A saved source line is not a model forecast. Research comparisons do not certify calibrated accuracy; browser rendering and full historical capture coverage are separate checks."}

def run(site,now=None,request=fetch):
    now=now or dt.datetime.now(UTC)
    if urlparse(site).scheme!="https" or not urlparse(site).hostname:
        raise ValueError("Only HTTPS public dashboard URL is permitted")
    parts=urlparse(site)
    path=parts.path.rstrip("/")
    for suffix in ("/dames-picks/classic.html","/dames-picks/index.html","/dames-picks"):
        if path.endswith(suffix):
            path=path[:-len(suffix)];break
    base=urlunparse((parts.scheme,parts.netloc,path+"/","","",""))
    errors=[]
    try:
        html=request(urljoin(base,"dames-picks/"))
    except (OSError,ValueError,UnicodeError) as exc:
        html=""
        errors.append("PUBLIC_DASHBOARD_HTTP_FAILED:"+type(exc).__name__)
    try:
        classic_html=request(urljoin(base,"dames-picks/classic.html"))
    except (OSError,ValueError,UnicodeError) as exc:
        classic_html=""
        errors.append("PUBLIC_CLASSIC_RENDERER_HTTP_FAILED:"+type(exc).__name__)
    sources={}
    for key,name in (("board","nba_odds_github_board.json"),("schedule","nba_schedule.json"),
                     ("coverage","automatic_line_coverage.json")):
        try:sources[key]=json.loads(request(urljoin(base,name)))
        except (OSError,ValueError,UnicodeError) as exc:
            sources[key]={}
            errors.append("PUBLIC_"+key.upper()+"_JSON_HTTP_FAILED:"+type(exc).__name__)
    report=evaluate(site,html,sources["board"],now,classic_html=classic_html,
                    schedule=sources["schedule"],coverage=sources["coverage"])
    report["checked_at"]=now.isoformat()
    report["site_url"]=base
    report["reasons"]=sorted(set(errors+report["reasons"]))
    if report["reasons"]:report["status"]="DEGRADED"
    # Do not claim rendered cards: browser execution is a separate proof.
    report["browser_render_verified"]=False
    return report

def run_with_retry(site, attempts=3, delay=20, probe=run, sleep=time.sleep):
    """Allow Pages propagation, retaining every failed observation as evidence.

    Only public static files are fetched. Exhaustion remains a real failure.
    """
    if not 1 <= attempts <= 3 or not 0 <= delay <= 20:
        raise ValueError("Canary retry budget exceeded")
    observations=[]
    for attempt in range(attempts):
        result=probe(site)
        observations.append({key: result.get(key) for key in
                             ("checked_at", "status", "reasons", "matched_offers")})
        if result["status"] in NON_FAILURE_STATES or attempt == attempts-1:
            break
        sleep(delay)
    return {**result, "attempt_count":len(observations), "attempts":observations}

def main():
    site=os.environ.get("SPORTS_BOT_PUBLIC_SITE_URL",DEFAULT_SITE)
    result=run_with_retry(site)
    STATUS.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print("PUBLIC DEPLOYMENT CHECK:",json.dumps(result,sort_keys=True))
    if result["status"] not in NON_FAILURE_STATES:
        sys.exit(1)

if __name__=="__main__":
    main()
