"""Check actual public iPhone-width board diagnostics visibility.

Public users should see every eligible published market, or an honest empty
state, with no internal capture/grade/source/build/debug text. An explicit ?diagnostics=1 query reveals
a collapsed developer disclosure. This opt-in is UI-only, not access control.
"""
import json
import os
import time
from datetime import datetime,timezone
from pathlib import Path

BASE=os.environ.get("DAMES_PICKS_UNIFIED_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")
EXPECTED=json.loads((Path(__file__).resolve().parents[1]/"docs/dames-picks/release.json").read_text())["release_id"]
def rendered_eligibility_matches(public):
    """UI completeness is assessed against eligible records, not all captures."""
    fields=("cardsCount","eligibleMarketCount","playerCardCount","eligiblePlayerCount",
            "missingMarkets","unexpectedMarkets","duplicateMarkets")
    if any(type(public.get(key)) is not int or public[key]<0 for key in fields):
        return False
    if public.get("mode")!="board" or public.get("loaded") is not True:
        return False
    if public["cardsCount"]!=public["eligibleMarketCount"] or public["playerCardCount"]!=public["eligiblePlayerCount"]:
        return False
    if public["missingMarkets"] or public["unexpectedMarkets"] or public["duplicateMarkets"]:
        return False
    if public["eligibleMarketCount"]:
        return public.get("emptyVisible") is False
    return (public.get("emptyVisible") is True and
            "current published feed" in public.get("emptyText","") and
            "No sample data is substituted" in public.get("emptyText",""))

def audit():
    from playwright.sync_api import sync_playwright
    from scripts.simple_app_contract import classic_url
    renderer_url=classic_url(BASE)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--no-sandbox"],
                                  executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        try:
            page=browser.new_page(viewport={"width":390,"height":844},
                      device_scale_factor=3,is_mobile=True,has_touch=True)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)[:300]))
            # This disclosure belongs to the classic analysis renderer. Its
            # release.json intentionally differs from the modern app shell;
            # verify the route that actually owns #diagnostics and state.
            # GitHub Pages may serve an older release briefly after the
            # push-triggered canary starts. Poll for the checked-out release HTML
            # instead of misclassifying deployment latency as UI regression.
            live_release=None
            for attempt in range(16):
                page.goto(classic_url(renderer_url,**{"verify-public":time.time_ns()}),
                          wait_until="domcontentloaded",timeout=45000)
                live_release=page.locator('meta[name="dames-release"]').get_attribute("content")
                if live_release==EXPECTED and page.locator("#diagnostics").count()==1:
                    break
                if attempt<15:time.sleep(5)
            if live_release!=EXPECTED:
                raise RuntimeError("DEPLOYMENT_RELEASE_MISMATCH: hosted release="+str(live_release))
            page.wait_for_function("() => typeof state!=='undefined' && !state.loading && !!state.updated",timeout=60000)
            public=page.evaluate("""() => ({
              release:document.querySelector('meta[name="dames-release"]')?.content,
              diagnosticDisplay:getComputedStyle(document.querySelector('#diagnostics')).display,
              diagnosticVisible:!!document.querySelector('#diagnostics').getClientRects().length,
              statusVisible:!!document.querySelector('#status').getClientRects().length,
              verifyVisible:!!document.querySelector('#verify-app').getClientRects().length,
              cardsVisible:!!document.querySelector('#cards').getClientRects().length,
              ...(() => {
                const expected=shown(),cards=[...document.querySelectorAll('#cards .classic-market-tile[data-id]')];
                const keys=expected.map(p=>m.key(p)),rendered=cards.map(c=>c.dataset.id),keySet=new Set(keys),renderedSet=new Set(rendered);
                const groups=new Set(expected.map(p=>JSON.stringify([p.sport,p.gameId||p.game||p.opponent,p.start,p.playerId||p.player,p.team])));
                const empty=document.querySelector('#cards .empty');
                return {mode:state.mode,loaded:!!state.updated&&!state.loading,
                  cardsCount:cards.length,eligibleMarketCount:expected.length,
                  playerCardCount:document.querySelectorAll('#cards .classic-player-card').length,eligiblePlayerCount:groups.size,
                  missingMarkets:keys.filter(k=>!renderedSet.has(k)).length,
                  unexpectedMarkets:rendered.filter(k=>!keySet.has(k)).length,
                  duplicateMarkets:rendered.length-renderedSet.size,
                  emptyVisible:!!empty&&!!empty.getClientRects().length,emptyText:empty?.textContent||''};
              })(),
              healthTextVisible:(document.querySelector('#board')?.innerText||'').includes('provider standard markets withheld')
            })""")
            page.goto(classic_url(renderer_url,diagnostics=1),wait_until="domcontentloaded",timeout=45000)
            page.wait_for_function("() => typeof state!=='undefined' && !state.loading && !!state.updated",timeout=60000)
            debug=page.evaluate("""() => ({
              diagnosticDisplay:getComputedStyle(document.querySelector('#diagnostics')).display,
              summaryVisible:!!document.querySelector('#diagnostics summary').getClientRects().length,
              open:document.querySelector('#diagnostics').open,
              verifyInitiallyVisible:!!document.querySelector('#verify-app').getClientRects().length
            })""")
            page.locator("#diagnostics summary").click()
            debug["verifyAfterOpen"]=page.locator("#verify-app").is_visible()
            debug["statusAfterOpen"]=page.locator("#status").is_visible()
            page.locator("#verify-app").click()
            page.wait_for_function("() => document.querySelector('#verify-result').textContent.includes('HTML and executing JS match') || document.querySelector('#verify-result').textContent.includes('OUTDATED APP') || document.querySelector('#verify-result').textContent.includes('Cannot verify')",timeout=30000)
            debug["releaseVerified"]=page.locator("#verify-result").inner_text().find("HTML and executing JS match")>=0
            checked_at=datetime.now(timezone.utc).isoformat()
            result={"checked_at":checked_at,"site_url":renderer_url,"public":public,"diagnostics":debug,"errors":errors,
                    "scope":"Public layout, eligible-market rendering and opt-in release verification. Capture coverage is assessed independently.",
                    "render_scope":"ELIGIBLE_MARKETS" if public["eligibleMarketCount"] else "NO_ELIGIBLE_MARKETS"}
            result["eligible_render_verified"]=rendered_eligibility_matches(public)
            result["status"]="READY" if (
                public["release"]==EXPECTED and
                public["diagnosticDisplay"]=="none" and
                not public["diagnosticVisible"] and
                not public["statusVisible"] and
                not public["verifyVisible"] and
                public["cardsVisible"] and
                result["eligible_render_verified"] and
                not public["healthTextVisible"] and
                debug["diagnosticDisplay"]!="none" and
                debug["summaryVisible"] and not debug["open"] and
                not debug["verifyInitiallyVisible"] and
                debug["verifyAfterOpen"] and debug["statusAfterOpen"] and
                debug["releaseVerified"] and not errors
            ) else "BLOCKED"
            Path("public-diagnostics-visibility.json").write_text(json.dumps(result,indent=2)+"\n")
            print("PUBLIC_DIAGNOSTICS_AUDIT",json.dumps(result))
            if result["status"]!="READY":
                raise SystemExit("Public diagnostic privacy/layout or owner query access not verified")
        finally:
            browser.close()
if __name__=="__main__":
    try:audit()
    except Exception as error:
        output={"checked_at":datetime.now(timezone.utc).isoformat(),"site_url":BASE,
                "status":"BLOCKED","eligible_render_verified":False,
                "reasons":["PUBLIC_DIAGNOSTICS_PROBE_FAILED"],
                "errors":[type(error).__name__+": "+str(error)[:600]],
                "scope":"The browser did not complete; rendered eligibility and release verification are unknown."}
        Path("public-diagnostics-visibility.json").write_text(json.dumps(output,indent=2)+"\n")
        print("PUBLIC_DIAGNOSTICS_AUDIT",json.dumps(output))
        raise SystemExit(1)
