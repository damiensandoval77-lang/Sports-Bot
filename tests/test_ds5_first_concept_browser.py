"""Desktop and phone regression for the simplified DS5 app.
Authentic saved receipts retain exact line, projection, direction, uncertainty
and capture identity. Controlled fixtures stay local and never become data.
"""
import contextlib
import copy
import csv
import io
import json
import re
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.simple_app_contract import assert_simple_shell, assert_destination, open_view, open_live_frame

def launch_browser(playwright):
    """Run the same contracts with either supported engine; Chromium is CI's default."""
    engine=os.environ.get("DAMES_BROWSER","chromium")
    if engine not in ("chromium","webkit"):
        raise ValueError("DAMES_BROWSER must be chromium or webkit")
    options={"headless":True}
    if engine=="chromium":
        options.update(args=["--no-sandbox"],
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
    return getattr(playwright,engine).launch(**options)

def verify_player_theme(page):
    # Computed styles catch the old purple rule winning through specificity or
    # the app loading a stale stylesheet URL, not just literal CSS edits.
    palette=page.evaluate("""() => {
        const css=(s,p,pseudo)=>getComputedStyle(document.querySelector(s),pseudo).getPropertyValue(p);
        return {
            header:css('#intelligence','background-image'),
            panel:css('#lab','background-image'),
            selector:css('#stat','background-color'),
            projection:css('#lab .detail-projection','background-image'),
            projectionNumber:css('#model-proj','color'),
            recent:css('[aria-label="Recent game performance"]','background-color'),
            axis:css('#bars','border-bottom-color'),
            chart:document.querySelector('#bars .bar:not(.bar-negative)') ?
                css('#bars .bar:not(.bar-negative)','background-image') : null
        };
    }""")
    assert "rgb(20, 24, 20)" in palette["header"],palette
    assert "rgb(16, 16, 16)" in palette["panel"],palette
    assert palette["selector"]=="rgb(23, 23, 23)",palette
    assert "rgb(25, 53, 21)" in palette["projection"],palette
    assert palette["projectionNumber"]=="rgb(139, 255, 114)",palette
    assert palette["recent"]=="rgb(11, 11, 11)",palette
    assert palette["axis"]=="rgb(80, 80, 80)",palette
    if palette["chart"] is not None:
        assert "rgb(102, 222, 82)" in palette["chart"],palette


def save_screenshot(page,name):
    out=Path(os.environ.get("DS5_SCREENSHOT_DIR","/tmp/ds5-first-concept"))
    out.mkdir(parents=True,exist_ok=True)
    width=page.viewport_size["width"]
    engine=os.environ.get("DAMES_BROWSER","chromium")
    page.screenshot(path=str(out/f"{engine}-{width}-{name}.png"),full_page=True)

def verify_visible_intelligence(page):
    desk=page.locator('#app-today [data-partner-view="today"]')
    expect(desk).to_have_count(1)
    drawer=desk.locator(".partner-drawer")
    summary=drawer.locator(":scope > summary")
    expect(summary).to_be_visible()
    expect(summary).to_contain_text("Research")
    expect(summary).to_contain_text("CourtAI · BestBook · SportsKing")
    assert not drawer.evaluate("e=>e.open")
    box=desk.bounding_box()
    assert box and box["height"]<=82, "Research must remain a compact row on the main screen"
    expect(desk.get_by_role("button",name="SportsKing research",exact=True)).to_be_hidden()
    summary.click()
    assert drawer.evaluate("e=>e.open")
    for source in ("CourtAI","BestBook","SportsKing"):
        button=desk.get_by_role("button",name=source+" research",exact=True)
        expect(button).to_be_visible()
        box=button.bounding_box()
        assert box and box["height"]>=44 and box["width"]>=44
    expect(desk.locator(".partner-chip-state")).to_have_text(["Not connected","Not connected","Not connected"])
    desk.get_by_role("button",name="SportsKing research").click()
    expect(desk.get_by_role("combobox",name="Research game")).to_be_visible()
    expect(desk.get_by_role("link",name="SportsKing · Model comparison")).to_be_visible()
    expect(desk.get_by_role("button",name="Copy SportsKing request")).to_be_visible()
    expect(desk.locator('input[type="file"]')).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    save_screenshot(page,"intelligence-expanded")
    summary.click()
    assert not drawer.evaluate("e=>e.open")
    # The main board must visibly change: one full-width flat list, rather
    # than the previous desktop card grid or a border around every player.
    board=page.locator("#app-props-list")
    expect(board).to_have_class(re.compile("compact-prop-board"))
    assert board.evaluate("e=>getComputedStyle(e).gridTemplateColumns.trim().split(/\\s+/).length===1")
    expect(page.locator("#app-today .board-section-heading h2",has_text="Player props")).to_be_visible()
    ranked=page.locator("#app-top-picks")
    if ranked.is_visible() and ranked.locator(".simple-top-pick").count():
        expect(ranked.locator(".board-rank-preview")).to_be_visible()
        expect(ranked.locator(".board-rank-preview")).to_contain_text("unvalidated")
    first=board.locator(".simple-player-card").first
    if first.count():
        expect(first.locator(".board-market-guide")).to_be_visible()
        assert first.evaluate("e=>getComputedStyle(e).borderTopWidth")== "0px"
        assert first.evaluate("e=>getComputedStyle(e).borderRadius")== "0px"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def open_filters(page):
    panel=page.locator("#app-today .simple-filter-panel")
    if not panel.evaluate("el=>el.open"):
        panel.locator(":scope > summary").click()
    expect(panel.locator("#app-stat-filter")).to_be_visible()
    return panel

def refresh_published(page):
    details=page.locator("#app-today .simple-disclosure").filter(
        has=page.locator("summary",has_text="Data details"))
    if not details.evaluate("el=>el.open"):
        details.locator("summary").click()
    page.get_by_role("button",name="Refresh published data",exact=True).click()

def fixture_availability(page,team,player,issued):
    page.route("**/injury_context.json",lambda r:r.fulfill(json={
        "status":"OFFICIAL_NBA_REPORT_VERIFIED","injury_data_verified":True,
        "source_pdf":"https://ak-static.cms.nba.com/referee/injury/Injury-Report_fixture.pdf",
        "report_issued_at":issued,"players":[{"player_id":player,"team":team,
        "game_date":"2026-12-13","status":"Available"}]}))

def verify_nba_player_line_currentness(browser, viewport, url):
    """Real Kenrich saved quote and full repeated-source receipt; no re-dating."""
    fixture=json.loads((ROOT/"tests/fixtures/ds5_player_current_line_20261218.json").read_text())
    original=fixture["board"]["quotes"][0]
    page=browser.new_page(viewport=viewport)
    base=url.split("/dames-picks/")[0]+"/"
    try:
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(base) else r.abort())
        for resource,key in [("nba_odds_github_board.json","board"),("nba_schedule.json","schedule"),
            ("current_form.json","form"),("injury_context.json","availability"),
            ("verified_nba_roster_departures.json","roster")]:
            page.route("**/"+resource,lambda r,_request,key=key:r.fulfill(json=fixture[key]))
        page.route("**/api/v1/odds/board?*",lambda r:r.fulfill(json={"status":"no_recent_standard_lines","quotes":[]}))
        page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;"
            "window.fixturePlayerClock=Date.parse("+json.dumps(fixture["now"])+");Date.now=()=>window.fixturePlayerClock;")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("""() => {
            const source=window.DS5DashboardSource?.(),feed=window.DS5MarketCacheSnapshot?.()?.NBA,
                q=feed?.quotes.find(q=>q.player==='Kenrich Williams'),cards=window.DS5ModelCards;
            return source?.formPlayers.some(p=>p.player_id==='1629026') && q &&
                cards?.nba(q,Date.now(),cards.lineContext(feed,Date.now()))?.signal.text==='Research only';
        }""",timeout=45000)
        open_view(page,"players")
        search=page.locator("#app-players #mobile-player-search")
        search.fill("Kenrich Williams")
        page.locator("#app-players").get_by_role("button",name="Search",exact=True).click()
        lab=page.locator("#lab");lab.locator("#stat").select_option("PTS")
        expect(lab.locator("#detail-line")).to_have_text("8.5")
        expect(lab.locator("#model-proj")).to_have_text("9.0")
        expect(lab.locator("#model-estimate")).to_have_text("51%")
        expect(lab.locator("#detail-lean")).to_have_text("Research only")
        expect(lab.locator("#detail-lean")).to_have_attribute("data-side","")
        expect(lab.locator("#detail-estimate-context")).to_contain_text("unvalidated estimate")
        proof=page.locator("#player-evidence")
        proof.locator(":scope > summary").click()
        note=page.locator("#detail-evidence-note")
        expect(note).to_contain_text("Saved line captured Dec 18, 2:02 AM ET")
        expect(note).to_contain_text("Frozen Dec 18, 1:28 AM ET")
        expect(note).to_contain_text("Exact line rechecked Dec 18, 3:31 AM ET")
        expect(note).not_to_contain_text("Current line availability is unverified")
        ai=page.locator("#app-player-ai");ai.locator(":scope > summary").click()
        ai.get_by_role("button",name="Compare lines",exact=True).click()
        expect(ai.locator("#aianswer")).to_contain_text("Exact line rechecked")
        expect(ai.locator("#aianswer")).to_contain_text(original["captured_at"])
        expect(ai.locator("#aianswer")).to_contain_text(original["model_attachment"]["forecast_captured_at"])
        expect(ai.locator("#aianswer")).not_to_contain_text("Current line availability is unverified")
        save_screenshot(page,"player-current-line")
        page.evaluate("""() => {
            const snapshot=window.DS5MarketCacheSnapshot;
            window.fixturePlayerProofMode='current';
            window.DS5MarketCacheSnapshot=()=>{
                const original=snapshot(),feed={...original.NBA,partnerCoverage:structuredClone(original.NBA.partnerCoverage)},
                    mode=window.fixturePlayerProofMode;
                if(mode==='unavailable')feed.status='unavailable';
                if(mode==='incomplete')feed.partnerCoverage.raw_scope_receipt.unclassified_rows=1;
                if(mode==='future')feed.partnerCoverage.checked_at=new Date(Date.now()+60000).toISOString();
                if(mode==='saved_only'){
                    const q=feed.quotes.find(q=>q.player==='Kenrich Williams'&&q.market_key==='player_points');
                    feed.partnerCoverage.raw_scope_receipt.standard_rows.find(r=>r.quote?.provider_player_id===q.provider_player_id&&
                        r.quote?.market_key===q.market_key).quote.line=9.5;
                }
                return {...original,NBA:feed};
            };
        }""")
        for mode in ("unavailable","incomplete","future","saved_only"):
            page.evaluate("mode=>{window.fixturePlayerProofMode=mode;document.dispatchEvent(new Event('ds5:market-cache-updated'));}",mode)
            expect(lab.locator("#detail-lean")).to_have_text("Stale line")
            expect(lab.locator("#detail-line")).to_have_text("8.5")
            expect(lab.locator("#model-proj")).to_have_text("9.0")
            expect(lab.locator("#model-estimate")).to_have_text("51%")
            expect(note).to_contain_text("did not return this saved line" if mode=="saved_only" else "Current line availability is unverified")
        page.evaluate("""() => {
            window.fixturePlayerProofMode='current';
            window.fixturePlayerClock=Date.parse('2026-12-18T08:31:59.364016+00:00')+30*60000;
            document.dispatchEvent(new Event('ds5:market-cache-updated'));
        }""")
        expect(lab.locator("#detail-lean")).to_have_text("Stale line")
        expect(note).to_contain_text("Exact line last rechecked")
        expect(note).to_contain_text("Current line availability is unverified")
        assert page.evaluate("window.DS5MarketCacheSnapshot().NBA.quotes.find(q=>q.player==='Kenrich Williams')")==original
    finally:
        page.close()

def verify_nba_lab_comparison(browser, viewport, url):
    page = browser.new_page(viewport=viewport)
    snapshot = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    saved_fixture = json.loads((ROOT / "tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())
    base = url.split("/dames-picks/")[0] + "/"
    def route(r):
        if r.request.url.startswith(base):
            r.continue_()
        else:
            r.abort()
    try:
        page.route("**/*", route)
        fixture_availability(page,"NOP","1629627","2026-12-14T01:30:00Z")
        # Two unchanged rows copied from published odds-board commit
        # 64dd2d7aa22: the joined Zion AST receipt and quote-only Jalen PTS.
        page.route("**/nba_odds_github_board.json",lambda r:r.fulfill(json=snapshot))
        # This receipt belongs to the Dec 13 slate. Keep its original exact
        # fixture after the rolling public schedule advances to the next day.
        page.route("**/nba_schedule.json",lambda r:r.fulfill(json={
            "games":saved_fixture["games"],"coverage_complete":True,
            "dates_eastern":["2026-12-13"]}))
        page.route("**/ai_no_line_pregame_archive.json",lambda r:r.fulfill(json={
            "status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE","predictions":[]}))
        page.route("**/verified_nba_roster_departures.json",lambda r:r.fulfill(
            json={"status":"OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED","roster_departures":[]}))
        page.route("**/api/v1/odds/board?*", lambda r:r.fulfill(
            json={"status":"no_recent_standard_lines","quotes":[]}))
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.fixtureLabClock=Date.parse('2026-12-14T01:42:00Z');
            Date.now=()=>window.fixtureLabClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("""() => window.DS5DashboardSource?.().formPlayers
            .some(p=>p.player==='Zion Williamson')""",timeout=45000)
        open_view(page,"players")
        search=page.locator("#app-players #mobile-player-search")
        submit=page.locator("#app-players").get_by_role("button",name="Search",exact=True)
        search.fill("Zion Williamson")
        submit.click()
        lab=page.locator("#lab")
        expect(lab).to_be_visible()
        lab.locator("#stat").select_option("AST")
        expect(lab.locator("#detail-line")).to_have_text("3.5")
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        expect(lab.locator("#model-estimate")).to_have_text("57%")
        expect(lab.locator("#detail-lean")).to_have_text("Research only")
        expect(lab.locator("#detail-estimate-context")).to_contain_text("unvalidated estimate")
        expect(lab.locator("#detail-status")).to_be_hidden()
        expect(lab.locator("#detail-fixture")).to_contain_text("NOP @ SAC")
        proof=page.locator("#player-evidence")
        expect(proof.locator(":scope > summary")).to_have_text("Details")
        assert not proof.evaluate("el=>el.open"), "Player evidence should start closed"
        expect(proof.locator("#detail-evidence-note")).to_be_hidden()
        expect(proof.locator("#app-player-ai")).to_have_count(1)
        expect(proof.locator("#app-player-ai")).to_be_hidden()
        expect(proof.locator("#splits")).to_have_count(1)
        verify_player_theme(page)
        save_screenshot(page,"player-nba")
        proof.locator(":scope > summary").focus();proof.locator(":scope > summary").press("Enter")
        expect(proof.locator("#detail-evidence-note")).to_be_visible()
        expect(proof.locator("#detail-evidence-note")).to_contain_text("Saved")
        expect(proof).to_contain_text("Uncalibrated model estimate")
        expect(proof).to_contain_text("Current line availability is unverified")
        ai=page.locator("#app-players #app-player-ai")
        expect(ai).to_be_visible()
        assert not ai.evaluate("el=>el.open"), "Dame's AI should start compact"
        expect(page.locator("#ai")).to_have_count(1)
        expect(page.locator("#app-legacy #ai")).to_have_count(0)
        ai.locator(":scope > summary").click()
        expect(ai.locator("#ai")).to_be_visible()
        ai.get_by_role("button",name="Compare lines",exact=True).click()
        expect(ai.locator("#aianswer")).to_contain_text("line 3.5")
        expect(ai.locator("#aianswer")).to_contain_text("projection 4.0")
        expect(ai.locator("#aianswer")).to_contain_text("Uncalibrated model estimate")
        ai.get_by_role("button",name="Show key stats",exact=True).click()
        expect(ai.locator("#aianswer")).to_contain_text("Source:")
        expect(ai.locator("#aianswer")).not_to_contain_text("Example answer layout")
        open_view(page,"today")
        expect(ai).to_be_hidden()
        open_view(page,"players")
        expect(ai).to_be_visible()
        # A failed identity lookup must not leave the last player's detail
        # visible under the newly requested name.
        page.evaluate("window.DamesSimpleApp.selectPlayer('Zion Williamson','AST','999999','NOP','401910103')")
        expect(page.locator("#app-player-detail")).to_be_hidden()
        expect(page.locator("#app-player-search-status")).to_contain_text("Player details are not available")
        assert page.evaluate("window.DS5DashboardSource().selectedPlayer") is None
        # Reopening the already-visible view must not blur an immediately
        # focused editor in a deferred animation frame (notably WebKit).
        focus_state=page.evaluate("""async () => {
            window.DamesSimpleApp.selectPlayer('Zion Williamson','AST','999999','NOP','401910103');
            const input=document.querySelector('#mobile-player-search');
            input.focus();
            input.value='No Such NBA';
            input.dispatchEvent(new Event('input',{bubbles:true}));
            await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
            return {focused:document.activeElement===input,value:input.value};
        }""")
        assert focus_state=={"focused":True,"value":"No Such NBA"}, focus_state
        search.fill("No Such NBA Player")
        expect(search).to_have_value("No Such NBA Player")
        submit.click()
        lookup=page.evaluate("""() => ({input:document.querySelector('#mobile-player-search').value,
            selected:window.DS5DashboardSource().selectedPlayer,
            lookup:window.DS5DashboardSource().playerLookup,
            hidden:document.querySelector('#app-player-detail').hidden})""")
        assert lookup["selected"] is None and lookup["hidden"], lookup
        assert lookup["lookup"] == {"query":"No Such NBA Player","league":"NBA","matched":False}, lookup
        # A late source refresh must not restore the previously selected player
        # after a failed lookup. The original quotes and forecasts remain saved.
        page.evaluate("""async () => {
            for(const name of ['ds5:data-updated','ds5:market-cache-updated','ds5:model-archive-updated']) {
                await Promise.resolve();document.dispatchEvent(new Event(name));
            }
        }""")
        expect(page.locator("#app-player-detail")).to_be_hidden()
        expect(page.locator("#app-player-search-status")).to_contain_text("No matching NBA player")
        assert page.evaluate("window.DS5DashboardSource().selectedPlayer") is None
        search.fill("Jalen Green")
        submit.click()
        lab.locator("#stat").select_option("PTS")
        page.evaluate("window.DamesSimpleApp.selectPlayer('Jalen Green','PTS','1630224','NOP','401910103')")
        expect(lab.locator("#detail-fixture")).to_have_text("Quote only · PTS 14.5")
        expect(lab.locator("#detail-estimate-context")).to_contain_text("No verified player forecast")
        expect(lab.locator("#detail-line")).to_have_text("—")
        expect(lab.locator("#detail-lean")).to_have_attribute("data-side","")
        expect(lab.locator("#model-proj")).to_have_text("—")
        expect(lab.locator("#model-estimate")).to_have_text("—")
        expect(lab.locator("#detail-status")).to_have_text("Projection pending")
        page.evaluate("""() => {
            const market=window.DS5MarketCacheSnapshot;
            window.DS5MarketCacheSnapshot=()=>{
                const result=market(),q=result.NBA.quotes.find(x=>x.player==='Jalen Green');
                result.NBA.quotes.push({...q,line:99.5});
                return result;
            };
            window.restoreMarket=()=>{window.DS5MarketCacheSnapshot=market};
            document.dispatchEvent(new Event('ds5:market-cache-updated'));
        }""")
        expect(lab.locator("#detail-fixture")).to_have_text("No verified comparison for this stat")
        page.evaluate("window.restoreMarket()")
        search.fill("Zion Williamson")
        assert search.input_value()=="Zion Williamson", "Typing must retain the intended player query"
        submit.click()
        lab.locator("#stat").select_option("AST")
        try:
            lookup=page.evaluate("""() => ({query:document.querySelector('#mobile-player-search').value,
                selected:window.DS5DashboardSource().selectedPlayer,
                lookup:window.DS5DashboardSource().playerLookup})""")
            assert lookup=={"query":"Zion Williamson","selected":"Zion Williamson",
                "lookup":{"query":"Zion Williamson","league":"NBA","matched":True}}, lookup
            expect(lab.locator("#model-proj")).to_have_text("4.0")
        except AssertionError:
            # Keep the assertion and timeout unchanged. Preserve the actual
            # failed selection/evidence state before finally closes the page.
            with contextlib.suppress(Exception):
                diagnostic=page.evaluate("""() => {
                    const source=window.DS5DashboardSource?.(),feed=window.DS5MarketCacheSnapshot?.()?.NBA;
                    const now=Date.now(),cards=window.DS5ModelCards,context=cards?.lineContext?.(feed,now);
                    const text=sel=>document.querySelector(sel)?.textContent?.slice(0,300)??null;
                    return {clock:new Date(now).toISOString(),query:document.querySelector('#mobile-player-search')?.value,
                        stat:document.querySelector('#stat')?.value,selected:source?.selectedPlayer,
                        lookup:source?.playerLookup,sourceStatus:source?.status,
                        active:document.activeElement?.id,projection:text('#model-proj'),fixture:text('#detail-fixture'),
                        detailStatus:text('#detail-status'),estimateContext:text('#detail-estimate-context'),
                        playerHeading:text('#intelligence h1'),statHeading:text('#games-title'),
                        searchStatus:text('#app-player-search-status'),rosterStatus:cards?.rosterStatus?.(),
                        marketStatus:feed?.status,quoteCount:feed?.quotes?.length,
                        getter:String(window.DS5MarketCacheSnapshot).slice(0,180),
                        players:(source?.formPlayers||[]).filter(p=>p.player==='Zion Williamson').slice(0,3)
                            .map(p=>({player:p.player,playerId:p.player_id??p.playerId,team:p.team})),
                        games:(source?.games||[]).filter(g=>String(g.id)==='401910103').slice(0,3),
                        quotes:(feed?.quotes||[]).filter(q=>q.player==='Zion Williamson').slice(0,4).map(q=>{
                            let model=null,error=null;try{model=cards?.nba?.(q,now,context)}catch(e){error=String(e).slice(0,200)}
                            const x=q.model_attachment;return {player:q.player,market:q.market_key,line:q.line,
                                game:q.canonical_game_id,start:q.event_start,captured:q.captured_at,observed:q.observed_at,
                                attachment:x?{player:x.forecast_player,playerId:x.player_id,team:x.team,
                                    stat:x.stat,projection:x.projection,start:x.forecast_start,captured:x.forecast_captured_at}:null,
                                model:model?{projection:model.projection,playerId:model.playerId,team:model.team}:null,error};})};
                }""")
                print("NBA_LAB_RETURN_FAILURE "+json.dumps(diagnostic,sort_keys=True)[:12000],flush=True)
            with contextlib.suppress(Exception):
                save_screenshot(page,"nba-lab-return-failure")
            raise
        page.evaluate("""() => {
            window.fixtureLabClock=Date.parse('2026-12-14T02:00:00Z');
            document.dispatchEvent(new Event('ds5:market-cache-updated'));
        }""")
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        expect(lab.locator("#detail-status")).to_have_text("Past game")
        expect(lab.locator("#detail-fixture")).to_contain_text("NOP @ SAC")
        expect(lab.locator(".metricbox").filter(has_text="Model estimate").locator("b")).to_have_text("57%")
        expect(lab.locator("#detail-lean")).to_have_text("Archived")
        expect(proof).to_contain_text("Archived")
        assert page.locator("#ds5-top-cards article").count()==0

        # The same identified player can have a saved line, an unpriced
        # forecast, and a late availability change. Keep one player card.
        open_view(page,"today")
        page.evaluate("""() => {
            window.fixtureLabClock=Date.parse('2026-12-14T01:42:00Z');
            const q=window.DS5MarketCacheSnapshot().NBA.quotes.find(x=>x.player==='Zion Williamson');
            const x=q.model_attachment;
            const row={player:x.forecast_player,player_id:x.player_id,team:x.team,game:x.forecast_game,
                start:x.forecast_start,captured_at:x.forecast_captured_at,projection:x.projection,
                is_pregame_prediction:true,line:null,direction:null,stat:x.stat};
            window.DS5ModelOnlySnapshot=()=>({status:"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                predictions:[row,{...row,stat:'REB',projection:7}]});
            window.DS5OfficialAvailability={fresh:()=>true,listed:()=>'QUESTIONABLE',out:()=>false,permits:()=>false};
            document.dispatchEvent(new Event('ds5:market-cache-updated'));
        }""")
        card=page.locator('#app-props-list article[data-player="Zion Williamson"]')
        expect(card).to_have_count(1)
        expect(card.locator("dd")).to_have_text(["3.5","4.0"])
        expect(card.locator(".ds5-nfl-market-tile > .simple-card-meta")).to_have_text("Estimate paused")
        expect(card.locator(".simple-card-details")).to_contain_text("Questionable")
        expect(card).not_to_contain_text("57%")
        filters=open_filters(page)
        page.get_by_role("button",name="All projections",exact=True).click()
        expect(card).to_have_count(1)
        expect(card.locator("h5")).to_have_text(["Rebounds","Assists"])
        page.get_by_role("button",name="Saved lines",exact=True).click()
        expect(card.locator("h5")).to_have_text("Assists")
        filters.get_by_role("button",name="Done",exact=True).click()
        assert not filters.evaluate("el=>el.open")
        expect(filters.locator(":scope > summary")).to_be_focused()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.evaluate("""() => {
            window.fixtureLabClock=Date.parse('2026-12-14T02:10:00Z');
            window.DS5OfficialAvailability.listed=()=>'OUT';
            document.dispatchEvent(new Event('ds5:data-updated'));
        }""")
        expect(card).to_have_count(0)
    finally:
        page.close()

def verify_public_prediction_lab(browser, viewport, url, name):
    page = browser.new_page(viewport=viewport)
    try:
        page.add_init_script("window.DAMES_DISABLE_DIRECT_SCORES=true;window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        assert_simple_shell(page)
        page.wait_for_function("""() => window.DS5DashboardSource?.().formPlayers
            .some(p=>p.player==='Zion Williamson')""",timeout=45000)
        open_view(page,"players")
        lookup=page.locator("#app-players")
        lookup.locator("#mobile-player-search").fill("Zion Williamson")
        lookup.get_by_role("button",name="Search",exact=True).click()
        lab=page.locator("#lab")
        expect(lab).to_be_visible()
        lab.locator("#stat").select_option("AST")
        result={key:lab.locator(selector).inner_text() for key,selector in {
            "line":"#detail-line","projection":"#model-proj","estimate":"#model-estimate",
            "fixture":"#detail-fixture","status":"#detail-status"}.items()}
        if result["line"]!="—":
            proof=page.locator("#player-evidence")
            proof.locator(":scope > summary").click()
            note=proof.locator("#detail-evidence-note")
            expect(note).to_be_visible()
            # Unlike the injected stale/future/omitted fixtures, the public
            # board may legitimately receive a new exact recheck during this run.
            evidence=note.evaluate("""node => {
                const now=Date.now(), feed=window.DS5MarketCacheSnapshot?.()?.NBA;
                const cards=window.DS5ModelCards, context=cards?.lineContext?.(feed,now);
                const line=Number(document.querySelector('#detail-line').textContent);
                const forecast=Number(document.querySelector('#model-proj').textContent);
                const format=stamp=>new Date(stamp).toLocaleString("en-US",{
                  timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"
                })+" ET";
                const candidates=(feed?.quotes||[]).filter(q=>q.player==="Zion Williamson"&&
                    q.market_key==="player_assists"&&q.line===line&&
                    cards?.nba?.(q,now,context)?.projection?.toFixed(1)===forecast.toFixed(1));
                const rechecks=candidates.map(q=>{
                    const proof=cards.lineObservation(q,context,now);
                    const seen=Date.parse(proof?.observedAt), tip=Date.parse(q.event_start);
                    return proof?.status==="current"&&seen<=now&&now-seen<30*60000&&now<tip?
                      "Exact line rechecked "+format(seen)+".":null;
                }).filter(Boolean);
                return {text:node.textContent,rechecks,selected:window.DS5DashboardSource?.().selectedPlayer};
            }""")
            assert evidence["selected"]=="Zion Williamson",evidence
            if "Exact line rechecked " in evidence["text"]:
                assert any(s in evidence["text"] for s in evidence["rechecks"]),evidence
                assert "Current line availability is unverified" not in evidence["text"],evidence
            elif "The latest complete source receipt did not return this saved line" not in evidence["text"]:
                assert "Current line availability is unverified" in evidence["text"],evidence
        else:
            assert result["estimate"]=="—",result
        verify_player_theme(page)
        print(f"PASS public {name}: Players / Zion Williamson / Assists and black/green theme: {result}",flush=True)
    finally:
        page.close()

def verify_saved_nfl_detail(browser, viewport, url, standalone=False):
    """Exact published V3 future fixture, then isolated malformed/legacy variants."""
    page=browser.new_page(viewport=viewport)
    fixture=json.loads((ROOT/"tests/fixtures/ds5_detail_nfl_v3_20261214.json").read_text())
    row=copy.deepcopy(fixture["row"])
    current={"row":row, "manifest_reads":0}
    origin=url.split("/dames-picks/")[0]+"/"
    def router(route):
        from urllib.parse import urlsplit
        path=urlsplit(route.request.url).path
        if path.endswith("/nfl/data/schedule_2026.json"):
            route.fulfill(json={"season":2026,"games":[fixture["game"]]})
        elif path.endswith("/nfl/data/latest_2026.json"):
            current["manifest_reads"] += 1
            # Simulate a real publication handoff: the first manifest is old
            # and its shard already belongs to the fresh snapshot.
            captured = "2026-12-13T01:00:00Z" if not standalone and current["manifest_reads"] == 1 else row["captured_at"]
            route.fulfill(json={"season":2026,"rows":1,"captured_at":captured,"files":["latest_2026_00.csv"]})
        elif path.endswith("/nfl/data/latest_2026_00.csv"):
            output=io.StringIO();writer=csv.DictWriter(output,fieldnames=list(current["row"]))
            writer.writeheader();writer.writerow(current["row"])
            route.fulfill(body=output.getvalue(),content_type="text/csv")
        elif path.endswith("/nfl/data/active_frozen_2026.json"):
            route.fulfill(json={"scope":"EXACT_ARCHIVED_PREGAME_ROWS","records":[]})
        elif path.endswith("/nfl/data/standard_quote_only_2026.json"):
            # This case isolates one saved model; unrelated provider-only
            # offers are exercised separately by the quote adapter fixtures.
            route.fulfill(json={"schema":"NFL_STANDARD_QUOTE_ONLY_V1","season":2026,
                "source":"PrizePicks","source_commit":fixture["source_private_commit"],
                "captured_at":row["captured_at"],"records":[],"frozen_records":[]})
        elif route.request.url.startswith(origin):route.continue_()
        else:route.abort()
    try:
        page.route("**/*",router)
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.fixtureDetailClock=Date.parse('2026-12-14T02:20:00Z');
            Date.now=()=>window.fixtureDetailClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
        page.wait_for_function("""() => window.DS5DashboardSource?.().league==='NFL' &&
            window.DS5DashboardSource().status==='complete' && window.DS5DashboardSource().picks.length===1""",timeout=45000)
        if standalone:
            page.locator("#search").fill(row["player"])
            page.locator("#search").press("Enter")
        else:
            assert current["manifest_reads"] == 2, current["manifest_reads"]
            assert page.evaluate("window.DS5DashboardSource().nflFrozenStatus") == "complete"
            assert page.evaluate("window.DS5DashboardSource().nflFrozenCapture") == row["captured_at"]
            # The future NFL fixture appears under Tomorrow and opens the same
            # immutable record from its card, including a separate push mass.
            page.locator("#app-day").select_option("2026-12-14")
            card=page.locator('#app-props-list .simple-player-card[data-player="Trevor Lawrence"]')
            expect(card).to_be_visible()
            tile=card.locator('[data-stat="Pass Completions"]')
            expect(tile.locator("dd")).to_have_text(["20", "20.7"])
            assert card.locator(".simple-player-avatar").evaluate("(el) => el.getAttribute('aria-hidden')") == "true"
            team_logo = page.evaluate("""() => {
                const avatar=window.DS5TeamEmblem("NFL","JAX","TL");
                const image=avatar.querySelector("img");
                const src=image.src; image.dispatchEvent(new Event("error"));
                return [src,avatar.textContent,window.DS5TeamEmblem("NFL","UNKNOWN","TL").textContent];
            }""")
            assert team_logo == ["https://a.espncdn.com/i/teamlogos/nfl/500/jax.png", "TL", "TL"]
            expect(tile.locator(".ds5-nfl-hit-estimate strong")).to_have_text("46%")
            expect(tile.locator(".ds5-nfl-hit-estimate")).to_have_attribute("title",re.compile("6.6% push"))
            card.get_by_role("button",name="View Trevor Lawrence player details",exact=True).focus()
            card.get_by_role("button",name="View Trevor Lawrence player details",exact=True).press("Enter")
            assert_destination(page,"players")
        page.locator("#stat").select_option("Pass Completions")
        lab=page.locator("#lab")
        expect(lab.locator("#model-proj")).to_have_text("20.7")
        expect(lab.locator("#detail-line")).to_have_text("20.0")
        expect(lab.locator("#detail-lean")).to_have_text("Leans over")
        if standalone:
            expect(lab.locator("#detail-status")).to_contain_text("Saved")
        else:
            expect(lab.locator("#detail-status")).to_be_hidden()
        expect(lab.locator("#detail-fixture")).to_contain_text("PIT @ JAX")
        estimate=lab.locator("#model-estimate")
        expect(estimate).to_have_text("46%")
        expect(estimate).to_have_attribute("title",re.compile("Uncalibrated.*6.6% push chance is separate"))
        expect(estimate).to_have_attribute("title",re.compile(re.escape(row["captured_at"])))
        expect(lab.locator("#detail-push")).to_be_visible()
        expect(lab.locator("#detail-push")).to_have_text("6.6% chance of a tie (push), counted separately.")
        proof=page.locator("#player-evidence")
        assert not proof.evaluate("el=>el.open")
        if not standalone:
            expect(proof.locator("#app-player-ai")).to_have_count(1)
            expect(proof.locator("#app-player-ai")).to_be_hidden()
            save_screenshot(page,"player-nfl")
        proof.locator(":scope > summary").click()
        expect(proof.locator("#detail-evidence-note")).to_be_visible()
        expect(proof.locator("#detail-evidence-note")).to_contain_text("Saved")
        expect(proof).to_contain_text("9:09 PM ET")
        expect(proof).to_contain_text("Current line availability is unverified")
        assert page.evaluate("window.DS5DashboardSource().selectedPick.direction")=="LESS"
        assert page.evaluate("window.DamesPickPolicy.decision(window.DS5DashboardSource().selectedPick).status")=="pass"
        # The descriptive past-game clears follow the displayed Over side;
        # the original frozen Less direction remains untouched.
        page.evaluate("""() => {
            const p=window.DS5DashboardSource().picks[0];
            p.logs=[{date:'2026-11-20',actual:25},{date:'2026-11-27',actual:24},{date:'2026-12-04',actual:10}];
            document.querySelector('#stat').dispatchEvent(new Event('change'));
        }""")
        page.locator("#player-more-stats summary").click()
        expect(page.locator("#splits tbody")).to_be_visible()
        expect(page.locator("#splits tbody")).to_contain_text("2/3 past games")
        if not standalone:
            assert page.locator("#ds5-top-cards article").count()==0
            assert page.evaluate("document.documentElement.scrollWidth")<=viewport["width"]+1
        # Inspecting a saved quote does not renew it when it ages or tips off.
        for stamp,label in [("2026-12-14T04:20:00Z","Saved"),("2026-12-15T01:20:00Z","Archived")]:
            page.evaluate("""({stamp,row}) => {
                window.fixtureDetailClock=Date.parse(stamp);
                window.DS5DashboardSource().selectPlayer(row.player,row.stat,row.player_id,row.team);
            }""",{"stamp":stamp,"row":row})
            expect(estimate).to_have_text("46%")
            if standalone:
                expect(lab.locator("#detail-status")).to_contain_text(label)
            elif label=="Archived":
                expect(lab.locator("#detail-status")).to_have_text("Past game")
            else:
                expect(lab.locator("#detail-status")).to_be_hidden()
            expect(proof.locator("#detail-evidence-note")).to_contain_text(label)
            expect(lab.locator("#detail-fixture")).to_contain_text("PIT @ JAX")
        # Returning to a recently loaded league restores that league's stat
        # options instead of leaving NBA PTS selected for an NFL player.
        page.evaluate("window.fixtureDetailClock=Date.parse('2026-12-14T02:20:00Z')")
        page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
        page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
        expect(page.locator("#stat")).to_have_value("Pass Completions")
        expect(lab.locator("#model-proj")).to_have_text("20.7")
        expect(estimate).to_have_text("46%")
        for variant in ("invalid_v3","legacy_v1"):
            changed=copy.deepcopy(row);evidence=json.loads(changed["matchup_evidence"])
            changed["projection_id"]="detail-test-"+variant
            if variant=="invalid_v3":evidence["predictive_distribution"]["calibration_before"]=[2027,1]
            else:
                evidence.update(schema="NFL_OPPONENT_FEATURES_V1",method="NFL_MATCHUP_RESIDUAL_V1")
                evidence.pop("predictive_distribution")
            changed["matchup_evidence"]=json.dumps(evidence);current["row"]=changed
            page.evaluate("""() => {
                window.fixtureDetailClock=Date.parse('2026-12-14T02:20:00Z');
                document.dispatchEvent(new Event('ds5:recheck-published-lines'));
            }""")
            page.wait_for_function("""tag => window.DS5DashboardSource().status==='complete' &&
                window.DS5DashboardSource().selectedPick?.modelId===tag &&
                window.DS5DashboardSource().selectedPick?.matchupPreview===null""",
                arg=changed["projection_id"],timeout=45000)
            expect(lab.locator("#model-proj")).to_have_text("20.7")
            expect(lab.locator("#model-estimate")).to_have_text("—")
            expect(lab.locator("#detail-push")).to_be_hidden()
        # This hostile local copy has the same display name and team but a
        # different stable identity. Its newer receipt must not win selection.
        page.evaluate("""row => {
            const source=window.DS5DashboardSource(),original=source.picks[0];
            source.picks.unshift({...original,playerId:'wrong-player-id',line:999,projection:1000,
                captured:'2026-12-14T02:19:00Z'});
            source.selectPlayer(row.player,row.stat,row.player_id,row.team);
        }""",row)
        expect(lab.locator("#detail-line")).to_have_text("20.0")
        assert str(page.evaluate("window.DS5DashboardSource().selectedPick.playerId"))==str(row["player_id"])
    finally:
        page.close()

def verify_live_market_cards(browser, viewport, url, production):
    page = browser.new_page(viewport=viewport, device_scale_factor=1)
    try:
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.ds5TestNow=Date.parse('2026-12-13T21:42:00Z');
            Date.now=()=>window.ds5TestNow;""")
        if not production:
            origin = url.split("/dames-picks/")[0] + "/"
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        # Actual authorized 28-row DET–IND standard quote fixture, frozen in
        # repository receipt ff6d246d18b8a025e5eea4a5898894ef064a8e21.
        rows = [
        ("Pascal Siakam", "player_points", 21),
        ("Isaiah Joe", "player_points", 17.5),
        ("Daniss Jenkins", "player_points", 15.5),
        ("Duncan Robinson", "player_points", 14.5),
        ("John Collins", "player_points", 13.5),
        ("Aaron Nesmith", "player_points", 12.5),
        ("Andrew Nembhard", "player_points", 12.5),
        ("Kelly Oubre Jr.", "player_points", 12.5),
        ("Ivica Zubac", "player_points", 11.5),
        ("Ausar Thompson", "player_points", 11),
        ("Kevin Huerter", "player_points", 9.5),
        ("T.J. McConnell", "player_points", 8.5),
        ("Tolu Smith", "player_points", 7.5),
        ("Ron Holland", "player_points", 6.5),
        ("Ausar Thompson", "player_rebounds", 8),
        ("Pascal Siakam", "player_rebounds", 6),
        ("Kelly Oubre Jr.", "player_rebounds", 4.5),
        ("Kevin Huerter", "player_rebounds", 3.5),
        ("Isaiah Joe", "player_rebounds", 3.5),
        ("Ron Holland", "player_rebounds", 3.5),
        ("Duncan Robinson", "player_rebounds", 2.5),
        ("Ivica Zubac", "player_rebounds", 11),
        ("Tolu Smith", "player_rebounds", 6),
        ("Aaron Nesmith", "player_rebounds", 4),
        ("Andrew Nembhard", "player_assists", 6.5),
        ("Daniss Jenkins", "player_assists", 4.5),
        ("Pascal Siakam", "player_assists", 3),
        ("Ausar Thompson", "player_assists", 6),
        ]
        quotes = [dict(league="NBA", event_id="da1f721bc9aa6db90dd73d1f7796417b",
                       canonical_game_id="401910100", matchup="Detroit Pistons @ Indiana Pacers",
                       event_start="2026-12-13T22:00:00+00:00", observed_at="2026-12-13T21:33:51+00:00",
                       captured_at="2026-12-13T21:34:48+00:00", bookmaker="prizepicks",
                       market_key=market, player=player, line=line, source="the_odds_api",
                       is_standard=True, player_identity_verified=False,
                       model_projection=None, hit_estimate=None, grade=None) for player, market, line in rows]
        page.route("**/nba_odds_github_board.json", lambda route: route.fulfill(
            json={"schema": 1, "source": "the_odds_api", "quotes": quotes}))
        page.route("**/ai_no_line_pregame_archive.json",lambda r:r.fulfill(json={
            "status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE","predictions":[]}))
        page.route("**/nba_schedule.json",lambda r:r.fulfill(json={"games":[{
            "id":"401910100","start":"2026-12-13T22:00:00+00:00",
            "away":"Detroit Pistons","home":"Indiana Pacers","away_abbreviation":"DET",
            "home_abbreviation":"IND","game":"Detroit Pistons @ Indiana Pacers"}]}))
        page.route("**/api/v1/odds/board?*", lambda route: route.fulfill(
            json={"status": "no_recent_standard_lines", "quotes": []}))
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if production:
            # Push/dispatch runs can start before the controlled Pages rollout.
            # Check the actual branded homepage before exercising the new module;
            # PR jobs verify the candidate from their local server, not production.
            token = 'script[src*="simple-today.js"]'
            for attempt in range(15):
                if page.locator(token).count():
                    break
                time.sleep(6)
                page.reload(wait_until="domcontentloaded", timeout=20000)
            else:
                raise AssertionError("Public simplified Today card assets did not deploy")
        market = page.locator("#app-props-list")
        cards=market.locator(".simple-player-card")
        expect(cards).to_have_count(12)
        page.locator("#app-today .simple-more").click()
        expect(cards).to_have_count(14)
        expect(market.locator(".ds5-nfl-market-tile")).to_have_count(28)
        # Quote-only rows already say why they have no model. The compact layout
        # omits the second unavailable-estimate block without inventing a value.
        expect(market.locator(".ds5-nfl-hit-estimate")).to_have_count(0)
        expect(market).to_contain_text("Quote only. No verified model comparison is attached.")
        expect(market.get_by_text("Projection", exact=True).first).to_be_visible()
        assert all(t == "No forecast" for t in market.locator(".ds5-nfl-lean").all_text_contents())
        assert all(t == "Quote only" for t in market.locator(".ds5-nfl-lean").evaluate_all("els=>els.map(el=>el.title)"))
        assert page.locator("#ds5-top-cards article").count() == 0
        # A periodic data refresh can replace the card between Playwright's
        # count assertion and bounding_box().  Check the expected visible
        # expanded layout in a single browser evaluation, without weakening
        # the exact 14-player/28-market fixture or width requirement.
        page.wait_for_function("""width => {
            const cards = [...document.querySelectorAll('#app-props-list .simple-player-card')];
            if (cards.length !== 14 ||
                document.querySelectorAll('#app-props-list .ds5-nfl-market-tile').length !== 28) return false;
            return cards.every(card => {
                const rect = card.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0 && rect.width <= width;
            });
        }""", arg=viewport["width"], timeout=10000)
        if not production:
            # Synthetic frozen model evidence exercises the rendered contract;
            # it never enters repository/provider data or validated pick lists.
            fixture_availability(page,"IND","1627783","2026-12-13T21:30:00Z")
            q = quotes[0]
            q["model_attachment"] = dict(
                schema="NBA_EXACT_LINE_MODEL_COMPARISON_V1", calibrated=False, research_only=True,
                eligible_for_top_picks=False, kind="FROZEN_PRETIP_COMPARISON", attached_at=q["captured_at"],
                forecast_captured_at="2026-12-13T20:50:00Z", quote_captured_at=q["captured_at"],
                quote_observed_at=q["observed_at"], event_id=q["event_id"], canonical_game_id=q["canonical_game_id"],
                event_start=q["event_start"], forecast_start=q["event_start"], matchup=q["matchup"],
                forecast_game=q["matchup"], player=q["player"], forecast_player=q["player"], player_id="1627783",
                team="IND", away_team="DET", home_team="IND", market_key=q["market_key"], stat="PTS",
                line=q["line"], projection=19, model_reference="b"*64, error_reference_id="c"*64,
                identity_method="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT",
                availability={"status":"not_listed","observed_at":"2026-12-13T20:45:00Z"},
                probability=dict(method="CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED",
                    calibrated=False, reference_id="c"*64, model_reference="b"*64, reference_sha256="d"*64,
                    reference_generated_at="2026-12-13T20:50:00Z", calibration_train_before="2026-12-01",
                    calibration_from="2026-12-01", calibration_through="2026-12-10", training_cutoff="2026-12-13",
                    support="nonnegative_integer", rounding="nearest_integer_half_up", sample_size=1000,
                    counts={"more":300,"less":600,"push":100},more=.3,less=.6,push=.1))
            refresh_published(page)
            modeled = market.locator(".simple-player-card").filter(has_text="Pascal Siakam").locator(".ds5-nfl-market-tile").filter(
                has=page.get_by_role("heading",name="Points",exact=True))
            expect(modeled.locator("dd")).to_have_text(["21", "19.0"])
            nba_logo = page.evaluate("""() => {
                const avatar=window.DS5TeamEmblem("NBA","IND","PS");
                return avatar.querySelector("img").src;
            }""")
            assert nba_logo == "https://a.espncdn.com/i/teamlogos/nba/500/ind.png"
            expect(modeled.locator(".ds5-nfl-lean")).to_have_text("UNDER · Research")
            expect(modeled.locator(".ds5-nfl-lean")).to_have_css("color", "rgb(255, 82, 96)")
            over = page.evaluate("""() => {
                const card=window.DS5PlayerMarketCard({player:"Fixture",context:"Fixture",markets:[
                  {market:"Points",line:10,projection:12,signal:{text:"Over",color:"over"}}]});
                document.body.append(card);
                try {
                  const badge=card.querySelector(".ds5-nfl-lean");
                  return [badge.textContent,getComputedStyle(badge).color];
                } finally { card.remove(); }
            }""")
            assert over == ["OVER", "rgb(57, 255, 20)"], over
            expect(modeled.locator(".ds5-nfl-hit-estimate span")).to_have_text("Model estimate")
            expect(modeled.locator(".ds5-nfl-hit-estimate strong")).to_have_text("60%")
            expect(modeled.locator(".ds5-nfl-hit-estimate")).to_have_attribute("title", re.compile("Uncalibrated.*10.0% push"))
            receipt = page.evaluate("""async () => {
                const now=Date.now(), start=new Date(now+300000).toISOString();
                const e={id:'401910100',date:start,status:{type:{state:'pre',name:'STATUS_SCHEDULED'}},
                  competitions:[{competitors:[
                    {homeAway:'away',team:{id:'6',abbreviation:'DET',displayName:'Detroit Pistons'}},
                    {homeAway:'home',team:{id:'11',abbreviation:'IND',displayName:'Indiana Pacers'}}],
                    odds:[{provider:{id:'100',name:'DraftKings'},homeTeamOdds:{team:{id:'11'},moneyLine:-160},
                      awayTeamOdds:{team:{id:'6'},moneyLine:135},overUnder:231.5,details:'IND -3.5',spread:-3.5}]}]};
                const l=window.DamesPicksLive;
                const n=await l.fetchNFL({games:[{game_id:'fixture',kickoff_utc:start,away:'DET',home:'IND'}]},
                    {now,fetch:async()=>({ok:true,json:async()=>({events:[e]})})});
                const bad=structuredClone(e);bad.competitions[0].odds[0].awayTeamOdds.team.id='99';
                const book=l.pregameMoneyline(e,now);
                const refused=l.pregameMoneyline(bad,now)===null&&l.pregameMoneyline(e,now+300000)===null;
                const game={id:'401910100',start:'2026-12-13T22:00:00+00:00',state:'scheduled',
                  away_name:'Detroit Pistons',home_name:'Indiana Pacers',away_code:'DET',home_code:'IND',
                  moneyline:{...book,start:'2026-12-13T22:00:00+00:00'}};
                window.DS5DashboardSource=()=>({league:'NBA',games:[game],picks:[]});
                document.dispatchEvent(new CustomEvent('ds5:open-game-lines',{detail:{league:'NBA',gameId:game.id}}));
                return {book,refused,nfl:n?.scoreboard?.[0]?.moneyline?.away,
                        score:n?.scoreboard?.[0]?.away_score};
            }""")
            assert receipt["book"]["spread"] == {"home":-3.5,"away":3.5}
            assert receipt["refused"] and receipt["nfl"] == "+135" and receipt["score"] is None
            detail=page.locator("#ds5-game-lines")
            expect(detail).to_be_visible()
            expect(detail.get_by_role("heading",name="Pregame team markets")).to_be_visible()
            expect(detail).to_contain_text("231.5")
            expect(detail).to_contain_text("+3.5")
            expect(detail).to_contain_text("-160")
            same=detail.locator(".ds5-projection-player").filter(has_text="Pascal Siakam").locator(".ds5-nfl-market-tile").filter(
                has=page.get_by_role("heading",name="Points",exact=True))
            player_card=detail.locator(".ds5-projection-player").filter(has_text="Pascal Siakam")
            expect(player_card).to_have_css("background-color","rgb(17, 17, 17)")
            expect(player_card).to_have_css("background-image","none")
            expect(player_card.locator("h4")).to_have_css("color","rgb(245, 245, 245)")
            expect(same).to_have_css("background-color","rgb(23, 23, 23)")
            expect(same.locator("h5")).to_have_css("color","rgb(245, 245, 245)")
            expect(same.locator("dd")).to_have_text(["21","19.0"])
            expect(same.locator(".ds5-nfl-lean")).to_have_text("UNDER · Research")
            expect(same.locator(".ds5-nfl-lean")).to_have_css("color", "rgb(255, 82, 96)")
            expect(same.locator(".ds5-nfl-hit-estimate strong")).to_have_text("60%")
            expect(detail).to_contain_text("Model saved Dec 13")
            detail.get_by_role("button",name="Close",exact=True).click()
            assert page.locator("#ds5-top-five .ds5-nba-live-player").count()==0
        page.evaluate("window.ds5TestNow=Date.parse('2026-12-13T22:00:00Z')")
        refresh_published(page)
        expect(market.locator('[data-record-status="Current line"]')).to_have_count(0)
        expect(market.locator('[data-record-status="Archived pregame line"]')).to_have_count(28)
        expect(page.locator("#app-props-status")).to_contain_text("28 props")
        expect(cards).to_have_count(14 if production else 15)
        assert page.locator("#ds5-top-cards article").count()==0
    finally:
        page.close()

def verify_live_first_fixture(browser, viewport, url):
    # Use the real dashboard entry with a fixed slate and independent score
    # receipt. Provider routes are blocked; no odds or data collection runs.
    page = browser.new_page(viewport=viewport)
    now = "2026-12-13T21:00:00Z"
    def game(game_id, time, away, home, away_name, home_name):
        return dict(id=game_id,start=f"2026-12-13T{time}:00Z",away=away_name,home=home_name,
                    away_abbreviation=away,home_abbreviation=home,game=f"{away_name} @ {home_name}",date_eastern="2026-12-13")
    final = game("101","18:00","PHX","UTA","Phoenix Suns","Utah Jazz")
    awaiting = game("102","18:15","DEN","POR","Denver Nuggets","Portland Trail Blazers")
    first_live = game("103","20:00","BOS","BKN","Boston Celtics","Brooklyn Nets")
    second_live = game("104","20:30","HOU","CHI","Houston Rockets","Chicago Bulls")
    later = game("105","23:00","DET","IND","Detroit Pistons","Indiana Pacers")
    unknown = game("106","19:50","LAL","LAC","Los Angeles Lakers","LA Clippers")
    routes = {
        "/nba_schedule.json": {"games":[later,second_live,unknown,final,first_live,awaiting]},
        "/nba_scoreboard_independent.json": {"is_live_score_source":True,"generated_at":now,
            "games":[dict(id=("0022600103" if g["id"]=="103" else g["id"]),game=g["game"],game_state=state,away_score=88,home_score=92,
                          start=g["start"],date_eastern=g["date_eastern"],away_abbreviation=g["away_abbreviation"],home_abbreviation=g["home_abbreviation"])
                     for g,state in [(final,"post"),(first_live,"in"),(second_live,"in")]]
                    + [{"id":unknown["id"],"game":"Wrong matchup","game_state":"in","away_score":88,"home_score":92}]},
        "/current_form.json":{"players":[]},
    }
    origin = url.split("/dames-picks/")[0] + "/"
    def router(route):
        from urllib.parse import urlsplit
        path = urlsplit(route.request.url).path
        if path in routes:
            route.fulfill(json=routes[path])
        elif urlsplit(route.request.url).netloc=="a.espncdn.com" and "/teamlogos/nba/" in path:
            route.fulfill(content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20" fill="green"/></svg>')
        elif route.request.url.startswith(origin):
            route.continue_()
        else:
            route.abort()
    try:
        page.route("**/*", router)
        page.add_init_script(f"""window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.fixtureScoreClock=Date.parse('{now}');
            Date.now=()=>window.fixtureScoreClock;""")
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        cards = page.locator("#app-today .simple-game[data-ds5-league=NBA]")
        expect(cards).to_have_count(6)
        expect(cards.first.locator(".simple-game-time")).to_contain_text("LIVE")
        def order():
            return cards.evaluate_all("(nodes)=>nodes.map(n=>n.dataset.ds5GameId)")
        assert order()==["103","104","105","101","102","106"]
        expect(cards.nth(4).locator(".simple-game-time")).to_have_text("Awaiting score")
        expect(cards.nth(5).locator(".simple-game-time")).to_have_text("Awaiting score")
        expect(cards.nth(3).locator(".simple-game-time")).to_contain_text("Final")
        expect(cards.first.locator(".simple-game-team img")).to_have_count(2)
        expect(cards.first.locator('img').first).to_have_attribute("src","https://a.espncdn.com/i/teamlogos/nba/500/bos.png")
        expect(cards.first.locator(".simple-game-value")).to_have_text(["88","92"])
        assert page.evaluate("getComputedStyle(document.body).backgroundColor")=="rgb(0, 0, 0)"
        assert page.locator(".sport-nav button.selected").evaluate("e=>getComputedStyle(e).backgroundColor")=="rgb(57, 255, 20)"
        page.evaluate("""() => {
            const old=window.DS5DashboardSource;
            window.DS5DashboardSource=()=>{const source=old();return {...source,games:source.games.map(g=>
              g.id==="105"?{...g,moneyline:{id:g.id,game:"Detroit Pistons @ Indiana Pacers",start:g.start,
                book:"DraftKings",observed_at:new Date(Date.now()-30000).toISOString(),
                away:"+115",home:"-135",spread:{away:2.5,home:-2.5},total:226.5}}:g)}};
            document.dispatchEvent(new Event("ds5:data-updated"));
        }""")
        priced=page.locator('#app-today .simple-game[data-ds5-game-id="105"]')
        expect(priced.locator(".simple-game-value")).to_have_text(["+115","-135"])
        expect(priced.locator(".simple-game-market")).to_have_text("IND -2.5 · O/U 226.5")
        # Test-only frozen quote on the live cross-ID fixture; preserve exact tip
        # and original pregame capture so the real home drawer has a player card.
        page.evaluate("""() => {
            const old=window.DS5DashboardSource;
            window.DS5DashboardSource=()=>{const source=old(),fixture=source.games.find(g=>g.id==="103");
              const p={sport:"NBA",player:"Fixture Player",playerId:"fixture",team:"BOS",stat:"PTS",source:"PrizePicks",
                marketTier:"standard",line:19.5,start:fixture.start,gameId:fixture.id,
                captured:new Date(Date.parse(fixture.start)-60000).toISOString(),
                quoteObservedAt:new Date(Date.parse(fixture.start)-60000).toISOString()};
              return {...source,picks:[...(source.picks||[]),p],matchEvent:(row,g)=>row===p?g.id==="103":source.matchEvent?.(row,g)}};
            document.dispatchEvent(new Event("ds5:data-updated"));
        }""")
        expect(cards.first).to_have_attribute("data-state","live")
        cards.first.click()
        drawer = page.locator("#ds5-game-lines")
        expect(drawer.locator("h2")).to_have_text("Boston Celtics at Brooklyn Nets")
        player=drawer.locator(".ds5-projection-player").filter(has_text="Fixture Player")
        expect(player).to_be_visible()
        expect(player).to_have_css("background-color","rgb(17, 17, 17)")
        expect(player.locator("h4")).to_have_css("color","rgb(245, 245, 245)")
        expect(player.locator(".ds5-nfl-market-tile")).to_have_css("background-color","rgb(23, 23, 23)")
        drawer.get_by_role("button",name="Close",exact=True).click()
        expect(cards.first).to_be_focused()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        # A newer score for one game cannot restamp another observed earlier.
        seen = page.evaluate("""() => {
            const now=Date.now(), iso=n=>new Date(n).toISOString();
            const one={game:'first',id:'103',game_state:'in',away_score:88,home_score:92};
            const two={...one,game:'second',id:'104'};
            const board=(when,games)=>({is_live_score_source:true,generated_at:iso(when),games});
            const helper=window.DamesPicksLive;
            const merged=helper.mergeScores(board(now-19*60000,[one]),board(now,[two]),now);
            const refreshed=helper.mergeScores(merged,board(now+2*60000,[two]),now+2*60000);
            return [merged.games.find(g=>g.id==='103')?.observed_at===iso(now-19*60000),
                refreshed.games.map(g=>g.id)];
        }""")
        assert seen == [True, ["104"]]
        # An old receipt must stop moving its games ahead of the slate.
        page.evaluate("""() => {window.fixtureScoreClock+=21*60000;
            document.dispatchEvent(new Event('ds5:data-updated'));}""")
        assert order()==["105","101","102","106","103","104"]
        expect(page.locator('#app-today .simple-game[data-state="live"]')).to_have_count(0)
    finally:
        page.close()

def verify_public_game_cards(page, league, name):
    open_view(page,"today")
    games = page.locator(f'#app-today .simple-game[data-ds5-league="{league}"]')
    page.wait_for_function("""league => {
        const source=window.DS5DashboardSource?.();
        return source?.league===league && source.status==='complete';
    }""",arg=league,timeout=45000)
    if not games.count():
        expect(page.locator("#app-today .simple-games")).to_contain_text("No "+league+" games are published")
        print(f"PASS public {name}: {league} has no published games for the selected day; no fixtures inferred",flush=True)
        return
    live=page.locator(f'#app-today .simple-game[data-ds5-league="{league}"][data-state="live"]')
    chosen=live.first if live.count() else games.first
    state=chosen.get_attribute("data-state")
    game_id=chosen.get_attribute("data-ds5-game-id")
    expected_count=page.evaluate("""({league,gameId})=>{
        const source=window.DS5DashboardSource?.(),now=Date.now();
        const market=window.DS5MarketCacheSnapshot?.();
        const frozen=league==="NFL"?window.DS5CurrentSlate?.frozenNFLBoard(source,now,{includeStarted:true}):null;
        return window.DS5GameLines.collect(source,{league,gameId},now,{market,frozen}).lines.length;
    }""",{"league":league,"gameId":game_id})
    chosen.click()
    detail=page.locator("#ds5-game-lines")
    expect(detail).to_be_visible()
    headline=detail.locator("h2").inner_text()
    assert " at " in headline,headline
    expect(detail).to_have_css("background-color","rgb(11, 11, 11)")
    player_cards=detail.locator(".ds5-projection-player")
    if expected_count:
        expect(player_cards.first).to_be_visible()
    if player_cards.count():
        expect(player_cards.first).to_have_css("background-color","rgb(17, 17, 17)")
        expect(player_cards.first).to_have_css("background-image","none")
        expect(player_cards.first.locator("h4")).to_have_css("color","rgb(245, 245, 245)")
        expect(player_cards.first.locator(".ds5-nfl-market-tile").first).to_have_css("background-color","rgb(23, 23, 23)")
    checked_cards=player_cards.count()
    detail.get_by_role("button",name="Close",exact=True).click()
    expect(chosen).to_be_focused()
    print(f"PASS public {name}: {league} exact game drawer ({headline}), state={state}, player_cards={checked_cards}, saved_lines={expected_count}, black/green palette",flush=True)

def verify_today_forecasts(browser,viewport,url):
    """All eligible no-line forecasts are browsable without inventing a quote."""
    page=browser.new_page(viewport=viewport)
    origin=url.split("/dames-picks/")[0]+"/"
    bos=dict(id="nba-fixture-a",start="2026-12-13T21:00:00Z",state="scheduled",
        away_name="Boston Celtics",home_name="Brooklyn Nets",away_code="BOS",home_code="BKN")
    tor=dict(id="nba-fixture-b",start="2026-12-13T22:00:00Z",state="scheduled",
        away_name="Toronto Raptors",home_name="Oklahoma City Thunder",away_code="TOR",home_code="OKC")
    tomorrow=dict(id="nba-fixture-tomorrow",start="2026-12-14T23:00:00Z",state="scheduled",
        away_name="Boston Celtics",home_name="Brooklyn Nets",away_code="BOS",home_code="BKN")
    def forecast(g,i,**changes):
        return dict(dict(is_pregame_prediction=True,line=None,direction=None,projection=17.5,
            captured_at="2026-12-13T18:00:00Z",start=g["start"],game=f'{g["away_name"]} @ {g["home_name"]}',
            team=g["away_code"],player=f"Player {i:02}",player_id=str(i),stat="PTS"),**changes)
    predictions=[forecast(bos,i) for i in range(25)]+[
        forecast(tor,25,stat="AST"),forecast(bos,26,player="Officially Out"),
        forecast(tor,27,player="Mismatched Game",game="Other @ Teams"),
        forecast(tor,28,player="Line-backed Not Forecast",line=17.5),
        forecast(bos,0,projection=20,captured_at="2026-12-13T18:05:00Z"),
        forecast(bos,0,stat="REB",projection=7),forecast(bos,29,player="Departed Team Fixture"),
        forecast(tomorrow,30,player="Tomorrow Fixture")]
    departure=dict(status="OFFICIAL_TRADE_VERIFIED",player_id="29",player="Departed Team Fixture",
        departed_team="BOS",destination_team="NOP",effective_at="2026-12-11T18:30:00Z",
        observed_at="2026-12-12T00:00:00Z",sources=["https://www.nba.com/celtics/news/fixture-transfer",
        "https://www.nba.com/pelicans/news/fixture-transfer","https://www.nba.com/player/29/fixture-player"])
    try:
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin) else r.abort())
        page.route("**/ai_no_line_pregame_archive.json",lambda r:r.fulfill(json={
            "status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE","predictions":predictions,
            "roster_departures":[departure]}))
        page.route("**/verified_nba_roster_departures.json",lambda r:r.fulfill(json={
            "status":"OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED","roster_departures":[departure]}))
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.todayFixtureClock=Date.parse('2026-12-13T20:00:00Z');Date.now=()=>window.todayFixtureClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("""() => window.DS5ModelOnlySnapshot?.()?.predictions?.some(p=>p.player==='Player 00') &&
            window.DS5ModelCards?.rosterStatus?.()==='ready' && window.DS5DashboardSource?.()?.status==='complete'""",timeout=45000)
        page.evaluate("""games => {
            window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games,picks:[]});
            window.DS5OfficialAvailability={out:p=>p.player_id==='26'};
            document.dispatchEvent(new Event('ds5:data-updated'));
        }""",[bos,tor,tomorrow])
        cards=page.locator("#app-props-list .simple-player-card")
        expect(page.locator("#app-props-status")).to_contain_text("12 of 26 players · 27 props")
        expect(cards).to_have_count(12)
        first=cards.filter(has=page.get_by_role("heading",name="Player 00",exact=True))
        expect(first.locator("h5")).to_have_text(["Points","Rebounds"])
        expect(first.locator("dt")).to_have_text(["Projection","Projection"])
        expect(first.locator("dd")).to_have_text(["20.0","7.0"])
        expect(first.locator(".ds5-nfl-hit-estimate")).to_have_count(0)
        expect(page.locator("#app-props-list")).not_to_contain_text("Officially Out")
        expect(page.locator("#app-props-list")).not_to_contain_text("Departed Team Fixture")
        expect(page.locator("#app-props-list")).not_to_contain_text("Line-backed Not Forecast")
        page.locator("#app-today .simple-more").click();expect(cards).to_have_count(24)
        page.locator("#app-today .simple-more").click();expect(cards).to_have_count(26)
        search=page.locator("#app-prop-search")
        search.fill("Player 24");expect(cards).to_have_count(1)
        expect(cards).to_contain_text("Player 24")
        page.evaluate("document.dispatchEvent(new Event('ds5:data-updated'))")
        expect(search).to_be_focused()
        search.clear()
        filters=open_filters(page)
        page.locator("#app-game-filter").select_option("nba-fixture-b")
        page.locator("#app-stat-filter").select_option("AST")
        expect(filters.locator(":scope > summary")).to_have_text("Filters · 2")
        expect(cards).to_have_count(1);expect(cards).to_contain_text("Player 25")
        page.locator("#app-today").get_by_role("button",name="Clear filters",exact=True).click()
        assert not filters.evaluate("el=>el.open"), "An outside click closes Filters"
        expect(filters.locator(":scope > summary")).to_have_text("Filters")
        page.locator("#app-day").select_option("2026-12-14")
        expect(cards).to_have_count(1);expect(cards).to_contain_text("Tomorrow Fixture")
        expect(cards.locator('[data-record-status="Projection only"]')).to_have_count(1)
        page.locator("#app-day").select_option("2026-12-13")
        page.evaluate("""() => {window.todayFixtureClock=Date.parse('2026-12-13T21:05:00Z');
            document.dispatchEvent(new Event('ds5:data-updated'));}""")
        open_filters(page)
        page.locator("#app-game-filter").select_option("nba-fixture-a")
        filters.locator("#app-game-filter").press("Escape")
        assert not filters.evaluate("el=>el.open")
        expect(filters.locator(":scope > summary")).to_be_focused()
        expect(page.locator("#app-props-status")).to_contain_text("26 players")
        expect(cards.first.locator('[data-record-status="Archived projection only"]')).to_have_count(1)
        expect(cards.first.locator(".ds5-nfl-hit-estimate")).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    finally:
        page.close()


def verify_published_recheck(browser,viewport,url):
    """Refresh adopts a newer publication without renewing an old quote."""
    page=browser.new_page(viewport=viewport)
    origin=url.split("/dames-picks/")[0]+"/"
    fixture_game={"id":"B1","away_code":"MIL","home_code":"MEM","state":"scheduled","start":"2026-12-12T22:00:00Z"}
    versions=[{"publishedAt":"2026-12-12T14:00:00Z","observed":"2026-12-12T13:54:00Z"},
              {"publishedAt":"2026-12-12T15:20:00Z","observed":"2026-12-12T15:19:00Z"}]
    serve={"i":0}
    def backup_response(route):
        latest=versions[serve["i"]]
        route.fulfill(json={"status":"VERIFIED_BACKUP_COMPARISONS","date":"2026-12-12","calibrated":False,
            "publishedAt":latest["publishedAt"],"rows":[{"gameId":"B1","away":"MIL","home":"MEM",
            "start":fixture_game["start"],"observed":latest["observed"],"line":12.5,
            "projection":14.2,"player":"Fixture backup player","stat":"AST"}]})
    try:
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin) else r.abort())
        page.route("**/nba-free-backup.json",backup_response)
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;
            Date.now=()=>Date.parse('2026-12-12T15:25:00Z');""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("() => window.DS5DashboardSource?.()?.status==='complete'",timeout=45000)
        page.evaluate("""game => {window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games:[game],picks:[],formPlayers:[]});
            document.dispatchEvent(new Event('ds5:data-updated'));}""",fixture_game)
        details=page.locator("#app-today .simple-disclosure").filter(has=page.locator("summary",has_text="Data details"))
        details.locator("summary").click()
        expect(page.locator("#ds5-line-freshness")).to_contain_text("Stale quotes only")
        serve["i"]=1
        with page.expect_response(lambda r:"nba-free-backup.json" in r.url and r.ok):
            refresh_published(page)
        expect(page.locator("#ds5-line-freshness")).to_contain_text("Fresh quotes in 1 of 1 remaining games")
        expect(page.locator("#ds5-top-cards article")).to_have_count(0)
    finally:
        page.close()


def verify_projection_only_detail(browser,viewport,url):
    """A Today forecast opens its exact player/game; absent lines stay absent."""
    fixture=json.loads((ROOT/"tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())
    saved=json.loads((ROOT/"tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    archive=fixture["archive"]
    latest=max(archive["prediction_versions"],key=lambda p:p["captured_at"])
    quotes={"value":{"quotes":[]}}
    origin=url.split("/dames-picks/")[0]+"/"
    page=browser.new_page(viewport=viewport)
    try:
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin) else r.abort())
        page.route("**/current_form.json",lambda r:r.fulfill(json=fixture["form"]))
        page.route("**/nba_schedule.json",lambda r:r.fulfill(json={"games":fixture["games"]}))
        page.route("**/ai_no_line_pregame_archive.json",lambda r:r.fulfill(json=archive))
        page.route("**/nba_odds_github_board.json",lambda r:r.fulfill(json=quotes["value"]))
        page.route("**/api/v1/odds/board?*",lambda r:r.fulfill(json={"status":"no_recent_standard_lines","quotes":[]}))
        page.route("**/lagged_matchup_all_market_ledger.json",lambda r:r.fulfill(json={"records":[]}))
        page.route("**/prizepicks_pregame_line_archive.json",lambda r:r.fulfill(json={"records":[]}))
        page.route("**/verified_nba_roster_departures.json",lambda r:r.fulfill(json={
            "status":"OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED","roster_departures":[]}))
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.projectionFixtureClock=Date.parse('2026-12-14T02:20:00Z');Date.now=()=>window.projectionFixtureClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("""() => window.DS5DashboardSource?.()?.status==='complete' &&
            window.DS5ModelOnlySnapshot?.()?.prediction_versions?.length>0 && window.DS5ModelCards.rosterStatus()==='ready'""",timeout=45000)
        page.evaluate("""() => {
            window.actualRosterStatus=window.DS5ModelCards.rosterStatus;
            window.actualDeparted=window.DS5ModelCards.departedBefore;
            window.DS5OfficialAvailability={out:()=>false};
            window.implicitPlayerScrolls=0;
            const original=Element.prototype.scrollIntoView;
            Element.prototype.scrollIntoView=function(...args){
                if(this.id==='intelligence'||this.id==='lab')window.implicitPlayerScrolls++;
                return original.apply(this,args);
            };
        }""")
        page.locator("#app-day").select_option("2026-12-14")
        card=page.locator('#app-props-list .simple-player-card[data-player="Zion Williamson"]')
        expect(card).to_have_count(1)
        expect(card.locator("dd")).to_have_text("4.0")
        expect(card.locator(".ds5-nfl-hit-estimate")).to_have_count(0)
        card.get_by_role("button",name="View Zion Williamson player details",exact=True).click()
        assert_destination(page,"players")
        lab=page.locator("#lab")
        expect(lab).to_have_class(re.compile("detail-projection-only"))
        expect(lab.locator("#model-proj")).to_be_visible()
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        expect(lab.locator("#detail-fixture")).to_contain_text("NOP @ LAL")
        expect(lab.locator("#detail-status")).to_have_text("No line")
        for selector in ("#detail-line","#model-estimate"):
            expect(lab.locator(selector)).to_have_text("—")
            expect(lab.locator(selector)).to_be_hidden()
        expect(lab.locator("#detail-lean")).to_be_hidden()
        expect(lab.locator("#detail-push")).to_be_hidden()
        assert page.evaluate("window.implicitPlayerScrolls")==0
        assert page.evaluate("window.DS5DashboardSource().selectedPick") is None
        proof=page.locator("#player-evidence")
        proof.locator(":scope > summary").click()
        expect(proof.locator("#detail-evidence-note")).to_be_visible()
        expect(proof.locator("#detail-evidence-note")).to_contain_text("9:03 PM ET")
        expect(proof).to_contain_text("No line or hit estimate")
        # Mutations are isolated in this test page. They must never acquire a
        # displayed projection by the player's name or a nearby game date.
        invalids={
            "player identity":{"player_id":"999999"},"team":{"team":"LAL"},
            "stat":{"stat":"REB"},"fixture":{"game":"Other @ Teams"},
            "start":{"start":"2026-12-15T03:01:00+00:00"},
            "future capture":{"captured_at":"2026-12-14T02:30:00+00:00"},
            "post-tip capture":{"captured_at":"2026-12-15T03:01:00+00:00"},
        }
        for label,change in invalids.items():
            changed={**latest,**change}
            clock="2026-12-15T04:00:00Z" if label=="post-tip capture" else "2026-12-14T02:20:00Z"
            page.evaluate("""({row,clock}) => {
                window.projectionFixtureClock=Date.parse(clock);
                window.DS5ModelOnlySnapshot=()=>({status:'IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE',predictions:[row]});
                document.dispatchEvent(new Event('ds5:model-archive-updated'));
            }""",{"row":changed,"clock":clock})
            expect(lab.locator("#model-proj"),label).to_have_text("—")
            expect(lab.locator("#model-estimate"),label).to_have_text("—")
        page.evaluate("""row => {
            window.projectionFixtureClock=Date.parse('2026-12-14T02:20:00Z');
            window.DS5ModelOnlySnapshot=()=>({status:'IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE',
                predictions:[row],prediction_versions:[{...row,projection:row.projection+1}]});
            document.dispatchEvent(new Event('ds5:model-archive-updated'));
        }""",latest)
        expect(lab.locator("#model-proj")).to_have_text("—")
        for gate in ("roster","departure","out"):
            page.evaluate("""({row,gate}) => {
                window.DS5ModelOnlySnapshot=()=>({status:'IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE',predictions:[row]});
                window.DS5ModelCards.rosterStatus=gate==='roster'?()=> 'loading':window.actualRosterStatus;
                window.DS5ModelCards.departedBefore=gate==='departure'?()=>true:window.actualDeparted;
                window.DS5OfficialAvailability={out:()=>gate==='out'};
                document.dispatchEvent(new Event('ds5:model-archive-updated'));
            }""",{"row":latest,"gate":gate})
            expect(lab.locator("#model-proj"),gate).to_have_text("—")
        # Restoring the exact archived receipt also restores its true value.
        page.evaluate("""archive => {
            window.DS5ModelOnlySnapshot=()=>archive;
            window.DS5ModelCards.rosterStatus=window.actualRosterStatus;
            window.DS5ModelCards.departedBefore=window.actualDeparted;
            window.DS5OfficialAvailability={out:()=>false};
            window.DS5DashboardSource().selectPlayer('Zion Williamson','AST','1629627','NOP','401910103');
        }""",archive)
        expect(lab.locator("#detail-status")).to_have_text("Past game")
        expect(proof.locator("#detail-evidence-note")).to_contain_text("Archived pregame projection")
        expect(lab.locator("#detail-fixture")).to_contain_text("NOP @ SAC")
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        # A valid saved line comparison takes precedence for that exact game.
        quotes["value"]=saved
        open_view(page,"today")
        with page.expect_response(lambda r:"nba_odds_github_board.json" in r.url and r.ok):
            refresh_published(page)
        page.evaluate("window.DamesSimpleApp.selectPlayer('Zion Williamson','AST','1629627','NOP','401910103')")
        expect(lab.locator("#detail-line")).to_have_text("3.5",timeout=45000)
        expect(lab.locator("#model-estimate")).to_have_text("57%")
        expect(lab).not_to_have_class(re.compile("detail-projection-only"))
        expect(lab.locator("#detail-line")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    finally:
        page.close()


def main():
    from functools import partial
    from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
    import threading
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self,*_):pass
    out=Path(os.environ.get("DS5_SCREENSHOT_DIR","/tmp/ds5-first-concept"));out.mkdir(parents=True,exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(ROOT/"docs"))) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        local_root=f"http://127.0.0.1:{server.server_port}/"
        url=os.environ.get("DS5_BASE_URL",local_root+"dames-picks/")
        production=bool(os.environ.get("DS5_BASE_URL"))
        with sync_playwright() as p:
            browser=launch_browser(p)
            for name,viewport in [("desktop",{"width":1560,"height":1000}),("phone",{"width":390,"height":844})]:
                if not production:
                    verify_nba_lab_comparison(browser,viewport,url)
                    print(f"PASS {name}: authentic Zion line/projection/estimate/capture, archived state and quote-only rejection",flush=True)
                    verify_nba_player_line_currentness(browser,viewport,url)
                    print(f"PASS {name}: genuine Kenrich line recheck, original forecast clocks, source failure and expiry",flush=True)
                    verify_saved_nfl_detail(browser,viewport,url)
                    print(f"PASS {name}: authentic NFL Tomorrow→player, exact side/push, malformed V3 rejection and unchanged gate",flush=True)
                    if name=="desktop":
                        verify_saved_nfl_detail(browser,viewport,url.rstrip('/')+'/concept-3-connected.html',standalone=True)
                        print("PASS standalone: shared saved NFL evidence dependency",flush=True)
                    verify_live_first_fixture(browser,viewport,url)
                    print(f"PASS {name}: live-first exact games, honest missing scores, old observations never restamped",flush=True)
                    verify_today_forecasts(browser,viewport,url)
                    print(f"PASS {name}: grouped forecasts, every-page search, game/stat/day, out/departure exclusion, honest archive",flush=True)
                    verify_projection_only_detail(browser,viewport,url)
                    print(f"PASS {name}: exact no-line Today→Players, latest saved version, identity/fixture/capture/conflict/out gates",flush=True)
                    verify_published_recheck(browser,viewport,url)
                    print(f"PASS {name}: one refresh adopts newer published quote without ranking it",flush=True)
                else:
                    verify_public_prediction_lab(browser,viewport,url,name)
                verify_live_market_cards(browser,viewport,url,production)
                print(f"PASS {name}: 28 authentic standard quote tiles, no fabricated predictions, separate push and archive at tip",flush=True)
                page=browser.new_page(viewport=viewport)
                errors=[];page.on("pageerror",lambda error:errors.append(str(error)))
                page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;")
                if not production:
                    page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(local_root) else r.abort())
                page.goto(url,wait_until="domcontentloaded",timeout=60000)
                assert_simple_shell(page)
                expect(page.locator("#app-legacy")).to_be_hidden()
                verify_visible_intelligence(page)
                page.screenshot(path=str(out/f"ds5-{name}-today.png"),full_page=True)
                if production:
                    verify_public_game_cards(page,"NBA",name)
                    page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
                    verify_public_game_cards(page,"NFL",name)
                    # Verify the new results presentation on the actual Pages
                    # origin at both viewports, not only synthetic fixtures.
                    if page.locator('script[src*="recent-results=20261223-independent-results"]').count():
                        page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
                        open_view(page,"results")
                        results=page.locator("#app-results #ds5-official-results")
                        expect(results.get_by_role("heading",name="Standard forecast results")).to_be_visible(timeout=25000)
                        expect(results.get_by_text("Forecast comparisons, not official locked picks.",exact=True)).to_be_visible()
                        expect(results.get_by_text("Official Standard archive",exact=True)).to_be_visible()
                        expect(results.locator("#ds5-goblin-scorecard")).to_contain_text("Completed saved slates",timeout=25000)
                        recent=results.locator(".recent-results")
                        recent.get_by_role("button",name="15 days").click()
                        expect(recent.get_by_role("button",name="15 days")).to_have_attribute("aria-pressed","true")
                        print(f"PASS public {name}: "+results.locator(".results-scorecards").inner_text().replace("\n"," | "),flush=True)
                for view in ("players","slip","results","today"):
                    open_view(page,view)
                    if view=="players":
                        expect(page.locator('#app-players [data-partner-view="players"]')).to_be_visible()
                    if view=="results":
                        scorecards=page.locator("#ds5-official-results .results-scorecards")
                        expect(scorecards).to_be_visible(timeout=25000)
                        if viewport["width"]<=720:
                            assert scorecards.evaluate("e=>getComputedStyle(e).gridTemplateColumns.trim().split(/\\s+/).length") == 1
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),view
                open_live_frame(page)
                expect(page.locator('#app-live [data-partner-view="live"]')).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"),"live"
                open_view(page,"today")
                assert not errors,errors
                page.close()
                print(f"PASS {name}: five destinations, one visible page, no duplicate old panels or runtime errors",flush=True)
            browser.close()

if __name__=="__main__":main()
