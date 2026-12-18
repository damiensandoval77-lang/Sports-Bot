#!/usr/bin/env python3
"""Public Pages smoke against the actual deployed app; no paid API polling."""
import os
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.simple_app_contract import assert_simple_shell, open_view, open_live_frame

URL=os.getenv("DAME_SITE_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")
OUTPUT=ROOT/"test-artifacts";OUTPUT.mkdir(exist_ok=True)
INDEX=ROOT/"docs/dames-picks/index.html"
EXPECTED=re.search(r'<meta name="dames-release" content="([^"]+)"',INDEX.read_text()).group(1)


def main():
    with sync_playwright() as pw:
        engines=os.environ.get("DAMES_BROWSERS","chromium,webkit").split(",")
        for engine in engines:
            assert engine in ("chromium","webkit"),engine
            bt=getattr(pw,engine)
            options={"executable_path":os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None} if engine=="chromium" else {}
            browser=bt.launch(headless=True,**options)
            for width in (393,1448):
                page=browser.new_page(viewport={"width":width,"height":900},device_scale_factor=1)
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
                page.goto(URL+"?release_smoke="+EXPECTED,wait_until="domcontentloaded",timeout=45000)
                release=page.locator('meta[name="dames-release"]').get_attribute("content")
                assert release==EXPECTED,(release,EXPECTED)
                assert_simple_shell(page)
                # Require actual published schedule and player logs. The
                # independent capture gates still assess source-quote coverage.
                page.wait_for_function("""() => {
                    const source=window.DS5DashboardSource?.();
                    return source?.league==='NBA' && source.status==='complete' &&
                        source.formPlayers.length>0 && source.games.length>0;
                }""",timeout=45000)
                page.screenshot(path=str(OUTPUT/f"dames-LIVE-{engine}-{width}.png"),full_page=True)
                open_view(page,"players")
                expect(page.locator("#mobile-player-search")).to_be_visible()
                open_view(page,"results")
                expect(page.locator("#ds5-official-results")).to_be_visible()
                expect(page.locator("#ds5-watchlist")).to_be_visible()
                frame=open_live_frame(page)
                frame.wait_for_function("() => typeof state!=='undefined' && state.mode==='live'",timeout=30000)
                for league in ("NFL","NBA"):
                    page.locator(".sport-nav").get_by_role("button",name=league,exact=True).click()
                    frame.wait_for_function("league => state.league===league",arg=league,timeout=15000)
                open_view(page,"today")
                assert not errors,errors
                print(f"PASS DEPLOYED {engine} {width}px: checked-out release, real NBA feeds, five destinations, NBA/NFL switch")
                page.close()
            browser.close()

if __name__=="__main__":main()
