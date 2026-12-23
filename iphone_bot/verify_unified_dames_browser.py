"""Independent Chromium test of the ONLY public Dame's Picks NBA+NFL app.

This does not touch provider APIs, wager, fabricate records or read secrets.
Checks real GitHub Pages JavaScript, both league tabs and rendered saved cards.
"""
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"docs/dames-picks/browser_readiness.json"
URL=os.environ.get("DAMES_PICKS_UNIFIED_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")

def assess(nba,nfl,errors, *, app_title, url=URL, now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    reasons=[]
    if "NBA + NFL" not in app_title:reasons.append("NOT_UNIFIED_APP")
    for sport,obs in (("NBA",nba),("NFL",nfl)):
        if obs.get("selected") != sport:reasons.append(sport+"_TAB_NOT_SELECTED")
        if not obs.get("loaded"):reasons.append(sport+"_DATA_NOT_LOADED")
        if obs.get("rows",0)<1:reasons.append(sport+"_NO_SAVED_RECORDS")
        if obs.get("rows",0)>0 and obs.get("rendered",0)<1:reasons.append(sport+"_NO_RENDERED_PICK_CARDS")
        reasons.extend(sport+"_"+reason for reason in assess_market_render(obs.get("market_render",{})))
        # A historical-card-only browser success is not a working LIVE app.
        # The current schedule determines whether a game should have scores
        # and players. A 15-minute tipoff grace permits provider delay.
        expected=obs.get("live_expected")
        if not isinstance(expected,int) or expected<0:
            reasons.append(sport+"_LIVE_COVERAGE_NOT_TESTED")
        elif expected>0:
            if obs.get("live_missing",0)>0:
                reasons.append(sport+"_STARTED_GAMES_MISSING_LIVE_DATA")
            if obs.get("score_missing",0)>0:
                reasons.append(sport+"_STARTED_GAMES_MISSING_SCORES")
            if obs.get("player_missing",0)>0:
                reasons.append(sport+"_STARTED_GAMES_MISSING_PLAYERS")
        # A partially loaded NFL export can still leave many visible cards.
        # The site's own warning must not be masked by a nonzero card count.
        observed_errors=obs.get("errors") or []
        markers=("NFL feed partially loaded","NFL export unavailable",
                 "NFL permanent grading ledgers unavailable") if sport=="NFL" else (
                 "NBA frozen ledger unavailable","NBA standard quote archive unavailable")
        if any(any(marker in str(err) for marker in markers) for err in observed_errors):
            reasons.append(sport+"_REQUIRED_FEED_ERRORS")
    if errors:reasons.append("UNHANDLED_JS_ERRORS")
    return {"checked_at":now.isoformat(),"status":"READY" if not reasons else "DEGRADED",
            "browser_render_verified":not reasons,"site_url":url,
            "app_title":app_title,"NBA":nba,"NFL":nfl,
            "reasons":reasons,"browser_errors":errors[:10],
            "note":"Real merged-app DOM check. Not proof every live prop has a line, that feeds are fresh, or that grades are complete."}

def assess_live_order(observation):
    """Check rendered fixture identities/order independently of the UI sorter."""
    reasons=[]
    if observation.get("selected") != observation.get("sport") or observation.get("mode") != "live":
        reasons.append("LIVE_VIEW_NOT_SELECTED")
    expected=observation.get("expected_ids",[])
    cards=observation.get("cards",[])
    ids=[card.get("id") for card in cards]
    if len(ids)!=len(set(ids)) or set(ids)!=set(expected):
        reasons.append("LIVE_FIXTURE_RENDER_MISMATCH")
    priorities={"in":0,"stale":1,"scheduled":2,"unknown":3,"final":4}
    previous=None
    for card in cards:
        rank=priorities.get(card.get("state"),3)
        try:
            start=dt.datetime.fromisoformat(card.get("start", "").replace("Z","+00:00")).timestamp()
        except (ValueError,TypeError,AttributeError):
            start=float("inf")
        if card.get("state")=="final" and math.isfinite(start):
            start=-start
        key=(rank,start)
        if previous is not None and key<previous:
            reasons.append("LIVE_FIXTURES_OUT_OF_ORDER")
            break
        previous=key
    return list(dict.fromkeys(reasons))


def assess_market_render(obs):
    """Grouped cards must retain every eligible source market exactly once."""
    fields=("expected","rendered","expected_groups","rendered_groups","hidden","missing","unexpected","duplicates")
    if any(type(obs.get(k)) is not int or obs[k]<0 for k in fields):
        return ["MARKET_COVERAGE_NOT_TESTED"]
    if (obs["expected"]!=obs["rendered"] or obs["expected_groups"]!=obs["rendered_groups"] or
            any(obs[k] for k in ("hidden","missing","unexpected","duplicates")) or obs.get("group_order_matches") is not True):
        return ["MARKET_RENDER_MISMATCH"]
    if obs["expected"]==0 and not obs.get("honest_empty"):
        return ["MARKET_EMPTY_STATE_MISSING"]
    return []


def observe_market_render(page):
    return page.evaluate("""() => {
      const source=shown(), cards=[...document.querySelectorAll('#cards .classic-market-tile[data-id]')];
      const expected=source.map(p=>m.key(p)),actual=cards.map(e=>e.dataset.id),want=new Set(expected),got=new Set(actual);
      const groups=new Map();
      for(const p of source){const key=JSON.stringify([p.sport,p.gameId||p.game||p.opponent,p.start,p.playerId||p.player,p.team]);
        if(!groups.has(key))groups.set(key,[]);groups.get(key).push(m.key(p));}
      const renderedGroups=[...document.querySelectorAll('#cards .classic-player-card')];
      const empty=document.querySelector('#cards .empty');
      return {expected:source.length,rendered:cards.length,expected_groups:groups.size,rendered_groups:renderedGroups.length,
        hidden:cards.filter(e=>!e.getClientRects().length||getComputedStyle(e).visibility==='hidden').length,
        missing:expected.filter(id=>!got.has(id)).length,unexpected:actual.filter(id=>!want.has(id)).length,
        duplicates:actual.length-got.size+expected.length-want.size,
        group_order_matches:JSON.stringify([...groups.values()])===JSON.stringify(renderedGroups.map(e=>[...e.querySelectorAll('[data-id]')].map(t=>t.dataset.id))),
        honest_empty:!!empty&&!!empty.getClientRects().length&&empty.textContent.includes('current published feed')&&empty.textContent.includes('No sample data is substituted')};
    }""")


def select_embedded_view(frame, view):
    """Exercise embedded handlers after verifying the real DS5 controls.

    The embedded controls are intentionally hidden by the single app header.
    The public navigation and sport controls are clicked separately in probe().
    """
    if view not in ("board","live","tracker","saved"):
        raise ValueError("Unknown embedded view")
    result=frame.evaluate("""mode => {
      const b=document.querySelector('button[data-view="'+mode+'"]');
      if(!b)return {found:false};
      b.click();
      return {found:true, selected:state.mode};
    }""",view)
    if not result.get("found") or result.get("selected")!=view:
        raise RuntimeError("Embedded "+view+" handler failed to select correct view")

def select_embedded_league(frame, sport):
    """Invoke the saved renderer after the public sport switch is verified."""
    if sport not in ("NBA","NFL"):
        raise ValueError("Unknown embedded sport")
    frame.evaluate("""sport => {
      const button=document.querySelector('button[data-league="'+sport+'"]');
      if(!button)throw new Error('Missing saved renderer sport');
      button.click();
    }""",sport)
    frame.wait_for_function("sport => state.league===sport",arg=sport,timeout=15000)

def observe_live_order(page, sport):
    select_embedded_league(page,sport)
    select_embedded_view(page,"live")
    # Rendering is synchronous. A click throwing inside the application must
    # not pass merely because Tracker's archived cards still remain visible.
    observed=page.evaluate("""sport => {
      const expected=m.currentSlateGames(state.liveGames,sport);
      const byId=new Map(expected.map(g=>[g.sport+"|"+g.gameId,g]));
      return {sport,selected:state.league,mode:state.mode,expected_ids:[...byId.keys()],
        cards:[...document.querySelectorAll('#cards [data-game]')].map(el=>{
          const id=el.dataset.game,g=byId.get(id);
          return {id,state:g?.state,start:g?.start||null,
                  text:el.textContent.slice(0,240)};
        })};
    }""",sport)
    observed["reasons"]=assess_live_order(observed)
    return observed

def finite_display(value, *, unavailable=True):
    if unavailable and value=="—":return True
    if not isinstance(value,str) or not value.strip():return False
    try:return math.isfinite(float(value))
    except ValueError:return False


def valid_market_fields(value):
    estimate=value.get("estimate")
    valid_estimate=estimate=="Not calibrated" or (isinstance(estimate,str) and estimate.endswith("%") and
        finite_display(estimate[:-1],unavailable=False) and 0<=float(estimate[:-1])<=100)
    return (finite_display(value.get("line")) and finite_display(value.get("projection")) and
            value.get("direction") in ("Over","Under","Pass") and valid_estimate)


def assess_confidence(obs):
    reasons=assess_market_render(obs.get("market_render",{}))
    if not isinstance(obs.get("viewport_width"),int) or not 320<=obs["viewport_width"]<=390 or obs.get("overflow",0)>1:
        reasons.append("NBA_CONFIDENCE_PHONE_LAYOUT")
    records=obs.get("records")
    if not isinstance(records,list) or len(records)!=obs.get("market_render",{}).get("expected"):
        return reasons+["NBA_CONFIDENCE_COVERAGE_NOT_TESTED"]
    for record in records:
        card=record.get("card",{})
        expected={field:record.get("expected_"+field) for field in ("line","projection","direction","estimate")}
        if not valid_market_fields(expected):reasons.append("NBA_CONFIDENCE_COVERAGE_NOT_TESTED")
        if not card.get("complete") or not card.get("visible") or not valid_market_fields(card):
            reasons.append("NBA_CONFIDENCE_VISIBLE_METRICS_MISSING")
        for field in ("line","projection","direction"):
            if card.get(field)!=record.get("expected_"+field):
                reasons.append("NBA_CORRECTION_CHANGED_PICK")
        if card.get("estimate")!=record.get("expected_estimate"):
            reasons.append("NBA_CORRECTION_DISPLAY_MISMATCH")
        if "%" in str(card.get("estimate","")) and not record.get("certified_provenance"):
            reasons.append("NBA_UNVERIFIED_PERCENTAGE_DISPLAYED")
    if records:
        chosen=next((r for r in records if r.get("id")==obs.get("id")),None)
        detail=obs.get("detail",{})
        if not chosen or not detail.get("complete") or not detail.get("visible") or not valid_market_fields(detail):
            reasons.append("NBA_CONFIDENCE_VISIBLE_METRICS_MISSING")
        elif any(detail.get(k)!=chosen["card"].get(k) for k in ("line","projection","direction","estimate")):
            reasons.append("NBA_CORRECTION_DISPLAY_MISMATCH")
        try:source=json.loads(obs.get("source_before") or "null")
        except (ValueError,TypeError):source=None
        if (not isinstance(source,dict) or not {"id","line","projection","direction","grade","captured","start"}.issubset(source) or
                source.get("id")!=obs.get("id") or obs.get("source_before")!=obs.get("source_after")):
            reasons.append("NBA_CORRECTION_CHANGED_PICK_OR_GRADE")
    return list(dict.fromkeys(reasons))


def observe_confidence(page):
    select_embedded_league(page,"NBA")
    select_embedded_view(page,"board")
    audit=observe_market_render(page)
    # An empty pregame board is honest after tip. Inspect saved cards as well
    # so absent upcoming corrections cannot bypass the visible-value gate.
    scope="PREGAME_MARKETS"
    if audit["expected"]==0:
        pregame_audit=audit
        select_embedded_view(page,"tracker")
        audit=observe_market_render(page)
        scope="SAVED_MARKETS"
    else:
        pregame_audit=None
    obs=page.evaluate("""() => {
      const finite=n=>typeof n==='number'&&Number.isFinite(n), formatted=n=>finite(n)?n.toFixed(1):'—';
      const visible=e=>!!e&&!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
      const read=el=>{
        const selectors=['[data-metric="line"] strong','[data-metric="projection"] strong','.classic-market-badge','.classic-hit-estimate strong'];
        const fields=selectors.map(s=>el?.querySelectorAll(s));
        return {complete:fields.every(a=>a?.length===1),visible:visible(el)&&fields.every(a=>a?.length===1&&visible(a[0])),
          line:fields[0]?.[0]?.textContent.trim(),projection:fields[1]?.[0]?.textContent.trim(),
          direction:fields[2]?.[0]?.textContent.trim(),estimate:fields[3]?.[0]?.textContent.trim()};
      };
      const els=[...document.querySelectorAll('#cards .classic-market-tile[data-id]')];
      const records=shown().map(p=>{
        const h=m.hitEstimate(p),x=p.matchupEstimate,cap=Date.parse(p.captured),tip=Date.parse(p.start);
        const proof=h?.calibrated===true&&h.opponentAwareVerified===true&&finite(h.rate)&&h.rate>=0&&h.rate<=1&&
          x?.method==='PREGAME_MATCHUP_CONDITIONED_V1'&&x.research_only===false&&x.opponent_aware_verified===true&&x.calibrated===true&&
          typeof x.model_id==='string'&&!!x.model_id.trim()&&finite(x.original_line)&&x.original_line===p.line&&x.direction===p.direction&&
          finite(x.modeled_selected_probability)&&x.modeled_selected_probability===h.rate&&Number.isFinite(cap)&&Number.isFinite(tip)&&cap<tip&&Date.parse(x.captured_at)===cap&&
          ['opponent_position_defense','projected_minutes','usage_opportunities','teammate_availability','depth_role','pace_possessions'].every(k=>{
            const f=x.factors?.[k],at=Date.parse(f?.observed_at);
            return typeof f?.source==='string'&&!!f.source.trim()&&Number.isFinite(at)&&at<=cap&&finite(f.baseline)&&f.baseline>0&&finite(f.matchup)&&f.matchup>0;
          });
        const passed=window.DamesPickPolicy?.decision(p,{hit:h})?.status==='pass';
        const show=!!proof&&!p.quoteOnly&&finite(p.line)&&['MORE','LESS'].includes(p.direction)&&!passed;
        const id=m.key(p),el=els.find(e=>e.dataset.id===id);
        return {id,corrected:h?.confidenceCorrected===true,certified_provenance:!!proof,
          expected_line:formatted(p.line),expected_projection:formatted(p.projection),
          expected_direction:p.quoteOnly||!finite(p.line)||passed||!['MORE','LESS'].includes(p.direction)?'Pass':p.direction==='MORE'?'Over':'Under',
          expected_estimate:show?Math.round(h.rate*100)+'%':'Not calibrated',card:read(el)};
      });
      const chosen=records.find(r=>r.corrected)||records.find(r=>r.certified_provenance)||records[0];
      const p=chosen?shown().find(p=>m.key(p)===chosen.id):null;
      const snapshot=p=>p?JSON.stringify({id:m.key(p),line:p.line,projection:p.projection,direction:p.direction,grade:p.grade,hit:p.hit,actual:p.actual,captured:p.captured,start:p.start}):null;
      return {records,id:chosen?.id,source_before:snapshot(p),viewport_width:innerWidth,
        overflow:document.documentElement.scrollWidth-innerWidth};
    }""")
    obs.update(market_render=audit,scope=scope)
    if obs.get("records"):
        selector=page.evaluate("""id => '#cards .classic-market-tile[data-id="'+CSS.escape(id)+'"]'""",obs["id"])
        page.locator(selector).click(timeout=10000)
        obs["detail"]=page.evaluate("""() => {
          const el=document.querySelector('#detail-content .hero .classic-market-detail');
          const selectors=['[data-metric="line"] strong','[data-metric="projection"] strong','.classic-market-badge','.classic-hit-estimate strong'];
          const a=selectors.map(s=>el?.querySelectorAll(s));
          const visible=e=>!!e&&!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
          return {complete:a.every(x=>x?.length===1),visible:visible(el)&&a.every(x=>x?.length===1&&visible(x[0])),
            line:a[0]?.[0]?.textContent.trim(),projection:a[1]?.[0]?.textContent.trim(),direction:a[2]?.[0]?.textContent.trim(),estimate:a[3]?.[0]?.textContent.trim()};
        }""")
        obs["source_after"]=page.evaluate("""() => {const p=state.picked;return p?JSON.stringify({id:m.key(p),line:p.line,projection:p.projection,direction:p.direction,grade:p.grade,hit:p.hit,actual:p.actual,captured:p.captured,start:p.start}):null;}""")
        obs["overflow"]=max(obs["overflow"],page.evaluate("document.documentElement.scrollWidth-innerWidth"))
        page.locator('#back').click(timeout=10000)
    obs["reasons"]=assess_confidence(obs)
    if pregame_audit is not None:
        obs["pregame_market_render"]=pregame_audit
        obs["reasons"].extend(assess_market_render(pregame_audit))
    # Keep the public report useful without embedding thousands of saved rows.
    obs["checked_markets"]=len(obs.pop("records"))
    return obs


def assess_pace(obs):
    reasons=[]
    if not isinstance(obs.get('viewport_width'),int) or not 320<=obs['viewport_width']<=390 or obs.get('overflow',0)>1:
        reasons.append('LIVE_PACE_PHONE_OVERFLOW')
    rows=obs.get('rows',[]); expected=obs.get('expected_ids')
    actual=[r.get('id') for r in rows]
    if not isinstance(expected,list) or obs.get('expected_rows')!=len(expected):
        reasons.append('LIVE_PACE_COVERAGE_NOT_TESTED')
    elif len(actual)!=len(set(actual)) or len(expected)!=len(set(expected)) or set(actual)!=set(expected):
        reasons.append('LIVE_PACE_PROP_RENDER_MISMATCH')
    elif not expected and not obs.get('empty_notice'):
        reasons.append('LIVE_PACE_EMPTY_STATE_MISSING')
    for row in rows:
        if (not row.get('visible') or row.get('actual_count')!=1 or not row.get('actual_visible') or
                not finite_display(row.get('actual')) or not finite_display(row.get('expected_actual')) or row.get('actual')!=row.get('expected_actual')):
            reasons.append('LIVE_PACE_ACTUAL_MISMATCH')
        wanted=row.get('expected_pace')
        if 'expected_pace' not in row or (wanted is not None and (not finite_display(wanted,unavailable=False) or float(wanted)<0)):
            reasons.append('LIVE_PACE_COVERAGE_NOT_TESTED')
        if wanted is None:
            if row.get('pace_count')!=0:reasons.append('LIVE_PACE_UNVERIFIED_VALUE')
        elif (row.get('pace_count')!=1 or not row.get('pace_visible') or row.get('pace')!=wanted or
              row.get('pace_label')!='Pace' or row.get('pace_title')!='Game-clock pace; not an AI forecast'):
            reasons.append('LIVE_PACE_VALUE_OR_LABEL_MISMATCH')
    return list(dict.fromkeys(reasons))


def observe_pace(page):
    select_embedded_league(page,"NBA")
    select_embedded_view(page,"live")
    target=page.evaluate("""() => {
      const g=m.currentSlateGames(state.liveGames,'NBA').find(g=>g.state==='in'&&g.fresh);
      return g?g.sport+'|'+g.gameId:null;
    }""")
    if not target:
        return {"scope":"NO_FRESH_LIVE_GAME", "reasons":[]}
    selector=page.evaluate("""id => '#cards [data-game="'+CSS.escape(id)+'"]'""",target)
    page.locator(selector).click(timeout=10000)
    obs=page.evaluate("""() => {
      const g=state.gamePicked,source=m.displayCurrentPicks(rows().filter(p=>p.gameId===g.gameId||p.game===g.game));
      const finite=n=>typeof n==='number'&&Number.isFinite(n),formatted=n=>finite(n)?n.toFixed(1):'—';
      const normalize=s=>String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9]/g,'');
      const visible=e=>!!e&&!!e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
      const expected=new Map(source.map(p=>{
        let actual=null;
        if(p.grade!=='EXCLUDED_VERIFIED_DNP'){
          if(p.grade==='GRADED'&&p.gradeSource&&finite(p.actual))actual=p.actual;
          else {
            const raw=state.health.nbaLive?.games?.find(x=>x.game===g.game);
            const official=raw&&typeof raw.id==='string'&&/^[0-9]{10}$/.test(raw.id)&&[
              'https://cdn.nba.com/static/json/liveData/boxscore/boxscore_'+raw.id+'.json',
              'https://nba-prod-us-east-1-mediaops-stats.s3.amazonaws.com/NBA/liveData/boxscore/boxscore_'+raw.id+'.json'
            ].includes(raw.source_url);
            const espn=raw&&typeof raw.event_id==='string'&&/^[0-9]+$/.test(raw.event_id)&&raw.event_id===String(p.gameId)&&
              raw.source_url==='https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event='+raw.event_id;
            const verifiedQuoteName=g.sport==='NBA'&&g.state==='in'&&g.fresh&&p.quoteOnly===true&&p.quoteVerified===true&&
              p.playerId===null&&!p.team&&!!normalize(p.player)&&raw&&p.game===raw.game&&
              Number.isFinite(Date.parse(p.start))&&Date.parse(p.start)===Date.parse(g.start)&&
              ((official&&Date.parse(p.start)===Date.parse(raw.game_start))||(espn&&Date.parse(p.start)===Date.parse(raw.start)));
            const matches=g.players.filter(x=>(verifiedQuoteName?!!x.team:(m.sameTeam?m.sameTeam(g.sport,x.team,p.team):x.team===p.team))&&normalize(x.player)===normalize(p.player));
            const value=matches.length===1?matches[0].stats?.[g.sport==='NFL'?p.target:p.stat]:null;
            if(finite(value))actual=value;}
        }
        const pace=p.live?.pace,regulation=g.sport==='NBA'?48:60;
        const valid=g.state==='in'&&g.fresh&&finite(actual)&&actual>=0&&p.live?.actual===actual&&finite(pace?.value)&&pace.value>=0&&
          finite(pace?.elapsedMinutes)&&pace.elapsedMinutes>=5&&pace.elapsedMinutes<regulation&&pace.regulationMinutes===regulation&&
          Math.abs(pace.value-actual*regulation/pace.elapsedMinutes)<1e-8;
        return [m.key(p),{expected_actual:formatted(actual),expected_pace:valid?formatted(pace.value):null}];
      }));
      return {game:g.game,viewport_width:innerWidth,overflow:document.documentElement.scrollWidth-innerWidth,
        expected_rows:source.length,expected_ids:source.map(p=>m.key(p)),
        empty_notice:document.querySelector('#detail-content').innerText.includes('No verified pregame standard quotes were archived for this game.'),
        rows:[...document.querySelectorAll('#detail-content .classic-market-tile[data-prop]')].map(e=>{
          const a=e.querySelectorAll('[data-metric="actual"] strong'),pace=[...e.querySelectorAll('.classic-market-actual')].filter(x=>!x.hasAttribute('data-metric'));
          return {id:e.dataset.prop,...expected.get(e.dataset.prop),visible:visible(e),
            actual_count:a.length,actual_visible:a.length===1&&visible(a[0]),actual:a[0]?.textContent.trim(),
            pace_count:pace.length,pace_visible:pace.length===1&&visible(pace[0])&&visible(pace[0].querySelector('strong')),
            pace:pace[0]?.querySelector('strong')?.textContent.trim(),pace_label:pace[0]?.querySelector('span')?.textContent.trim(),pace_title:pace[0]?.title};
        })};
    }""")
    obs['scope']='NO_SAVED_PROPS' if obs['expected_rows']==0 else 'SAVED_PROP_PACE'
    obs['reasons']=assess_pace(obs)
    page.locator('#back').click(timeout=10000)
    return obs

def probe():
    from scripts.simple_app_contract import assert_simple_shell, open_view, open_live_frame, select_sport
    from playwright.sync_api import sync_playwright
    errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=["--no-sandbox"],
                                   executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        try:
            # The user-facing DS5 homepage is the ONLY public entry point.
            # The existing NBA/NFL tools mount inside its workspace frame.
            # Verify both layers, not a standalone classic.html URL or a stale
            # homepage assumption. No paid odds APIs are exercised here.
            host=browser.new_page(viewport={"width":390,"height":844},
                                  device_scale_factor=2,
                                  locale="en-US",timezone_id="America/New_York")
            host.on("pageerror",lambda e: errors.append(str(e)[:240]))
            response=host.goto(URL,wait_until="domcontentloaded",timeout=45000)
            if response is None or response.status != 200:
                raise RuntimeError("DS5 unified homepage HTTP status not 200")
            host.locator("#simple-app").wait_for(timeout=45000)
            assert_simple_shell(host)
            if not "Dame’s Picks" in host.title():
                raise RuntimeError("DS5 homepage branding did not render")
            for destination in ("players","results","today"):
                open_view(host,destination)
            page=open_live_frame(host)
            # The lazy iframe's controls can arrive before its script and
            # feeds. Wait for the renderer before invoking its handlers.
            page.wait_for_function("() => typeof state !== 'undefined' && !!state.updated && !state.loading",timeout=60000)
            # Saved-record and independent live feed gates still inspect the
            # production renderer. The public app has four routes; its Live
            # route owns this one frame instead of five duplicate workspaces.
            for renderer_view in ("tracker","live","saved","board"):
                select_embedded_view(page,renderer_view)
            # Initial page load may complete before the app's asynchronous
            # browser-direct scoreboard/boxscore refresh. Test live state
            # AFTER one completed forced refresh, not a transient race.
            page.wait_for_function("() => !state.liveBusy",timeout=45000)
            direct=page.evaluate("""async () => {
              if(typeof liveTick!=="function")return {attempted:false,reason:"NO_LIVE_REFRESH_FUNCTION"};
              await liveTick(true);
              return {attempted:true,received:!!state.direct,
                directGames:state.direct?.feed?.games?.length||0,
                directScores:state.direct?.board?.games?.length||0,
                directErrors:state.direct?.feed?.errors?.slice?.(0,8)||[],
                at:state.directAt||null};
            }""")
            page.wait_for_function("() => !state.liveBusy",timeout=45000)
            title=page.evaluate("document.title")
            result={}
            for sport in ("NBA","NFL"):
                select_sport(host,sport)
                page.wait_for_function("sport => state.league===sport",arg=sport,timeout=15000)
                # Tracker shows original saved records even when today's
                # pregame board is intentionally empty after tipoff.
                select_embedded_view(page,"tracker")
                page.wait_for_timeout(400)
                observation=page.evaluate("""sport => ({
                  selected:state.league,
                  loaded:!!state.updated && !state.loading,
                  rows:sport==="NBA"?state.nba.length:state.nfl.length,
                  rendered:document.querySelectorAll('#cards .classic-market-tile[data-id]').length,
                  ...(() => {
                    // Catch live feed failures the archived tracker used to
                    // hide. Only require data for this league's matchups
                    // 15 minutes–4 hours after scheduled tipoff; no guesses.
                    const now=Date.now(), active=(sport==="NBA"?state.liveGames:state.liveGames)
                      .filter(g=>g.sport===sport && (
                        g.state==="in" || (
                          Number.isFinite(Date.parse(g.start)) &&
                          now-Date.parse(g.start)>=15*60000 &&
                          now-Date.parse(g.start)<=4*3600000 &&
                          g.state!=="final"
                        )
                      ));
                    return {
                      live_expected:active.length,
                      live_missing:active.filter(g=>!g.fresh ||
                        !g.observedAt || g.state==="unknown" || g.state==="stale").length,
                      score_missing:active.filter(g=>g.awayScore==null || g.homeScore==null).length,
                      player_missing:active.filter(g=>!Array.isArray(g.players)||g.players.length===0).length
                    };
                  })(),
                  nfl_export_missing:state.league==="NFL"?(state.nflExportMissing||[]).slice(0,20):[],
                  errors:typeof classicStatusIssues==='function'?classicStatusIssues(state).slice(0,12):state.errors.slice(0,12),
                  status:document.querySelector('#status')?.textContent?.slice(0,250)
                })""",sport)
                observation["market_render"]=observe_market_render(page)
                observation["live_order"]=observe_live_order(page,sport)
                result[sport]=observation
            report=assess(result["NBA"],result["NFL"],errors,app_title=title)
            report["parent_title"]=host.title()
            report["parent_design"]="DS5 Today / Players / Live / Results"
            report["browser_direct_probe"]=direct
            report["live_pace"]=observe_pace(page)
            report["reasons"].extend(report["live_pace"]["reasons"])
            report["nba_confidence"]=observe_confidence(page)
            report["reasons"].extend(report["nba_confidence"]["reasons"])
            # Keep the same context/service-worker/cache and reload as a returning
            # user does. This tests a warm reload, not an invented historical cache.
            host.reload(wait_until="domcontentloaded",timeout=45000)
            host.locator("#simple-app").wait_for(state="attached",timeout=45000)
            # Live opens the native board first. The detailed tracker is opt-in
            # on both a cold visit and a warm reload; exercise the real control.
            page=open_live_frame(host)
            page.wait_for_function("() => typeof state !== 'undefined' && !!state.updated && !state.loading",timeout=60000)
            page.wait_for_function("() => !state.liveBusy",timeout=45000)
            report["warm_reload"]={sport:observe_live_order(page,sport) for sport in ("NBA","NFL")}
            report["cache_test_scope"]="Same-context warm reload; historical-version cache compatibility is tested offline."
            for sport in ("NBA","NFL"):
                for phase,obs in (("FIRST_LOAD",result[sport]["live_order"]),("WARM_RELOAD",report["warm_reload"][sport])):
                    report["reasons"].extend(sport+"_"+phase+"_"+reason for reason in obs["reasons"])
            if errors and "UNHANDLED_JS_ERRORS" not in report["reasons"]:
                report["reasons"].append("UNHANDLED_JS_ERRORS")
            report["browser_errors"]=errors[:10]
            if report["reasons"]:
                report["status"]="DEGRADED"
                report["browser_render_verified"]=False
            if not direct.get("attempted"):
                report["reasons"].append("BROWSER_DIRECT_REFRESH_NOT_TESTED")
                report["status"]="DEGRADED"
                report["browser_render_verified"]=False
            return report
        finally:
            browser.close()

def main():
    try:report=probe()
    except Exception as exc:
        report={"checked_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                "status":"DEGRADED","browser_render_verified":False,
                "site_url":URL,"reasons":["UNIFIED_BROWSER_PROBE_FAILED"],
                "browser_errors":[type(exc).__name__+":"+str(exc)[:250]]}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print("UNIFIED_BROWSER",json.dumps(report))
    if report["status"]!="READY":sys.exit(1)

if __name__=="__main__":main()
