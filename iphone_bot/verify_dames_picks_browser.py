"""Actual Chromium smoke test of Version E against saved repository feeds, no paid provider calls."""
from __future__ import annotations
import contextlib
import functools
import http.server
import pathlib
import threading
from playwright.sync_api import sync_playwright

ROOT=pathlib.Path(__file__).resolve().parents[1]/"docs"

def check():
    handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(ROOT))
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
    runner=threading.Thread(target=server.serve_forever,daemon=True)
    runner.start()
    url=f"http://127.0.0.1:{server.server_port}/dames-picks/classic.html"
    errors=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
            try:
                page=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=2)
                page.on("pageerror",lambda e:errors.append(str(e)))
                response=page.goto(url,wait_until="domcontentloaded",timeout=45000)
                assert response and response.status==200, "Version E HTTP 200 missing"
                page.wait_for_function("() => document.querySelector('#status').textContent.includes('Checked')",timeout=30000)
                page.locator('[data-view="tracker"]').click()
                try:
                    page.locator("#board:not(.hidden) #cards button[data-id]").first.wait_for(timeout=15000)
                except Exception:
                    details=page.evaluate("""() => ({
                        status:document.querySelector('#status')?.textContent,
                        view:state.mode,
                        now:new Date().toISOString(),
                        nowEastern:new Date().toLocaleString('en-US',{timeZone:'America/New_York'}),
                        nbaCount:state.nba.length,
                        sample:state.nba.slice(0,3).map(p=>({player:p.player,start:p.start,captured:p.captured,stat:p.stat})),
                        currentCount:m.displayCurrentPicks(state.nba,Date.now(),true).length
                    })""")
                    raise AssertionError(f"NBA tracker rendered zero current slate cards: {details}; page errors={errors[:5]}")
                nba_count=page.locator("#board:not(.hidden) #cards button[data-id]").count()
                assert nba_count>0,"No NBA tracker cards from published frozen ledger"
                page.locator("#board:not(.hidden) #cards button[data-id]").first.click()
                page.locator("#detail:not(.hidden)").wait_for()
                assert page.locator("#detail-content .hero").count()==1,"NBA player detail did not render"
                page.locator("#back").click()
                page.locator('[data-league="NFL"]').click()
                page.locator("#board:not(.hidden) #cards button[data-id]").first.wait_for(timeout=15000)
                nfl_count=page.locator("#board:not(.hidden) #cards button[data-id]").count()
                assert nfl_count>0,"No NFL tracker cards from published standard lines"
                page.locator("#board:not(.hidden) #cards button[data-id]").first.click()
                page.locator("#detail:not(.hidden)").wait_for()
                assert page.locator("#detail-content .hero").count()==1,"NFL player detail did not render"
                # UI-only eligible fixture: do not inherit today's first row's
                # stale quote, abstention flags or another model estimate.
                # No fixture is written to a feed or the saved-pick ledger.
                eligibility=page.evaluate("""() => {
                    const now=Date.now(),captured=new Date(now-60000).toISOString();
                    state.picked={...state.picked,sport:'NFL',source:'PrizePicks',
                        start:new Date(now+3600000).toISOString(),captured,
                        quoteObservedAt:captured,marketTier:'standard',quoteOnly:false,
                        line:49.5,projection:56,direction:'MORE',injury:null,
                        injuryUncertainty:false,opponentContextUnavailable:false,singleSourceHistory:false,
                        confidenceCorrection:null,matchupEstimate:null,
                        matchupPreview:{rate:0.61,asOf:captured,sport:'NFL',
                            method:'NFL_MATCHUP_RESIDUAL_V1',calibrated:false,playingTimeUncertain:false}};
                    renderDetail();return forwardDecision(state.picked).status;
                }""")
                assert eligibility=='lean', 'The preview-rendering fixture must be an eligible model lean'
                hero=page.locator('#detail-content .hero')
                assert hero.locator('.classic-market-badge').inner_text()=='Over'
                assert hero.locator('.classic-hit-estimate strong').inner_text()=='Not calibrated'
                assert '61%' not in hero.inner_text()
                assert hero.locator('.meter').count()==0
                assert hero.get_by_text('Estimate methodology',exact=True).count()==1

                # The same estimate must disappear when the forward policy
                # abstains; rendering a preview cannot bypass that policy.
                page.evaluate("() => {state.picked.projection=49.6;renderDetail();}")
                hero=page.locator('#detail-content .hero')
                assert hero.locator('.classic-market-badge').inner_text()=='Pass'
                assert 'The projection is too close to the line.' in hero.inner_text()
                assert '61%' not in hero.inner_text()
                assert hero.locator('.meter').count()==0
                page.evaluate("() => {state.picked.projection=56;state.picked.opponentContextUnavailable=true;renderDetail();}")
                assert hero.locator('.classic-market-badge').inner_text()=='Pass'
                assert 'The player’s role or matchup inputs aren’t verified.' in hero.inner_text()
                assert '61%' not in hero.inner_text()
                page.evaluate("() => {state.picked.opponentContextUnavailable=false;state.picked.quoteObservedAt=new Date(Date.now()-91*60000).toISOString();renderDetail();}")
                assert hero.locator('.classic-market-badge').inner_text()=='Pass'
                assert 'A fresh, verified standard line isn’t available.' in hero.inner_text()
                assert '61%' not in hero.inner_text()
                page.evaluate("() => {state.picked.quoteObservedAt=state.picked.captured;delete state.picked.matchupPreview;renderDetail();}")
                assert hero.locator('.classic-hit-estimate strong').inner_text()=='Not calibrated'
                assert hero.locator('.meter').count()==0
                page.evaluate("() => {state.picked.quoteOnly=true;state.picked.projection=null;state.picked.direction=null;renderDetail();}")
                assert 'Line only' in hero.inner_text()
                assert hero.locator('.classic-market-badge').inner_text()=='Pass'
                assert hero.locator('[data-metric=projection] strong').inner_text()=='—'
                assert hero.locator('.classic-hit-estimate strong').inner_text()=='Not calibrated'
                assert '61%' not in hero.inner_text()
                assert hero.locator('.meter').count()==0

                page.locator("#back").click()
                page.locator('[data-view="live"]').click()
                page.locator('[data-league="NBA"]').click()
                nba_live_games=page.locator("[data-game]").count()
                assert nba_live_games>0,"Published NBA scoreboard games are missing from Live"
                page.locator("[data-game]").first.click()
                assert page.locator("#detail-content").get_by_text("Full published player box score",exact=False).count()>0
                assert page.locator("#detail-content").get_by_text("Saved pregame standard lines",exact=False).count()>0
                page.locator("#back").click()
                page.locator('[data-league="NFL"]').click()
                nfl_live_games=page.locator("[data-game]").count()
                assert nfl_live_games>0,"Published NFL scoreboard games are missing from Live"
                page.locator("[data-game]").first.click()
                assert page.locator("#detail-content").get_by_text("Full published player box score",exact=False).count()>0
                assert page.locator("#detail-content").get_by_text("Scoreboard",exact=True).count()>0
                assert not errors, f"Client-side JavaScript exceptions: {errors[:5]}"
                print(f"Version E Chromium PASS: {nba_count} NBA / {nfl_count} NFL forecast cards, {nba_live_games} NBA / {nfl_live_games} NFL live-scoreboard game cards")
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()

if __name__=="__main__":
    check()
