"""Actual Today -> Players -> Slip acceptance using SYNTHETIC Goblin fixtures.

The Goblin quotes and probabilities are BROWSER TEST ONLY: not actual offers,
production forecasts, settlement samples, or accuracy proof. They exist only
in intercepted localhost responses; a visible banner also labels screenshots.
The authentic standard-line fixture stays unchanged. External requests are
blocked. This script never publishes data or places an entry.
"""
from __future__ import annotations

import copy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import threading
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.simple_app_contract import assert_destination, assert_simple_shell, open_view
from test_ds5_first_concept_browser import fixture_availability, launch_browser, save_screenshot

NOW = "2026-12-14T01:42:00Z"
PREFERENCE_KEY = "dames.line-preference.v2"


def synthetic_report(original):
    """Synthetic Goblins are separate from the authentic standard quote input."""
    attachment = original["model_attachment"]
    common = {
        "test_only": True, "sport": "NBA", "game_id": original["canonical_game_id"],
        "fixture": original["matchup"], "team": attachment["team"],
        "player_id": attachment["player_id"], "player": original["player"],
        "start": original["event_start"], "provider_player_id": "test-only-provider-player",
        "source": "prizepicks_partner", "observed_at": "2026-12-14T01:39:00Z",
        "captured_at": "2026-12-14T01:40:00Z", "tier": "goblin", "status": "eligible",
        "reason": "SYNTHETIC BROWSER TEST ONLY: not an actual offered quote",
        "forecast_captured_at": "2026-12-14T01:30:00Z",
    }
    rows = []
    for stat, side, line, standard, projection, probability in [
        ("PTS", "Less", 29.5, 25.5, 24.0, .80), ("REB", "More", 4.5, 6.5, 6.0, .72),
    ]:
        reference = "browser-test-only-" + stat
        rows.append({
            **common, "id": "test-only-goblin-" + stat,
            "provider_projection_id": "test-only-projection-" + stat,
            "stat": stat, "line": line, "side": side, "standard_line": standard,
            "projection": projection, "model_reference": reference,
            "difficulty": {"side": side, "tier": "goblin", "test_only": True},
            "probability": {
                "value": probability, "method": "SYNTHETIC_BROWSER_TEST_ONLY",
                "calibrated": False, "line": line, "side": side,
                "model_reference": reference, "conditional_on_playing": True,
            },
        })
    return {
        "schema": "DAME_GOBLIN_CANDIDATES_V1", "test_only": True,
        "generated_at": "2026-12-14T01:41:00Z",
        "coverage": {"description": "SYNTHETIC BROWSER TEST ONLY"}, "candidates": rows, "results": {},
    }


def entrypoint_html(*, late_script=False):
    """Use the real entrypoint; separately exercise loading after app and Slip."""
    html = (ROOT / "docs/dames-picks/index.html").read_text()
    pattern = r'<script\b[^>]*\bsrc="goblin-lines\.js[^\"]*"[^>]*>\s*</script>'
    scripts = re.findall(pattern, html)
    assert len(scripts) == 1, "Production entrypoint must load goblin-lines.js once"
    assert len(re.findall(r'<link\b[^>]*\bhref="goblin-lines\.css[^\"]*"', html)) == 1
    if late_script:
        html = re.sub(pattern, "", html)
        assert html.rfind("slip-builder.js") > html.rfind("simple-app.js")
        html = html.replace("</body>", scripts[0] + "\n</body>")
        assert html.rfind("goblin-lines.js") > html.rfind("slip-builder.js")
    banner = (
        '<div id="goblin-browser-test-banner" style="padding:8px 12px;'
        'background:#3b2a00;color:#ffe6a1;font:600 12px/1.4 sans-serif">'
        'BROWSER TEST ONLY · Synthetic Goblin quotes and estimates · No real offers</div>'
    )
    return re.sub(r"(<body\b[^>]*>)", lambda match: match.group(1) + banner, html, count=1)


def assert_no_payout(page, expected_count):
    expect(page.locator(".slip-builder-leg")).to_have_count(expected_count)
    expect(page.locator(".slip-builder-payouts")).to_be_hidden()
    expect(page.locator(".slip-builder-payouts table")).to_have_count(0)
    expect(page.locator(".slip-builder-format-comparison")).to_have_count(0)
    analysis = page.evaluate("DamesSlipBuilder.analyze()")
    assert analysis["has_goblins"] is True
    for field in ("payout_vector", "expected_return", "expected_net", "all_hit_probability"):
        assert analysis[field] is None, field + " must not use standard payout assumptions"
    assert analysis["payout_verified"] is False and analysis["qualified"] is False
    assert analysis["comparisons"] == []
    assert "actual offered payout" in analysis["payout_label"]


def assert_green(locator):
    components = locator.evaluate("el => getComputedStyle(el).color.match(/\\d+/g).slice(0,3).map(Number)")
    assert components[1] > components[0] and components[1] > components[2], components


def verify(browser, viewport, base, *, late_script=False):
    page = browser.new_page(viewport=viewport, device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    quotes = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    fixture = json.loads((ROOT / "tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())
    original = next(row for row in quotes["quotes"] if row.get("model_attachment"))
    report = synthetic_report(original)
    served = {"report": copy.deepcopy(report), "http_status": 200}
    html = entrypoint_html(late_script=late_script)

    def route_request(route):
        request = route.request
        if not request.url.startswith(base):
            route.abort()
        elif request.is_navigation_request() and urlsplit(request.url).path in (
            "/dames-picks/", "/dames-picks/index.html"
        ):
            route.fulfill(status=200, content_type="text/html", body=html)
        else:
            route.continue_()

    def goblin_response(route):
        if served["http_status"] == 200:
            route.fulfill(json=served["report"])
        else:
            route.fulfill(status=served["http_status"], content_type="application/json", body="{}")

    page.route("**/*", route_request)
    page.route("**/goblin_candidates.json", goblin_response)
    fixture_availability(page, "NOP", "1629627", "2026-12-14T01:30:00Z")
    page.route("**/nba_odds_github_board.json", lambda route: route.fulfill(json=quotes))
    page.route("**/current_form.json", lambda route: route.fulfill(json=fixture["form"]))
    page.route("**/nba_schedule.json", lambda route: route.fulfill(json={
        "games": fixture["games"], "coverage_complete": True, "dates_eastern": ["2026-12-13", "2026-12-14"]}))
    page.route("**/ai_no_line_pregame_archive.json", lambda route: route.fulfill(json={
        "status": "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE", "predictions": []}))
    page.route("**/verified_nba_roster_departures.json", lambda route: route.fulfill(json={
        "status": "OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED", "roster_departures": []}))
    page.route("**/model_learning.json", lambda route: route.fulfill(json={
        "schema": "DAMES_LEARNING_V1", "generated": "2026-12-14T01:41:00Z", "cards": [],
        "calibration": {}, "markets": {}, "counts": {}, "coverage": {}, "issues": []}))
    page.route("**/api/v1/odds/board?*", lambda route: route.fulfill(json={
        "status": "no_recent_standard_lines", "quotes": []}))
    page.add_init_script(
        "window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;"
        "window.goblinBrowserTestClock=Date.parse(" + json.dumps(NOW) + ");"
        "Date.now=()=>window.goblinBrowserTestClock;"
    )
    try:
        page.goto(base + "dames-picks/", wait_until="domcontentloaded", timeout=60000)
        assert_simple_shell(page)
        section = page.locator("#goblin-lines-today")
        expect(section).to_be_visible(timeout=45000)
        switch = section.get_by_role("switch", name="Prefer Goblin lines", exact=True)
        expect(switch).to_have_attribute("aria-checked", "false")
        assert page.evaluate("DamesGoblinLines.STORAGE_KEY") == PREFERENCE_KEY
        expect(section.locator(".goblin-line-card")).to_have_count(0)
        switch.click()
        expect(switch).to_have_attribute("aria-checked", "true")
        expect(section.locator(".goblin-line-card")).to_have_count(2, timeout=45000)
        less = section.locator(".goblin-line-card").filter(has_text="Less 29.5 Points")
        more = section.locator(".goblin-line-card").filter(has_text="More 4.5 Rebounds")
        expect(less).to_contain_text("80% · Unvalidated Less estimate")
        expect(less).to_contain_text("Standard line: 25.5")
        expect(less.locator(".goblin-line-add")).to_be_enabled(timeout=45000)
        assert_green(less.locator(".goblin-line-contract"))
        assert_green(less.locator(".goblin-line-badge"))
        assert section.evaluate("el => !!(el.compareDocumentPosition(document.querySelector('#app-props-list')) & Node.DOCUMENT_POSITION_FOLLOWING)")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        save_screenshot(page, "goblin-test-only-today")

        # Exercise the actual player link, Players route, and its Add control.
        less.get_by_role("button", name="View Zion Williamson player details", exact=True).click()
        assert_destination(page, "players")
        player_section = page.locator("#goblin-lines-player")
        expect(player_section).to_be_visible()
        expect(player_section.locator(".goblin-line-card")).to_have_count(2)
        player_less = player_section.locator(".goblin-line-card").filter(has_text="Less 29.5 Points")
        expect(player_less.locator(".goblin-line-add")).to_be_enabled()
        player_less.locator(".goblin-line-add").click()
        expect(player_less.locator(".goblin-line-add")).to_have_text("Added")
        save_screenshot(page, "goblin-test-only-player")
        open_view(page, "slip")
        goblin_leg = page.locator(".slip-builder-leg").filter(has_text="PTS 29.5")
        expect(goblin_leg).to_contain_text("Goblin")
        expect(goblin_leg).to_contain_text("Less 80%")
        expect(goblin_leg).to_contain_text("Not yet validated")
        expect(goblin_leg.locator('[data-slip-action="side"][data-side="-1"]')).to_have_attribute("aria-pressed", "true")
        expect(goblin_leg.locator('[data-slip-action="side"][data-side="1"]')).to_be_disabled()
        saved = page.evaluate("DamesSlipBuilder.snapshot().legs[0]")
        assert saved["side"] == -1 and saved["record"]["line"] == 29.5
        assert saved["record"]["marketTier"] == "goblin"
        assert saved["record"]["rawQuote"]["test_only"] is True
        assert saved["record"]["slipSelection"]["estimate"] == .80
        assert_no_payout(page, 1)

        # Mix the unchanged, authentic standard AST quote into the draft.
        open_view(page, "today")
        standard_add = page.locator('#app-props-list article[data-player="Zion Williamson"] .ds5-nfl-market-tile[data-stat="AST"] .simple-slip-add')
        expect(standard_add).to_be_enabled(timeout=45000)
        standard_add.click()
        open_view(page, "slip")
        assert_no_payout(page, 2)
        expect(page.locator(".slip-builder-summary")).to_contain_text("Check the actual entry payout")
        legs = page.evaluate("DamesSlipBuilder.snapshot().legs")
        assert sorted(leg["record"].get("marketTier", "standard") for leg in legs) == ["goblin", "standard"]
        assert next(leg for leg in legs if leg["record"].get("marketTier") != "goblin")["record"]["line"] == original["line"]
        save_screenshot(page, "goblin-test-only-mixed-slip")

        # Two Goblins also suppress the normal two-pick base multiplier.
        open_view(page, "today")
        more.locator(".goblin-line-add").click()
        open_view(page, "slip")
        standard_leg = page.locator(".slip-builder-leg").filter(has_text="Assists 3.5")
        expect(standard_leg).to_have_count(1)
        standard_leg.locator('[data-slip-action="remove"]').click()
        page.get_by_label("Hypothetical stake", exact=True).fill("10")
        assert_no_payout(page, 2)
        page.get_by_label("Slip format", exact=True).select_option("flex")
        assert_no_payout(page, 2)
        save_screenshot(page, "goblin-test-only-goblin-slip")
        page.reload(wait_until="domcontentloaded")
        assert_destination(page, "slip")
        expect(goblin_leg).to_contain_text("Less 80%", timeout=45000)
        expect(goblin_leg.locator('[data-slip-action="side"][data-side="1"]')).to_be_disabled()
        assert_no_payout(page, 2)

        # Preference changes presentation only; both settings survive reload.
        open_view(page, "today")
        switch.click()
        expect(switch).to_have_attribute("aria-checked", "false")
        expect(section.locator(".goblin-line-card")).to_have_count(0)
        expect(standard_add).to_be_visible()
        assert page.evaluate("key => localStorage.getItem(key)", PREFERENCE_KEY) == "standard"
        page.reload(wait_until="domcontentloaded")
        assert_destination(page, "today")
        expect(switch).to_have_attribute("aria-checked", "false")
        expect(section.locator(".goblin-line-card")).to_have_count(0)
        expect(standard_add).to_be_visible(timeout=45000)
        switch.click()
        expect(switch).to_have_attribute("aria-checked", "true")
        expect(section.locator(".goblin-line-card")).to_have_count(2, timeout=45000)
        assert page.evaluate("key => localStorage.getItem(key)", PREFERENCE_KEY) == "goblin"
        page.reload(wait_until="domcontentloaded")
        expect(switch).to_have_attribute("aria-checked", "true")
        expect(section.locator(".goblin-line-card")).to_have_count(2, timeout=45000)
        assert page.evaluate("DamesSlipBuilder.count()") == 2

        # An empty response and an unavailable response remain distinguishable.
        served["report"] = {**report, "candidates": []}
        page.evaluate("DamesGoblinLines.refresh()")
        expect(section.locator(".goblin-lines-status")).to_have_text("No current NBA Goblins available. Standard lines remain available below.")
        expect(section.locator(".goblin-line-card")).to_have_count(0)
        expect(standard_add).to_be_visible()
        save_screenshot(page, "goblin-test-only-empty")
        served["http_status"] = 503
        page.reload(wait_until="domcontentloaded")
        expect(section.locator(".goblin-lines-status")).to_have_text("Current Goblin lines are unavailable. Standard lines remain available below.")
        expect(section.locator(".goblin-line-card")).to_have_count(0)
        expect(standard_add).to_be_visible(timeout=45000)
        assert page.evaluate("DamesGoblinLines.snapshot()") is None
        open_view(page, "slip")
        assert_no_payout(page, 2)
        expect(goblin_leg).to_contain_text("Refresh needed")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert not errors, errors
        print("PASS Goblin browser TEST ONLY", viewport["width"], "late script" if late_script else "production script order", flush=True)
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
                verify(browser, {"width": 390, "height": 844}, base)
                verify(browser, {"width": 1360, "height": 900}, base, late_script=True)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
