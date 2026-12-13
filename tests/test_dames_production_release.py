#!/usr/bin/env python3
"""Public Pages smoke against the ACTUAL deployed URL, no paid API polling."""
import os,re
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
URL=os.getenv("DAME_SITE_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")
OUTPUT=Path("test-artifacts");OUTPUT.mkdir(exist_ok=True)
INDEX=Path(__file__).resolve().parents[1]/"docs/dames-picks/index.html"
EXPECTED=re.search(r'<meta name="dames-release" content="([^"]+)"',INDEX.read_text()).group(1)
def main():
 with sync_playwright() as pw:
  for bt in (pw.chromium,pw.webkit):
   browser=bt.launch(headless=True)
   for width in (393,1448):
    page=browser.new_page(viewport={"width":width,"height":900},device_scale_factor=1)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
    page.goto(URL+"?release_smoke="+EXPECTED,wait_until="domcontentloaded",timeout=45000)
    release=page.locator('meta[name="dames-release"]').get_attribute("content")
    assert release==EXPECTED,(release,EXPECTED)
    expect(page.locator(".unified-tab")).to_have_count(5,timeout=20000)
    workspaces=page.locator(".unified-tab").evaluate_all("nodes=>nodes.map(node=>node.dataset.workspace)")
    assert workspaces==["player","board","live","tracker","saved"],workspaces
    expect(page.locator(".sport-nav button")).to_have_text(["NBA","NFL"])
    expect(page.locator(".ds5-dashboard")).to_be_visible()
    expect(page.locator("#ds5-top-five")).to_be_visible()
    # Require the real published schedule and player logs. Quote coverage has
    # its own gate; the release smoke must not fabricate or require prop lines.
    page.wait_for_function("""() => {
     const source=window.DS5DashboardSource?.();
     return source?.league==='NBA' && source.status==='complete' &&
       source.formPlayers.length>0 && source.games.length>0;
    }""",timeout=45000)
    page.screenshot(path=str(OUTPUT/f"dames-LIVE-{bt.name}-{width}.png"),full_page=True)
    page.locator(".ds5-side-nav button").filter(has_text="Dame's Picks").click()
    expect(page.locator("#unified-workspace")).to_be_visible(timeout=20000)
    expect(page.frame_locator("#unified-frame").locator('[data-view="board"]')).to_have_class("active",timeout=30000)
    page.locator('[data-workspace="saved"]').click()
    expect(page.frame_locator("#unified-frame").locator('[data-view="saved"]')).to_have_class("active",timeout=15000)
    frame=page.frame_locator("#unified-frame")
    expect(frame.locator("button[data-league]")).to_have_text(["NBA","NFL"])
    for league in ("NFL","NBA"):
     frame.locator(f'button[data-league="{league}"]').click()
     expect(frame.locator(f'button[data-league="{league}"]')).to_have_class("active",timeout=15000)
    for workspace in ("live","tracker"):
     page.locator(f'[data-workspace="{workspace}"]').click()
     expect(frame.locator(f'[data-view="{workspace}"]')).to_have_class("active",timeout=15000)
    page.locator('[data-workspace="player"]').click()
    expect(page.locator(".wrap")).to_be_visible(timeout=10000)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),"Horizontal overflow on public site"
    assert not errors,errors
    print(f"PASS DEPLOYED {bt.name} {width}px: checked-out release, real NBA feeds, five workspaces, NBA/NFL switcher, DS5",flush=True)
    page.close()
   browser.close()
if __name__=="__main__":main()
