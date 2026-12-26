"""Exercise the user-built slip from a real saved quote on desktop and phone.

The local clock and saved receipt fixture are isolated from the public site.
This checks interactions and evidence handling, not model accuracy.
"""
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.simple_app_contract import assert_destination, assert_simple_shell, open_view
from test_ds5_first_concept_browser import fixture_availability, launch_browser, save_screenshot


def verify_builder(browser, viewport, base):
    page = browser.new_page(viewport=viewport)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    quote = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    fixture = json.loads((ROOT / "tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())
    original = next(row for row in quote["quotes"] if row.get("model_attachment"))
    attachment = original["model_attachment"]
    # A fresh learner intentionally disagrees with the visible frozen forecast.
    # The draft must preserve the card, not silently adopt this opposite side.
    learner = {
        "sport": "NBA", "game": original["canonical_game_id"], "start": original["event_start"],
        "provider_start": original["event_start"], "pid": attachment["player_id"],
        "player": original["player"], "team": attachment["team"], "stat": "AST", "line": original["line"],
        "chosen": "A", "models": dict.fromkeys("ABCDE", 1.5), "side": -1, "p": .68,
        "push_probability": 0, "calibrated": None, "cohort": "v1|NBA AST|A",
        "probability_cohort": "v1|NBA AST|A", "probability_side": -1,
        "probability_line": original["line"], "probability_model": "A", "probability_revision": None,
        "revision": "memory_1", "observed": original["observed_at"], "capture": original["captured_at"],
        "saved": "2026-12-14T01:41:00Z", "source": original["source"], "bookmaker": "prizepicks",
        "is_standard": True, "period": "full_game", "reasons": ["calibration pending"], "context": {"flags": []},
    }
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
    fixture_availability(page, "NOP", "1629627", "2026-12-14T01:30:00Z")
    page.route("**/nba_odds_github_board.json", lambda route: route.fulfill(json=quote))
    page.route("**/model_learning.json", lambda route: route.fulfill(json={
        "schema": "DAMES_LEARNING_V1", "generated": learner["saved"], "cards": [learner],
        "calibration": {}, "markets": {}, "counts": {}, "coverage": {}, "issues": []}))
    page.route("**/nba_schedule.json", lambda route: route.fulfill(json={
        "games": fixture["games"], "coverage_complete": True, "dates_eastern": ["2026-12-13"]}))
    page.route("**/ai_no_line_pregame_archive.json", lambda route: route.fulfill(json={
        "status": "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE", "predictions": []}))
    page.route("**/verified_nba_roster_departures.json", lambda route: route.fulfill(json={
        "status": "OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED", "roster_departures": []}))
    page.route("**/api/v1/odds/board?*", lambda route: route.fulfill(json={
        "status": "no_recent_standard_lines", "quotes": []}))
    page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
        window.DAMES_DISABLE_DIRECT_SCORES=true;
        window.fixtureSlipClock=Date.parse('2026-12-14T01:42:00Z');
        Date.now=()=>window.fixtureSlipClock;""")
    try:
        page.goto(base + "dames-picks/", wait_until="domcontentloaded", timeout=60000)
        assert_simple_shell(page)
        nav = page.locator(".simple-nav")
        nav_box = nav.bounding_box()
        assert nav_box and nav_box["y"] > viewport["height"] * .75, "Navigation must stay at the bottom"
        expect(page.locator("#app-today #dames-slip-value")).to_have_count(0)
        expect(page.locator("#app-today #dames-market-check")).to_have_count(0)
        tile = page.locator('#app-props-list article[data-player="Zion Williamson"] .ds5-nfl-market-tile[data-stat="AST"]')
        add = tile.locator("button.simple-slip-add")
        expect(add).to_be_enabled(timeout=45000)
        page.wait_for_function("window.DS5Learning?.version?.() === '2026-12-14T01:41:00Z'")
        expect(tile).to_contain_text("57%")
        box = add.bounding_box()
        assert box and box["width"] >= 44 and box["height"] >= 44, "Add needs a usable phone target"
        add.click()
        expect(add).to_have_attribute("aria-pressed", "true")
        expect(nav.locator('[data-app-view="slip"]')).to_contain_text("1")
        notice = page.locator("#app-today .simple-slip-notice")
        expect(notice).to_be_visible()
        expect(notice).to_contain_text("Added Zion Williamson")
        expect(notice).to_contain_text("Slip (1 pick)")
        # A later removal must clear the old Add confirmation on Today. A new
        # successful Add still announces its result after the change event.
        open_view(page, "slip")
        page.locator('.slip-builder-leg [data-slip-action="remove"]').click()
        expect(page.locator(".slip-builder-leg")).to_have_count(0)
        assert page.evaluate("DamesSlipBuilder.count()") == 0
        open_view(page, "today")
        expect(notice).to_be_hidden()
        expect(notice).to_have_text("")
        expect(add).to_have_attribute("aria-pressed", "false")
        add.click()
        expect(add).to_have_attribute("aria-pressed", "true")
        expect(notice).to_be_visible()
        expect(notice).to_contain_text("Added Zion Williamson")
        expect(notice).to_contain_text("Slip (1 pick)")
        save_screenshot(page,"slip-today")
        # Filtering is only presentation and must not withdraw a chosen quote.
        page.locator("#app-prop-search").fill("Nobody matches this filter")
        expect(nav.locator('[data-app-view="slip"]')).to_contain_text("1")
        open_view(page, "slip")
        source_details = page.locator(".slip-builder-details")
        expect(source_details.locator("[data-nfl-review]")).to_have_count(1)
        expect(source_details.locator("[data-nfl-review]")).to_be_hidden()
        expect(source_details).to_be_visible()
        expect(source_details.locator(":scope > summary")).to_have_text("Details")
        assert not source_details.evaluate("node => node.open")
        expect(page.locator("#slip-builder-mount > .slip-builder > details")).to_have_count(1)
        for panel_id in ("dames-slip-value", "dames-slip-simulator", "dames-market-check"):
            disclosure = page.locator("#" + panel_id)
            expect(disclosure).to_be_hidden()
            assert disclosure.evaluate("node => !!node.closest('.slip-builder-details')"), "Research belongs inside Details"
            assert not disclosure.evaluate("node => node.open"), "Research must start collapsed"
        row = page.locator(".slip-builder-leg")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Zion Williamson")
        expect(row).to_contain_text("3.5")
        expect(row).to_contain_text("More 57%")
        expect(row).to_contain_text("Model estimate")
        expect(row).to_contain_text("Not yet validated")
        expect(row).not_to_contain_text("conditional on playing")
        expect(row.locator('[data-slip-action="side"][data-side="1"]')).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("DamesSlipBuilder.analyze().legs[0].probability") is None
        expect(page.locator(".slip-builder-summary .slip-builder-metrics")).to_have_count(0)
        assert "conditional on playing" in source_details.text_content()
        assert "latest learner comparison: More 32.0%" in source_details.text_content()
        source_details.locator(":scope > summary").click()
        expect(page.locator("#dames-slip-value")).to_be_visible()
        source_details.locator(":scope > summary").click()
        less = row.locator('[data-slip-action="side"][data-side="-1"]')
        for control in row.locator("button").all():
            box = control.bounding_box()
            assert box and box["width"] >= 44 and box["height"] >= 44, "Slip controls need usable phone targets"
        less.click()
        expect(less).to_have_attribute("aria-pressed", "true")
        expect(row).to_contain_text("Less 43%")
        expect(notice).to_have_attribute("hidden", "")
        expect(notice).to_have_text("")
        page.get_by_label("Slip format", exact=True).select_option("flex")
        page.get_by_label("Hypothetical stake", exact=True).fill("17.50")
        save_screenshot(page,"slip-selected")
        # The route, exact selected line, direction, format and amount survive reload.
        page.reload(wait_until="domcontentloaded")
        assert_destination(page, "slip")
        row = page.locator(".slip-builder-leg")
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Zion Williamson")
        expect(row).to_contain_text("3.5")
        expect(row).to_contain_text("Less 43%", timeout=45000)
        expect(row.locator('[data-slip-action="side"][data-side="-1"]')).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_label("Slip format", exact=True)).to_have_value("flex")
        expect(page.get_by_label("Hypothetical stake", exact=True)).to_have_value("17.5")
        # Changing sport never creates a second draft or drops the selected leg.
        page.locator(".sport-nav").get_by_role("button", name="NFL", exact=True).click()
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Zion Williamson")
        page.locator(".sport-nav").get_by_role("button", name="NBA", exact=True).click()
        # A started selection remains visible for review, without a live edge.
        page.evaluate("""() => {
            window.fixtureSlipClock=Date.parse('2026-12-14T02:01:00Z');
            document.dispatchEvent(new Event('ds5:data-updated'));
        }""")
        expect(page.locator("#slip-builder-mount")).to_contain_text("started")
        expect(row).to_have_count(1)
        row.locator('[data-slip-action="remove"]').click()
        expect(row).to_have_count(0)
        page.reload(wait_until="domcontentloaded")
        expect(page.locator(".slip-builder-leg")).to_have_count(0)
        assert_destination(page, "slip")
        assert not errors, errors
        print("PASS compact slip", viewport["width"], "add/feedback/filter/side/format/stake/reload/sport/start/remove", flush=True)
    finally:
        page.close()


def main():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT / "docs"))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/"
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            try:
                for viewport in [{"width": 1360, "height": 900}, {"width": 390, "height": 844}, {"width": 320, "height": 740}]:
                    verify_builder(browser, viewport, base)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
