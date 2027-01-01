"""Independent real Chromium check of the deployed Sports-Bot AI cards.

Unlike source-file or HTTP checks, this executes the public site's JavaScript
and verifies genuine provider line + AI projection elements in rendered DOM.
No account secrets, wagers, paid provider calls, or stored browser sessions.
"""
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"docs/browser_card_probe.json"
URL=os.environ.get("SPORTS_BOT_PUBLIC_SITE_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")
EXPECTED={"Cleveland Cavaliers @ Charlotte Hornets",
          "Los Angeles Lakers @ Atlanta Hawks",
          "Washington Wizards @ Detroit Pistons",
          "Memphis Grizzlies @ Toronto Raptors",
          "Indiana Pacers @ Dallas Mavericks",
          "Denver Nuggets @ Houston Rockets",
          "San Antonio Spurs @ Phoenix Suns",
          "New Orleans Pelicans @ Golden State Warriors"}

READINESS_PHASES={
    "source_readiness":("dashboard_complete","today_api","game_lines_api"),
    "evidence_readiness":("roster_ready","forecast_archive_ready","market_snapshot_usable"),
}
READINESS_SNAPSHOT="""() => {
  const read=fn=>{try{return fn()}catch{return null}},source=read(()=>window.DS5DashboardSource?.()),
    archive=read(()=>window.DS5ModelOnlySnapshot?.()),market=read(()=>window.DS5MarketCacheSnapshot?.()?.NBA),
    roster=read(()=>window.DS5ModelCards?.rosterStatus?.()),loader=read(()=>window.DS5ModelArchiveStatus?.());
  return {document_state:document.readyState,simple_app:!!document.querySelector('#simple-app'),
    source_status:source?.status??null,source_sport:source?.league??null,roster_status:roster,
    archive_status:archive?.status??null,archive_predictions:Array.isArray(archive?.predictions)?archive.predictions.length:null,
    archive_loader:loader,market_status:market?.status??null,market_quotes:Array.isArray(market?.quotes)?market.quotes.length:null,
    predicates:{dashboard_complete:source?.status==='complete',today_api:!!window.DamesToday,game_lines_api:!!window.DS5GameLines,
      roster_ready:roster==='ready',forecast_archive_ready:archive?.status==='IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE',
      market_snapshot_usable:['available','empty'].includes(market?.status)}};
}"""


def readiness_diagnostics(snapshot,phase):
    """Describe failed predicates without relaxing or inferring readiness."""
    snapshot=snapshot if isinstance(snapshot,dict) else {}
    predicates=snapshot.get("predicates")
    predicates=predicates if isinstance(predicates,dict) else {}
    required=READINESS_PHASES.get(phase,())
    return dict(phase=phase,readiness=snapshot,
                blocked_predicates=[name for name in required if predicates.get(name) is not True])


def capture_readiness(page):
    try:
        return page.evaluate(READINESS_SNAPSHOT)
    except Exception as error:
        return {"diagnostic_error":type(error).__name__+":"+str(error)[:160]}


class BrowserProbeFailure(RuntimeError):
    def __init__(self,phase,error,diagnostics):
        super().__init__(f"{phase}: {type(error).__name__}: {str(error)[:240]}")
        self.diagnostics=diagnostics


def _public_resource(url):
    # Public diagnostics need only the requested filename, never query strings.
    name=Path(urlsplit(url).path).name
    return name if name.endswith((".json",".js")) else None

def slate_requirements(games, now):
    """The full slate stays visible; capture is due 30 minutes before tip."""
    today=now.astimezone(ZoneInfo("America/New_York")).date()
    expected,upcoming,due,window_open=set(),set(),set(),set()
    for game in games:
        try:
            start=dt.datetime.fromisoformat(game["start"].replace("Z","+00:00"))
        except (KeyError,TypeError,ValueError):
            continue
        if start.tzinfo is None or not game.get("game") or start.astimezone(ZoneInfo("America/New_York")).date()!=today:
            continue
        name=game["game"];expected.add(name)
        if start>now:
            upcoming.add(name)
            if start-now<=dt.timedelta(hours=6):window_open.add(name)
            if start-now<=dt.timedelta(minutes=30):due.add(name)
    return expected,upcoming,due,window_open


def assess(board_count,labels,tiles,errors,now,per_game=None,simulation_count=None,standard_lines=0,model_chances=0,diagnostics=None,expected_games=None,required_upcoming=None,all_upcoming=None,collection_window_open=None):
    reasons=[]
    if errors:reasons.append("UNHANDLED_JS_ERRORS")
    expected=set(EXPECTED if expected_games is None else expected_games)
    upcoming=set(expected if required_upcoming is None else required_upcoming)
    if not upcoming.issubset(expected):
        reasons.append("UPCOMING_GAME_NOT_IN_OFFICIAL_SCHEDULE")
    if upcoming and board_count==0:
        reasons.append("NO_RENDERED_PRIZEPICKS_AI_CARDS")
    if upcoming and standard_lines==0:
        reasons.append("NO_RENDERED_VERIFIED_STANDARD_LINES")
    if upcoming and model_chances==0:
        reasons.append("NO_RENDERED_NEW_AI_CHANCES")
    missing=sorted(expected-set(tiles))
    if missing:
        reasons.append("OFFICIAL_NBA_GAMES_MISSING_NAVIGATION")
    unmatched=sorted(game for game in upcoming if per_game is not None and per_game.get(game,0)<1)
    if unmatched:
        reasons.append("SCHEDULED_GAME_WITHOUT_RENDERED_PP_AI_CARDS")
    future=set(upcoming if all_upcoming is None else all_upcoming)
    waiting=sorted(game for game in future-upcoming if not per_game or per_game.get(game,0)<1)
    phase=("COLLECTING" if set(waiting)&set(collection_window_open or ()) else "WAITING_FOR_CAPTURE_WINDOW") if waiting else "COMPLETE_FOR_CHECKED_SCOPE"
    return {
        "checked_at":now.isoformat(),
        "status":"DEGRADED" if reasons else phase if waiting else "READY",
        "browser_render_verified":not reasons,
        "capture_phase":phase,
        "waiting_for_capture_games":waiting,
        "all_upcoming_games_have_rendered_comparisons":bool(future) and all((per_game or {}).get(game,0)>0 for game in future),
        "rendered_ai_cards":board_count,
        "rendered_verified_standard_lines":standard_lines,
        "rendered_new_ai_chances":model_chances,
        "diagnostics":diagnostics or {},
        "line_and_projection_cards":len(labels),
        "rendered_20k_simulation_cards":simulation_count,
        "game_tiles_seen":sorted(set(tiles)),
        "scheduled_game_count":len(expected),
        "upcoming_game_count":len(future),
        "capture_due_game_count":len(upcoming),
        "upcoming_games_checked":sorted(upcoming),
        "missing_official_games":missing,
        "games_without_rendered_matches":unmatched,
        "rendered_matches_by_game":per_game or {},
        "reasons":reasons,
        "browser_errors":errors[:8],
        "public_site":URL,
        "note":"Executed public browser DOM; research matches, not verified wagering picks or complete vendor coverage."
    }

def probe():
    """Check the visible Today cards against their published source records."""
    from playwright.sync_api import sync_playwright
    from scripts.simple_app_contract import assert_simple_shell, select_sport
    now=dt.datetime.now(dt.timezone.utc)
    errors=[]
    phase="browser_setup"
    phase_trace=[]
    resource_failures=[]
    started=time.monotonic()

    def enter(name):
        nonlocal phase
        phase=name
        phase_trace.append(dict(phase=name,elapsed_ms=round((time.monotonic()-started)*1000)))

    def request_failed(request):
        resource=_public_resource(request.url)
        if resource and len(resource_failures)<16:
            resource_failures.append(dict(resource=resource,error=str(request.failure or "request failed")[:160]))

    def response_received(response):
        resource=_public_resource(response.url)
        if resource and response.status>=400 and len(resource_failures)<16:
            resource_failures.append(dict(resource=resource,http_status=response.status))
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=["--no-sandbox"],
                                   executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        try:
            page=browser.new_page(viewport={"width":390,"height":844},
                                  locale="en-US",timezone_id="America/New_York")
            page.on("pageerror",lambda e:errors.append(str(e)[:240]))
            page.on("requestfailed",request_failed)
            page.on("response",response_received)
            enter("public_navigation")
            response=page.goto(URL,wait_until="domcontentloaded",timeout=45000)
            if response is None or response.status!=200:raise RuntimeError("Public DS5 HTTP status not 200")
            enter("simple_shell")
            page.locator("#simple-app").wait_for(timeout=45000)
            if not "Dame’s Picks" in page.title():
                raise RuntimeError("DS5 parent brand missing")
            assert_simple_shell(page)
            select_sport(page,"NBA")
            enter("source_readiness")
            page.wait_for_function("() => window.DS5DashboardSource?.().status==='complete' && !!window.DamesToday && !!window.DS5GameLines",timeout=60000)
            enter("evidence_readiness")
            page.wait_for_function("""() => window.DS5ModelCards?.rosterStatus?.()==='ready' &&
                window.DS5ModelOnlySnapshot?.()?.status==='IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE' &&
                ['available','empty'].includes(window.DS5MarketCacheSnapshot?.()?.NBA?.status)""",timeout=45000)
            enter("today_rendering")
            # Wait for the actual alternate feed attempt before enumerating the
            # mixed board. The adapter still excludes stale/withdrawn offers.
            page.wait_for_function("() => !!window.DamesToday?.unifySlate && window.DamesGoblinLines?.version()>0",timeout=20000)
            page.evaluate("() => window.DamesToday.refresh()")
            # Test both views. The default must only show priced tiles when
            # prices exist. Check every forecast in the expanded view below.
            default_error=page.evaluate("""()=>{
              const summary=document.querySelector('#app-props-status').dataset;
              return Number(summary.quotes)>0 && !!document.querySelector('#app-props-list [data-record-kind=forecast]');
            }""")
            # The compact app keeps the availability switch inside Filters.
            # Open the real control before deciding whether the expanded view
            # exists; a closed details panel is not an absent forecast view.
            filters=page.locator("#app-today .simple-filter-panel")
            filters.wait_for(state="visible",timeout=15000)
            if filters.get_attribute("open") is None:
                filters.locator("summary").click()
            expand=page.get_by_role("button",name="All projections",exact=True)
            if expand.is_visible():
                expand.click()
                if expand.get_attribute("aria-pressed")!="true":
                    raise RuntimeError("Cannot open complete forecast view")
            filters.get_by_role("button",name="Done",exact=True).click()
            # Today is paginated by player. Read every visible page before
            # assessing coverage; the old classic button.pick selector was
            # permanently empty after cards became grouped market tiles.
            more=page.locator("#app-today .simple-more")
            for _ in range(200):
                if not more.is_visible():break
                before=page.locator("#app-props-list .simple-player-card").count()
                more.click()
                page.wait_for_function("count => document.querySelectorAll('#app-props-list .simple-player-card').length>count",arg=before,timeout=10000)
            else:raise RuntimeError("Today pagination did not finish within the public card bound")
            obs=page.evaluate("""() => {
              const source=window.DS5DashboardSource(),now=Date.now(),day=window.DamesToday.etDay(now);
              const slate=window.DamesToday.buildSlate(source,now,{day,
                market:window.DS5MarketCacheSnapshot?.()||{},archive:window.DS5ModelOnlySnapshot?.(),
                collect:window.DS5GameLines.collect,modelOnlyMatches:window.DS5CurrentSlate?.modelOnlyMatches,
                modelCards:window.DS5ModelCards,officialOut:(p,g,t)=>window.DS5OfficialAvailability?.out(p,g,t)===true,
                listed:(p,g,t)=>window.DS5OfficialAvailability?.listed?.(p,g,t)});
              const helper=window.DamesGoblinLines,report=helper.snapshot();
              const alternates=helper.records(report,source,{day,now});
              const predictions=helper.combinedRows(report,source,{day,now,availability:window.DS5OfficialAvailability});
              const expected=window.DamesToday.unifySlate(slate,alternates,predictions).records;
              const used=new Set(),perGame={},quotesByGame={},names=[],problems=[];
              const alternateIds=new Set(alternates.map(r=>r.goblinCandidateId)),renderedAlternateIds=new Set();
              const sourceTier=p=>p.kind==='forecast'?'':p.marketTier==='goblin'?'goblin':'standard';
              // Ensure mixed rendering cannot silently drop a standard quote.
              if(slate.records.filter(p=>p.kind==='quote').length!==expected.filter(p=>sourceTier(p)==='standard').length)
                problems.push('standard source quotes missing from mixed pool');
              const cards=[...document.querySelectorAll('#app-props-list .simple-player-card .ds5-nfl-market-tile')];
              let standard=0,chances=0,modeled=0,quoteOnly=0,goblin=0;
              const finite=x=>typeof x==='number'&&Number.isFinite(x);
              // An unpriced Today forecast can show the learner's selected model rather
              // than the original A. Derive the expected number independently of the DOM.
              // Keep original quote, research, paused, and Goblin comparisons untouched.
              function expectedProjection(p,learning){
                const base=p.projection;
                if(p.kind!=='forecast'||p.line!==null||p.researchOnly||p.paused||p.marketTier==='goblin'||
                   !Number.isFinite(base)||typeof learning?.resolve!=='function')return base;
                const q=learning.resolve(p,'NBA');
                if(!q||q.chosen==='A')return base;
                if(['live','final'].includes(p.game.state)||q.sport!=='NBA'||String(q.game)!==String(p.game.id)||!p.playerId||String(q.pid)!==String(p.playerId)||
                   q.team!==p.team||![q.stat,q.label].includes(p.stat)||q.line!==null||
                   Date.parse(q.start)!==Date.parse(p.game.start)||!Number.isFinite(q.models?.A)||
                   Math.abs(q.models.A-base)>=.0001||!['B','C','D','E'].includes(q.chosen)||
                   !Number.isFinite(q.models[q.chosen]))throw Error('unverified forecast model selection');
                return q.models[q.chosen];
              }
              for(const card of cards){
                const group=card.closest('.simple-player-card'),values={};
                if(!card.getClientRects().length)problems.push('source market is hidden');
                for(const part of card.querySelectorAll('.ds5-nfl-market-values > div'))values[part.querySelector('dt')?.textContent?.trim()]=part.querySelector('dd')?.textContent?.trim();
                const line=values.Line==='—'||values.Line===undefined?null:Number(values.Line);
                const projection=values.Projection==='—'||values.Projection===undefined?null:Number(values.Projection);
                const matches=expected.map((p,i)=>({p,i})).filter(({p})=>String(p.game.id)===group.dataset.gameId&&
                  p.player===card.dataset.sourcePlayer&&String(p.playerId||'')===card.dataset.sourcePlayerId&&
                  (p.team||'')===card.dataset.sourceTeam&&String(p.playerId||'')===String(group.dataset.playerId||'')&&
                  (p.playerId||p.player===group.dataset.player)&&p.stat===card.dataset.stat&&p.line===line&&
                  p.kind===card.dataset.recordKind&&sourceTier(p)===(card.dataset.marketTier||'')&&
                  (sourceTier(p)!=='goblin'||p.goblinCandidateId===card.dataset.offerId));
                if(matches.length!==1){problems.push('source identity or line mismatch: '+JSON.stringify({
                  game:group.dataset.gameId,player:group.dataset.player,sourcePlayer:card.dataset.sourcePlayer,
                  playerId:card.dataset.sourcePlayerId,stat:card.dataset.stat,line,tier:card.dataset.marketTier,
                  offer:card.dataset.offerId,matches:matches.length}));continue;}
                const {p,i}=matches[0];
                if(used.has(i))problems.push('duplicate source market');used.add(i);
                const target=expectedProjection(p,window.DS5Learning);
                if(target===null?projection!==null:!finite(target)||!finite(projection)||Math.abs(projection-target)>.051)problems.push('projection differs from source');
                const game=(p.game.away_name||p.game.away)+' @ '+(p.game.home_name||p.game.home);
                if(sourceTier(p)==='goblin'){
                  goblin++;renderedAlternateIds.add(card.dataset.offerId);
                  const side=card.querySelector('.ds5-nfl-lean')?.textContent.trim();
                  if(side!==(p.goblinSide===1?'More':'Less'))problems.push('Goblin direction differs from source');
                  const chance=card.querySelector('.ds5-nfl-hit-estimate strong')?.textContent.trim();
                  if(finite(p.estimate)&&chance!==Math.round(p.estimate*100)+'%')problems.push('Goblin estimate differs from source');
                  continue;
                }
                if(p.kind!=='quote'||p.book!=='PrizePicks'||!finite(p.line))continue;
                standard++;quotesByGame[game]=(quotesByGame[game]||0)+1;
                if(!finite(p.projection)){quoteOnly++;continue;}
                modeled++;names.push(p.player);perGame[game]=(perGame[game]||0)+1;
                const chance=card.querySelector('.ds5-nfl-hit-estimate strong')?.textContent.trim();
                if(finite(p.estimate)&&chance===Math.round(p.estimate*100)+'%')chances++;
              }
              if(used.size!==expected.length||cards.length!==expected.length)problems.push('eligible source markets not fully rendered');
              if(alternateIds.size!==renderedAlternateIds.size||[...alternateIds].some(id=>!renderedAlternateIds.has(id)))
                problems.push('eligible Goblin offers not fully rendered');
              return {cards:modeled,totalTiles:cards.length,expectedTiles:expected.length,matchedTiles:used.size,
                expectedGoblin:alternateIds.size,renderedGoblin:goblin,alternateFeedAvailable:!!report,
                names,standard,chances,perGame,quoteOnly,quotesByGame,problems,
                games:slate.games.map(g=>({id:g.id,start:g.start,game:(g.away_name||g.away)+' @ '+(g.home_name||g.home)})),
                tiles:[...document.querySelectorAll('#app-today .simple-game')].map(el=>source.games.find(g=>String(g.id)===el.dataset.ds5GameId)).filter(Boolean).map(g=>(g.away_name||g.away)+' @ '+(g.home_name||g.home)),
                sourceStatus:source.status,viewport:{width:innerWidth,height:innerHeight},overflow:document.documentElement.scrollWidth-innerWidth};
            }""")
            # The independent published schedule is the denominator. An empty
            # renderer must not prove its own completeness with an empty list.
            enter("official_schedule")
            schedule=page.request.get(page.url.split('/dames-picks',1)[0]+"/nba_schedule.json").json()
            expected,upcoming,due,window=slate_requirements(schedule.get('games',[]),now)
            day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
            schedule_usable=schedule.get('coverage_complete') is True and day in schedule.get('dates_eastern',[])
            result=assess(obs['cards'],obs['names'],obs['tiles'],errors,now,obs['perGame'],
                          standard_lines=obs['standard'],model_chances=obs['chances'],
                          expected_games=expected,required_upcoming=due,all_upcoming=upcoming,collection_window_open=window,
                          diagnostics={"scheduleUsable":schedule_usable,"viewport":obs['viewport'],"source":obs['sourceStatus'],
                            "phase_trace":phase_trace,"readiness":capture_readiness(page),"resource_failures":resource_failures,
                            "eligible_market_render_problems":obs['problems'],
                            "expected_market_tiles":obs['expectedTiles'],"matched_market_tiles":obs['matchedTiles'],
                            "expected_goblin_offers":obs['expectedGoblin'],"rendered_goblin_offers":obs['renderedGoblin'],
                            "alternate_feed_available":obs['alternateFeedAvailable'],
                            "capture_due_minutes_before_tip":30,"collection_window_hours_before_tip":6})
            result['rendered_quote_only_lines']=obs['quoteOnly'];result['rendered_quotes_by_game']=obs['quotesByGame']
            result['rendered_today_market_tiles']=obs['totalTiles']
            if not schedule_usable:
                result['reasons'].append('OFFICIAL_SLATE_DIAGNOSTICS_MISSING')
            if default_error:result['reasons'].append('TODAY_UNPRICED_TILE_IN_SAVED_LINES')
            if obs['problems']:result['reasons'].append('TODAY_ELIGIBLE_MARKET_RENDER_MISMATCH')
            if obs['overflow']>1:result['reasons'].append('TODAY_PHONE_HORIZONTAL_OVERFLOW')
            if result['reasons']:
                result['status']='DEGRADED';result['browser_render_verified']=False
            return result
        except Exception as error:
            snapshot=capture_readiness(page) if "page" in locals() else {}
            diagnostics=readiness_diagnostics(snapshot,phase)
            diagnostics.update(phase_trace=phase_trace,resource_failures=resource_failures,
                               elapsed_ms=round((time.monotonic()-started)*1000),unhandled_js_errors=errors[:8])
            raise BrowserProbeFailure(phase,error,diagnostics) from error
        finally:browser.close()

def failed_probe(error,now):
    """A failed browser probe gives no evidence of counts or missing games."""
    return {"checked_at":now.isoformat(),"status":"DEGRADED",
            "browser_render_verified":False,"rendered_ai_cards":None,
            "line_and_projection_cards":None,"missing_official_games":None,
            "reasons":["PUBLIC_BROWSER_PROBE_FAILED"],
            "browser_errors":[type(error).__name__+":"+str(error)[:280]],
            "diagnostics":getattr(error,"diagnostics",{}),
            "public_site":URL,
            "note":"The probe did not complete; rendered coverage and missing games are unknown."}

def main():
    now=dt.datetime.now(dt.timezone.utc)
    try:
        output=probe()
    except Exception as e:
        output=failed_probe(e,now)
    REPORT.write_text(json.dumps(output,indent=2,sort_keys=True)+"\n")
    print("PUBLIC BROWSER RENDER:",json.dumps(output,sort_keys=True))
    if output["status"] not in ("READY","WAITING_FOR_CAPTURE_WINDOW","COLLECTING"):
        sys.exit(1)

if __name__=="__main__":
    main()
