"""Browser smoke test for the FIRST DS5 Sports Media concept.
Only local published snapshots are used; third-party live score/photo calls are disabled.
Tests functional navigations and valid empty-data handling, not mocked predictions.
"""
import contextlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("DS5_SCREENSHOT_DIR", "/tmp/ds5-first-concept"))
OUT.mkdir(parents=True, exist_ok=True)
port = 18765
server = subprocess.Popen(
    [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT / "docs")],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL
)
try:
    url = os.environ.get("DS5_BASE_URL", f"http://127.0.0.1:{port}/dames-picks/")
    for _ in range(70):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(.2)
    else:
        raise AssertionError("Local Pages test server failed to start")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        for name, viewport in [
            ("desktop", {"width": 1560, "height": 1000}),
            ("phone", {"width": 390, "height": 844})
        ]:
            page = browser.new_page(viewport=viewport, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                "window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;"
                "window.DAMES_DISABLE_DIRECT_SCORES=true;"
            )
            if not os.environ.get("DS5_BASE_URL"):
                local_root = f"http://127.0.0.1:{port}/"
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(local_root) else route.abort())
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector("body.ds5-first-concept .ds5-dashboard", timeout=15000)
            except Exception:
                print("DEBUG title:", page.title(), flush=True)
                print("DEBUG body class:", page.locator("body").get_attribute("class"), flush=True)
                print("DEBUG dashboard count:", page.locator(".ds5-dashboard").count(), flush=True)
                print("DEBUG scripts:", [x.get_attribute("src") for x in page.locator("script[src]").all()], flush=True)
                print("DEBUG page errors:", errors[:10], flush=True)
                page.screenshot(path=str(OUT / f"ds5-{name}-failed.png"), full_page=True)
                raise
            assert page.locator(".ds5-sidebar").count()==1, "missing DS5 sidebar"
            assert page.locator(".ds5-main .ds5-titlebar").is_visible(), "missing first-concept heading"
            assert page.locator(".ds5-player-feature .hero").count()==1, "missing connected player profile"
            assert page.locator(".ds5-matchup-feature #matchup").count()==1, "missing matching research panel"
            assert page.locator("#ds5-props-rows").count()==1, "missing actual line summary"
            assert page.locator("#ds5-live-info").count()==1, "missing real score summary"
            assert page.locator("#ds5-grade-rate").count()==1, "missing graded records summary"
            assert page.locator(".topbar .brandbolt").inner_text().replace("\n","").strip()=="DS5"
            assert page.locator("link[href*='ds5-v1.css']").count()==1
            assert page.locator(".ds5-sidebar").is_visible()
            if name=="phone":
                assert page.locator(".ds5-sidebar").bounding_box()["width"]<=viewport["width"], "sidebar overflows phone"
            if not os.environ.get("DS5_BASE_URL"):
                freshness = page.locator("#ds5-line-freshness")
                news = page.locator("#ds5-around-slate")
                assert freshness.is_visible() and freshness.get_by_text("Line freshness", exact=True).count()==1
                assert news.is_visible() and news.get_by_text("Around the Slate", exact=True).count()==1
                assert news.evaluate("(el) => !!el.closest('.ds5-sidebar')")== (name=="desktop")
                if name=="phone":
                    assert news.evaluate("(el) => el.previousElementSibling.id")=="ds5-top-five"
                    assert news.bounding_box()["width"]<=viewport["width"], "news rail overflows phone"
            if not os.environ.get("DS5_BASE_URL"):
                button = page.get_by_role("button", name="One pick per player", exact=True)
                expect(button).to_have_attribute("aria-pressed", "false")
                assert button.bounding_box()["width"] <= viewport["width"]
                assert button.bounding_box()["height"] >= 44
                page.evaluate("""() => {
                  const start='2026-12-12T22:00:00Z';
                  const make=(playerId,player,stat,rate,overrides={})=>({
                    playerId,player,stat,rate,sport:'NBA',source:'PrizePicks',marketTier:'standard',line:5.5,
                    projection:7,direction:'MORE',start,captured:'2026-12-12T14:55:00Z',
                    quoteObservedAt:'2026-12-12T14:51:00Z',team:'BOS',opponent:'NYK',...overrides});
                  Date.now=()=>Date.parse('2026-12-12T15:00:00Z');
                  window.DS5OfficialAvailability={out:()=>false};
                  const data={
                    league:'NBA',status:'complete',matchEvent:()=>true,formPlayers:[],
                    games:[{id:'fixture',start,state:'scheduled',away:'NYK',home:'BOS',away_code:'NYK',home_code:'BOS'}],
                    picks:[make('1','Same Name','AST',.80),make('1','Same Name','PTS',.79),
                     make('2','Same Name','REB',.78),make('3','Third','PTS',.77),
                     make('1','Same Name','PRA',.95,{pass:true}),
                     make('1','Same Name','FG3',.99,{quoteObservedAt:'2026-12-12T12:00:00Z'})]
                  };
                  window.DS5DashboardSource=()=>data;
                  window.DamesPicksModel.hitEstimate=p=>({calibrated:true,opponentAwareVerified:true,rate:p.rate});
                  window.DamesPickPolicy.decision=p=>p.pass?{status:'pass',reason:'Fixture pass'}:{status:'lean'};
                  window.DS5ConceptOne.refresh();
                }""")
                cards = page.locator("#ds5-top-cards article")
                expect(cards).to_have_count(4)
                expect(cards.nth(1)).to_contain_text("Same Name · PTS")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                expect(cards).to_have_count(3)
                expect(cards.nth(0)).to_contain_text("Same Name · AST")
                expect(cards.nth(1)).to_contain_text("Same Name · REB")
                expect(page.locator("#ds5-props-rows tr")).to_have_count(4)
                expect(page.get_by_text("Why the bot passed (1)", exact=True)).to_be_visible()
                button.click()
                expect(button).to_have_attribute("aria-pressed", "false")
                expect(cards).to_have_count(4)
                page.evaluate("""() => {
                  const s=window.DS5DashboardSource();
                  s.picks=s.picks.filter(p=>p.pass||p.stat==='FG3');
                  window.DS5ConceptOne.refresh();
                }""")
                button.click()
                expect(page.locator("#ds5-top-cards")).to_contain_text("No picks qualified.")
                page.reload(wait_until="domcontentloaded")
                expect(page.get_by_role("button", name="One pick per player", exact=True)).to_have_attribute("aria-pressed","false")
                print(f"PASS {name}: opt-in Top 5 uses unique player IDs after eligibility and remains reversible")
            if os.environ.get("DS5_REQUIRE_TOP_MODE") == "true":
                button = page.get_by_role("button", name="One pick per player", exact=True)
                expect(button).to_have_attribute("aria-pressed", "false")
                box = button.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 1
                assert box["height"] >= 44
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                assert page.locator("#ds5-pass-summary").is_visible()
                assert page.locator("#ds5-grade-rate").is_visible()
                shown = page.locator("#ds5-top-cards").inner_text()
                button.click()
                expect(button).to_have_attribute("aria-pressed", "false")
                print(f"PASS public {name}: default off, switched on/off; live Top 5: {shown[:180]!r}")
            page.screenshot(path=str(OUT / f"ds5-{name}.png"), full_page=True)
            page.locator(".ds5-side-nav button").filter(has_text="Live Tracker").first.click()
            page.wait_for_selector("body.unified-tool-mode", timeout=5000)
            assert page.locator("#unified-workspace").is_visible(), "live tracker navigation failed"
            page.locator(".unified-navigation button[data-workspace=player]").click()
            page.wait_for_selector("body:not(.unified-tool-mode) .ds5-main", timeout=5000)
            assert page.locator(".ds5-main").is_visible(), "could not return to dashboard"
            assert not errors, f"{name} JavaScript errors: {errors[:5]}"
            print(f"PASS {name}: first-concept layout, nav, live adapter, labels, and no runtime exception")
            page.close()
        browser.close()
finally:
    server.terminate()
    with contextlib.suppress(Exception):
        server.wait(timeout=8)
