"""Local browser acceptance for full-game forecasts using a published report.

Initial source forecasts and prices are read unchanged. The saved-after-start
scenario changes one latest score in an isolated local display fixture while
retaining its original score. It is never a settlement or accuracy sample.
External services are blocked; no provider calls or publication are performed.
"""
from __future__ import annotations

import copy
import datetime as dt
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
import threading
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def millis(value):
    return int(dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def screenshot(page, output, name):
    path = output / (str(page.viewport_size["width"]) + "-" + name + ".png")
    page.screenshot(path=str(path), full_page=True)
    return str(path)


def no_overflow(page, selector=None):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Page has horizontal overflow"
    if selector:
        assert page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth + 1"), selector + " overflows horizontally"


def verify(browser, viewport, base, report, output):
    page = browser.new_page(viewport=viewport, device_scale_factor=1)
    errors, blocked, responses = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: responses.append({"url": response.url, "status": response.status}) if response.url.startswith(base) and response.status >= 400 else None)
    served = {"report": copy.deepcopy(report)}

    def route_external(route):
        if route.request.url.startswith(base):
            route.continue_()
        else:
            blocked.append(route.request.url)
            route.abort()

    page.route("**/*", route_external)
    page.route("**/game_predictions.json", lambda route: route.fulfill(json=served["report"]))
    # Serve the exact derived browser view in the isolated pre-publish fixture.
    # Production still needs the actual generated artifact and a successful load.
    from iphone_bot.publish_goblin_candidates import browser_report
    compact_goblins = browser_report(json.loads((ROOT / "docs/goblin_candidates.json").read_text()))
    page.route("**/goblin_browser.json", lambda route: route.fulfill(json=compact_goblins))
    page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;"
        "window.gameForecastAcceptanceClock=" + str(millis(report["generated_at"])) + ";Date.now=()=>window.gameForecastAcceptanceClock;")
    result = {"viewport": viewport, "screenshots": []}
    try:
        page.goto(base + "dames-picks/", wait_until="domcontentloaded", timeout=60000)
        assert_simple_shell(page)
        page.wait_for_function("window.DS5GamePredictions?.version()>0 && document.querySelector('#app-today .game-prediction-compact')", timeout=30000)
        current_badge = page.locator(".game-prediction-compact", has_text=re.compile(r"^Model "))
        current_nba = page.locator('#app-today .simple-game[data-ds5-league="NBA"]').filter(has=current_badge)
        if not current_nba.count():
            page.locator("#app-day").select_option(page.locator("#app-day option").nth(1).get_attribute("value"))
        expect(current_nba.first).to_be_visible(timeout=30000)
        nba_id = current_nba.first.get_attribute("data-ds5-game-id")
        nba = page.locator('#app-today .simple-game[data-ds5-league="NBA"][data-ds5-game-id=' + json.dumps(nba_id) + ']')
        # Trial clicks retain Playwright's locator reattachment/actionability
        # retries while scrolling, without opening the drawer in this snapshot.
        # A direct scroll holds an element handle that async feed paints replace.
        nba.click(trial=True, timeout=15000)
        expect(nba.locator(".game-prediction-compact")).to_contain_text("Model")
        expect(nba.locator(".game-prediction-compact")).to_contain_text("Research")
        no_overflow(page)
        result["nba_card"] = nba.inner_text()
        result["screenshots"].append(screenshot(page, output, "nba-today"))
        nba.click()
        drawer = page.locator("#ds5-game-lines")
        expect(drawer).to_be_visible()
        value = page.evaluate("id => {const s=DS5DashboardSource();return DS5GamePredictions.resolve(s.games.find(g=>String(g.id)===id),s.league);}", nba_id)
        expected_title = page.evaluate("id => {const g=DS5DashboardSource().games.find(g=>String(g.id)===id);return (g.away_name||g.away_code||g.away)+' at '+(g.home_name||g.home_code||g.home);}", nba_id)
        expect(drawer.locator("h2")).to_have_text(expected_title)
        model = drawer.locator(".game-prediction")
        expect(model).to_contain_text("Research estimate")
        expect(model).to_contain_text("uncalibrated")
        expect(model).to_contain_text("Starting lineups are unconfirmed")
        expected_scores = page.evaluate("p=>[p.away_score.toFixed(1),p.home_score.toFixed(1)]", value["projection"])
        expected_handicap = page.evaluate("p=>{const n=-p.home_margin;return (n>0?'+':'')+n.toFixed(1);}", value["projection"])
        expected_total = page.evaluate("p=>p.total.toFixed(1)", value["projection"])
        expect(model.locator(".game-prediction-side strong")).to_have_text(expected_scores)
        expect(model).to_contain_text(value["home"] + " " + expected_handicap)
        expect(model).to_contain_text(expected_total)
        no_overflow(page, "#ds5-game-lines .game-prediction")
        result["nba_detail"] = model.inner_text()
        result["screenshots"].append(screenshot(page, output, "nba-detail"))
        comparisons = model.locator(".game-prediction-comparisons")
        if comparisons.count():
            comparisons.locator("summary").click()
            expected_book = value["row"]["comparisons"][0]["book"]
            expect(comparisons).to_contain_text(expected_book)
            expect(comparisons).to_contain_text("no-vig book")
            expect(comparisons).to_contain_text("paper EV")
            no_overflow(page, "#ds5-game-lines .game-prediction")
            result["screenshots"].append(screenshot(page, output, "nba-comparisons"))
        drawer.get_by_role("button", name="Close", exact=True).click()
        expect(nba).to_be_focused()

        # Today/Tomorrow deliberately has no NFL games on some weekdays.
        # On those days exercise an actual published upcoming matchup in a
        # simulated local pregame clock, retaining the original model values.
        # Freshness timestamps below belong only to this browser fixture.
        original_clock = dt.datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
        eastern = ZoneInfo("America/New_York")
        today = original_clock.astimezone(eastern).date()
        upcoming = sorted((row for row in report["games"]
            if row["sport"] == "NFL" and row.get("status") == "ready"
            and row.get("forecast_kind") == "current" and row.get("projection")
            and millis(row["captured_at"]) <= millis(report["generated_at"]) < millis(row["start"])),
            key=lambda row: millis(row["start"]))
        assert upcoming, "No published upcoming NFL full-game forecast available for acceptance"
        first = upcoming[0]
        next_day = dt.datetime.fromisoformat(first["start"].replace("Z", "+00:00")).astimezone(eastern).date()
        nfl_clock_fixture = next_day > today + dt.timedelta(days=1)
        if nfl_clock_fixture:
            simulated = dt.datetime.fromisoformat(first["start"].replace("Z", "+00:00")) - dt.timedelta(minutes=90)
            simulated_row = copy.deepcopy(first)
            simulated_row["captured_at"] = simulated.isoformat()
            result["nfl_offday_fixture"] = {"game_id": first["game_id"], "source_captured_at": first["captured_at"],
                                             "simulated_clock": simulated.isoformat(), "test_only": True}
            served["report"] = {**report, "generated_at": simulated.isoformat(), "games": [simulated_row]}
            before = page.evaluate("DS5GamePredictions.version()")
            page.evaluate("at => {window.gameForecastAcceptanceClock=at;DS5GamePredictions.refresh();}", millis(simulated.isoformat()))
            page.wait_for_function("n => DS5GamePredictions.version()>n", arg=before)
        select_sport(page, "NFL")
        # League selection changes before the NFL archive and dates finish loading.
        # Choose the day from a real ready fixture, not an early empty DOM.
        fixture = page.wait_for_function("""() => {
            const source=window.DS5DashboardSource?.();
            if(source?.league!=='NFL'||source.status!=='complete')return null;
            const available=[...document.querySelectorAll('#app-day option')].map(o=>o.value);
            const eastern=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/New_York',
                year:'numeric',month:'2-digit',day:'2-digit'});
            for(const g of source.games){
                const start=Date.parse(g.start);
                if(!Number.isFinite(start))continue;
                const date=eastern.format(start),value=window.DS5GamePredictions?.resolve(g,'NFL');
                if(available.includes(date)&&value?.status==='ready'&&!value.started)return {id:String(g.id),date};
            }
            return null;
        }""",timeout=30000).json_value()
        page.locator("#app-day").select_option(fixture["date"])
        nfl_id = fixture["id"]
        nfl = page.locator('#app-today .simple-game[data-ds5-league="NFL"][data-ds5-game-id=' + json.dumps(nfl_id) + ']')
        nfl.click(trial=True, timeout=15000)
        expect(nfl.locator(".game-prediction-compact")).to_contain_text("Model")
        result["nfl_card"] = nfl.inner_text()
        no_overflow(page)
        result["screenshots"].append(screenshot(page, output, "nfl-today"))
        nfl.click()
        expect(drawer).to_be_visible()
        expect(model).to_contain_text("Research estimate")
        expect(model).to_contain_text("Tie")
        expect(model).to_contain_text("uncalibrated")
        nfl_value = page.evaluate("id => {const s=DS5DashboardSource();return DS5GamePredictions.resolve(s.games.find(g=>String(g.id)===id),s.league);}", nfl_id)
        nfl_scores = page.evaluate("p=>[p.away_score.toFixed(1),p.home_score.toFixed(1)]", nfl_value["projection"])
        expect(model.locator(".game-prediction-side strong")).to_have_text(nfl_scores)
        no_overflow(page, "#ds5-game-lines .game-prediction")
        result["nfl_detail"] = model.inner_text()
        result["screenshots"].append(screenshot(page, output, "nfl-detail"))
        drawer.get_by_role("button", name="Close", exact=True).click()

        if nfl_clock_fixture:
            served["report"] = copy.deepcopy(report)
            before = page.evaluate("DS5GamePredictions.version()")
            page.evaluate("at => {window.gameForecastAcceptanceClock=at;DS5GamePredictions.refresh();}", millis(report["generated_at"]))
            page.wait_for_function("n => DS5GamePredictions.version()>n", arg=before)

        open_view(page, "results")
        panel = page.locator("#game-prediction-results")
        expect(panel).to_have_count(1)
        # Game evidence is deliberately subordinate to the existing results.
        page.locator("#app-results-details").evaluate("el => el.open=true")
        panel.locator(":scope > summary").click()
        expect(panel).to_contain_text("Separate from player-prop results")
        expect(panel).to_contain_text("Each sport, model revision and market")
        no_overflow(page, "#game-prediction-results")
        result["results"] = panel.inner_text()
        result["screenshots"].append(screenshot(page, output, "results"))
        before = page.evaluate("DS5GamePredictions.version()")
        page.evaluate("DS5GamePredictions.refresh()")
        page.wait_for_function("n => DS5GamePredictions.version()>n", arg=before)
        expect(panel).to_have_count(1)
        assert panel.evaluate("el => el.open"), "Refresh closed the evidence disclosure"
        for _ in range(2):
            open_view(page, "today")
            open_view(page, "results")
        expect(panel).to_have_count(1)

        # Local temporal fixture: give the latest forecast a distinguishable
        # score while keeping the saved original unchanged. A current row
        # without an original must vanish at tip. A genuine nested original
        # must remain available when the clock crosses tip between updates.
        open_view(page, "today")
        select_sport(page, "NBA")
        original = next(row for row in report["games"] if row["sport"] == "NBA" and row["game_id"] == value["row"]["game_id"])
        latest = copy.deepcopy(original)
        latest.pop("original_forecast", None)
        latest["projection"]["home_score"] += 3
        latest["projection"]["home_margin"] += 3
        latest["projection"]["total"] += 3
        served["report"]["games"] = [latest]
        page.evaluate("DS5GamePredictions.refresh()")
        after = millis(original["start"]) + 60000
        page.evaluate("at => {window.gameForecastAcceptanceClock=at;document.dispatchEvent(new Event('ds5:data-updated'));}", after)
        page.locator("#app-day").select_option(page.locator("#app-day option").first.get_attribute("value"))
        original_card = page.locator('#app-today .simple-game[data-ds5-game-id="' + nba_id + '"]')
        expect(original_card.locator(".game-prediction-compact")).to_have_count(0)
        saved = copy.deepcopy(original)
        saved.pop("original_forecast", None)
        saved["forecast_kind"] = "saved_pregame"
        latest["original_forecast"] = saved
        page.evaluate("at => {window.gameForecastAcceptanceClock=at;document.dispatchEvent(new Event('ds5:data-updated'));}", millis(report["generated_at"]))
        page.evaluate("DS5GamePredictions.refresh()")
        expect(original_card.locator(".game-prediction-compact")).to_contain_text("Model")
        before = page.evaluate("DS5GamePredictions.version()")
        page.evaluate("at => {window.gameForecastAcceptanceClock=at;document.dispatchEvent(new Event('ds5:data-updated'));}", after)
        expect(original_card.locator(".game-prediction-compact")).to_contain_text("Pregame", timeout=10000)
        assert page.evaluate("DS5GamePredictions.version()") == before, "Switch must not require a new report"
        original_card.click()
        expect(drawer).to_be_visible()
        expect(model).to_contain_text("Saved pregame prediction")
        expect(model).to_contain_text("Original forecast saved")
        expect(model.locator(".game-prediction-side strong")).to_have_text(expected_scores)
        expect(model).to_contain_text("uncalibrated")
        no_overflow(page, "#ds5-game-lines .game-prediction")
        result["screenshots"].append(screenshot(page, output, "saved-pregame-local-fixture"))
        result["browser_errors"] = errors
        result["local_http_errors"] = responses
        result["blocked_external_requests"] = len(blocked)
        assert not errors, errors
        assert not responses, responses
        return result
    except Exception:
        screenshot(page, output, "failure")
        raise
    finally:
        page.close()


def main():
    # Browser dependencies are needed only for this standalone acceptance run,
    # not for the scheduled publisher's offline unittest discovery.
    global expect, assert_simple_shell, open_view, select_sport
    from playwright.sync_api import expect, sync_playwright
    from scripts.simple_app_contract import assert_simple_shell, open_view, select_sport
    from test_ds5_first_concept_browser import launch_browser
    report_path = Path(os.environ.get("DS5_GAME_REPORT", ROOT / "docs/game_predictions.json"))
    report = json.loads(report_path.read_text())
    output = Path(os.environ.get("DS5_GAME_SCREENSHOT_DIR", ROOT / "artifacts/game-ui-acceptance"))
    output.mkdir(parents=True, exist_ok=True)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

    results = []
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "docs"))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/"
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            try:
                for viewport in [{"width": 390, "height": 844}, {"width": 1280, "height": 900}]:
                    results.append(verify(browser, viewport, base, report, output))
                    print("PASS full-game UI", viewport, flush=True)
            finally:
                browser.close()
    receipt = {"report": str(report_path), "generated_at": report["generated_at"], "results": results,
        "scope": "Local browser acceptance. Saved-after-start case is an isolated display fixture; no accuracy claim."}
    (output / "acceptance.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(output / "acceptance.json", flush=True)


if __name__ == "__main__":
    main()
