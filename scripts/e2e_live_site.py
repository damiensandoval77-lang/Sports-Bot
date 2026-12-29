"""Verify the deployed Dame's Picks app with a real mobile-size browser."""
import datetime as dt
from zoneinfo import ZoneInfo
import hashlib
import json
import os
import math
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from scripts.mobile_board_health import board_rendered
from scripts.mobile_card_scope import BOARD_CARDS, BOARD_GAMES, verify_board_scope
from scripts.stalled_feed_probe import stalled_feed_deadline
from iphone_bot.nba_standard_quote_archive import moment, valid_quote

BASE=(sys.argv[1] if len(sys.argv)>1 else "https://damiensandoval77-lang.github.io/Sports-Bot").rstrip("/")
OUT=Path(sys.argv[2] if len(sys.argv)>2 else "out")
def get_bytes(path):
    # Retry one transient transport timeout, never a missing/malformed release.
    for attempt in range(2):
        req=urllib.request.Request(f"{BASE}/{path}?e2e={int(dt.datetime.now().timestamp())}",headers={"Cache-Control":"no-cache","User-Agent":"DamesPicks-ExactRelease-E2E"})
        try:
            with urllib.request.urlopen(req,timeout=30) as r:return r.read()
        except (TimeoutError, urllib.error.URLError) as exc:
            if isinstance(exc, urllib.error.URLError) and not isinstance(exc.reason, TimeoutError):
                raise
            if attempt:
                raise
            print(f"Public evidence read timed out for {path}; retrying once", file=sys.stderr)
            time.sleep(1)
def get(path):return json.loads(get_bytes(path))
def git_blob_sha(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
def stamp(raw):
    value=dt.datetime.fromisoformat(str(raw).replace("Z","+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)

def browser_error_summary(error):
    """Keep the end of locator call logs, where the actual obstruction is reported."""
    detail = str(error)
    if len(detail) > 1600:
        detail = detail[:760] + "\n…\n" + detail[-760:]
    evidence = getattr(error, "pagination_evidence", None)
    if evidence:
        detail += "\nPagination evidence: " + json.dumps(evidence, separators=(",", ":"))
    return type(error).__name__ + ":" + detail


PAGER_TOUCH_TRACE = """() => {
    const key = '__damesPagerTouchTrace';
    window[key]?.cleanup();
    const events = [], counts = {pointerdown: 0, pointerup: 0, click: 0}, controller = new AbortController();
    const types = ['pointerdown', 'pointerup', 'click'];
    for (const type of types) document.addEventListener(type, event => {
        const button = event.target.closest?.('#app-today .simple-more');
        if (!button) return;
        counts[type]++;
        events.push({type, ms: Math.round(performance.now()), scroll: Math.round(scrollY)});
        if (events.length > 9) events.shift();
    }, {capture: true, signal: controller.signal});
    window[key] = {events, counts, cleanup: () => controller.abort()};
}"""

PAGER_FAILURE_SNAPSHOT = """() => {
    const button = document.querySelector('#app-today .simple-more');
    const rectangle = button?.getBoundingClientRect();
    const hit = rectangle && document.elementFromPoint(
        rectangle.left + rectangle.width / 2, rectangle.top + rectangle.height / 2);
    return {
        events: window.__damesPagerTouchTrace?.events || [],
        counts: window.__damesPagerTouchTrace?.counts || {},
        settle: window.__damesPagerSettleTrace || null,
        cards: document.querySelectorAll('#app-props-list .simple-player-card').length,
        tiles: document.querySelectorAll('#app-props-list [data-record-kind]').length,
        scrollY: Math.round(scrollY), height: innerHeight,
        button: rectangle ? [rectangle.top, rectangle.bottom].map(Math.round) : null,
        hit: hit?.closest('#app-today .simple-more') ? 'pager' :
             hit?.closest('.simple-bottom-nav') ? 'bottom-nav' : hit?.tagName || null
    };
}"""


PAGER_SCROLL_AND_SETTLE = """button => {
    // Safari can defer rendering callbacks even when hit testing is available.
    // Sample actual geometry over time instead of depending on animation frames.
    const trace = {samples: 0, misses: 0, geometryResets: 0, scrollOnlyResets: 0,
        longestSampleGapMs: 0, elapsedMs: 0, result: 'sampling'};
    globalThis.__damesPagerSettleTrace = trace;
    // A fixed continuation button is already in the user's viewport. Calling
    // scrollIntoView on it in WebKit can still scroll to its enormous flow
    // position and force a full layout before a perfectly valid touch.
    const rect = button.getBoundingClientRect.bind(button);
    const fixed = getComputedStyle(button).position === 'fixed';
    const visibleFixed = fixed && (() => {
        const r = rect();
        return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0
            && r.left + r.width <= innerWidth && r.top + r.height <= innerHeight
            && document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
                ?.closest('#app-today .simple-more') === button;
    })();
    trace.scrolled = !visibleFixed;
    if (!visibleFixed) button.scrollIntoView({behavior: 'instant', block: 'center', inline: 'nearest'});
    return new Promise(resolve => {
        let anchor = null, stableSince = 0;
        const started = performance.now();
        let previous = started;
        function sample() {
            const now = performance.now();
            trace.elapsedMs = Math.round(now - started);
            trace.longestSampleGapMs = Math.max(trace.longestSampleGapMs, Math.round(now - previous));
            previous = now;
            if (!button.isConnected || now - started >= 3000) {
                trace.result = !button.isConnected ? 'detached' : 'deadline';
                resolve(false);
                return;
            }
            trace.samples++;
            const rect = button.getBoundingClientRect();
            const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
            const current = [rect.top, rect.left, rect.width, rect.height, scrollY];
            if (!(rect.width > 0 && rect.height > 0 && hit?.closest('#app-today .simple-more') === button)) {
                trace.misses++;
                anchor = null;
            } else if (!anchor || !current.every((value, i) => Math.abs(value - anchor[i]) < .5)) {
                if (anchor) {
                    if (current.slice(0, 4).every((value, i) => Math.abs(value - anchor[i]) < .5))
                        trace.scrollOnlyResets++;
                    else trace.geometryResets++;
                }
                anchor = current;
                stableSince = now;
            } else if (now - stableSince >= 100) {
                trace.result = 'settled';
                resolve(true);
                return;
            }
            setTimeout(sample, 50);
        }
        sample();
    });
}"""


PAGER_HIT_GEOMETRY = """button => {
    if (!button.isConnected) return null;
    const rect = button.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return rect.width > 0 && rect.height > 0 && hit?.closest('#app-today .simple-more') === button
           ? [rect.top, rect.left, rect.width, rect.height, scrollY] : null;
}"""


def settle_after_timer_starvation(button, wait=time.sleep, clock=time.monotonic):
    """Use independent synchronous hit tests when WebKit lost its sampling timer."""
    trace = button.evaluate("() => globalThis.__damesPagerSettleTrace || null", timeout=1000)
    if (not isinstance(trace, dict) or trace.get("result") != "deadline"
            or trace.get("samples") != 1 or trace.get("misses") != 0
            or trace.get("geometryResets") != 0 or trace.get("scrollOnlyResets") != 0
            or type(trace.get("longestSampleGapMs")) not in (int, float)
            or trace["longestSampleGapMs"] < 3000):
        return False
    started = clock()
    anchor = None
    for sample in range(3):
        if sample:
            wait(.05)
        if clock() - started >= 3:
            return False
        current = button.evaluate(PAGER_HIT_GEOMETRY, timeout=850)
        if (not isinstance(current, list) or len(current) != 5
                or not all(type(x) in (int, float) and math.isfinite(x) for x in current)
                or current[2] <= 0 or current[3] <= 0):
            return False
        if anchor is None:
            anchor = current
        elif any(abs(x - y) >= .5 for x, y in zip(anchor, current)):
            return False
    elapsed = clock() - started
    return .1 <= elapsed < 3


def settle_after_locator_timeout(page, wait=time.sleep, clock=time.monotonic):
    """Reacquire the exact current pager without a long browser-side promise."""
    selector = "#app-today .simple-more"
    started = clock()
    scrolled = page.evaluate("""selector => {
        const nodes = document.querySelectorAll(selector);
        if (nodes.length !== 1 || !nodes[0].getClientRects().length) return false;
        const button = nodes[0];
        const r = button.getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        const visibleFixed = getComputedStyle(button).position === 'fixed'
            && r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0
            && r.left + r.width <= innerWidth && r.top + r.height <= innerHeight
            && hit?.closest(selector) === button;
        if (!visibleFixed) button.scrollIntoView({behavior: 'instant', block: 'center', inline: 'nearest'});
        return true;
    }""", selector)
    if scrolled is not True:
        return False
    sample_geometry = "selector => { const nodes = document.querySelectorAll(selector); " \
        "return nodes.length === 1 ? (" + PAGER_HIT_GEOMETRY + ")(nodes[0]) : null; }"
    anchor = None
    for sample in range(3):
        if sample:
            wait(.05)
        if clock() - started >= 3:
            return False
        current = page.evaluate(sample_geometry, selector)
        if (not isinstance(current, list) or len(current) != 5
                or not all(type(x) in (int, float) and math.isfinite(x) for x in current)
                or current[2] <= 0 or current[3] <= 0):
            return False
        if anchor is None:
            anchor = current
            first_hit = clock()
        elif any(abs(x - y) >= .5 for x, y in zip(anchor, current)):
            return False
    return clock() - first_hit >= .1 and clock() - started < 3


def delivered_pagination_tap(snapshot, page_number, before):
    """A browser timeout is not a failed touch if exact input and new cards are proven."""
    if not isinstance(snapshot, dict):
        return False
    counts, events, after = (snapshot.get(key) for key in ("counts", "events", "cards"))
    sequence = ["pointerdown", "pointerup", "click"]
    return (isinstance(counts, dict) and all(counts.get(kind) == page_number for kind in sequence)
            and isinstance(events, list) and len(events) >= 3
            and [event.get("type") if isinstance(event, dict) else None for event in events[-3:]] == sequence
            and type(after) is int and before < after <= before + 12)


def paginate_today(page, max_pages=200, recovered=None):
    """Expand the phone board with real touch input and require progress after each tap."""
    more = page.locator("#app-today .simple-more")
    selector = "#app-props-list .simple-player-card"
    cards = page.locator(selector)
    page.evaluate(PAGER_TOUCH_TRACE)
    for page_index in range(max_pages):
        if not more.is_visible():
            return
        before = cards.count()
        phase = "settle_target"
        try:
            try:
                settled = (more.evaluate(PAGER_SCROLL_AND_SETTLE, timeout=4500)
                           or settle_after_timer_starvation(more))
            except Exception as error:
                # In WebKit the locator operation itself can time out before the
                # browser even starts the sampler. No touch was dispatched.
                if type(error).__name__ != "TimeoutError" or not settle_after_locator_timeout(page):
                    raise
                settled = True
            if not settled:
                raise RuntimeError("Today pagination button did not settle at a tappable position")
            phase = "touch_dispatch"
            more.tap(timeout=8000)
            phase = "wait_for_cards"
            page.wait_for_function(
                "([selector, before]) => document.querySelectorAll(selector).length > before",
                arg=[selector, before], timeout=5000,
            )
        except Exception as error:
            evidence = {"phase": phase, "page": page_index + 1, "before": before}
            try:
                snapshot = page.evaluate(PAGER_FAILURE_SNAPSHOT)
                if isinstance(snapshot, dict):
                    evidence["browser"] = snapshot
            except Exception:
                pass
            error.pagination_evidence = evidence
            if (phase in {"touch_dispatch", "wait_for_cards"} and type(error).__name__ == "TimeoutError"
                    and delivered_pagination_tap(evidence.get("browser"), page_index + 1, before)):
                if recovered is not None:
                    recovered.append(evidence)
                continue
            raise
    if more.is_visible():
        raise RuntimeError("Today pagination did not finish")


def today_counts_match(display):
    """Check the fully expanded default board against its compact visible count.

    Coverage details may be collapsed. The visible player/prop summary must
    still agree with the actual DOM and the independent source counters.
    """
    fields=("quotes","comparisons","estimates","forecasts","visible","visibleQuotes","visiblePlayers")
    if any(not re.fullmatch(r"\d+",str(display.get(k,""))) for k in fields):return False
    quotes,comparisons,estimates,forecasts,visible,visible_quotes,players=(int(display[k]) for k in fields)
    if not 0<=estimates<=comparisons<=quotes:return False
    # Reconcile both tiers independently. Do not inflate the verified
    # standard denominator or allow missing/duplicate alternate tiles.
    alternate_fields=("goblinQuotes","visibleGoblinQuotes","visibleStandardQuotes")
    if any(k in display for k in alternate_fields):
        if any(not re.fullmatch(r"\d+",str(display.get(k,""))) for k in alternate_fields):return False
        goblins,visible_goblins,visible_standard=(int(display[k]) for k in alternate_fields)
        if goblins!=visible_goblins or quotes!=visible_standard:return False
    else:
        goblins=0
    expected=quotes+goblins if quotes+goblins else forecasts
    if visible!=expected or visible_quotes!=quotes+goblins:return False
    notice=str(display.get("notice",""))
    match=re.match(r"^Showing (\d+) of (\d+) players · (\d+) props?\b",notice)
    if not expected:return players==0 and match is None
    return bool(match and 0<players<=visible and
                tuple(map(int,match.groups()))==(players,players,visible))

def expected_today_markets(quotes,report,now):
    """Independently verify each exception. A name or a missing forecast cannot excuse a line."""
    from iphone_bot.nba_prospective_comparisons import valid_comparison, MARKETS
    issued=moment(report.get("report_issued_at"))
    verified=(report.get("status")=="OFFICIAL_NBA_REPORT_VERIFIED" and report.get("injury_data_verified") is True
              and re.fullmatch(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[A-Za-z0-9_.-]+\.pdf",
                               str(report.get("source_pdf","")))
              and issued and dt.timedelta()<=now-issued<=dt.timedelta(hours=8))
    expected,excluded=set(),set()
    for q in quotes:
        x=q.get("model_attachment") or {}
        attached=moment(x.get("attached_at"))
        identified=attached and attached<=now and valid_comparison(q,attached)
        day=moment(q["event_start"]).astimezone(ZoneInfo("America/New_York")).date().isoformat()
        player=x["forecast_player"] if identified else q["player"]
        key=(str(q["canonical_game_id"]),player,MARKETS[q["market_key"]],float(q["line"]))
        statuses={str(r.get("status","")).strip().upper() for r in report.get("players",[])
                  if isinstance(r,dict) and identified and str(r.get("player_id"))==x["player_id"]
                  and r.get("team")==x["team"] and r.get("game_date")==day}
        if verified and statuses=={"OUT"}:
            excluded.add(key)
        else:
            expected.add(key)
    return expected,excluded

def today_saved_quotes(board, day, now):
    return [q for q in board.get("quotes", []) if isinstance(q, dict)
            and valid_quote(q, moment(q.get("captured_at"))) and moment(q["captured_at"]) <= now
            and moment(q["event_start"]).astimezone(ZoneInfo("America/New_York")).date().isoformat() == day]


def exact_refresh_match(previous, refreshed, report, visible, day, now):
    """Allow one newer authenticated board, never a fuzzy player or threshold match."""
    if (not isinstance(refreshed, dict) or not isinstance(refreshed.get("quotes"), list)
            or not isinstance(report, dict)):
        return None
    old = moment(previous.get("generated_at"))
    new = moment(refreshed.get("generated_at"))
    if not old or not new or not old < new <= now:
        return None
    quotes = today_saved_quotes(refreshed, day, now)
    expected, excluded = expected_today_markets(quotes, report, now)
    if not expected or expected != visible or excluded.intersection(visible):
        return None
    return quotes, expected, excluded


def captured_game_keys(saved, board, schedule, now):
    """Count genuine pretip lines from both old and current collectors.

    A quote does not need a model prediction to prove that its game was
    captured. Require the exact scheduled fixture and original source time.
    """
    keys=set()
    def number(value):return type(value) in (int,float) and math.isfinite(value)
    for record in saved:
        captured,start=moment(record.get("captured_at")),moment(record.get("start"))
        if (record.get("pickem_tier")=="standard" and record.get("standard_line_two_sided_verified") is True
                and number(record.get("line")) and captured and start and captured<=now and captured<start):
            keys.add((record.get("game"),start))
    if not isinstance(board,dict) or board.get("schema")!=1 or board.get("source") not in ("the_odds_api","nba_standard_board"):return keys
    games={}
    for game in schedule:
        gid=str(game.get("id") or "")
        if gid:games[gid]=None if gid in games else game
    def team(value):
        value=re.sub(r"[^a-z0-9]","",str(value).lower())
        return "losangelesclippers" if value=="laclippers" else value
    for quote in board.get("quotes",[]):
        captured=moment(quote.get("captured_at")) if isinstance(quote,dict) else None
        if not captured or captured>now or not valid_quote(quote,captured):continue
        game=games.get(str(quote.get("canonical_game_id")))
        if not game:continue
        start,quoted_start=moment(game.get("start")),moment(quote.get("event_start"))
        sides=str(game.get("game","")).split(" @ ")
        if (not start or not quoted_start or not dt.timedelta()<=start-quoted_start<=dt.timedelta(minutes=15)
                or list(map(team,sides))!=list(map(team,quote["matchup"].split(" @ ")))):continue
        keys.add((game["game"],start))
    return keys

def main():
    from playwright.sync_api import sync_playwright
    from scripts.simple_app_contract import assert_simple_shell, open_live_frame, open_view
    OUT.mkdir(parents=True,exist_ok=True)
    engine=os.environ.get("DAMES_BROWSER","chromium")
    if engine not in ("chromium","webkit"):raise ValueError("Unsupported browser engine")
    now=dt.datetime.now(dt.timezone.utc)
    expected_manifest=json.loads((Path(__file__).resolve().parents[1]/"docs/dames-picks/release.json").read_text())
    remote_manifest=get("dames-picks/release.json")
    release=remote_manifest.get("release_id")
    expected_release=expected_manifest["release_id"]
    sched=get("nba_schedule.json").get("games",[])
    saved=get("lagged_matchup_all_market_ledger.json").get("records",[])
    shared_quotes=get("nba_odds_github_board.json")
    expected_upcoming_picks=sum(1 for r in saved if r.get("start") and now <= stamp(r["start"]) <= now + dt.timedelta(hours=24))
    recorded=captured_game_keys(saved,shared_quotes,sched,now)
    nearby=[]
    for game in sched:
        if not game.get("start") or game.get("game_state") in ("post","final"):continue
        start=stamp(game["start"])
        delta=(start-now).total_seconds()/60
        if -240<=delta<=180:
            nearby.append({"game":game.get("game"),"minutes_to_tip":round(delta),
                           "has_capture":(game.get("game"),start) in recorded})
    missing=[r for r in nearby if not r["has_capture"]]
    report={"browser":engine,"timezone":"America/New_York","checked_at":now.isoformat(),"deployed_release":release,"expected_repository_release":expected_release,"nearby_games":nearby,"checks":[]}
    def check(name,ok,details):
        report["checks"].append({"name":name,"status":"PASS" if ok else "FAIL","details":details})
    check("deployed_release_matches_repository",release==expected_release,
          {"deployed":release,"repository":expected_release})
    check("deployed_manifest_matches_repository",remote_manifest==expected_manifest,
          {"deployed_asset_pins":remote_manifest.get("asset_blob_sha1"),"repository_asset_pins":expected_manifest.get("asset_blob_sha1")})
    asset_evidence={}
    for name,expected_sha in expected_manifest.get("asset_blob_sha1",{}).items():
        try:
            actual_sha=git_blob_sha(get_bytes("dames-picks/"+name))
            asset_evidence[name]={"expected":expected_sha,"deployed":actual_sha,"exact_match":expected_sha==actual_sha}
        except Exception as error:
            asset_evidence[name]={"expected":expected_sha,"error":str(error),"exact_match":False}
    check("every_deployed_asset_matches_exact_repository_blob",bool(asset_evidence) and all(v["exact_match"] for v in asset_evidence.values()),asset_evidence)
    with sync_playwright() as browser_tool:
        browser=getattr(browser_tool,engine).launch(headless=True,**({"args":["--no-sandbox"],
            "executable_path":os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or None} if engine=="chromium" else {}))
        check("canary_excludes_retained_hidden_detail_cards",verify_board_scope(browser),
              {"scope":"isolated synthetic selector regression; not live-site evidence"})
        # Verify the user-facing DS5 entry and its real unified workspace.
        # Detailed saved-card tests below exercise that workspace renderer at
        # its same-origin route, without relying on the old homepage layout.
        host=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=2,
                              is_mobile=True,has_touch=True,timezone_id="America/New_York")
        parent_errors=[]
        recovered_pagination=[]
        host.on("pageerror",lambda error:parent_errors.append(str(error)))
        host.goto(f"{BASE}/dames-picks/?e2e={int(now.timestamp())}",wait_until="domcontentloaded",timeout=60000)
        host.locator("#simple-app").wait_for(timeout=45000)
        try:
            assert_simple_shell(host)
            for destination in ("players","slip","results","today"):
                open_view(host,destination)
            host.wait_for_function("""()=>document.querySelector('#app-props-status')?.dataset.sport==='NBA'""",timeout=15000)
            day=now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
            today=today_saved_quotes(shared_quotes,day,now)
            expected,excluded=expected_today_markets(today,get("injury_context.json"),now)
            expected_lines=len(expected)
            if today:
                # The archive and quote board arrive independently. Poll for
                # the actual rendered receipt, then keep the failure evidence.
                from playwright.sync_api import TimeoutError as BrowserTimeout
                try:
                    host.wait_for_function("""([day,expected])=>{
                      const d=document.querySelector('#app-props-status')?.dataset;
                      return d?.sport==='NBA'&&d.day===day&&Number(d.quotes)>=expected&&
                       window.DS5DashboardSource?.()?.status==='complete'&&
                       window.DS5MarketCacheSnapshot?.()?.NBA?.status==='available'&&
                       window.DS5ModelCards?.rosterStatus?.()==='ready'&&
                       (!expected||document.querySelector('#app-props-list [data-record-kind]'));
                    }""",arg=[day,expected_lines],timeout=25000)
                except BrowserTimeout:
                    pass
            host.wait_for_function("() => !!window.DamesToday?.unifySlate && window.DamesGoblinLines?.version()>0",timeout=20000)
            host.evaluate("() => window.DamesToday.refresh()")
            paginate_today(host,recovered=recovered_pagination)
            display=host.evaluate("""()=>{
              const el=document.querySelector('#app-props-status');
              const cards=[...document.querySelectorAll('#app-props-list [data-record-kind]')].filter(n=>n.getClientRects().length);
              const standard=cards.filter(n=>n.dataset.recordKind==='quote'&&n.dataset.marketTier!=='goblin');
              const goblins=cards.filter(n=>n.dataset.recordKind==='quote'&&n.dataset.marketTier==='goblin');
              const markets=standard.map(n=>{
                const group=n.closest('article');
                const value=[...n.querySelectorAll('dt')].find(t=>t.textContent==='Line')?.nextElementSibling?.textContent;
                return [group.dataset.gameId,n.dataset.sourcePlayer||group.querySelector('h4').textContent,n.dataset.stat,value?Number(value):null];
              });
              const helper=window.DamesGoblinLines,source=window.DS5DashboardSource(),now=Date.now();
              const alternateRows=helper?.records(helper.snapshot(),source,{day:el.dataset.day,now})||[];
              const expectedIds=new Set(alternateRows.map(r=>r.goblinCandidateId)),seenIds=new Set();
              let exactAlternates=true;
              for(const n of goblins){
                const group=n.closest('article'),row=alternateRows.find(r=>r.goblinCandidateId===n.dataset.offerId);
                const value=[...n.querySelectorAll('dt')].find(t=>t.textContent==='Line')?.nextElementSibling?.textContent;
                if(!row||seenIds.has(n.dataset.offerId)||String(row.game.id)!==group.dataset.gameId||
                   String(row.playerId)!==String(group.dataset.playerId)||String(row.playerId)!==n.dataset.sourcePlayerId||
                   row.player!==n.dataset.sourcePlayer||row.team!==n.dataset.sourceTeam||row.stat!==n.dataset.stat||
                   row.line!==Number(value)||n.querySelector('.ds5-nfl-lean')?.textContent.trim()!==(row.goblinSide===1?'More':'Less'))exactAlternates=false;
                seenIds.add(n.dataset.offerId);
              }
              exactAlternates=exactAlternates&&seenIds.size===expectedIds.size&&[...expectedIds].every(id=>seenIds.has(id));
              return {...el.dataset,visible:cards.length,visibleQuotes:standard.length+goblins.length,
                visibleStandardQuotes:standard.length,visibleGoblinQuotes:goblins.length,exactAlternates,
                visiblePlayers:[...document.querySelectorAll('#app-props-list .simple-player-card')].filter(n=>n.getClientRects().length).length,
                markets,fresh:window.DS5OfficialAvailability?.fresh?.()===true,notice:el.textContent};
            }""")
            visible={tuple(key) for key in display.pop("markets")}
            quotes,comparisons,estimates,forecasts=[int(display[k]) for k in ('quotes','comparisons','estimates','forecasts')]
            check("today_line_and_model_counts",today_counts_match(display),display)
            check("verified_goblin_lines_reach_today",display["exactAlternates"],{
                  "eligible":int(display["goblinQuotes"]),"rendered":display["visibleGoblinQuotes"]})
            counts_exact=(display["day"]==day and quotes==len(visible)==display["visibleStandardQuotes"]
                          and display["visible"]==display["visibleQuotes"]==quotes+display["visibleGoblinQuotes"])
            matching=expected<=visible and not excluded.intersection(visible)
            checked_generation=shared_quotes.get("generated_at")
            refreshed_board=False
            # The phone and the initial receipt can straddle a real board publication.
            # A single re-read must explain every displayed line exactly; no relaxations.
            if today and counts_exact and not matching:
                try:
                    latest=get("nba_odds_github_board.json")
                    report_now=get("injury_context.json")
                    verification_time=dt.datetime.now(dt.timezone.utc)
                    refreshed=exact_refresh_match(shared_quotes,latest,report_now,visible,day,verification_time)
                except (OSError, ValueError, TypeError):
                    refreshed=None
                if refreshed is not None:
                    today,expected,excluded=refreshed
                    expected_lines=len(expected)
                    checked_generation=latest["generated_at"]
                    refreshed_board=True
                    matching=True
            check("verified_lines_reach_today",not today or (counts_exact and matching),
                  {"verified_quotes":len(today),"distinct_player_markets":expected_lines+len(excluded),
                   "verified_out_markets":sorted(excluded),"missing_eligible_lines":sorted(expected-visible),
                   "checked_board_generated_at":checked_generation,"board_refreshed_mid_check":refreshed_board,
                   "board_lines":quotes,"comparisons":comparisons,
                   "estimates":estimates,"settled_standard_picks":sum(r.get("grade")=="GRADED"
                   and r.get("pickem_tier")=="standard" and r.get("standard_line_two_sided_verified") is True
                   and r.get("start") and stamp(r["start"]).astimezone(ZoneInfo("America/New_York")).date().isoformat()==display["day"] for r in saved)})
            if any(moment(q["event_start"])>now for q in today):
                check("current_official_injuries",display["fresh"],display["notice"])
            open_live_frame(host)
            parent_ok="Dame’s Picks" in host.title() and not parent_errors
        except Exception as error:
            parent_ok=False
            parent_errors.append(browser_error_summary(error))
        check("ds5_public_homepage_and_unified_workspace",parent_ok,
              {"title":host.title(),"errors":parent_errors[:6],"recovered_pagination":recovered_pagination})
        host.close()
        page=browser.new_page(viewport={"width":390,"height":844},device_scale_factor=2,is_mobile=True,has_touch=True,timezone_id="America/New_York")
        errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(f"{BASE}/dames-picks/classic.html?e2e={int(now.timestamp())}",wait_until="domcontentloaded",timeout=60000)
        page.wait_for_timeout(5000)
        if expected_upcoming_picks:
            try:
                page.wait_for_function("document.querySelectorAll('#board:not(.hidden) #cards button[data-id]').length > 0", timeout=45000)
            except Exception:
                pass  # Record a failed rendering check and screenshot below.
        running=page.evaluate("globalThis.__damesRunningAssets || {}")
        coverage=page.evaluate("(()=>{const x=document.querySelector('#coverage');return {visible:!!x&&!x.hidden&&!!x.textContent,text:x?.textContent||''}})()")
        cards=page.locator(BOARD_CARDS).count()
        footer_evidence=page.evaluate("""() => Array.from(
          document.querySelectorAll('#board:not(.hidden) #cards button[data-id]')).map(card => {
            const footer=card.querySelector('.classic-hit-estimate');
            const label=footer?.querySelector('span')?.textContent?.trim() || null;
            const value=footer?.querySelector('strong')?.textContent?.trim() || null;
            const player=card.closest('.classic-player-card')?.querySelector('h3')?.textContent?.trim() || null;
            return {player,label,value, line:!!card.querySelector('[data-metric=line]'),
                    projection:!!card.querySelector('[data-metric=projection]')};
          })""")
        # Fault injection against the actual deployed helper. Route only this
        # synthetic same-origin request; no provider request or data is changed.
        deadline_evidence=stalled_feed_deadline(page)
        check("deployed_stalled_feed_deadline",deadline_evidence.get("rejected") is True
              and deadline_evidence.get("error")=="Feed request timed out"
              and 80<=deadline_evidence.get("elapsed_ms",0)<3000,deadline_evidence)
        check("phone_has_no_horizontal_overflow",page.evaluate(
            "document.documentElement.scrollWidth <= innerWidth + 1"),{"width":390})
        # Bound screenshot size even when hundreds of cards are present.
        page.screenshot(path=str(OUT/"iphone-deployed.png"),full_page=False)
        under=page.locator(BOARD_CARDS).filter(has=page.locator('.classic-market-badge.under'))
        if under.count():
            under.first.click()
            page.locator('#detail-content .classic-market-badge.under').wait_for(timeout=10000)
            under_color=page.locator('#detail-content .classic-market-badge.under').evaluate(
                "el => getComputedStyle(el).backgroundColor")
            check("under_detail_is_red",under_color=="rgb(67, 31, 44)",{"color":under_color})
            page.screenshot(path=str(OUT/"under-player-detail.png"))
            page.locator('#back').click()
        else:
            report["checks"].append({"name":"under_detail_is_red","status":"SKIP",
                                     "details":{"reason":"No authentic Under card available"}})
        detail_evidence=[]
        for sport in ("NBA","NFL"):
            page.locator('[data-view="tracker"]').click()
            page.locator('[data-league="'+sport+'"]').click()
            try:
                page.locator(BOARD_CARDS).first.wait_for(timeout=15000)
                page.locator(BOARD_CARDS).first.click()
                page.locator('#detail:not(.hidden)').wait_for(timeout=10000)
                evidence=page.evaluate("""() => {
                    const hero=document.querySelector('#detail-content .hero');
                    return {player:document.querySelector('#player')?.textContent,
                            projection:!!hero, take_immediately_after_projection:
                            !!hero?.nextElementSibling?.classList.contains('take')};
                }""")
                tabs=page.locator('#markets button').evaluate_all("buttons => buttons.map(b => ({text:b.textContent, width:b.clientWidth, content_width:b.scrollWidth}))")
                check(sport.lower()+"_market_tab_labels_fit",bool(tabs) and
                      all(t["content_width"]<=t["width"]+1 for t in tabs),tabs)
                detail_evidence.append({"sport":sport,**evidence})
                page.screenshot(path=str(OUT/(sport.lower()+"-player-detail.png")))
                page.locator('#back').click()
                check(sport.lower()+"_player_detail_and_take",bool(evidence.get("projection"))
                      and bool(evidence.get("take_immediately_after_projection")),evidence)
            except Exception as error:
                check(sport.lower()+"_player_detail_and_take",False,{"error":str(error)[:400]})
                if page.locator('#back').is_visible():page.locator('#back').click()
            page.locator('[data-view="live"]').click()
            game_count=page.locator(BOARD_GAMES).count()
            if game_count:
                page.locator(BOARD_GAMES).first.click()
                text=page.locator('#detail-content').inner_text()
                check(sport.lower()+"_game_detail",'Full published player box score' in text,
                      {"games":game_count,"boxscore_section":'Full published player box score' in text})
                page.screenshot(path=str(OUT/(sport.lower()+"-game-detail.png")))
                page.locator('#back').click()
            else:
                check(sport.lower()+"_game_detail",False,{"games":0})
        browser.close()
    footer_details={"visible_board_cards":cards,"cards":footer_evidence[:12]}
    if cards:
        check("live_board_has_player_market_tiles",
              len(footer_evidence)==cards and
              all(x["player"] and x["line"] and x["projection"] and x["label"]=="Hit estimate"
                  and (x["value"]=="Not calibrated" or
                       bool(x["value"] and x["value"].endswith("%") and x["value"][:-1].isdigit()
                            and 0<=int(x["value"][:-1])<=100)) for x in footer_evidence),
              footer_details)
    else:
        report["checks"].append({"name":"live_board_has_player_market_tiles",
                                 "status":"SKIP","details":footer_details})
    check("executing_assets_match_repository_release",bool(running) and all(running.get(name)==expected_release for name in ("feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js")),running)
    check("no_browser_javascript_exceptions",not errors,errors[:8])
    check("board_cards_or_honest_empty_state",board_rendered(cards, expected_upcoming_picks),{"cards":cards,"nearby_games":len(nearby),"expected_upcoming_picks":expected_upcoming_picks})
    check("near_tip_saved_standard_lines",not [g for g in missing if g["minutes_to_tip"]<=30],
          {"missing":missing,"capture_due_minutes_before_tip":30,
           "sources":["original standard-line model ledger","shared standard quote board"],
           "scope":"Capture proof only; quote-only lines are not model predictions."})
    check("missing_games_disclosed",not missing or coverage["visible"],coverage)
    report["overall"]="FAIL" if any(c["status"]=="FAIL" for c in report["checks"]) else "PASS"
    (OUT/"iphone-deployed.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 1 if report["overall"]=="FAIL" else 0
if __name__=="__main__":raise SystemExit(main())
