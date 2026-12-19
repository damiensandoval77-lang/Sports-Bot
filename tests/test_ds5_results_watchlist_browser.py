"""Phone-width browser check using only checked-in files and an isolated game fixture."""
from functools import partial
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.simple_app_contract import open_view
from test_ds5_first_concept_browser import launch_browser, save_screenshot
DOCS = ROOT / "docs"

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*_):pass

def assert_accounting(results):
    cells=results.locator("#app-results-details > div:not(#app-results-research) > dl > div").evaluate_all("""nodes =>
        Object.fromEntries(nodes.map(node=>[node.querySelector('dt').textContent,
            Number(node.querySelector('dd').textContent.replaceAll(',',''))]))""")
    assert all(isinstance(value,int) and value>=0 for value in cells.values()),cells
    decisions=cells["Wins"]+cells["Losses"]
    if decisions:
        displayed=float(results.locator(".simple-results-headline strong").inner_text().removesuffix("%"))
        assert abs(displayed-100*cells["Wins"]/decisions)<=.00501,(displayed,cells)
    else:
        expect(results.locator(".simple-results-headline")).to_have_count(0)
        expect(results.get_by_text("No decisions for these filters.",exact=True)).to_be_visible()
    # Pushes, voids and pending rows remain separate from the decision denominator.
    assert {"Wins","Losses","Pushes","Voids"}<=cells.keys(),cells

def main():
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=DOCS)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page(viewport={"width":390,"height":844})
            errors = []
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
            page.goto(base+"/dames-picks/", wait_until="domcontentloaded")
            open_view(page,"results")
            results=page.locator("#app-results #ds5-official-results")
            expect(results).to_be_visible()
            outer=results.locator(":scope > details")
            if not outer.evaluate("el=>el.open"):
                outer.locator(":scope > summary").click()
            details=results.locator("#app-results-details")
            filters=results.locator(".simple-result-filters")
            grade_counts=details.locator(":scope > div:not(#app-results-research) > dl")
            expect(details.locator(":scope > summary")).to_have_text("Details")
            assert not details.evaluate("el=>el.open"), "Diagnostics must start closed"
            assert not filters.evaluate("el=>el.open"), "Filters must start closed"
            expect(grade_counts).to_have_count(1,timeout=25000)
            expect(grade_counts).to_be_hidden()
            expect(details.locator("#app-results-research")).to_have_count(1)
            assert not any("nba_prospective_comparison_audit.json" in url for url in requests), requests
            assert not any("nba_forecast_accountability.json" in url for url in requests), requests
            save_screenshot(page,"results")
            with page.expect_request("**/nba_prospective_comparison_audit.json"):
                details.locator(":scope > summary").click()
            expect(grade_counts).to_be_visible(timeout=25000)
            expect(details.locator(".results-definition")).to_contain_text("Hit rate = wins ÷ (wins + losses)")
            expect(details.locator(".results-definition")).to_contain_text("Pushes, voids and pending")
            expect(grade_counts.get_by_text("Wins", exact=True)).to_be_visible()
            expect(grade_counts.get_by_text("Pushes", exact=True)).to_be_visible()
            expect(grade_counts.get_by_text("Voids", exact=True)).to_be_visible()
            expect(grade_counts.get_by_text("Pending", exact=True)).to_be_visible()
            assert_accounting(results)
            replay=results.locator("#saved-pick-replay")
            expect(replay.locator(":scope > summary")).to_have_text("Saved picks & Goblin replay")
            assert not replay.evaluate("el=>el.open"), "Saved history must load lazily"
            with page.expect_request("**/prizepicks_pregame_line_archive.json"):
                replay.locator(":scope > summary").click()
            expect(replay.locator(".saved-replay-card").first).to_be_visible(timeout=30000)
            expect(replay.get_by_text("Archived easier threshold replay (side unverified):",exact=False)).to_be_visible()
            replay.get_by_label("Replay outcome").select_option("rescued")
            expect(replay.locator(".saved-replay-card").first).to_contain_text("Archived alternate (side unverified)")
            expect(replay.locator(".saved-replay-card").first).to_contain_text("→ HIT")
            replay.get_by_label("Replay outcome").select_option("")
            replay.get_by_label("Replay history").select_option("baseline")
            expect(replay.get_by_text("Archived easier threshold replay (side unverified):",exact=False)).to_be_visible()
            replay.get_by_label("Replay history").select_option("goblin")
            expect(replay.get_by_text("Actual saved Goblin forecasts.",exact=False)).to_be_visible()
            assert replay.evaluate("(el)=>el.getBoundingClientRect().right<=innerWidth")
            replay.locator(":scope > summary").click()
            filters.locator(":scope > summary").click()
            results.get_by_label("Stat").select_option("AST")
            expect(grade_counts).to_be_visible()
            results.get_by_label("From (ET)").fill("2099-01-01")
            expect(results.get_by_text("No decisions for these filters.")).to_be_visible()
            page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
            expect(results.get_by_text("No decisions for these filters.")).to_be_visible(timeout=25000)
            expect(replay).to_be_hidden()
            expect(results.get_by_label("Stat").locator('option[value="FPTS"]')).to_have_count(1)
            results.get_by_label("From (ET)").fill("")
            expect(results.locator(".simple-results-headline")).to_be_visible(timeout=25000)
            expect(results.locator(".simple-results-headline span")).to_have_text("Full ledger hit rate")
            expect(results.locator("#nfl-results-qualification")).to_be_visible()
            expect(results.locator("#nfl-decision-scope")).to_contain_text("provider and training evidence")
            assert_accounting(results)
            expect(details.locator("#app-results-research")).to_have_count(1)
            results.get_by_label("From (ET)").fill("2099-01-01")
            expect(results.locator("#nfl-decision-scope")).to_have_count(0)
            results.get_by_label("From (ET)").fill("")
            watch=page.locator("#ds5-watchlist")
            fixture="""() => {
              const start=new Date(Date.now()-60000).toISOString();
              window.DS5DashboardSource=()=>({
               league:'NBA',status:'complete',picks:[{sport:'NBA',player:'Fixture Player',playerId:'1',stat:'AST',projection:8.2,line:7.5,captured:new Date(Date.now()-120000).toISOString()}],
               games:[{id:'fixture-game',start,away:'AAA',home:'BBB',state:'final',awayScore:101,homeScore:103}],
               matchEvent:(p,g)=>g.id==='fixture-game'
              });
            }"""
            page.evaluate(fixture)
            page.evaluate("document.dispatchEvent(new Event('ds5:data-updated'))")
            if not watch.locator("details").first.evaluate("el=>el.open"):
                watch.locator(":scope > details > summary").click()
            watch.get_by_label("Game", exact=True).select_option("fixture-game")
            expect(watch.get_by_text("Verified final: AAA 101 · BBB 103")).to_be_visible()
            expect(watch.get_by_text("Fixture Player · AST projection 8.2", exact=False)).to_be_visible()
            watch.get_by_role("button",name="Save game",exact=True).click()
            watch.get_by_role("button",name="Save player",exact=True).click()
            page.reload(wait_until="domcontentloaded")
            open_view(page,"results")
            page.evaluate(fixture)
            page.evaluate("document.dispatchEvent(new Event('ds5:data-updated'))")
            if not watch.locator("details").first.evaluate("el=>el.open"):
                watch.locator(":scope > details > summary").click()
            expect(watch.get_by_role("button",name="Remove Fixture Player")).to_be_visible()
            watch.get_by_role("button",name="View AAA @ BBB",exact=False).click()
            expect(watch.get_by_text("Verified final: AAA 101 · BBB 103")).to_be_visible()
            fallback_start=page.evaluate("() => new Date(Date.now()+60000).toISOString()")
            archive_attempts = []
            def archive_route(route):
                archive_attempts.append(route.request.url)
                if len(archive_attempts)==1:
                    return route.fulfill(status=503, body="Temporary archive outage")
                return route.fulfill(json={
                  "status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                  "predictions":[
                    {"is_pregame_prediction":True,"line":None,"direction":None,"player":"Model Fixture",
                     "player_id":"8","stat":"AST","team":"CCC","projection":4.5,"captured_at":"2025-09-01T12:00:00Z",
                     "start":fallback_start,"game":"Away Full @ Home Full"},
                    {"is_pregame_prediction":True,"line":None,"direction":None,"player":"Out Fixture",
                     "player_id":"9","stat":"AST","team":"DDD","projection":6.1,"captured_at":"2025-09-01T12:00:00Z",
                     "start":fallback_start,"game":"Away Full @ Home Full"}
                  ]
                })
            page.route("**/ai_no_line_pregame_archive.json", archive_route)
            page.evaluate("""(start) => {
              window.DS5OfficialAvailability={out:(p)=>p.player_id==='9'};
              window.DS5DashboardSource=()=>({league:'NBA',status:'complete',picks:[],
               games:[{id:'fallback-game',start,away:'CCC',home:'DDD',away_code:'CCC',home_code:'DDD',
                 away_name:'Away Full',home_name:'Home Full',state:'scheduled'}]});
              document.dispatchEvent(new Event("ds5:data-updated"));
            }""",fallback_start)
            watch.get_by_label("Game", exact=True).select_option("fallback-game")
            expect(watch.get_by_text("Model-only forecast archive unavailable. No values inferred.")).to_be_visible()
            expect(watch.get_by_text("Model Fixture · AST projection 4.5", exact=False)).to_have_count(0)
            watch.get_by_role("button", name="Retry forecasts").click(timeout=5000)
            expect(watch.get_by_text("Published model-only pregame forecasts · no line or hit estimate", exact=False)).to_be_visible()
            expect(watch.get_by_text("Model Fixture · AST projection 4.5", exact=False)).to_be_visible()
            expect(watch.get_by_text("Officially Out: 1 model-only stat forecasts hidden for this game.")).to_be_visible()
            expect(watch.get_by_text("Out Fixture", exact=False)).to_have_count(0)
            expect(watch.get_by_role("button", name="Retry forecasts")).to_have_count(0)
            assert len(archive_attempts)==2,archive_attempts
            assert watch.evaluate("(e) => e.getBoundingClientRect().right <= innerWidth")
            assert not errors, errors
            print("PASS phone-width published results filters, exact game view, browser-local reload and no page errors")
            browser.close()

if __name__ == "__main__":
    main()
