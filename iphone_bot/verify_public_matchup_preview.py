"""Read-only public-phone acceptance for current exact-line NBA research.

The five-destination homepage and the lazy classic renderer have separate
release identities. Research estimates stay explicitly uncertified; missing
eligible research is reported as blocked, never substituted with sample data.
"""
import json
import os
import re
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urljoin

from iphone_bot.publish_current_nba_comparisons import current_state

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
        "CURRENT_PUBLISHED_SOURCE":result.get("currentSourceVerified") is True,
        "NO_BROWSER_ERRORS":not result.get("browser_errors"),
    }
    capture=result.get("captureState") or {}
    waiting=(capture.get("status") in ("WAITING_FOR_CAPTURE","NO_UPCOMING_GAMES")
        and capture.get("eligible_quotes")==0 and capture.get("missing_due_games")==[]
        and isinstance(capture.get("upcoming_games"),list)
        and all(g.get("capture_due") is False for g in capture["upcoming_games"])
        and result.get("matchupPreviewRows")==0 and result.get("visiblePreviewCards")==0)
    if waiting:
        result["checks"]=checks
        result["reasons"]=[name for name,passed in checks.items() if not passed]
        result["status"]=capture["status"] if all(checks.values()) else "BLOCKED"
        result["preview_verified"]=False
        result["scope"]="Current exact-line previews await eligible pregame quotes; this is not ready-for-picks or whole-site coverage approval."
        return result
    checks.update({
        "RESEARCH_PREVIEWS_AVAILABLE":result.get("matchupPreviewRows",0)>=1,
        "ELIGIBLE_UPCOMING_PREVIEW_RENDERED":result.get("visiblePreviewCards",0)>=1 and result.get("selectedCardVisible") is True,
        "NO_REDUNDANT_MODEL_LABEL":result.get("noRedundantCardLabel") is True and result.get("noRedundantDetailLabel") is True,
        "UNCERTAINTY_EXPLAINED":result.get("detailExplainsUncertainty") is True,
        "RESEARCH_NOT_CERTIFIED":result.get("noCertifiedHitChance") is True and result.get("cardEstimateUncalibrated") is True,
        "FROZEN_VALUES_UNCHANGED":result.get("frozenValuesUnchanged") is True,
    })
    result["checks"]=checks
    result["reasons"]=[name for name,passed in checks.items() if not passed]
    result["status"]="READY" if all(checks.values()) else "BLOCKED"
    result["preview_verified"]=result["status"]=="READY"
    result["scope"]="Upcoming current exact-line model comparisons; not whole-site line coverage or certified hit probability."
    return result


def observe_page(host):
    from scripts.simple_app_contract import assert_simple_shell,open_live_frame,open_view
    host.locator("#simple-app").wait_for(timeout=45000)
    assert_simple_shell(host)
    result={"wrapperVerified":True,"shellRelease":host.locator('meta[name="dames-release"]').get_attribute("content")}
    frame=open_live_frame(host)
    frame.wait_for_function("() => typeof state !== 'undefined' && !!state.updated && !state.loading",timeout=60000)
    result["release"]=frame.locator('meta[name="dames-release"]').get_attribute("content")
    host.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
    open_view(host,"today")
    host.wait_for_function("""() => window.DS5DashboardSource?.()?.league==='NBA' &&
      window.DS5DashboardSource?.()?.status!=='loading' && window.DS5MarketCacheSnapshot?.()?.NBA &&
      window.DS5ModelCards?.rosterStatus?.()==='ready' && window.DamesToday?.buildSlate""",timeout=60000)
    board_response=host.request.get(urljoin(URL,"../nba_odds_github_board.json"))
    schedule_response=host.request.get(urljoin(URL,"../nba_schedule.json"))
    if board_response.status!=200 or schedule_response.status!=200:
        raise ValueError("Current published quote board/schedule unavailable")
    result["captureState"]=current_state(board_response.json(),schedule_response.json(),datetime.now(timezone.utc))
    result["currentSourceVerified"]=True
    result.update(host.evaluate("""() => {
      const source=DS5DashboardSource(),now=Date.now(),market=DS5MarketCacheSnapshot(),today=DamesToday.etDay(now);
      const days=[today,DamesToday.nextDay(today)];
      const rows=days.flatMap(day=>DamesToday.buildSlate(source,now,{day,market,
        archive:DS5ModelOnlySnapshot?.(),collect:DS5GameLines.collect,
        modelOnlyMatches:DS5CurrentSlate.modelOnlyMatches,modelCards:DS5ModelCards,
        officialOut:(p,g,t)=>DS5OfficialAvailability?.out(p,g,t)===true}).records);
      const previews=rows.filter(r=>r.kind==='quote'&&Number.isFinite(r.projection)&&Date.parse(r.game.start)>now);
      const picked=previews[0];
      const quote=picked?(market.NBA?.quotes||[]).find(q=>String(q.canonical_game_id)===String(picked.game.id)&&
        q.player===picked.player&&q.line===picked.line&&q.captured_at===picked.capturedAt&&
        q.model_attachment?.stat===picked.stat):null;
      return {nbaRows:rows.length,matchupPreviewRows:previews.length,upcomingCards:rows.length,
        visiblePreviewCards:0,firstPlayer:picked?.player||null,firstMarket:picked?.stat||null,
        firstGame:picked?String(picked.game.id):null,firstDay:picked?DamesToday.etDay(Date.parse(picked.game.start)):null,
        firstCapture:picked?.capturedAt||null,
        firstRate:picked?.estimate??null,intactOriginalLine:picked?.line??null,
        intactOriginalProjection:picked?.projection??null,originalQuoteJson:quote?JSON.stringify(quote):null,
        noCertifiedHitChance:quote?.model_attachment?.calibrated===false&&
          quote?.model_attachment?.research_only===true&&quote?.model_attachment?.eligible_for_top_picks===false};
    }"""))
    if result["matchupPreviewRows"]>0:
        host.locator("#app-day").select_option(result["firstDay"])
        host.locator("#app-prop-search").fill(result["firstPlayer"])
        filters=host.locator("#app-today .simple-filter-panel")
        if not filters.evaluate("element => element.open"):
            filters.locator(":scope > summary").click()
        host.locator("#app-game-filter").select_option(result["firstGame"])
        host.locator("#app-stat-filter").select_option(result["firstMarket"])
        filters.get_by_role("button",name="Done",exact=True).click()
        card=host.locator('#app-props-list .simple-player-card[data-player='+json.dumps(result["firstPlayer"])+
            '][data-game-id='+json.dumps(result["firstGame"])+']')
        result["renderedCardCount"]=host.locator("#app-props-list .simple-player-card").count()
        result["selectedCardVisible"]=card.count()==1 and card.is_visible()
        if result["selectedCardVisible"]:
            result["visiblePreviewCards"]=1
            result["renderedCardExcerpt"]=card.inner_text()[:400]
            result["noRedundantCardLabel"]="Matchup model" not in card.inner_text()
            estimate=card.locator('.ds5-nfl-market-tile[data-stat='+json.dumps(result["firstMarket"])+'] .ds5-nfl-hit-estimate')
            label,value=estimate.locator("span").inner_text(),estimate.locator("strong").inner_text()
            note=(estimate.get_attribute("title") or "").lower()
            result["cardEstimateUncalibrated"]=(label=="Model estimate" and "uncalibrated" in note
                or label=="Hit estimate" and value in ("Not calibrated","Unavailable","No lean"))
            card.get_by_text("Source details",exact=True).click()
            detail=card.locator(".simple-card-details")
            detail_text=detail.inner_text().lower()
            result["noRedundantDetailLabel"]="matchup model" not in detail_text
            result["detailExplainsUncertainty"]=("uncalibrated" in detail_text
                or "no compatible pregame probability reference" in detail_text)
            selected=host.evaluate("""p => {
              const quote=(DS5MarketCacheSnapshot().NBA?.quotes||[]).find(q=>
                String(q.canonical_game_id)===p.firstGame&&q.player===p.firstPlayer&&
                q.line===p.intactOriginalLine&&q.captured_at===p.firstCapture&&q.model_attachment?.stat===p.firstMarket);
              const model=quote?DS5ModelCards.nba(quote):null;
              return {quote:quote?JSON.stringify(quote):null,projection:model?.projection??null};
            }""",result)
            result["frozenValuesUnchanged"]=(selected["quote"]==result["originalQuoteJson"]
                and selected["projection"]==result["intactOriginalProjection"])
    result.pop("originalQuoteJson",None)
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
    if result["status"] not in ("READY","WAITING_FOR_CAPTURE","NO_UPCOMING_GAMES"):
        raise SystemExit("Public matchup research preview not verified: "+", ".join(result["reasons"]))


if __name__=="__main__":verify()
