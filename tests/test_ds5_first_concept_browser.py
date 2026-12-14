"""Browser smoke test for the FIRST DS5 Sports Media concept.
Only local published snapshots are used; third-party live score/photo calls are disabled.
Tests functional navigations and valid empty-data handling, not mocked predictions.
"""
import contextlib
import copy
import csv
import io
import json
import re
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright, expect

def verify_nba_lab_comparison(browser, viewport, url):
    page = browser.new_page(viewport=viewport)
    snapshot = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    base = url.split("/dames-picks/")[0] + "/"
    def route(r):
        if r.request.url.startswith(base):
            r.continue_()
        else:
            r.abort()
    try:
        page.route("**/*", route)
        # Two unchanged rows copied from published odds-board commit
        # 64dd2d7aa22: the joined Zion AST receipt and quote-only Jalen PTS.
        page.route("**/nba_odds_github_board.json",lambda r:r.fulfill(json=snapshot))
        page.route("**/verified_nba_roster_departures.json",lambda r:r.fulfill(
            json={"status":"OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED","roster_departures":[]}))
        page.route("**/api/v1/odds/board?*", lambda r:r.fulfill(
            json={"status":"no_recent_standard_lines","quotes":[]}))
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.fixtureLabClock=Date.parse('2026-12-14T01:42:00Z');
            Date.now=()=>window.fixtureLabClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.wait_for_function("""() => window.DS5DashboardSource?.().formPlayers
            .some(p=>p.player==='Zion Williamson')""",timeout=45000)
        page.locator(".ds5-side-nav").get_by_role("button",name="Prediction Lab",exact=True).click()
        search=page.locator("#ds5-research-landing #mobile-player-search")
        submit=page.locator("#ds5-research-landing").get_by_role("button",name="Search",exact=True)
        search.fill("Zion Williamson")
        submit.click()
        lab=page.locator("#lab")
        expect(lab).to_be_visible()
        lab.locator("#stat").select_option("AST")
        expect(lab.locator("#prop-line")).to_contain_text("3.5")
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        expect(lab.locator(".metricbox").filter(has_text="Model estimate").locator("b")).to_have_text("57%")
        expect(lab.locator("#prop-line")).to_contain_text("Over")
        expect(lab.locator("#prop-line")).to_contain_text("Saved standard line")
        expect(lab.locator("#prop-line")).to_contain_text("NOP @ SAC")
        compare=page.get_by_role("button",name="Compare lines",exact=True)
        compare.click()
        answer=page.locator("#aianswer")
        expect(answer).to_contain_text("PrizePicks standard AST line 3.5, pregame frozen projection 4.0")
        expect(answer).to_contain_text("Over model estimate 57%")
        expect(answer).to_contain_text("Uncalibrated model estimate")
        search.fill("Jalen Green")
        submit.click()
        lab.locator("#stat").select_option("PTS")
        compare.click()
        expect(lab.locator("#model-proj")).to_have_text("—")
        expect(answer).to_contain_text("No exact captured standard line to compare")
        search.fill("Zion Williamson")
        submit.click()
        lab.locator("#stat").select_option("AST")
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        page.evaluate("""() => {
            window.fixtureLabClock=Date.parse('2026-12-14T02:00:00Z');
            document.dispatchEvent(new Event('ds5:market-cache-updated'));
        }""")
        compare.click()
        expect(lab.locator("#model-proj")).to_have_text("4.0")
        expect(lab.locator("#prop-line")).to_contain_text("Archived standard line")
        expect(lab.locator("#prop-line")).to_contain_text("NOP @ SAC")
        expect(lab.locator(".metricbox").filter(has_text="Model estimate").locator("b")).to_have_text("57%")
        expect(answer).to_contain_text("Over model estimate 57%")
        assert page.locator("#ds5-top-cards article").count()==0
    finally:
        page.close()

def verify_public_prediction_lab(browser, viewport, url, name):
    page = browser.new_page(viewport=viewport)
    try:
        page.add_init_script("window.DAMES_DISABLE_DIRECT_SCORES=true;window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        expect(page.locator('script[src*="lab-comparisons=20261214"]')).to_have_count(1)
        page.wait_for_function("""() => window.DS5DashboardSource?.().formPlayers
            .some(p=>p.player==='Zion Williamson')""",timeout=45000)
        page.locator(".ds5-side-nav").get_by_role("button",name="Prediction Lab",exact=True).click()
        lookup=page.locator("#ds5-research-landing")
        lookup.locator("#mobile-player-search").fill("Zion Williamson")
        lookup.get_by_role("button",name="Search",exact=True).click()
        lab=page.locator("#lab")
        expect(lab).to_be_visible()
        lab.locator("#stat").select_option("AST")
        page.get_by_role("button",name="Compare lines",exact=True).click()
        answer=page.locator("#aianswer")
        result=answer.inner_text()
        assert result.startswith(("PrizePicks standard AST line","Standard AST line","No exact captured standard line")),result
        if result.startswith("PrizePicks standard"):
            assert ("Research comparison only; no calibrated hit estimate" in result
                    or "Current line availability is unverified" in result),result
        print(f"PASS public {name}: Prediction Lab / Zion Williamson / Assists: {result}",flush=True)
    finally:
        page.close()

def verify_saved_nfl_detail(browser, viewport, url, standalone=False):
    """Exact published V3 future fixture, then isolated malformed/legacy variants."""
    page=browser.new_page(viewport=viewport)
    fixture=json.loads((ROOT/"tests/fixtures/ds5_detail_nfl_v3_20261214.json").read_text())
    row=copy.deepcopy(fixture["row"])
    current={"row":row}
    origin=url.split("/dames-picks/")[0]+"/"
    def router(route):
        from urllib.parse import urlsplit
        path=urlsplit(route.request.url).path
        if path.endswith("/nfl/data/schedule_2026.json"):
            route.fulfill(json={"season":2026,"games":[fixture["game"]]})
        elif path.endswith("/nfl/data/latest_2026.json"):
            route.fulfill(json={"season":2026,"rows":1,"captured_at":row["captured_at"],"files":["latest_2026_00.csv"]})
        elif path.endswith("/nfl/data/latest_2026_00.csv"):
            output=io.StringIO();writer=csv.DictWriter(output,fieldnames=list(current["row"]))
            writer.writeheader();writer.writerow(current["row"])
            route.fulfill(body=output.getvalue(),content_type="text/csv")
        elif path.endswith("/nfl/data/active_frozen_2026.json"):
            route.fulfill(json={"scope":"EXACT_ARCHIVED_PREGAME_ROWS","records":[]})
        elif route.request.url.startswith(origin):route.continue_()
        else:route.abort()
    try:
        page.route("**/*",router)
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.fixtureDetailClock=Date.parse('2026-12-14T02:20:00Z');
            Date.now=()=>window.fixtureDetailClock;""")
        page.goto(url,wait_until="domcontentloaded",timeout=60000)
        page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True).click()
        page.wait_for_function("""() => window.DS5DashboardSource?.().league==='NFL' &&
            window.DS5DashboardSource().status==='complete' && window.DS5DashboardSource().picks.length===1""",timeout=45000)
        if standalone:
            page.locator("#search").fill(row["player"])
            page.locator("#search").press("Enter")
        else:
            page.locator(".ds5-side-nav").get_by_role("button",name="Prediction Lab",exact=True).click()
            search=page.locator("#ds5-research-landing #mobile-player-search")
            search.fill(row["player"])
            page.locator("#ds5-research-landing").get_by_role("button",name="Search",exact=True).click()
        page.locator("#stat").select_option("Pass Completions")
        lab=page.locator("#lab")
        expect(lab.locator("#model-proj")).to_have_text("20.7")
        expect(lab.locator("#prop-line")).to_contain_text("Over 20.0")
        expect(lab.locator("#prop-line")).to_contain_text("Saved standard line")
        expect(lab.locator("#prop-line")).to_contain_text("PIT @ JAX")
        estimate=lab.locator(".metricbox").filter(has_text="Model estimate").locator("b")
        expect(estimate).to_have_text("46%")
        expect(estimate).to_have_attribute("title",re.compile("Uncalibrated.*6.6% push chance is separate"))
        expect(page.locator('[aria-label="Prop hit estimate"] h2')).to_have_text("Model estimate")
        expect(page.locator(".bulletnotes")).to_contain_text("9:09 PM ET")
        expect(page.locator(".bulletnotes")).to_contain_text("Current line availability is unverified")
        page.get_by_role("button",name="Compare lines",exact=True).click()
        expect(page.locator("#aianswer")).to_contain_text("Over model estimate 46%")
        expect(page.locator("#aianswer")).to_contain_text(row["captured_at"])
        assert page.evaluate("window.DS5DashboardSource().selectedPick.direction")=="LESS"
        assert page.evaluate("window.DamesPickPolicy.decision(window.DS5DashboardSource().selectedPick).status")=="pass"
        # The descriptive past-game clears follow the displayed Over side;
        # the original frozen Less direction remains untouched.
        page.evaluate("""() => {
            const p=window.DS5DashboardSource().picks[0];
            p.logs=[{date:'2026-11-20',actual:25},{date:'2026-11-27',actual:24},{date:'2026-12-04',actual:10}];
            document.querySelector('#stat').dispatchEvent(new Event('change'));
        }""")
        expect(page.locator("#splits tbody")).to_contain_text("2/3 past games")
        if not standalone:
            assert page.locator("#ds5-top-cards article").count()==0
            assert page.evaluate("document.documentElement.scrollWidth")<=viewport["width"]+1
        # Inspecting a saved quote does not renew it when it ages or tips off.
        for stamp,label in [("2026-12-14T04:20:00Z","Saved"),("2026-12-15T01:20:00Z","Archived")]:
            page.evaluate("""({stamp,row}) => {
                window.fixtureDetailClock=Date.parse(stamp);
                window.DS5DashboardSource().selectPlayer(row.player,row.stat,row.player_id,row.team);
            }""",{"stamp":stamp,"row":row})
            expect(estimate).to_have_text("46%")
            expect(lab.locator("#prop-line")).to_contain_text(label+" standard line")
            expect(lab.locator("#prop-line")).to_contain_text("PIT @ JAX")
        for variant in ("invalid_v3","legacy_v1"):
            changed=copy.deepcopy(row);evidence=json.loads(changed["matchup_evidence"])
            changed["projection_id"]="detail-test-"+variant
            if variant=="invalid_v3":evidence["predictive_distribution"]["calibration_before"]=[2027,1]
            else:
                evidence.update(schema="NFL_OPPONENT_FEATURES_V1",method="NFL_MATCHUP_RESIDUAL_V1")
                evidence.pop("predictive_distribution")
            changed["matchup_evidence"]=json.dumps(evidence);current["row"]=changed
            page.evaluate("""() => {
                window.fixtureDetailClock=Date.parse('2026-12-14T02:20:00Z');
                document.dispatchEvent(new Event('ds5:recheck-published-lines'));
            }""")
            page.wait_for_function("""tag => window.DS5DashboardSource().status==='complete' &&
                window.DS5DashboardSource().selectedPick?.modelId===tag &&
                window.DS5DashboardSource().selectedPick?.matchupPreview===null""",
                arg=changed["projection_id"],timeout=45000)
            expect(lab.locator("#model-proj")).to_have_text("20.7")
            expect(lab.locator(".metricbox").filter(has_text="Hit estimate").locator("b")).to_have_text("—")
    finally:
        page.close()

def verify_live_market_cards(browser, viewport, url, production):
    page = browser.new_page(viewport=viewport, device_scale_factor=1)
    try:
        page.add_init_script("""window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;
            window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.ds5TestNow=Date.parse('2026-12-13T21:42:00Z');
            Date.now=()=>window.ds5TestNow;""")
        if not production:
            origin = url.split("/dames-picks/")[0] + "/"
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin) else route.abort())
        # Actual authorized 28-row DET–IND standard quote fixture, frozen in
        # repository receipt ff6d246d18b8a025e5eea4a5898894ef064a8e21.
        rows = [
        ("Pascal Siakam", "player_points", 21),
        ("Isaiah Joe", "player_points", 17.5),
        ("Daniss Jenkins", "player_points", 15.5),
        ("Duncan Robinson", "player_points", 14.5),
        ("John Collins", "player_points", 13.5),
        ("Aaron Nesmith", "player_points", 12.5),
        ("Andrew Nembhard", "player_points", 12.5),
        ("Kelly Oubre Jr.", "player_points", 12.5),
        ("Ivica Zubac", "player_points", 11.5),
        ("Ausar Thompson", "player_points", 11),
        ("Kevin Huerter", "player_points", 9.5),
        ("T.J. McConnell", "player_points", 8.5),
        ("Tolu Smith", "player_points", 7.5),
        ("Ron Holland", "player_points", 6.5),
        ("Ausar Thompson", "player_rebounds", 8),
        ("Pascal Siakam", "player_rebounds", 6),
        ("Kelly Oubre Jr.", "player_rebounds", 4.5),
        ("Kevin Huerter", "player_rebounds", 3.5),
        ("Isaiah Joe", "player_rebounds", 3.5),
        ("Ron Holland", "player_rebounds", 3.5),
        ("Duncan Robinson", "player_rebounds", 2.5),
        ("Ivica Zubac", "player_rebounds", 11),
        ("Tolu Smith", "player_rebounds", 6),
        ("Aaron Nesmith", "player_rebounds", 4),
        ("Andrew Nembhard", "player_assists", 6.5),
        ("Daniss Jenkins", "player_assists", 4.5),
        ("Pascal Siakam", "player_assists", 3),
        ("Ausar Thompson", "player_assists", 6),
        ]
        quotes = [dict(league="NBA", event_id="da1f721bc9aa6db90dd73d1f7796417b",
                       canonical_game_id="401910100", matchup="Detroit Pistons @ Indiana Pacers",
                       event_start="2026-12-13T22:00:00+00:00", observed_at="2026-12-13T21:33:51+00:00",
                       captured_at="2026-12-13T21:34:48+00:00", bookmaker="prizepicks",
                       market_key=market, player=player, line=line, source="the_odds_api",
                       is_standard=True, player_identity_verified=False,
                       model_projection=None, hit_estimate=None, grade=None) for player, market, line in rows]
        page.route("**/nba_odds_github_board.json", lambda route: route.fulfill(
            json={"schema": 1, "source": "the_odds_api", "quotes": quotes}))
        page.route("**/api/v1/odds/board?*", lambda route: route.fulfill(
            json={"status": "no_recent_standard_lines", "quotes": []}))
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if production:
            # Push/dispatch runs can start before the controlled Pages rollout.
            # Check the actual branded homepage before exercising the new module;
            # PR jobs verify the candidate from their local server, not production.
            token = 'script[src*="layout=player-cards-20261213"]'
            for attempt in range(15):
                if page.locator(token).count():
                    break
                time.sleep(6)
                page.reload(wait_until="domcontentloaded", timeout=20000)
            else:
                raise AssertionError("Public NBA Live Market Lines card assets did not deploy")
        market = page.locator("#ds5-odds-market")
        expect(market.get_by_role("heading", name="Detroit Pistons @ Indiana Pacers")).to_be_visible()
        expect(market.locator(".ds5-nba-live-player")).to_have_count(14)
        expect(market.locator(".ds5-nfl-market-tile")).to_have_count(28)
        expect(market.locator(".ds5-nfl-hit-estimate strong").first).to_have_text("Unavailable")
        expect(market.get_by_text("Projection", exact=True).first).to_be_visible()
        assert all(t == "Quote only" for t in market.locator(".ds5-nfl-lean").all_text_contents())
        assert page.locator("#ds5-top-five .ds5-nba-live-player").count() == 0
        assert market.locator(".ds5-nba-live-player").first.bounding_box()["width"] <= viewport["width"]
        if not production:
            # Synthetic frozen model evidence exercises the rendered contract;
            # it never enters repository/provider data or validated pick lists.
            q = quotes[0]
            q["model_attachment"] = dict(
                schema="NBA_EXACT_LINE_MODEL_COMPARISON_V1", calibrated=False, research_only=True,
                eligible_for_top_picks=False, kind="FROZEN_PRETIP_COMPARISON", attached_at=q["captured_at"],
                forecast_captured_at="2026-12-13T20:50:00Z", quote_captured_at=q["captured_at"],
                quote_observed_at=q["observed_at"], event_id=q["event_id"], canonical_game_id=q["canonical_game_id"],
                event_start=q["event_start"], forecast_start=q["event_start"], matchup=q["matchup"],
                forecast_game=q["matchup"], player=q["player"], forecast_player=q["player"], player_id="1627783",
                team="IND", away_team="DET", home_team="IND", market_key=q["market_key"], stat="PTS",
                line=q["line"], projection=19, model_reference="b"*64, error_reference_id="c"*64,
                identity_method="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT",
                availability={"status":"not_listed","observed_at":"2026-12-13T20:45:00Z"},
                probability=dict(method="CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED",
                    calibrated=False, reference_id="c"*64, model_reference="b"*64, reference_sha256="d"*64,
                    reference_generated_at="2026-12-13T20:50:00Z", calibration_train_before="2026-12-01",
                    calibration_from="2026-12-01", calibration_through="2026-12-10", training_cutoff="2026-12-13",
                    support="nonnegative_integer", rounding="nearest_integer_half_up", sample_size=1000,
                    counts={"more":300,"less":600,"push":100},more=.3,less=.6,push=.1))
            market.get_by_role("button", name="Recheck published lines").click()
            modeled = market.locator(".ds5-nba-live-player").filter(has_text="Pascal Siakam").locator(".ds5-nfl-market-tile").filter(
                has=page.get_by_role("heading",name="Points",exact=True))
            expect(modeled.locator("dd")).to_have_text(["21", "19.0"])
            expect(modeled.locator(".ds5-nfl-lean")).to_have_text("Under")
            expect(modeled.locator(".ds5-nfl-hit-estimate span")).to_have_text("Model estimate")
            expect(modeled.locator(".ds5-nfl-hit-estimate strong")).to_have_text("60%")
            expect(modeled.locator(".ds5-nfl-hit-estimate")).to_have_attribute("title", re.compile("Uncalibrated.*10.0% push"))
            receipt = page.evaluate("""async () => {
                const now=Date.now(), start=new Date(now+300000).toISOString();
                const e={id:'401910100',date:start,status:{type:{state:'pre',name:'STATUS_SCHEDULED'}},
                  competitions:[{competitors:[
                    {homeAway:'away',team:{id:'6',abbreviation:'DET',displayName:'Detroit Pistons'}},
                    {homeAway:'home',team:{id:'11',abbreviation:'IND',displayName:'Indiana Pacers'}}],
                    odds:[{provider:{id:'100',name:'DraftKings'},homeTeamOdds:{team:{id:'11'},moneyLine:-160},
                      awayTeamOdds:{team:{id:'6'},moneyLine:135},overUnder:231.5,details:'IND -3.5',spread:-3.5}]}]};
                const l=window.DamesPicksLive;
                const n=await l.fetchNFL({games:[{game_id:'fixture',kickoff_utc:start,away:'DET',home:'IND'}]},
                    {now,fetch:async()=>({ok:true,json:async()=>({events:[e]})})});
                const bad=structuredClone(e);bad.competitions[0].odds[0].awayTeamOdds.team.id='99';
                const book=l.pregameMoneyline(e,now);
                const refused=l.pregameMoneyline(bad,now)===null&&l.pregameMoneyline(e,now+300000)===null;
                const game={id:'401910100',start:'2026-12-13T22:00:00+00:00',state:'scheduled',
                  away_name:'Detroit Pistons',home_name:'Indiana Pacers',away_code:'DET',home_code:'IND',
                  moneyline:{...book,start:'2026-12-13T22:00:00+00:00'}};
                window.DS5DashboardSource=()=>({league:'NBA',games:[game],picks:[]});
                document.dispatchEvent(new CustomEvent('ds5:open-game-lines',{detail:{league:'NBA',gameId:game.id}}));
                return {book,refused,nfl:n?.scoreboard?.[0]?.moneyline?.away,
                        score:n?.scoreboard?.[0]?.away_score};
            }""")
            assert receipt["book"]["spread"] == {"home":-3.5,"away":3.5}
            assert receipt["refused"] and receipt["nfl"] == "+135" and receipt["score"] is None
            detail=page.locator("#ds5-game-lines")
            expect(detail).to_be_visible()
            expect(detail.get_by_role("heading",name="Pregame team markets")).to_be_visible()
            expect(detail).to_contain_text("231.5")
            expect(detail).to_contain_text("+3.5")
            expect(detail).to_contain_text("-160")
            same=detail.locator(".ds5-projection-player").filter(has_text="Pascal Siakam").locator(".ds5-nfl-market-tile").filter(
                has=page.get_by_role("heading",name="Points",exact=True))
            expect(same.locator("dd")).to_have_text(["21","19.0"])
            expect(same.locator(".ds5-nfl-hit-estimate strong")).to_have_text("60%")
            expect(detail).to_contain_text("Model saved Dec 13")
            detail.get_by_role("button",name="Close",exact=True).click()
            assert page.locator("#ds5-top-five .ds5-nba-live-player").count()==0
        page.evaluate("window.ds5TestNow=Date.parse('2026-12-13T22:00:00Z')")
        market.get_by_role("button", name="Recheck published lines").click()
        expect(market.locator(".ds5-nba-live-player")).to_have_count(0)
        expect(market.get_by_role("status")).to_contain_text("No recent source-verified standard NBA lines")
    finally:
        page.close()

def verify_live_first_fixture(browser, viewport, url):
    # Use the real dashboard entry with a fixed slate and independent score
    # receipt. Provider routes are blocked; no odds or data collection runs.
    page = browser.new_page(viewport=viewport)
    now = "2026-12-13T21:00:00Z"
    def game(game_id, time, away, home, away_name, home_name):
        return dict(id=game_id,start=f"2026-12-13T{time}:00Z",away=away_name,home=home_name,
                    away_abbreviation=away,home_abbreviation=home,game=f"{away_name} @ {home_name}")
    final = game("101","18:00","PHX","UTA","Phoenix Suns","Utah Jazz")
    awaiting = game("102","18:15","DEN","POR","Denver Nuggets","Portland Trail Blazers")
    first_live = game("103","20:00","BOS","BKN","Boston Celtics","Brooklyn Nets")
    second_live = game("104","20:30","HOU","CHI","Houston Rockets","Chicago Bulls")
    later = game("105","23:00","DET","IND","Detroit Pistons","Indiana Pacers")
    unknown = game("106","19:50","LAL","LAC","Los Angeles Lakers","LA Clippers")
    routes = {
        "/nba_schedule.json": {"games":[later,second_live,unknown,final,first_live,awaiting]},
        "/nba_scoreboard_independent.json": {"is_live_score_source":True,"generated_at":now,
            "games":[dict(id=g["id"],game=g["game"],game_state=state,away_score=88,home_score=92)
                     for g,state in [(final,"post"),(first_live,"in"),(second_live,"in")]]
                    + [{"id":unknown["id"],"game":"Wrong matchup","game_state":"in","away_score":88,"home_score":92}]},
        "/current_form.json":{"players":[]},
    }
    origin = url.split("/dames-picks/")[0] + "/"
    def router(route):
        from urllib.parse import urlsplit
        path = urlsplit(route.request.url).path
        if path in routes:
            route.fulfill(json=routes[path])
        elif route.request.url.startswith(origin):
            route.continue_()
        else:
            route.abort()
    try:
        page.route("**/*", router)
        page.add_init_script(f"""window.DAMES_DISABLE_DIRECT_SCORES=true;
            window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.fixtureScoreClock=Date.parse('{now}');
            Date.now=()=>window.fixtureScoreClock;""")
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        cards = page.locator("#sports .game[data-ds5-league=NBA]")
        expect(cards).to_have_count(6)
        expect(cards.first.locator(".status").first).to_have_text("LIVE · verified")
        def order():
            return cards.evaluate_all("(nodes)=>nodes.map(n=>n.dataset.ds5GameId)")
        assert order()==["103","104","102","106","105","101"]
        expect(cards.nth(2).locator(".status").first).to_have_text("Awaiting score")
        expect(cards.nth(3).locator(".status").first).to_have_text("Awaiting score")
        expect(cards.last.locator(".status").first).to_have_text("Final · verified")
        assert page.locator("#sports").evaluate("(el)=>el.scrollLeft")==0
        cards.first.click()
        drawer = page.locator("#ds5-game-lines")
        expect(drawer.locator("h2")).to_have_text("Boston Celtics at Brooklyn Nets")
        drawer.get_by_role("button",name="Close",exact=True).click()
        rail = page.locator("#sports")
        if viewport["width"] == 390:
            before = rail.evaluate("(el)=>{el.scrollLeft=el.scrollWidth;return el.scrollLeft;}")
            assert before>0
            page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
            assert order()==["103","104","102","106","105","101"]
            assert rail.evaluate("(el)=>el.scrollLeft")==before
        # A newer score for one game cannot restamp another observed earlier.
        seen = page.evaluate("""() => {
            const now=Date.now(), iso=n=>new Date(n).toISOString();
            const one={game:'first',id:'103',game_state:'in',away_score:88,home_score:92};
            const two={...one,game:'second',id:'104'};
            const board=(when,games)=>({is_live_score_source:true,generated_at:iso(when),games});
            const helper=window.DamesPicksLive;
            const merged=helper.mergeScores(board(now-19*60000,[one]),board(now,[two]),now);
            const refreshed=helper.mergeScores(merged,board(now+2*60000,[two]),now+2*60000);
            return [merged.games.find(g=>g.id==='103')?.observed_at===iso(now-19*60000),
                refreshed.games.map(g=>g.id)];
        }""")
        assert seen == [True, ["104"]]
        # An old receipt must stop moving its games ahead of the slate.
        page.evaluate("window.fixtureScoreClock+=21*60000")
        page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True).click()
        assert order()==["101","102","106","103","104","105"]
        expect(page.locator("#sports .game .status",has_text="LIVE · verified")).to_have_count(0)
    finally:
        page.close()

def verify_public_game_cards(page, league, name):
    # This check uses the published slate and normal browser ESPN adapter,
    # never the separate injected quote/clock fixture above.
    expect(page.locator("#games-btn")).to_have_text(f"All {league} Games")
    games = page.locator(f'#sports .game[data-ds5-league="{league}"]')
    expect(games.first).to_be_visible(timeout=45000)
    assert games.first.locator(".team").count() == 2
    statuses = games.evaluate_all("(cards)=>cards.map(n=>n.querySelector('.status')?.textContent)")
    ranks = [0 if x=="LIVE · verified" else 2 if x=="Final · verified" else 1 for x in statuses]
    assert ranks==sorted(ranks), statuses
    scoped = games.filter(has=page.locator(".status", has_text=re.compile(r"\bET$"))).first
    upcoming = scoped.count() > 0
    chosen = scoped if upcoming else games.first
    teams = chosen.locator(".teamtxt").all_text_contents()
    preliminary = chosen.locator("small.status")
    if upcoming:
        expect(preliminary).to_be_visible()
        market = preliminary.inner_text()
        if market != "Pregame odds unavailable":
            expect(preliminary).to_have_attribute("title", "DraftKings via ESPN")
            assert re.search(r"\bML\b|Spread [-+]|Total \d", market), market
    chosen.click()
    detail = page.locator("#ds5-game-lines")
    expect(detail).to_be_visible()
    headline = detail.locator("h2").inner_text()
    assert " at " in headline, (headline, teams)
    if upcoming and not detail.get_by_role("heading", name=re.compile(r"Team moneyline|Pregame team markets")).count():
        expect(detail).to_contain_text("No current verified team odds")
    detail.get_by_role("button", name="Close", exact=True).click()
    print(f"PASS public {name}: {league} score cards and game drawer on the real slate ({headline}; pregame={upcoming})", flush=True)

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("DS5_SCREENSHOT_DIR", "/tmp/ds5-first-concept"))
OUT.mkdir(parents=True, exist_ok=True)
port = 18765
server = subprocess.Popen(
    [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT / "docs")],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL
)
try:
    url = os.environ.get("DS5_BASE_URL", f"http://127.0.0.1:{port}/dames-picks/")
    for _ in range(70):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(.2)
    else:
        raise AssertionError("Local Pages test server failed to start")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"],
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None)
        for name, viewport in [
            ("desktop", {"width": 1560, "height": 1000}),
            ("phone", {"width": 390, "height": 844})
        ]:
            production = bool(os.environ.get("DS5_BASE_URL"))
            if not production:
                verify_nba_lab_comparison(browser, viewport, url)
                print(f"PASS {name}: Lab preserves exact saved/archived Zion AST estimate and withholds quote-only rows", flush=True)
                verify_saved_nfl_detail(browser,viewport,url)
                print(f"PASS {name}: saved NFL V3 detail, exact displayed side/push, legacy rejection and unchanged pick gate",flush=True)
                if name=="desktop":
                    verify_saved_nfl_detail(browser,viewport,url.split('?',1)[0].rstrip('/')+'/concept-3-connected.html',standalone=True)
                    print("PASS standalone: shared saved NFL model evidence dependency",flush=True)
                verify_live_first_fixture(browser, viewport, url)
                print(f"PASS {name}: verified live game priority, past unverified tip, and exact game click", flush=True)
            if production:
                verify_public_prediction_lab(browser, viewport, url, name)
            if not production or os.environ.get("GITHUB_EVENT_NAME") != "pull_request":
                verify_live_market_cards(browser, viewport, url, production)
                print(f"PASS {name}: 28 verified NBA quote tiles in Live Market Lines; expire at tip", flush=True)
            if not production:
                journey = browser.new_page(viewport=viewport, device_scale_factor=1)
                journey.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;")
                local_root = f"http://127.0.0.1:{port}/"
                journey.route("**/*", lambda route: route.continue_() if route.request.url.startswith(local_root) else route.abort())
                journey.goto(url, wait_until="domcontentloaded", timeout=60000)
                sections = journey.get_by_role("navigation", name="Sections", exact=True)
                landing = journey.locator("#ds5-research-landing")
                expect(landing).to_be_hidden()
                sections.get_by_role("button", name="Prediction Lab", exact=True).click()
                expect(landing.get_by_role("heading", name="Prediction Lab")).to_be_visible()
                sections.get_by_role("button", name="Player Intelligence", exact=True).click()
                expect(landing.get_by_role("heading", name="Player Intelligence")).to_be_visible()
                expect(journey.locator("#intelligence")).to_be_hidden()
                player = landing.get_by_role("combobox", name="Find player")
                expect(journey.locator('#concept3-players option[value="Zion Williamson"]')).to_have_count(1, timeout=20000)
                player.fill("Zion Williamson")
                landing.get_by_role("button", name="Search", exact=True).click()
                expect(journey.locator("#intelligence h1")).to_contain_text("Zion Williamson")
                sections.get_by_role("button", name="Prediction Lab", exact=True).click()
                expect(landing.get_by_role("heading", name="Prediction Lab")).to_be_visible()
                expect(journey.locator("#lab #stat")).to_be_visible()
                sections.get_by_role("button", name="Dame's Picks", exact=True).click()
                expect(landing).to_be_hidden()
                expect(journey.locator("#unified-workspace")).to_be_hidden()
                expect(journey.locator(".ds5-titlebar")).to_be_visible()
                journey.wait_for_function("() => window.scrollY <= 2")
                journey.close()
                print(f"PASS {name}: native home, Player Intelligence search and Prediction Lab", flush=True)
            page = browser.new_page(viewport=viewport, device_scale_factor=1)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                "window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;"
                + ("" if production else "window.DAMES_DISABLE_DIRECT_SCORES=true;")
            )
            if not os.environ.get("DS5_BASE_URL"):
                local_root = f"http://127.0.0.1:{port}/"
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(local_root) else route.abort())
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector("body.ds5-first-concept .ds5-dashboard", timeout=15000)
            except Exception:
                print("DEBUG title:", page.title(), flush=True)
                print("DEBUG body class:", page.locator("body").get_attribute("class"), flush=True)
                print("DEBUG dashboard count:", page.locator(".ds5-dashboard").count(), flush=True)
                print("DEBUG scripts:", [x.get_attribute("src") for x in page.locator("script[src]").all()], flush=True)
                print("DEBUG page errors:", errors[:10], flush=True)
                page.screenshot(path=str(OUT / f"ds5-{name}-failed.png"), full_page=True)
                raise
            assert page.locator(".ds5-sidebar").count()==1, "missing DS5 sidebar"
            assert page.locator(".ds5-main .ds5-titlebar").is_visible(), "missing first-concept heading"
            assert page.locator(".ds5-player-feature .hero").count()==1, "missing connected player profile"
            assert page.locator(".ds5-matchup-feature #matchup").count()==1, "missing matching research panel"
            assert page.locator("#ds5-props-rows").count()==1, "missing actual line summary"
            assert page.locator("#ds5-live-info").count()==1, "missing real score summary"
            assert page.locator("#ds5-grade-rate").count()==1, "missing graded records summary"
            assert page.locator(".topbar .brandbolt").inner_text().replace("\n","").strip()=="DS5"
            assert page.locator("link[href*='ds5-v1.css']").count()==1
            assert page.locator(".ds5-sidebar").is_visible()
            if name=="phone":
                assert page.locator(".ds5-sidebar").bounding_box()["width"]<=viewport["width"], "sidebar overflows phone"
            if not os.environ.get("DS5_BASE_URL"):
                freshness = page.locator("#ds5-line-freshness")
                news = page.locator("#ds5-around-slate")
                assert not freshness.is_visible(), "line freshness diagnostics appeared in the default dashboard"
                for selector in (".connected-banner", ".connected-tools", ".topbar .searchbox", "#sports > .slate-label"):
                    expect(page.locator(selector)).to_be_hidden()
                expect(page.locator("#sports")).to_be_visible()
                expect(page.locator(".topbar .sport-nav button", has_text="NBA")).to_be_visible()
                expect(page.locator(".topbar .sport-nav button", has_text="NFL")).to_be_visible()
                print(f"PASS {name}: marked slate clutter hidden; scoreboard and sport switch remain", flush=True)
                expect(page.locator("#ds5-odds-market").get_by_role("link", name="Line History")).to_be_visible()
                assert news.is_visible() and news.get_by_text("Around the Slate", exact=True).count()==1
                assert news.evaluate("(el) => !!el.closest('.ds5-sidebar')")== (name=="desktop")
                if name=="phone":
                    assert news.evaluate("(el) => el.previousElementSibling.id")=="ds5-top-five"
                    assert news.bounding_box()["width"]<=viewport["width"], "news rail overflows phone"
            if not os.environ.get("DS5_BASE_URL"):
                button = page.get_by_role("button", name="One pick per player", exact=True)
                expect(button).to_have_attribute("aria-pressed", "false")
                assert button.bounding_box()["width"] <= viewport["width"]
                assert button.bounding_box()["height"] >= 44
                page.evaluate("""() => {
                  const start='2026-12-12T22:00:00Z';
                  const make=(playerId,player,stat,rate,overrides={})=>({
                    playerId,player,stat,rate,sport:'NBA',source:'PrizePicks',marketTier:'standard',line:5.5,
                    projection:7,direction:'MORE',start,captured:'2026-12-12T14:55:00Z',
                    quoteObservedAt:'2026-12-12T14:51:00Z',team:'BOS',opponent:'NYK',...overrides});
                  Date.now=()=>Date.parse('2026-12-12T15:00:00Z');
                  window.DS5OfficialAvailability={out:()=>false};
                  const data={
                    league:'NBA',status:'complete',matchEvent:()=>true,formPlayers:[],
                    games:[{id:'fixture',start,state:'scheduled',away:'NYK',home:'BOS',away_code:'NYK',home_code:'BOS'}],
                    picks:[make('1','Same Name','AST',.80),make('1','Same Name','PTS',.79),
                     make('2','Same Name','REB',.78),make('3','Third','PTS',.77),
                     make('1','Same Name','PRA',.95,{pass:true}),
                     make('1','Same Name','FG3',.99,{quoteObservedAt:'2026-12-12T12:00:00Z'})]
                  };
                  window.DS5DashboardSource=()=>data;
                  window.DamesPicksModel.hitEstimate=p=>({calibrated:true,opponentAwareVerified:true,rate:p.rate});
                  window.DamesPickPolicy.decision=p=>p.pass?{status:'pass',reason:'Fixture pass'}:{status:'lean'};
                  window.DS5ConceptOne.refresh();
                }""")
                cards = page.locator("#ds5-top-cards article")
                expect(cards).to_have_count(4)
                expect(cards.nth(1).get_by_role("heading", name="Same Name")).to_be_visible()
                expect(cards.nth(1).locator("h5")).to_have_text("Points")
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                expect(cards).to_have_count(3)
                expect(cards.nth(0).locator("h5")).to_have_text("Assists")
                expect(cards.nth(1).locator("h5")).to_have_text("Rebounds")
                expect(page.locator("#ds5-props-rows tr")).to_have_count(4)
                expect(page.get_by_text("Why the bot passed (1)", exact=True)).to_be_visible()
                button.click()
                expect(button).to_have_attribute("aria-pressed", "false")
                expect(cards).to_have_count(4)
                page.evaluate("""() => {
                  const s=window.DS5DashboardSource();
                  s.picks=s.picks.filter(p=>p.pass||p.stat==='FG3');
                  window.DS5ConceptOne.refresh();
                }""")
                button.click()
                expect(page.locator("#ds5-top-cards")).to_contain_text("No picks qualified.")
                page.reload(wait_until="domcontentloaded")
                expect(page.get_by_role("button", name="One pick per player", exact=True)).to_have_attribute("aria-pressed","false")
                print(f"PASS {name}: opt-in Top 5 uses unique player IDs after eligibility and remains reversible")
                # One tab first sees an expired Pages sample, then rechecks a
                # newer publication. Keep mock artifacts entirely offline.
                clock = "2026-12-12T15:25:00Z"
                fixture_game = {"id":"B1","away_code":"MIL","home_code":"MEM","state":"scheduled","start":"2026-12-12T22:00:00Z"}
                page.evaluate("""([clock,game]) => {
                  Date.now=()=>Date.parse(clock);
                  window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games:[game],picks:[],formPlayers:[]});
                }""", [clock,fixture_game])
                versions = [{"publishedAt":"2026-12-12T14:00:00Z","observed":"2026-12-12T13:54:00Z"},
                            {"publishedAt":"2026-12-12T15:20:00Z","observed":"2026-12-12T15:19:00Z"}]
                serve = {"i":0}
                def backup_response(route):
                    latest = versions[serve["i"]]
                    route.fulfill(json={"status":"VERIFIED_BACKUP_COMPARISONS","date":"2026-12-12","calibrated":False,
                      "publishedAt":latest["publishedAt"],"rows":[{"gameId":"B1","away":"MIL","home":"MEM",
                        "start":fixture_game["start"],"observed":latest["observed"],"line":12.5,
                        "projection":14.2,"player":"Fixture backup player","stat":"AST"}]})
                page.route("**/nba-free-backup.json",backup_response)
                recheck=page.get_by_role("button",name="Recheck published lines",exact=True)
                # Let the initial context reads settle before exercising manual recheck.
                with page.expect_response(lambda r: "prizepicks_refresh_health.json" in r.url):
                    page.reload(wait_until="domcontentloaded")
                page.evaluate("""([clock,game]) => {
                  Date.now=()=>Date.parse(clock);
                  window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games:[game],picks:[],formPlayers:[]});
                  document.dispatchEvent(new Event("ds5:data-updated"));
                }""", [clock,fixture_game])
                expect(page.get_by_text("Backup NBA lines expired or unavailable",exact=True)).to_be_visible()
                expect(page.locator("#ds5-line-freshness")).to_contain_text("Stale quotes only")
                serve["i"]=1
                recheck.click()
                expect(page.get_by_text("Backup NBA line comparisons (1)",exact=True)).to_be_visible()
                expect(page.locator("#ds5-line-freshness")).to_contain_text("Fresh quotes in 1 of 1 remaining games")
                page.get_by_text("Backup NBA line comparisons (1)",exact=True).click()
                expect(page.get_by_text("Fixture backup player",exact=False)).to_be_visible()
                expect(page.locator("#ds5-top-cards")).to_contain_text("No verified picks yet")
                print(f"PASS {name}: recheck adopts newer Pages backup in both views without ranking it")
                # Explicitly separate a real saved-standard NFL board from all
                # live-quote and calibrated ranking surfaces.
                page.evaluate("""() => {
                  const start='2026-12-13T18:00:00Z', captured='2026-12-13T14:40:00Z';
                  Date.now=()=>Date.parse('2026-12-13T14:55:00Z');
                  const game={id:'nfl-fixture',start,state:'scheduled',away_code:'BUF',home_code:'MIA'};
                  const past={id:'nfl-started',start:'2026-12-13T14:50:00Z',state:'live',away_code:'NYG',home_code:'PHI'};
                  const source={league:'NFL',status:'complete',games:[game,past],nflFrozenCapture:captured,
                   matchEvent:(p,g)=>p.gameId===g.id && p.start===g.start && p.team===g.away_code && p.opponent===g.home_code,
                   picks:Array.from({length:16},(_,i)=>({sport:'NFL',source:'PrizePicks',marketTier:'standard',
                    chanceMethod:'NFL_FROZEN_MODEL',gameId:game.id,player:'NFL Fixture '+i,playerId:'n'+i,
                    team:'BUF',opponent:'MIA',start,captured,stat:'Passing Yards',line:25+i,projection:28+i,direction:'MORE'}))};
                  source.picks.push({...source.picks[0],stat:'Passing Touchdowns',line:1.5,projection:1.1});
                  source.picks.push({...source.picks[0],stat:'Pass Attempts',line:25,projection:25.1});
                  source.picks.push({...source.picks[0],player:'Not a standard line',playerId:'invalid',marketTier:'goblin'});
                  source.picks.push({...source.picks[0],player:'Archived Fixture',playerId:'archive',
                   gameId:past.id,team:past.away_code,opponent:past.home_code,start:past.start});
                  window.DS5DashboardSource=()=>source;
                  document.dispatchEvent(new Event('ds5:data-updated'));
                }""")
                expect(page.locator("#ds5-frozen-props-note")).to_contain_text("19 saved PrizePicks standard lines across 2 of 2")
                expect(page.locator("#ds5-line-freshness")).to_contain_text("18 saved NFL standard lines in 1 of 1")
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(8)
                grouped_card = page.locator("#ds5-props-rows .ds5-nfl-player").filter(has_text="NFL Fixture 0")
                expect(grouped_card.locator(".ds5-stat-box")).to_have_count(3)
                expect(grouped_card.locator(".ds5-nfl-lean-over")).to_have_text("Over")
                expect(grouped_card.locator(".ds5-nfl-lean-under")).to_have_text("Under")
                expect(grouped_card.locator(".ds5-nfl-lean-neutral")).to_have_text("Pass")
                for stat in ["Passing Yards","Passing Touchdowns","Pass Attempts"]:
                    tile=grouped_card.locator(".ds5-nfl-market-tile").filter(
                        has=page.get_by_role("heading",name=stat,exact=True))
                    expect(tile.locator(".ds5-nfl-hit-estimate strong")).to_have_text(
                        "No lean" if stat=="Pass Attempts" else "Not calibrated")
                page.evaluate("""() => {
                  const p=window.DS5DashboardSource().picks[0];p.direction='LESS';
                  p.matchupPreview={sport:'NFL',method:'NFL_MATCHUP_RESIDUAL_V2',calibrated:false,opponentAwareVerified:true,
                    asOf:p.captured,rate:.55,moreRate:.35,lessRate:.55,pushRate:.1};
                  document.dispatchEvent(new Event('ds5:data-updated'));
                }""")
                modeled_nfl=grouped_card.locator(".ds5-nfl-market-tile").filter(
                    has=page.get_by_role("heading",name="Passing Yards",exact=True))
                expect(modeled_nfl.locator(".ds5-nfl-hit-estimate strong")).to_have_text("35%")
                expect(modeled_nfl.locator(".ds5-nfl-hit-estimate span")).to_have_text("Model estimate")
                expect(modeled_nfl.locator(".ds5-nfl-lean-over")).to_have_text("Over")
                for stat in ["Passing Touchdowns","Pass Attempts"]:
                    unsupported=grouped_card.locator(".ds5-nfl-market-tile").filter(
                        has=page.get_by_role("heading",name=stat,exact=True))
                    expect(unsupported.locator(".ds5-nfl-hit-estimate strong")).to_have_text(
                        "No lean" if stat=="Pass Attempts" else "Not calibrated")
                expect(page.locator("#ds5-props-rows .ds5-projection-game-head h3")).to_have_text(["BUF @ MIA"])
                expect(page.locator("#ds5-top-cards article")).to_have_count(0)
                expect(page.locator("#ds5-props-rows")).not_to_contain_text("Not a standard line")
                inline_open = page.get_by_role("button", name="Open Today's Player Props", exact=True)
                inline_open.click()
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(17)
                expect(page.locator("#unified-workspace")).to_be_hidden()
                page.get_by_role("button", name="Collapse Today's Player Props", exact=True).click()
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(8)
                page.get_by_role("button", name="Show more", exact=True).click()
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(17)
                page.get_by_role("searchbox", name="Filter NFL props by player or market").fill("NFL Fixture 15")
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(1)
                expect(page.locator("#ds5-props-rows")).to_contain_text("Not calibrated")
                expect(page.locator("#ds5-props-rows")).to_contain_text("NFL Fixture 15")
                page.get_by_role("searchbox", name="Filter NFL props by player or market").fill("")
                games = page.get_by_role("combobox", name="Filter NFL props by game")
                expect(games.locator("option", has_text="NYG @ PHI")).to_contain_text("Archived")
                games.select_option("nfl-started")
                expect(page.locator("#ds5-props-rows .ds5-nfl-player")).to_have_count(1)
                expect(page.locator("#ds5-props-rows")).to_contain_text("Archived Fixture")
                expect(page.locator("#ds5-props-rows")).to_contain_text("Archived pregame")
                expect(page.locator("#ds5-frozen-props-note")).to_contain_text("not live odds or calibrated picks")
                bb = page.locator("#ds5-frozen-props-note").bounding_box()
                assert bb["x"] >= -1 and bb["x"] + bb["width"] <= viewport["width"] + 1, bb
                print(f"PASS {name}: upcoming and archived NFL lines are findable without qualifying uncalibrated picks")


            if not os.environ.get("DS5_BASE_URL"):
                # Exercise the real desktop/phone entry point, exact game matching,
                # exclusion, searching beyond the first page, and tipoff removal.
                bos = dict(id="nba-fixture-a", start="2026-12-13T21:00:00Z", state="scheduled",
                           away_name="Boston Celtics", home_name="Brooklyn Nets", away_code="BOS", home_code="BKN")
                tor = dict(id="nba-fixture-b", start="2026-12-13T22:00:00Z", state="scheduled",
                           away_name="Toronto Raptors", home_name="Oklahoma City Thunder", away_code="TOR", home_code="OKC")
                def forecast(g, i, **changes):
                    return dict(dict(is_pregame_prediction=True, line=None, direction=None, projection=17.5,
                                     captured_at="2026-12-13T18:00:00Z", start=g["start"],
                                     game=f'{g["away_name"]} @ {g["home_name"]}', team=g["away_code"],
                                     player=f"Player {i:02}", player_id=str(i), stat="PTS"), **changes)
                predictions = [forecast(bos, i) for i in range(25)]
                predictions += [forecast(tor, 25, stat="AST"), forecast(bos, 26, player="Officially Out"),
                                forecast(tor, 27, player="Mismatched Game", game="Other @ Teams"),
                                forecast(tor, 28, player="Line-backed Not Forecast", line=17.5),
                                forecast(bos, 0, projection=20, captured_at="2026-12-13T18:05:00Z"),
                                forecast(bos, 0, stat="REB", projection=7),
                                forecast(bos, 29, player="Departed Team Fixture")]
                departure=dict(status="OFFICIAL_TRADE_VERIFIED",player_id="29",player="Departed Team Fixture",
                    departed_team="BOS",destination_team="NOP",effective_at="2026-12-11T18:30:00Z",
                    observed_at="2026-12-12T00:00:00Z",sources=["https://www.nba.com/celtics/news/fixture-transfer",
                    "https://www.nba.com/pelicans/news/fixture-transfer","https://www.nba.com/player/29/fixture-player"])
                page.route("**/ai_no_line_pregame_archive.json", lambda route: route.fulfill(
                    json={"status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE","predictions":predictions,"roster_departures":[departure]}))
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("#ds5-model-only", state="attached")
                page.evaluate("""(games) => {
                    Date.now=()=>Date.parse('2026-12-13T20:00:00Z');
                    window.DS5DashboardSource=()=>({league:'NBA',status:'complete',games,picks:[]});
                    window.DS5OfficialAvailability={out:p=>p.player_id==='26'};
                    window.DS5ConceptOne.refresh();
                }""", [bos,tor])
                panel = page.locator("#ds5-model-only")
                expect(panel).to_be_visible()
                expect(panel).to_contain_text("27 published forecasts across 2 upcoming games")
                expect(panel.locator(".ds5-projection-player")).to_have_count(8)
                first = panel.locator(".ds5-projection-player").first
                expect(first.get_by_role("heading", name="Player 00")).to_be_visible()
                expect(first.locator("h5")).to_have_text(["Points", "Rebounds"])
                expect(first.locator("dt")).to_have_text(["Line", "Projection", "Line", "Projection"])
                expect(first.locator("dd")).to_have_text(["—", "20.0", "—", "7.0"])
                expect(first.locator(".ds5-nfl-hit-estimate strong")).to_have_text(["Unavailable", "Unavailable"])
                expect(panel.locator(".ds5-projection-game").first.get_by_role("heading", name="BOS @ BKN")).to_be_visible()
                assert first.bounding_box()["x"] + first.bounding_box()["width"] <= viewport["width"] + 1
                expect(panel).not_to_contain_text("Officially Out")
                expect(panel).not_to_contain_text("Departed Team Fixture")
                expect(panel).not_to_contain_text("Line-backed Not Forecast")
                assert panel.bounding_box()["width"] <= viewport["width"] + 1
                panel.get_by_role("button", name="Show more NBA projections").click()
                expect(panel.locator(".ds5-projection-player")).to_have_count(20)
                panel.get_by_role("button", name="Show more NBA projections").click()
                expect(panel.locator(".ds5-projection-player")).to_have_count(26)
                search = panel.get_by_role("searchbox", name="Filter NBA projections by player")
                search.fill("Player 24")
                expect(panel.locator(".ds5-projection-player")).to_have_count(1)
                expect(panel.locator(".ds5-projection-player")).to_contain_text("Player 24")
                page.evaluate("window.DS5ConceptOne.refresh()")
                expect(search).to_be_focused()
                search.clear()
                panel.get_by_role("combobox", name="Filter NBA projections by game").select_option("nba-fixture-b")
                panel.get_by_role("combobox", name="Filter NBA projections by stat").select_option("AST")
                expect(panel.locator(".ds5-projection-player")).to_have_count(1)
                expect(panel.locator(".ds5-projection-player").get_by_role("heading", name="Player 25")).to_be_visible()
                expect(panel.locator(".ds5-projection-player h5")).to_have_text("Assists")
                page.evaluate("""() => {
                    Date.now=()=>Date.parse('2026-12-13T21:05:00Z');
                    window.DS5ConceptOne.refresh();
                }""")
                expect(panel).to_contain_text("1 published forecast across 1 upcoming game")
                assert panel.get_by_role("option", name="BOS @ BKN").count()==0
                archive_toggle = panel.get_by_role("button", name="Show archived pregame projections")
                archive_toggle.click()
                expect(archive_toggle).to_have_attribute("aria-pressed", "true")
                expect(panel).to_contain_text("27 published forecasts across 1 started game")
                expect(panel).to_contain_text("Departed Team Fixture")
                expect(panel).to_contain_text("Saved before tip; not live projections")
                expect(panel).not_to_contain_text("Player 25")
                archive_toggle.click()
                expect(panel).to_contain_text("1 published forecast across 1 upcoming game")
                print(f"PASS {name}: every eligible forecast browsable, filters retained, tipped projections separately archived")

            if os.environ.get("DS5_REQUIRE_TOP_MODE") == "true":
                button = page.get_by_role("button", name="One pick per player", exact=True)
                expect(button).to_have_attribute("aria-pressed", "false")
                box = button.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 1
                assert box["height"] >= 44
                button.click()
                expect(button).to_have_attribute("aria-pressed", "true")
                assert page.locator("#ds5-pass-summary").is_visible()
                assert page.locator("#ds5-grade-rate").is_visible()
                shown = page.locator("#ds5-top-cards").inner_text()
                button.click()
                expect(button).to_have_attribute("aria-pressed", "false")
                print(f"PASS public {name}: default off, switched on/off; live Top 5: {shown[:180]!r}")
                verify_public_game_cards(page, "NBA", name)
                page.locator(".sport-nav").get_by_role("button", name="NFL", exact=True).click()
                verify_public_game_cards(page, "NFL", name)
                report = page.locator("#ds5-frozen-props-note")
                expect(report).to_be_visible()
                expect(report).not_to_contain_text("Loading the saved NFL board…", timeout=45000)
                summary = report.inner_text()
                if "saved PrizePicks standard lines across" in summary:
                    expect(page.get_by_role("searchbox", name="Filter NFL props by player or market")).to_be_visible()
                    tiles = page.locator("#ds5-props-rows .ds5-nfl-market-tile")
                    expect(tiles.first).to_be_visible()
                    for tile in tiles.all():
                        badge = tile.locator(".ds5-nfl-lean").inner_text()
                        footer = tile.locator(".ds5-nfl-hit-estimate")
                        label = footer.locator("span").inner_text()
                        value = footer.locator("strong").inner_text()
                        if badge == "Pass":
                            assert (label, value) == ("Hit estimate", "No lean")
                        elif re.fullmatch(r"\d{1,3}%", value):
                            assert label == "Model estimate" and 0 <= int(value[:-1]) <= 100
                            expect(footer).to_have_attribute("title", re.compile("Uncalibrated", re.I))
                        else:
                            assert (label, value) == ("Hit estimate", "Not calibrated")
                    rank = page.locator("#ds5-top-cards")
                    expect(rank).not_to_contain_text("Not calibrated")
                    expect(rank).not_to_contain_text("Model estimate")
                    bb = report.bounding_box()
                    assert bb["x"] >= -1 and bb["x"] + bb["width"] <= viewport["width"] + 1, bb
                print(f"PASS public {name}: deployed NFL frozen-standard board: {summary}")
                page.locator(".sport-nav").get_by_role("button", name="NBA", exact=True).click()

            if os.environ.get("DS5_REQUIRE_PUBLISHED_RECHECK") == "true":
                refresh = page.get_by_role("button", name="Recheck published lines", exact=True)
                expect(refresh).to_be_visible()
                box = refresh.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"] + 1
                with page.expect_response(lambda r: "nba-free-backup.json" in r.url and r.ok):
                    refresh.click()
                rail = page.locator("#ds5-line-freshness")
                expect(rail).to_contain_text("Fresh lines are not picks")
                print(f"PASS public {name}: Recheck published lines reads Pages; rendered status: {rail.inner_text()!r}")
                print(f"PASS public {name}: real ranked state: {page.locator('#ds5-top-cards').inner_text()[:180]!r}")
            page.screenshot(path=str(OUT / f"ds5-{name}.png"), full_page=True)
            page.locator(".ds5-side-nav button").filter(has_text="Live Tracker").first.click()
            page.wait_for_selector("body.unified-tool-mode", timeout=5000)
            assert page.locator("#unified-workspace").is_visible(), "live tracker navigation failed"
            page.locator(".unified-navigation button[data-workspace=player]").click()
            page.wait_for_selector("body:not(.unified-tool-mode) .ds5-main", timeout=5000)
            assert page.locator(".ds5-main").is_visible(), "could not return to dashboard"
            if not os.environ.get("DS5_BASE_URL") or os.environ.get("DS5_REQUIRE_WORKSPACE_CARDS") == "true":
                # Real same-origin tool entry points with their native data/filters:
                # Full view expands natively; deeper advanced tools still share the matte layout.
                tools = page.locator("#unified-workspace")
                heading = tools.get_by_role("heading", level=1)
                frame = tools.frame_locator("#unified-frame")
                props_open = page.get_by_role("button", name="Open Today's Player Props", exact=True)
                url_before = page.url
                props_open.click()
                expanded = page.get_by_role("button", name="Collapse Today's Player Props", exact=True)
                expect(expanded).to_have_attribute("aria-expanded", "true")
                expect(page.locator("#unified-workspace")).to_be_hidden()
                expect(page.locator(".ds5-main")).to_be_visible()
                assert page.url == url_before
                advanced = page.locator(".ds5-inline-expanded").get_by_role("button", name="Advanced prop tools", exact=True)
                advanced.click()
                expect(heading).to_have_text("Prop Board")
                expect(heading).to_be_focused()
                expect(frame.locator("body")).to_have_class(re.compile(r"ds5-workspace-embed"))
                expect(frame.locator(".nav")).to_be_hidden()
                expect(frame.locator(".head .brand")).to_be_hidden()
                expect(frame.locator('[data-league="NFL"]')).to_be_visible()
                frame.locator('[data-league="NFL"]').click()
                expect(page.locator(".sport-nav").get_by_role("button",name="NFL",exact=True)).to_have_class("selected")
                frame.locator('[data-league="NBA"]').click()
                expect(page.locator(".sport-nav").get_by_role("button",name="NBA",exact=True)).to_have_class("selected")
                expect(frame.locator("#section-title")).to_contain_text("Pregame board")
                assert frame.locator(".metric").first.evaluate("(n) => getComputedStyle(n).backgroundColor")=="rgb(38, 35, 51)"
                assert frame.locator(".metric").first.evaluate("(n) => getComputedStyle(n).borderTopWidth")=="1px"
                bb = tools.bounding_box()
                assert bb["x"] >= 0 and bb["x"] + bb["width"] <= viewport["width"] + 1, bb
                search = frame.locator("#query")
                search.fill("workspace functional lookup")
                page.locator(".unified-navigation button[data-workspace=live]").click()
                expect(heading).to_have_text("Live Scores")
                expect(frame.locator("#section-title")).to_have_text("Today’s games")
                expect(search).to_have_value("workspace functional lookup")
                page.locator(".unified-navigation button[data-workspace=saved]").click()
                expect(heading).to_have_text("Saved Picks")
                expect(frame.locator("#section-title")).to_have_text("Saved props")
                page.go_back()
                expect(heading).to_have_text("Live Scores")
                expect(frame.locator("#section-title")).to_have_text("Today’s games")
                page.locator(".unified-navigation button[data-workspace=tracker]").click()
                expect(heading).to_have_text("Live Tracker")
                expect(frame.locator("#section-title")).to_have_text("Frozen pick tracker")
                expect(tools.get_by_role("link", name=re.compile("Open Live Tracker in new tab"))).to_have_attribute(
                    "href", re.compile(r"classic\.html\?league=NBA&view=tracker&layout=workspace-player-tiles-20261213$"))
                tools.get_by_role("button", name="Back to dashboard").click()
                expect(page.locator(".ds5-main")).to_be_visible()
                expect(advanced).to_be_focused()
                expanded.click()
                expect(props_open).to_have_attribute("aria-expanded", "false")
                # The standalone deep link still works, with a standalone matte nav.
                direct_context = browser.new_context(viewport=viewport, device_scale_factor=1)
                direct_tab = direct_context.new_page()
                direct_tab.add_init_script("window.DAMES_DISABLE_EXTERNAL_PHOTOS=true;window.DAMES_DISABLE_DIRECT_SCORES=true;")
                if not os.environ.get("DS5_BASE_URL"):
                    direct_tab.route("**/*", lambda route: route.continue_() if route.request.url.startswith(local_root) else route.abort())
                deep = url.rstrip("/") + "/classic.html?league=NFL&view=saved&layout=workspace-player-tiles-20261213"
                direct_tab.goto(deep, wait_until="domcontentloaded", timeout=60000)
                expect(direct_tab.locator("#section-title")).to_have_text("Saved props")
                expect(direct_tab.locator("[data-league=\"NFL\"]")).to_have_class("active")
                expect(direct_tab.locator(".nav")).to_be_visible()
                assert direct_tab.locator(".metrics .metric").first.evaluate("(n) => getComputedStyle(n).backgroundColor")=="rgb(38, 35, 51)"
                direct_context.close()
                print(f"PASS {name}: boxed full-view routes, native controls, history, embedded nav and direct link")
            assert not errors, f"{name} JavaScript errors: {errors[:5]}"
            print(f"PASS {name}: first-concept layout, nav, live adapter, labels, and no runtime exception")
            page.close()
        browser.close()
finally:
    server.terminate()
    with contextlib.suppress(Exception):
        server.wait(timeout=8)
