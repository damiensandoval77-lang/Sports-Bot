"""Verify standalone line-history presentation and evidence filters at desktop and iPhone widths."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
GAMES = "2026_14_BUF_GB"
CAPTURE = "2026-12-13T17:40:00Z"
START = "2026-12-13T18:00:00Z"
quote = dict(source="native_prizepicks_public", is_demo=False, tier="standard", more_tier="standard",
             less_tier="standard", id="quote1", player="Fixture Guard", team="BOS", game="BOS @ BKN",
             stat="PTS", line=20.5, observed_at=CAPTURE, starts_at=START,
             source_generated_at="2026-12-13T17:41:00Z")
nfl = dict(schema="NFL_STANDARD_FROZEN_LINES_V1", season=2026, coverage="PUBLICLY_VALIDATED_FROZEN_SETTLEMENT_SUBSET",
           snapshot_date="2026-12-13", source_commit="a" * 40, opening_available=False,
           current_available=False, sequence_available=False,
           source_sha256={n: "b" * 64 for n in ("schedule_2026.json", "pp_graded_2026.csv", "pp_grading_pending_2026.csv")},
           columns="game_id,player_id,player,team,opponent,stat,line,captured_at,pick".split(","),
           game_starts={GAMES: START},
           records=[[GAMES, "a", "Fixture Quarterback", "BUF", "GB", "Pass Yards", 220.5, CAPTURE, "Less"]])
fixtures = {
    "prizepicks_pregame_line_archive.json": {"status": "VERIFIED_PRETIP_PRIZEPICKS_QUOTES_ARCHIVE",
        "quotes": [quote, {**quote, "id": "quote2", "line": 21.5,
                           "observed_at": "2026-12-13T17:43:00Z", "source_generated_at": "2026-12-13T17:44:00Z"},
                   {**quote, "id": "quote3", "player": "Bad Tier", "tier": "demon", "more_tier": "demon"}]},
    "prizepicks_site.json": {"board_offers": []},
    "lagged_matchup_all_market_ledger.json": {"status": "FROZEN_NEW_AI_ALL_MARKET", "records": []},
    "standard_frozen_line_history_2026-12-12.json": nfl,
}


def check_width(page, width, sel):
    item = page.locator(sel)
    expect(item).to_be_visible()
    box = item.bounding_box()
    assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1, (sel, box)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def verify(base, live):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        for width in (1400, 390):
            page = browser.new_page(viewport={"width": width, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            if not live:
                page.add_init_script("Date.now = () => Date.parse('2026-12-13T19:00:00Z');")

                def route_request(route):
                    addr = route.request.url
                    tail = addr.split("?")[0].rsplit("/", 1)[-1]
                    if tail in fixtures:
                        route.fulfill(json=fixtures[tail])
                    elif addr.startswith(base):
                        route.continue_()
                    else:
                        route.abort()

                page.route("**/*", route_request)
            page.goto(base + "line-history.html", wait_until="domcontentloaded")
            expect(page.get_by_role("heading", name="PrizePicks line history")).to_be_visible()
            expect(page.get_by_role("link", name="NBA history")).to_have_attribute("aria-current", "page")
            expect(page.locator("link[href*='line-history.css']")).to_have_attribute("href", "line-history.css?v=matte-20261213")
            check_width(page, width, ".history-hero")
            check_width(page, width, ".history-controls")
            if not live:
                expect(page.locator("#match-count")).to_have_text("1 matching markets")
                expect(page.locator("#detail .evidence-line").first).to_have_text("20.5")
                expect(page.locator("#detail .evidence-line").last).to_have_text("21.5")
                check_width(page, width, "#detail .history-match")
                cards = page.locator("#detail .cards")
                count = cards.evaluate("node => getComputedStyle(node).gridTemplateColumns.split(' ').filter(v => parseFloat(v) > 0).length")
                assert count == (1 if width == 390 else 3), (width, count)
                page.get_by_label("Stat").select_option("REB")
                expect(page.locator("#match-count")).to_have_text("0 matching markets")
                expect(page.get_by_text("No matching saved markets")).to_be_visible()
                page.get_by_label("Stat").select_option("PTS")
                page.get_by_label("Different prices captured only").check()
                expect(page.locator("#match-count")).to_have_text("1 matching markets")
            page.get_by_role("link", name="NFL history").click()
            expect(page.get_by_role("heading", name="PrizePicks frozen lines")).to_be_visible()
            expect(page.get_by_role("link", name="NFL history")).to_have_attribute("aria-current", "page")
            check_width(page, width, ".history-hero")
            check_width(page, width, ".history-controls")
            if not live:
                expect(page.locator("#nfl-detail .evidence-line")).to_have_text("Less 220.5")
                expect(page.locator("#nfl-detail .evidence-meta")).to_contain_text("Saved")
                check_width(page, width, "#nfl-detail .evidence-card")
                page.get_by_label("Player, team or stat").fill("missing player")
                expect(page.locator("#nfl-count")).to_have_text("No matches in the dated snapshot.")
                expect(page.locator("#nfl-detail")).to_be_hidden()
            page.get_by_role("link", name="NBA history").click()
            expect(page.get_by_role("heading", name="PrizePicks line history")).to_be_visible()
            assert not errors, errors
            print(f"PASS {'public' if live else 'fixture'} {width}px: common cards, league links, no overflow")
            page.close()
        browser.close()


if __name__ == "__main__":
    public = os.getenv("DS5_LINE_HISTORY_URL")
    if public:
        verify(public, True)
    else:
        handler = partial(SimpleHTTPRequestHandler, directory=ROOT / "docs")
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                verify(f"http://127.0.0.1:{server.server_port}/dames-picks/", False)
            finally:
                server.shutdown()
