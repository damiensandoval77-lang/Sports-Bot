"""Read-only public-phone acceptance for eligible opponent matchup research.

The four-destination homepage and the lazy classic renderer have separate
release identities. Research estimates stay explicitly uncertified; missing
eligible research is reported as blocked, never substituted with sample data.
"""
import json
import os
import re
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
URL=os.environ.get("SPORTS_BOT_PUBLIC_SITE_URL","https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/")
RELEASE=json.loads((ROOT/"docs/dames-picks/release.json").read_text())["release_id"]
SHELL_RELEASE=re.search(r'<meta name="dames-release" content="([^"]+)"',
                        (ROOT/"docs/dames-picks/index.html").read_text()).group(1)


def assess_preview(result):
    """Require actual eligible research, correct releases, and honest labels."""
    checks={
        "CURRENT_APP_SHELL":result.get("shellRelease")==SHELL_RELEASE and result.get("wrapperVerified") is True,
        "CURRENT_LIVE_RENDERER":result.get("release")==RELEASE,
        "RESEARCH_PREVIEWS_AVAILABLE":result.get("matchupPreviewRows",0)>=1,
        "ELIGIBLE_UPCOMING_PREVIEW_RENDERED":result.get("visiblePreviewCards",0)>=1 and result.get("selectedCardVisible") is True,
        "NO_REDUNDANT_MODEL_LABEL":result.get("noRedundantCardLabel") is True and result.get("noRedundantDetailLabel") is True,
        "UNCERTAINTY_EXPLAINED":result.get("detailExplainsUncertainty") is True,
        "RESEARCH_NOT_CERTIFIED":result.get("noCertifiedHitChance") is True and result.get("cardEstimateUncalibrated") is True,
        "FROZEN_VALUES_UNCHANGED":result.get("frozenValuesUnchanged") is True,
        "NO_BROWSER_ERRORS":not result.get("browser_errors"),
    }
    result["checks"]=checks
    result["reasons"]=[name for name,passed in checks.items() if not passed]
    result["status"]="READY" if all(checks.values()) else "BLOCKED"
    result["scope"]="Upcoming opponent-matchup research previews; not whole-site line coverage or certified hit probability."
    return result


def observe_page(host):
    from scripts.simple_app_contract import assert_simple_shell,open_live_frame
    from scripts.mobile_card_scope import BOARD_CARDS
    from iphone_bot.verify_unified_dames_browser import select_embedded_view
    host.locator("#simple-app").wait_for(timeout=45000)
    assert_simple_shell(host)
    result={"wrapperVerified":True,"shellRelease":host.locator('meta[name="dames-release"]').get_attribute("content")}
    frame=open_live_frame(host)
    frame.wait_for_function("() => typeof state !== 'undefined' && !!state.updated && !state.loading",timeout=60000)
    host.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
    frame.wait_for_function("() => !state.loading && state.league==='NBA'",timeout=15000)
    select_embedded_view(frame,"board")
    result.update(frame.evaluate("""() => {
      const previewRows=state.nba.filter(x=>x.matchupPreview);
      const upcoming=shown().filter(x=>x.matchupPreview),picked=upcoming[0];
      return {release:document.querySelector('meta[name="dames-release"]')?.content,
        nbaRows:state.nba.length,matchupPreviewRows:previewRows.length,
        upcomingCards:shown().length,visiblePreviewCards:upcoming.length,
        noRedundantCardLabel:!document.getElementById('cards')?.innerText?.includes('Matchup model'),
        firstPlayer:picked?.player||null,firstMarket:picked?.stat||null,
        firstRate:picked?.matchupPreview?.rate??null,firstKey:picked?m.key(picked):null,
        intactOriginalLine:picked?.line??null,intactOriginalProjection:picked?.projection??null,
        noCertifiedHitChance:picked?m.hitEstimate(picked)===null:null};
    }"""))
    if result["visiblePreviewCards"]>0:
        card=frame.locator(BOARD_CARDS+'[data-id='+json.dumps(result["firstKey"])+']')
        result["renderedCardCount"]=frame.locator(BOARD_CARDS).count()
        result["selectedCardVisible"]=card.count()==1 and card.is_visible()
        if result["selectedCardVisible"]:
            result["renderedCardExcerpt"]=card.inner_text()[:400]
            estimate=card.locator(".classic-hit-estimate")
            result["cardEstimateUncalibrated"]=(estimate.locator("span").inner_text()=="Hit estimate" and
                                                  estimate.locator("strong").inner_text()=="Not calibrated")
            card.click()
            detail=frame.locator("#detail-content")
            result["noRedundantDetailLabel"]="Matchup model" not in detail.inner_text()
            detail.get_by_text("Estimate methodology",exact=True).click()
            result["detailExplainsUncertainty"]="accuracy and probability calibration are being tracked prospectively" in detail.inner_text().lower()
            selected=frame.evaluate("() => state.picked?{key:m.key(state.picked),line:state.picked.line,projection:state.picked.projection}:null")
            result["frozenValuesUnchanged"]=selected=={
                "key":result["firstKey"],"line":result["intactOriginalLine"],
                "projection":result["intactOriginalProjection"]}
    return result


def verify():
    from playwright.sync_api import sync_playwright
    result={"site_url":URL,"checked_at":datetime.now(timezone.utc).isoformat()}
    errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=["--no-sandbox"],
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        try:
            host=browser.new_page(viewport={"width":390,"height":844},
                device_scale_factor=3,is_mobile=True,has_touch=True,
                timezone_id="America/New_York")
            host.on("pageerror",lambda e:errors.append(str(e)[:200]))
            response=host.goto(URL,wait_until="domcontentloaded",timeout=45000)
            if response is None or response.status!=200:
                raise RuntimeError("Public app HTTP status not 200")
            result.update(observe_page(host))
            host.screenshot(path="public-matchup-preview-iphone-width.png")
        except Exception as exc:
            errors.append(type(exc).__name__+": "+str(exc)[:280])
        finally:
            browser.close()
    result["browser_errors"]=errors
    assess_preview(result)
    Path("public-matchup-preview-browser.json").write_text(json.dumps(result,indent=2)+"\n")
    print("PUBLIC_MATCHUP_PREVIEW",json.dumps(result))
    if result["status"]!="READY":
        raise SystemExit("Public matchup research preview not verified: "+", ".join(result["reasons"]))


if __name__=="__main__":verify()
