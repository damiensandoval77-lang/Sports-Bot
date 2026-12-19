"""Exercise actual generated archive chunks through a local mobile browser."""
import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):
        pass


def main():
    manifest=json.loads((ROOT/"docs/dames-picks/history-audit/manifest.json").read_text())
    assert manifest["total_rows"]==sum(x["rows"] for x in manifest["datasets"])
    by_id={x["id"]:x for x in manifest["datasets"]}
    assert {"nba-primary","nba-baseline","nba-early","nba-legacy","nba-points",
            "nba-exact","nba-goblin","nfl-standard","nfl-goblin","nfl-demon"}<=set(by_id)
    with ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory=str(ROOT/"docs"))) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":390,"height":844},accept_downloads=True)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{server.server_port}/dames-picks/saved-history-audit.html")
            expect(page.locator("#snapshot")).to_contain_text("Automatically refreshed",timeout=30000)
            for id in ("nba-primary","nba-goblin","nfl-standard","nfl-goblin","nfl-demon"):
                page.locator("#source").select_option(id)
                expect(page.locator("#archive-status")).to_contain_text(by_id[id]["title"],timeout=30000)
                expect(page.locator("#page")).to_contain_text(f'{by_id[id]["rows"]:,} rows',timeout=30000)
                if by_id[id]["rows"]:
                    expect(page.locator("#cards .pick").first).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.locator("#source").select_option("nfl-standard")
            expect(page.locator("#archive-status")).to_contain_text("NFL standard archive")
            page.locator("#search").fill("no-such-test-player-zzzz")
            expect(page.locator("#page")).to_contain_text("0 rows")
            expect(page.locator("#download")).to_be_disabled()
            page.locator("#search").fill("")
            expect(page.locator("#cards .pick").first).to_be_visible()
            with page.expect_download() as download:
                page.locator("#download").click()
            assert download.value.suggested_filename.endswith(".csv")
            assert not errors,errors
            browser.close()
        server.shutdown()
    print("PASS generated saved history archive browser and filtered export")


if __name__=="__main__":
    main()
