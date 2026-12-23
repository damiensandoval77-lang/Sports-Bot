#!/usr/bin/env python3
"""Local release gate for four useful destinations and one Live renderer.

Checked-in data only. Synthetic card examples below verify presentation
invariants; they do not become provider records or model results.
"""
import os
import re
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.simple_app_contract import assert_simple_shell, assert_destination, open_view, open_live_frame, assert_route_url

DOCS=ROOT/"docs"
OUT=ROOT/"test-artifacts"
OUT.mkdir(exist_ok=True)

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_): pass


def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(DOCS)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    host=f"http://127.0.0.1:{server.server_port}"
    url=host+"/dames-picks/"
    try:
      with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        for w in (390,768,1448):
            page=browser.new_page(viewport={"width":w,"height":950},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(host) else route.abort())
            page.goto(url,wait_until="domcontentloaded")
            assert_simple_shell(page)
            assert not any("/classic.html" in frame.url for frame in page.frames), "Live should load on demand"
            expect(page.locator("#app-players #lab")).to_be_hidden()
            page.screenshot(path=str(OUT/f"dames-unified-home-{w}.png"),full_page=True)
            # Keyboard activation uses the same route as a phone tap. Browser
            # history restores the destination instead of exposing old panels.
            players=page.get_by_role("navigation",name="Main navigation").get_by_role("button",name="Players",exact=True)
            players.focus();players.press("Enter")
            assert_destination(page,"players");assert_route_url(page,"players")
            expect(page.locator("#mobile-player-search")).to_be_visible()
            open_view(page,"results");assert_route_url(page,"results")
            expect(page.locator("#app-results #ds5-official-results")).to_be_visible()
            expect(page.locator("#app-results #ds5-watchlist")).to_be_visible()
            page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
            page.go_back();assert_destination(page,"players")
            expect(page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True)).to_have_class("selected")
            assert_route_url(page,"players")
            page.go_forward();assert_destination(page,"results")
            expect(page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True)).to_have_class("selected")
            assert_route_url(page,"results")
            open_view(page,"live")
            expect(page.locator("#app-live-board .simple-live-game").first).to_be_visible(timeout=15000)
            expect(page.locator("#unified-frame")).not_to_have_attribute("src", re.compile("classic"))
            old=open_live_frame(page)
            old.wait_for_function("() => typeof state!=='undefined' && state.mode==='live'",timeout=35000)
            expect(old.locator('.nav')).to_be_hidden()
            for league in ("NFL","NBA"):
                page.locator(".sport-nav").get_by_role("button",name=league,exact=True).click()
                old.wait_for_function("league => state.league===league",arg=league,timeout=15000)
                expect(page.locator(".sport-nav").get_by_role("button",name=league,exact=True)).to_have_class("selected")
            old.wait_for_function("() => !!state.updated && !state.loading",timeout=45000)
            published=old.evaluate("() => m.currentSlateGames(state.liveGames,'NBA').map(g=>({id:g.sport+'|'+g.gameId,game:g.game}))")
            game_cards=old.locator('#cards button[data-game]')
            expect(game_cards).to_have_count(len(published))
            if published:
                selected=game_cards.first.get_attribute("data-game")
                expected=next(g["game"] for g in published if g["id"]==selected)
                game_cards.first.click()
                expect(old.locator("#detail")).to_be_visible()
                expect(old.locator("#player")).to_have_text(expected)
                expect(old.locator("#player")).to_be_focused()
                old.get_by_role("button",name="Back",exact=True).click()
                expect(old.locator("#detail")).to_be_hidden()
                expect(game_cards).to_have_count(len(published))
            else:
                expect(old.locator("#cards")).to_contain_text("No NBA game snapshots published")
            # Live score taps keep the modern screen and do not load classic.
            expect(page.locator("#app-live-tracker summary")).to_be_visible()
            page.locator("#app-live-tracker summary").click()
            expect(page.locator("#unified-frame")).not_to_have_attribute("src",re.compile("classic"))
            page.evaluate("""() => {
                const start=new Date().toISOString();
                window.__savedRouteSource=window.DS5DashboardSource;
                window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games:[
                  {id:'test-outer-nba',start,state:'live',away_code:'UTA',home_code:'CLE',awayScore:51,homeScore:53}
                ],picks:[{sport:'NBA',player:'Sample player',team:'UTA',stat:'PTS',line:17.5,
                  gameId:'test-outer-nba',playerId:'111',start,captured:new Date(Date.now()-60000).toISOString()}],
                matchEvent:()=>true,
                liveGame:()=>({observedAt:new Date().toISOString(),fresh:true,state:'in',
                  players:[{player:'Sample player',team:'UTA',stats:{PTS:11}}]})});
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            tile=page.locator('#app-live-board [data-ds5-game-id="test-outer-nba"]')
            expect(tile).to_contain_text("51–53")
            tile.click()
            native=page.locator("#app-live-game-detail")
            expect(native).to_be_visible()
            expect(native).to_contain_text("UTA 51 · CLE 53")
            expect(native).to_contain_text("Sample player")
            expect(native).to_have_css("background-color","rgb(11, 11, 11)")
            expect(native.locator(".simple-native-live-player").first).to_have_css("background-color","rgb(17, 17, 17)")
            expect(native.locator(".simple-native-live-player h3").first).to_have_css("color","rgb(245, 245, 245)")
            expect(native).to_contain_text("PTS 11 / 17.5 saved line")
            expect(page.locator("#unified-frame")).not_to_have_attribute("src",re.compile("classic"))
            native.get_by_role("button",name="All games",exact=True).click()
            expect(native).to_be_hidden()
            expect(tile).to_be_focused()
            page.evaluate("""() => {
                window.DS5DashboardSource=window.__savedRouteSource;
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            # Replay the saved Detroit–Minnesota fixture with late stats.
            page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
            page.evaluate("""() => {
                const start='2026-12-21T01:20:00Z', id='2026_15_DET_MIN';
                window.__savedDelayedSource=window.DS5DashboardSource;
                window.__delayedActuals=false;
                window.__finishedScore=false;
                const picks=[
                  ['PASS_ATT','Pass attempts',35.5],['PASS_CMP','Pass completions',22.5],
                  ['PASS_INT','Interceptions',0.5]
                ].map(([target,stat,line])=>({sport:'NFL',gameId:id,player:'Kirk Cousins',playerId:'00-0029604',
                  team:'MIN',opponent:'DET',target,stat,line,start,captured:'2026-12-21T00:53:20.076694Z'}));
                window.DS5DashboardSource=()=>({league:'NFL',status:'complete',games:[
                  {id,start,state:'live',away_code:'DET',home_code:'MIN',awayScore:3,homeScore:7,
                   observedAt:new Date(Date.now()-60000).toISOString()}
                ],picks,matchEvent:()=>true,liveGame:()=>window.__delayedActuals?({
                  observedAt:new Date().toISOString(),fresh:true,state:window.__finishedScore?'final':'in',
                  awayScore:window.__finishedScore?31:24,homeScore:window.__finishedScore?24:17,
                  players:[{player:'Kirk Cousins',team:'MIN',stats:{PASS_ATT:5,PASS_CMP:4,PASS_INT:0}}]
                }):null});
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            page.locator('#app-live-board [data-ds5-game-id="2026_15_DET_MIN"]').click()
            expect(native).to_contain_text("DET 3 · MIN 7")
            expect(native).to_contain_text("Pass attempts Pending / 35.5 saved line")
            expect(native).to_contain_text("Pass completions Pending / 22.5 saved line")
            page.evaluate("""() => {
                window.__delayedActuals=true;
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            expect(native).to_contain_text("Pass attempts 5 / 35.5 saved line")
            expect(native).to_contain_text("Pass completions 4 / 22.5 saved line")
            expect(native).to_contain_text("Interceptions 0 / 0.5 saved line")
            expect(native).to_contain_text("Live · DET 24 · MIN 17")
            page.evaluate("""() => {
                window.__finishedScore=true;
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            expect(native).to_contain_text("Final · DET 31 · MIN 24")
            expect(native).to_contain_text("Pass attempts 5 / 35.5 saved line")
            expect(page.locator("#unified-frame")).not_to_have_attribute("src",re.compile("classic"))
            native.get_by_role("button",name="All games",exact=True).click()
            page.evaluate("""() => {
                window.DS5DashboardSource=window.__savedDelayedSource;
                document.dispatchEvent(new Event('ds5:data-updated'));
            }""")
            page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
            old=open_live_frame(page)
            old.wait_for_function("() => typeof state!=='undefined' && state.mode==='live'",timeout=35000)
            # Synthetic DOM-only examples; no quotes, predictions, or grades are published.
            # An uncalibrated preview never becomes a percentage in either sport.
            tile_report=old.locator("#cards").evaluate("""host => {
                const a={sport:'NBA',gameId:'nba-test',team:'DET',opponent:'IND',playerId:'123',
                  player:'NBA sample',start:'2026-12-28T00:00:00Z',captured:'2026-12-27T18:00:00Z',
                  source:'PrizePicks standard',quoteOnly:false,stat:'PTS',line:null,projection:18.25,
                  direction:null,matchupPreview:{rate:.97}};
                let b={...a,stat:'AST',line:5.5,projection:7.0,direction:'MORE'};
                let c={...a,sport:'NFL',gameId:'nfl-test',team:'DET',stat:'Passing Yards',
                  playerId:'nfl23',player:'NFL sample',line:199.5,projection:210.25,direction:'MORE'};
                host.innerHTML=renderPlayerCards([a,b,{...b,gameId:'second-nba-game'},c],p=>marketTile(p));
                const t=host.querySelector('.classic-market-tile');
                const w=host.ownerDocument.defaultView;
                return {players:host.querySelectorAll('.classic-player-card').length,
                        markets:host.querySelectorAll('button[data-id]').length,
                        firstPlayerMarkets:host.querySelector('.classic-player-card').querySelectorAll('button[data-id]').length,
                        lineText:t.querySelector('[data-metric=line] strong').textContent,
                        estimateText:t.querySelector('.classic-hit-estimate').textContent,
                        cardGradient:w.getComputedStyle(host.querySelector('.classic-player-card')).backgroundImage.includes('linear-gradient('),
                        tileGradient:w.getComputedStyle(t).backgroundImage.includes('linear-gradient('),
                        forecasts:host.innerText.includes('18.3')&&host.innerText.includes('210.3'),
                        fakePercent:host.innerText.includes('97%'),
                        overflow:host.ownerDocument.documentElement.scrollWidth>w.innerWidth+1};
            }""")
            assert tile_report==dict(players=3,markets=4,firstPlayerMarkets=2,lineText="—",
                estimateText="Hit estimateNot calibrated",cardGradient=True,
                tileGradient=True,forecasts=True,fakePercent=False,overflow=False), tile_report
            assert old.locator('[data-league="TENNIS"]').count()==0
            page.screenshot(path=str(OUT/f"dames-unified-live-{w}.png"),full_page=True)
            open_view(page,"today")
            assert page.locator("#unified-workspace").is_hidden()
            # Leaving Live unloads the optional tracker; the same frame element can be reopened.
            expect(page.locator("#unified-frame")).not_to_have_attribute("src", re.compile("classic"))
            again=open_live_frame(page)
            assert again==old
            page.reload(wait_until="domcontentloaded")
            assert_route_url(page,"live")
            expect(page.locator("#app-live-board")).to_be_visible()
            expect(page.locator("#unified-frame")).not_to_have_attribute("src", re.compile("classic"))
            warmed=open_live_frame(page)
            warmed.wait_for_function("() => typeof state !== 'undefined' && state.mode==='live'",timeout=35000)
            open_view(page,"results")
            page.reload(wait_until="domcontentloaded")
            assert_simple_shell(page,"results")
            assert_route_url(page,"results")
            page.goto(url+"?view=players&league=NFL",wait_until="domcontentloaded")
            assert_simple_shell(page,"players")
            assert_route_url(page,"players")
            expect(page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True)).to_have_class("selected")
            page.wait_for_function("() => window.DS5DashboardSource?.()?.league==='NFL' && window.DS5DashboardSource().status==='complete'",timeout=45000)
            assert not errors, errors
            print(f"PASS {w}px: Today / Players / Live / Results, history, one Live frame, league sync, no fake estimates")
            page.close()
        browser.close()
    finally:
        server.shutdown()

if __name__=="__main__":main()
