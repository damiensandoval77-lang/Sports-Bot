"""Phone-width browser check using only checked-in files and an isolated game fixture."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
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

def assert_accounting(results, archived_nba=False):
    cells=results.locator("#app-results-details > div:not(#app-results-research) > dl > div").evaluate_all("""nodes =>
        Object.fromEntries(nodes.map(node=>[node.querySelector('dt').textContent,
            Number(node.querySelector('dd').textContent.replaceAll(',',''))]))""")
    assert all(isinstance(value,int) and value>=0 for value in cells.values()),cells
    decisions=cells["Wins"]+cells["Losses"]
    if decisions and archived_nba:
        expected=f"{100*cells['Wins']/decisions:.2f}%"
        expect(results.locator(".results-scorecard details > p").filter(has_text=expected)).to_have_count(1)
    elif decisions:
        displayed=float(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) .simple-results-headline strong").inner_text().removesuffix("%"))
        assert abs(displayed-100*cells["Wins"]/decisions)<=.00501,(displayed,cells)
    else:
        expect(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) .simple-results-headline")).to_have_count(0)
        expect(results.get_by_text("No graded picks for these filters",exact=True)).to_be_visible()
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
            page.add_init_script("""
                window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
                window.DAMES_DISABLE_DIRECT_SCORES=true;
                const originalInterval=window.setInterval.bind(window);
                window.setInterval=(callback, delay, ...args)=>{
                    if(delay===60000 && typeof callback==="function" && callback.name==="updateOpen")
                        (window.__resultsRefreshTicks ||= []).push(callback);
                    return originalInterval(callback, delay, ...args);
                };
            """)
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())

            now=datetime.now(timezone.utc)
            today=datetime.now(ZoneInfo('America/New_York')).date().isoformat()
            previous=(datetime.now(ZoneInfo('America/New_York')).date()-timedelta(days=1)).isoformat()
            old_day=(datetime.now(ZoneInfo('America/New_York')).date()-timedelta(days=20)).isoformat()
            official_rows = []
            page.route("**/lagged_matchup_all_market_ledger.json", lambda route: route.fulfill(json={
                "status":"FROZEN_NEW_AI_ALL_MARKET","records":official_rows
            }))
            current_wins = [3]
            today_rows = []
            today_goblin = {"day":today,"games":3,"offers":20,"win":1,"loss":0,"push":0,"void":0,"unresolved":19}
            previous_goblin = {"day":previous,"games":10,"offers":535,"win":439,"loss":92,"push":0,"void":4,"unresolved":0}
            page.route("**/nba_research_recent_results.json", lambda route: route.fulfill(json={
                "schema":"NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1","research_only":True,"generated_at":now.isoformat(),
                "rows":[{"day":previous,"stat":"AST","result":"win","count":current_wins[0]},
                        {"day":previous,"stat":"AST","result":"loss","count":1},
                        {"day":old_day,"stat":"AST","result":"loss","count":2}]+today_rows
            }))
            goblin_failure=[False]
            page.route("**/nba_goblin_results.json",lambda route: route.fulfill(status=503,body="fixture unavailable") if goblin_failure[0] else route.fulfill(json={
                "schema":"DAMES_NBA_GOBLIN_RESULTS_V1","generated_at":now.isoformat(),"days":[
                    previous_goblin,today_goblin]
            }))
            page.goto(base+"/dames-picks/", wait_until="domcontentloaded")
            open_view(page,"results")
            results=page.locator("#app-results #ds5-official-results")
            expect(results).to_be_visible()
            goblin=results.locator("#ds5-goblin-scorecard")
            expect(goblin.locator("strong")).to_have_text("82.7%")
            expect(goblin).to_contain_text("439–92")
            expect(goblin).to_contain_text("10 games")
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

            recent=results.locator(".recent-results")
            expect(recent).to_be_visible()
            thirty=recent.get_by_role("button",name="30 days",exact=True)
            fifteen=recent.get_by_role("button",name="15 days",exact=True)
            expect(thirty).to_have_attribute("aria-pressed","true")
            expect(recent.locator(".recent-results-value")).to_contain_text("graded forecasts")
            expect(recent.locator(".recent-results-value strong")).to_have_text("50.0%")
            expect(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) .simple-results-headline strong")).to_have_text("50.00%")
            expect(results.get_by_text("Official Standard archive",exact=True)).to_be_visible()
            older=recent.locator(".recent-results-value").get_attribute("data-from")
            fifteen.click()
            expect(fifteen).to_have_attribute("aria-pressed","true")
            expect(recent.locator(".recent-results-value strong")).to_have_text("75.0%")
            assert recent.locator(".recent-results-value").get_attribute("data-from") > older
            # Simulate the next verified grade being published while Results stays open.
            # Invoke the actual registered one-minute callback, not reload or click Refresh.
            current_wins[0] = 4
            with page.expect_request("**/nba_research_recent_results.json"):
                page.evaluate("""() => {
                    if(window.__resultsRefreshTicks?.length!==1) throw Error("Missing one-minute Results refresh");
                    window.__resultsRefreshTicks[0]();
                }""")
            expect(fifteen).to_have_attribute("aria-pressed","true")
            expect(recent.locator(".recent-results-value strong")).to_have_text("80.0%")
            expect(recent.locator(".recent-results-value")).to_contain_text("4–1 · 5 graded forecasts")
            thirty.click()
            expect(thirty).to_have_attribute("aria-pressed","true")
            expect(recent.locator(".recent-results-value strong")).to_have_text("57.1%")

            # One official win in days 16–30 updates the headline but cannot switch
            # that button to a different population than the 15-day button.
            official_rows.append({
                "pickem_tier":"standard","standard_line_two_sided_verified":True,"research_only":True,
                "player_id":"1","game":"A @ B","team":"B","stat":"AST","line":3.5,
                "start":old_day+"T18:00:00Z","captured_at":old_day+"T16:00:00Z",
                "market_updated":old_day+"T15:00:00Z","source_game_id":"fixture-nba-official",
                "estimated_hit_chance":{"modeled_direction":"More"},"grade":"GRADED",
                "actual":5,"direction_hit":True,"final_source":"NBA_CDN_FINAL"
            })
            with page.expect_request("**/lagged_matchup_all_market_ledger.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) .simple-results-headline strong")).to_have_text("57.14%")
            expect(results.get_by_text("100.00% · 1–0 · Graded through "+old_day,exact=True)).to_have_count(1)
            expect(recent.locator(".recent-results-value strong")).to_have_text("57.1%")
            expect(recent.locator(".recent-results-value")).to_contain_text("7 graded forecasts")
            fifteen.click()
            expect(recent.locator(".recent-results-value strong")).to_have_text("80.0%")
            thirty.click()
            # A failed legacy archive must not blank the current model or Goblin.
            archive_pattern="**/lagged_matchup_all_market_ledger.json"
            page.route(archive_pattern,lambda route: route.fulfill(status=503,body="Archive unavailable"))
            current_wins[0]=5
            with page.expect_response(lambda response: response.url.endswith("lagged_matchup_all_market_ledger.json") and response.status==503):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            current_card=results.locator(".results-scorecard:not(#ds5-goblin-scorecard)")
            expect(current_card.locator("strong")).to_have_text("62.50%")
            expect(recent.locator(".recent-results-value strong")).to_have_text("62.5%")
            expect(current_card.get_by_text("Official archive unavailable.",exact=True)).to_have_count(1)
            expect(goblin.locator("strong")).to_have_text("82.7%")
            page.unroute(archive_pattern)
            page.route(archive_pattern,lambda route: route.fulfill(json={
                "status":"FROZEN_NEW_AI_ALL_MARKET","records":official_rows
            }))
            current_card.get_by_text("Official Standard archive",exact=True).click()
            current_card.get_by_role("button",name="Retry archive").click()
            expect(current_card.get_by_text("100.00% · 1–0 · Graded through "+old_day,exact=True)).to_be_visible()
            current_card.get_by_text("Official Standard archive",exact=True).click()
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
            assert_accounting(results, archived_nba=True)
            daily=results.locator("#ds5-today-hit-rates")
            expect(daily).to_be_visible()
            expect(daily.locator("#ds5-today-standard")).to_contain_text("No graded comparisons yet")
            expect(daily.locator("#ds5-today-goblins strong")).to_have_text("100.0%")
            expect(daily.locator("#ds5-today-goblins")).to_contain_text("19 pending · Partial slate")
            previous_row=daily.locator("#ds5-previous-goblins")
            expect(previous_row).to_be_hidden()
            today_rows.extend([{"day":today,"stat":"PTS","result":"win","count":2},
                               {"day":today,"stat":"PTS","result":"loss","count":1}])
            today_goblin.update(win=3,loss=2,unresolved=15)
            with page.expect_request("**/nba_research_recent_results.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(daily.locator("#ds5-today-standard strong")).to_have_text("66.7%")
            expect(daily.locator("#ds5-today-standard")).to_contain_text("2–1")
            expect(daily.locator("#ds5-today-goblins strong")).to_have_text("60.0%")
            expect(daily.locator("#ds5-today-goblins")).to_contain_text("15 pending · Partial slate")
            expect(goblin.locator("strong")).to_have_text("82.7%")
            expect(goblin).to_contain_text("439–92")
            # Simulate a rollover where the prior day's saved slate is incomplete.
            previous_goblin.update(loss=90,unresolved=2)
            with page.expect_request("**/nba_goblin_results.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(previous_row).to_be_visible()
            expect(previous_row).to_contain_text("Previous slate still grading · "+previous+" ET")
            expect(previous_row).to_contain_text("439–90")
            expect(previous_row).to_contain_text("2 pending · Partial slate")
            expect(daily.locator("#ds5-today-goblins strong")).to_have_text("60.0%")
            expect(goblin).to_contain_text("No fully graded slate yet")
            goblin_failure[0]=True
            with page.expect_request("**/nba_goblin_results.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(previous_row).to_be_hidden()
            expect(daily.locator("#ds5-today-goblins")).to_contain_text("Results unavailable")
            goblin_failure[0]=False
            with page.expect_request("**/nba_goblin_results.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(previous_row).to_be_visible()
            expect(previous_row).to_contain_text("439–90")
            previous_goblin.update(loss=92,unresolved=0)
            with page.expect_request("**/nba_goblin_results.json"):
                page.evaluate("() => window.__resultsRefreshTicks[0]()")
            expect(previous_row).to_be_hidden()
            expect(goblin.locator("strong")).to_have_text("82.7%")
            filters.locator(":scope > summary").click()
            results.get_by_label("Stat").select_option("AST")
            expect(grade_counts).to_be_visible()
            results.get_by_label("From (ET)").fill("2099-01-01")
            expect(results.get_by_text("No graded Standard forecast comparisons for these filters.")).to_be_visible()
            page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
            expect(results.get_by_text("No graded picks for these filters")).to_be_visible(timeout=25000)
            expect(results.get_by_label("Stat").locator('option[value="FPTS"]')).to_have_count(1)
            results.get_by_label("From (ET)").fill("")
            expect(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) .simple-results-headline")).to_be_visible(timeout=25000)
            expect(results.locator(".results-scorecard:not(#ds5-goblin-scorecard) h3")).to_have_text("Standard")
            expect(results.locator("#ds5-goblin-scorecard")).to_be_hidden()
            expect(daily).to_be_hidden()
            expect(recent).to_be_visible()
            expect(thirty).to_have_attribute("aria-pressed","true")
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
