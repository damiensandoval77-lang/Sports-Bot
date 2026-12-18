"""Local-browser acceptance for the two-sport DS5 release. Never calls a paid provider."""
from functools import partial
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.simple_app_contract import assert_simple_shell, open_live_frame
DOCS=ROOT/"docs"

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*_):
        pass

def main():
    server=ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(DOCS)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    base=f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,
                executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
            for width in (393,768,1448):
                page=browser.new_page(viewport={"width":width,"height":900})
                requested=[]
                page.on("request",lambda r:requested.append(r.url))
                page.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true")
                page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(base) else route.abort())
                resp=page.goto(base+"/dames-picks/",wait_until="domcontentloaded",timeout=45000)
                assert resp is not None and resp.status==200
                assert_simple_shell(page)
                frame=open_live_frame(page)
                legacy=frame.locator("button[data-league]").evaluate_all(
                    "(nodes)=>nodes.map(el=>el.dataset.league)")
                assert legacy==["NBA","NFL"],legacy
                for league in ("NFL","NBA"):
                    page.locator(".sport-nav").get_by_role("button",name=league,exact=True).click()
                    frame.wait_for_function("league => typeof state!=='undefined' && state.league===league",arg=league,timeout=15000)
                    assert frame.locator(f'button[data-league="{league}"]').get_attribute("class")=="active"
                assert not any("tennis" in u.lower() for u in requested),requested
                print(f"PASS {width}px: NBA/NFL-only UI, five destinations and shared sport switcher; no removed provider requests",flush=True)
                page.close()
            browser.close()
    finally:
        server.shutdown()

if __name__=="__main__":
    main()
