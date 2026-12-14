#!/usr/bin/env python3
"""Release gate: Concept #3 is the homepage; original operational tools survive.
Local-only server, local repository fixtures, NO paid API or external network.
"""
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

DOCS=Path(__file__).resolve().parents[1]/"docs"
OUT=Path(__file__).resolve().parents[1]/"test-artifacts"
OUT.mkdir(exist_ok=True)

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_): pass

def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(DOCS)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    host=f"http://127.0.0.1:{server.server_port}"
    url=host+"/dames-picks/"
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        for w in (390,768,1448):
            page=browser.new_page(viewport={"width":w,"height":950},device_scale_factor=1)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(host) else route.abort())
            page.goto(url,wait_until="domcontentloaded")
            page.locator(".unified-navigation .unified-tab").first.wait_for(state="attached",timeout=30000)
            assert page.locator(".unified-tab").count()==5
            assert page.locator('[data-workspace="tennis"]').count()==0
            assert page.locator(".panel").count()==10, "Concept3 panel layout must remain unchanged"
            assert page.locator("#unified-workspace").is_hidden()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), "Landing page overflow"
            page.screenshot(path=str(OUT/f"dames-unified-home-{w}.png"),full_page=True)
            page.locator(".ds5-side-nav button").filter(has_text="Dame\'s Picks").first.click()
            expect(page.locator("#unified-workspace")).to_be_hidden()
            page.get_by_role("button", name="Open Today's Player Props", exact=True).click()
            page.locator("#ds5-panel-today-s-player-props").locator("..").get_by_role("button", name="Advanced prop tools", exact=True).click()
            expect(page.locator("#unified-workspace")).to_be_visible()
            old=page.frame_locator("#unified-frame")
            # The visible parent toolbar replaces the redundant embedded bottom bar;
            # wait for the rendered data view instead of the hidden legacy node.
            expect(old.locator('#section-title')).to_contain_text('Pregame board',timeout=35000)
            expect(page.locator('[data-workspace="board"]')).to_have_attribute('aria-pressed','true')
            expect(old.locator('.nav')).to_be_hidden()
            expect(old.locator('[data-view="board"]')).to_have_class("active",timeout=10000)
            expect(old.locator('[data-league="NBA"]')).to_have_class("active",timeout=10000)
            page.locator('[data-workspace="saved"]').click()
            for i in range(70):
                if "active" in (old.locator('[data-view="saved"]').get_attribute("class") or ""):break
                time.sleep(.1)
            else:raise AssertionError("Saved not switched within same website")
            page.locator('[data-workspace="live"]').click()
            expect(old.locator('[data-view="live"]')).to_have_class("active",timeout=10000)
            page.locator('[data-workspace="tracker"]').click()
            expect(old.locator('[data-view="tracker"]')).to_have_class("active",timeout=10000)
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
                        cardColor:w.getComputedStyle(host.querySelector('.classic-player-card')).backgroundColor,
                        tileColor:w.getComputedStyle(t).backgroundColor,
                        forecasts:host.innerText.includes('18.3')&&host.innerText.includes('210.3'),
                        fakePercent:host.innerText.includes('97%'),
                        overflow:host.ownerDocument.documentElement.scrollWidth>w.innerWidth+1};
            }""")
            assert tile_report==dict(players=3,markets=4,firstPlayerMarkets=2,lineText="—",
                estimateText="Hit estimateNot calibrated",cardColor="rgb(28, 27, 39)",
                tileColor="rgb(38, 35, 51)",forecasts=True,fakePercent=False,overflow=False), tile_report
            assert old.locator('[data-league="TENNIS"]').count()==0
            page.screenshot(path=str(OUT/f"dames-unified-tools-{w}.png"),full_page=True)
            page.locator('[data-workspace="player"]').click()
            assert page.locator(".wrap").is_visible()
            assert page.locator("#unified-workspace").is_hidden()
            assert not errors, errors
            print(f"PASS {w}px: Concept3 homepage; Board, Saved, Live, Tracker; no JS exceptions")
            page.close()
        browser.close()
    server.shutdown()
if __name__=="__main__":main()
