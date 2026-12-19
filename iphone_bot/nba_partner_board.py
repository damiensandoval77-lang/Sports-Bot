"""Collect standard full-game NBA lines without credentials. Dry run unless --publish."""
import argparse
import re
from collections import defaultdict
from iphone_bot import nba_odds_github_collector as collector
from iphone_bot.nba_standard_quote_archive import PARTNER, moment, valid_quote
from iphone_bot.nba_market_projection_join import MARKETS
from iphone_bot.nba_partner_scope import SCHEMA as SCOPE_SCHEMA, SCOPE, valid_scope_quote
import json
from collections import Counter
from urllib.request import Request, build_opener
from iphone_bot.nba_odds_standard_source_probe import NoRedirect

URL="https://partner-api.prizepicks.com/projections"
def read_page(page):
    url=f"{URL}?per_page=1000&single_stat=true&league_id=7&page={page}"
    req=Request(url,headers={"User-Agent":"DamesPicks-NBA-Research/1.0","Accept":"application/json"})
    with build_opener(NoRedirect()).open(req,timeout=25) as reply:
        data=reply.read(16000001)
        if len(data)>16000000:raise ValueError("response too large")
        return json.loads(data)

MIN = collector.MIN
STATS = dict(zip(("Points", "Rebounds", "Assists", "Pts+Rebs+Asts"), collector.STANDARD_MARKETS))
LOOKAHEAD = 30 * 60 * MIN
TRANSPORT_ERRORS = frozenset({"TimeoutError", "URLError", "ConnectionError",
    "ConnectionResetError", "ConnectionAbortedError", "ConnectionRefusedError", "RemoteDisconnected"})


def fixtures(schedule, now):
    stamp = moment(schedule.get("generated_at"))
    if (schedule.get("coverage_complete") is not True or not stamp
            or not stamp <= now <= stamp+720*MIN):
        raise ValueError("invalid schedule")
    matches = defaultdict(list)
    for g in schedule["games"]:
        start = moment(g.get("start"))
        if (g.get("game_state") == "pre" and start and 2*MIN <= start-now <= LOOKAHEAD
                and re.fullmatch(r"(?:401\d{6}|002\d{7})", str(g.get("id")))):
            matches[g["away_abbreviation"], g["home_abbreviation"], start].append(g)
    if any(len(v) != 1 for v in matches.values()):
        raise ValueError("duplicate schedule")
    return {k:v[0] for k,v in matches.items()}


def parse(row, included, games, now, *, raw_scope=False):
    def related(obj, key, kind):
        ref = obj["relationships"][key]["data"]
        if ref["type"] != kind:
            raise ValueError("unexpected relationship")
        return included[kind, str(ref["id"])]

    a = row["attributes"]
    stat = a.get("stat_type")
    market = STATS.get(stat)
    if (not market and not raw_scope) or a.get("odds_type") != "standard":
        return None, "other_market_or_tier"
    # New side-labelled payloads cannot smuggle an alternate into the existing
    # two-sided standard contract even if the row-level label says standard.
    selections = a.get("selections", [])
    if (not isinstance(selections, list) or any(not isinstance(s, dict)
            or s.get("tier") != "standard" or s.get("available") is not True for s in selections)
            or any((side+"_tier" in a or side+"_available" in a)
                and (a.get(side+"_tier") != "standard" or a.get(side+"_available") is not True)
                for side in ("more", "less"))):
        return None, "nonstandard_side_metadata"
    if (row["type"] != "projection" or a.get("allowed_wager_types") != "under_or_over"
            or a.get("is_promo") is not False or a.get("is_live") is not False
            or a.get("in_game") is not False or a.get("status") != "pre_game"
            or a.get("projection_type") != "Single Stat" or a.get("event_type") != "team"
            or any(a.get(k) is not None for k in ("discount_name","discount_percentage","flash_sale_line_score"))):
        return None, "ineligible_offer"
    player = related(row, "new_player", "new_player")
    p = player["attributes"]
    game = related(row, "game", "game")
    g = game["attributes"]
    if (str(related(row, "league", "league")["id"]) != "7" or p.get("league") != "NBA"
            or p.get("combo") is not False or related(row, "duration", "duration")["attributes"]["name"] != "Full"
            or g.get("is_live") is not False or g.get("status") not in ("scheduled", "created")):
        return None, "not_full_game_single_player"
    away, home = (related(game, side+"_team_data", "team")["attributes"]["abbreviation"]
                  for side in ("away", "home"))
    tip = moment(g.get("start_time"))
    fixture = games.get((away, home, tip))
    if not fixture or not now+2*MIN <= tip or {p.get("team"), a.get("description")} != {away, home}:
        return None, "fixture_or_team"
    label = p.get("name")
    if (not isinstance(label, str) or not 1 < len(label.strip()) <= 100
            or not all(c.isalpha() or c in " .-'’ʼ" for c in label)):
        return None, "invalid_label"
    q = dict(league="NBA", source=PARTNER, bookmaker="prizepicks", event_id="pp:"+str(game["id"]),
             canonical_game_id=str(fixture["id"]), event_start=tip.isoformat(),
             matchup=fixture["away"]+" @ "+fixture["home"], player=label.strip(),
             provider_player_id=str(player["id"]), provider_projection_id=str(row["id"]),
             provider_team=p["team"], provider_opponent=a["description"],
             provider_updated_at=a.get("updated_at"), provider_start_time=a.get("start_time"),
             market_key=market, line=a["line_score"], observed_at=now.isoformat(), captured_at=now.isoformat(),
             is_standard=True, odds_type=a["odds_type"], allowed_wager_types=a["allowed_wager_types"],
             is_promo=False, duration="Full", player_identity_verified=False,
             model_projection=None, hit_estimate=None, grade=None)
    if raw_scope:
        q.update(raw_stat_type=stat, quote_only=market is None)
        return (q, None) if valid_scope_quote(q, now) else (None, "invalid_quote_or_timestamp")
    return (q, None) if valid_quote(q, now) else (None, "invalid_quote_or_timestamp")


def collect(games, fetch=read_page, clock=collector.clock):
    """Fail closed on an incomplete pagination sequence. Never follow payload URLs."""
    from iphone_bot import prizepicks_goblin_scope as goblin
    grouped = defaultdict(list)
    goblin_rows, goblin_reasons = [], Counter()
    reasons = Counter()
    raw = Counter()
    breakdown = defaultdict(Counter)
    listed = set()
    seen = set()
    scope_rows, page_counts, page_observations = [], [], []
    nonstandard = unclassified = 0
    page = 1
    while True:
        body = fetch(page)
        now = clock()
        meta = body["meta"]
        if page == 1:
            pages, total = meta["total_pages"], meta.get("total_count")
        if (type(pages) is not int or not 1 <= pages <= 6 or meta["current_page"] != page
                or type(meta["current_page"]) is not int
                or meta["total_pages"] != pages or meta.get("total_count") != total
                or (total is not None and (type(total) is not int or total < 0))
                or not isinstance(body["data"], list) or (pages > 1 and not body["data"])):
            raise ValueError("invalid pagination")
        page_counts.append(len(body["data"]))
        included = {}
        for obj in body["included"]:
            key = obj["type"], str(obj["id"])
            if key in included and included[key] != obj:
                raise ValueError("inconsistent related records")
            included[key] = obj
        fixtures_by_id = {}
        for (kind, key), obj in included.items():
            if kind != "game":
                continue
            try:
                a, h = (included["team", str(obj["relationships"][side+"_team_data"]["data"]["id"])]
                        ["attributes"]["abbreviation"] for side in ("away","home"))
                game = games.get((a,h,moment(obj["attributes"]["start_time"])))
                if game:
                    fixtures_by_id[key] = str(game["id"])
                    listed.add(str(game["id"]))
            except (KeyError, TypeError, AttributeError):
                continue
        for row in body["data"]:
            rid = str(row["id"])
            if rid in seen:
                raise ValueError("repeated projection")
            seen.add(rid)
            attributes = row.get("attributes")
            tier = attributes.get("odds_type") if isinstance(attributes,dict) else None
            # Preserve side-specific alternates from this same response, outside
            # the standard quote and learning contracts. No additional request.
            try:
                alternate, rejection = goblin.parse(row, included, games, now)
            except (KeyError, ValueError, AttributeError, TypeError):
                alternate, rejection = [], "malformed"
            goblin_rows.extend(alternate)
            if rejection:
                goblin_reasons[rejection] += 1
            if tier == "standard":
                try:
                    scoped, exclusion = parse(row,included,games,now,raw_scope=True)
                except (KeyError,ValueError,AttributeError,TypeError):
                    scoped, exclusion = None, "malformed"
                scope_rows.append(dict(provider_projection_id=rid,quote=scoped,reason=exclusion))
            elif isinstance(tier,str) and tier:
                nonstandard += 1
            else:
                unclassified += 1
            try:
                ref = str(row["relationships"]["game"]["data"]["id"])
                if ref in fixtures_by_id:
                    gid = fixtures_by_id[ref]
                    raw[gid] += 1
                    a = row["attributes"]
                    category = ("other_tier" if a.get("odds_type")!="standard" else
                                "other_stat" if a.get("stat_type") not in STATS else
                                "one_sided_or_unspecified" if a.get("allowed_wager_types")!="under_or_over" else
                                "standard_candidate")
                    breakdown[gid][category] += 1
            except (KeyError, TypeError, AttributeError):
                pass
            try:
                q, reason = parse(row, included, games, now)
            except (KeyError, ValueError, AttributeError, TypeError):
                q, reason = None, "malformed"
            if reason:
                reasons[reason] += 1
            else:
                grouped[collector.snapshot_key(q)].append(q)
        # Preserve the actual response sequence even when the provider does
        # not publish a total_count. These are observed IDs and page clocks,
        # not an assertion that the endpoint exposes its whole catalogue.
        page_observations.append(dict(current_page=meta["current_page"], total_pages=pages,
            declared_total_count=total, observed_at=now.isoformat(),
            returned_projection_ids=[str(row["id"]) for row in body["data"]]))
        if page == pages:
            break
        page += 1
    if total is not None and total != len(seen):
        raise ValueError("incomplete result")
    result = []
    for quotes in grouped.values():
        if len(quotes) == 1 and moment(quotes[0]["event_start"]) >= now+2*MIN:
            result.append(quotes[0])
        else:
            reasons["ambiguous_or_closing"] += len(quotes)
    return result, dict(checked_at=now.isoformat(), status="observed", pages=pages,
                        raw=len(seen), rejected=dict(reasons), accepted=len(result), provider_board_complete=False,
                        raw_scope_receipt=dict(schema=SCOPE_SCHEMA,source_scope=SCOPE,checked_at=now.isoformat(),
                            declared_pages=pages,declared_total_count=total,page_counts=page_counts,returned_rows=len(seen),
                            page_observations=page_observations,
                            nonstandard_rows=nonstandard,unclassified_rows=unclassified,standard_rows=scope_rows),
                        goblin_scope_receipt=dict(schema=goblin.SCHEMA, status="observed", source=PARTNER,
                            sport="NBA", checked_at=now.isoformat(), provider_board_complete=False,
                            returned_rows=len(seen), candidates=[q for q in goblin_rows
                                if moment(q["start"]) >= now+2*MIN], rejected=dict(goblin_reasons)),
                        raw_games=dict(raw), listed_games=sorted(listed),
                        offer_types={gid:dict(counts) for gid,counts in breakdown.items()})


def due(old, q, now):
    if not old or old["source"] != PARTNER or old["line"] != q["line"]:
        return True
    captured = moment(old["captured_at"])
    tip = moment(q["event_start"])
    # Archive offer changes immediately and independently re-observe before lock.
    if now >= tip-45*MIN > captured or now >= tip-6*60*MIN > captured:
        return True
    interval = 18 if tip-now <= 90*MIN else 55 if tip-now <= 360*MIN else 180
    return now-captured >= interval*MIN


def missing_market_since(previous, gid, current, checked):
    """Only carry a zero through consecutive successful checks of the same game."""
    last = moment(previous.get("checked_at"))
    prior = previous.get("games", {}).get(gid, {})
    start = moment(current.get("start"))
    same = (previous.get("status")=="observed" and last and last < checked <= last+120*MIN
            and start and moment(prior.get("start"))==start
            and set(prior.get("teams", []))==set(current["teams"]) and len(current["teams"])==2)
    gaps = {}
    for m, n in current["markets"].items():
        if n:
            continue
        since = checked
        if same and prior.get("markets", {}).get(m)==0:
            first = moment(prior.get("missing_market_since", {}).get(m))
            since = first if first and first <= last else last
        gaps[m] = since.isoformat()
    return gaps


def refresh_interval(games, previous, now):
    """Keep checking partial slates at the normal quarter-hour wakes."""
    if not games:
        return 55
    if previous.get("status") == "unavailable":
        code = previous.get("http_status")
        transient = (type(code) is int and 500 <= code <= 599 if code is not None
                     else previous.get("error") in TRANSPORT_ERRORS)
        # An outage is not a new source observation. Distant-slate short recovery
        # requires a recent genuine success; repeated failures cannot renew this
        # ninety-minute window. Explicit denials/rate limits keep the cooldown.
        success, failed = map(moment, (previous.get("last_success"), previous.get("checked_at")))
        if transient and success and failed and success <= failed <= now <= success+90*MIN:
            return 12
        return 55
    if min(key[2] for key in games)-now <= 360*MIN:
        return 12
    if previous.get("status") != "observed":
        return 55
    active_days = set()
    empty_days = set()
    for (_,_,tip), game in games.items():
        if tip-now > collector.GAP_LOOKAHEAD:
            continue
        info = previous.get("games",{}).get(str(game["id"]),{})
        day = tip.astimezone(collector.ET).date()
        if moment(info.get("start")) == tip and any(info.get("markets",{}).values()):
            active_days.add(day)
            if any(not info["markets"].get(key) for key in MARKETS):
                return 12
        else:
            empty_days.add(day)
    if active_days & empty_days:
        return 12
    # Explicit, still-upcoming Goblin sides have a 30-minute freshness gate.
    # Reuse the existing quarter-hour wake and the same free page sequence;
    # do not leave them stale for the second half of each hourly interval.
    # No independent alternate-line request or failed-source cooldown bypass.
    from iphone_bot import prizepicks_goblin_scope as goblin
    receipt = previous.get("goblin_scope_receipt", {})
    checked = moment(previous.get("checked_at"))
    if (isinstance(receipt, dict) and receipt.get("schema") == goblin.SCHEMA
            and receipt.get("status") == "observed" and receipt.get("source") == PARTNER
            and receipt.get("sport") == "NBA" and checked and checked <= now
            and checked == moment(receipt.get("checked_at"))
            and isinstance(receipt.get("candidates"), list)):
        active = {(str(g["id"]), tip, away, home) for (away, home, tip), g in games.items()
                  if 2*MIN <= tip-now <= collector.GAP_LOOKAHEAD}
        for q in receipt["candidates"]:
            if (goblin.valid_quote(q, now) and moment(q["captured_at"]) == checked
                    and (q["game_id"], moment(q["start"]), q.get("away_team"), q.get("home_team")) in active):
                return 25
    return 55


def partial_rechecks(rows, attempts, now):
    """Keep evidence current through the first backup decision for a partial game."""
    markets = defaultdict(set)
    teams = defaultdict(set)
    claimed = {a.get("canonical_id") for a in attempts}
    for q in rows:
        gid = q["canonical_game_id"]
        tip = moment(q["event_start"])
        if (gid not in claimed and collector.COLLECTION_LOOKAHEAD+15*MIN < tip-now <= collector.GAP_LOOKAHEAD):
            markets[gid].add(q["market_key"])
            teams[gid].add(q["provider_team"])
    return {gid for gid in markets if len(teams[gid])==2 and markets[gid] < set(MARKETS)}


def select_observations(existing, observed, injuries, now, rechecks=()):
    """Only a fresh partner quote can carry a new pretip comparison."""
    from iphone_bot.nba_market_projection_join import availability
    from iphone_bot.nba_prospective_comparisons import valid_comparison
    events = Counter()
    changes = []
    for q in observed:
        old = existing.get(collector.snapshot_key(q))
        captured = moment(q.get("captured_at"))
        tip = moment(q.get("event_start"))
        if (not tip or not captured or not captured <= now < tip or not valid_quote(q, now)
                or (old and captured <= moment(old["captured_at"]))):
            continue
        # A distant unchanged offer normally waits three hours between saves.
        # Backup decisions require observations no older than 90 minutes.
        normal = due(old, q, now) or (q["canonical_game_id"] in rechecks
                                      and now-moment(old["captured_at"]) >= 75*MIN)
        before = (old or {}).get("model_attachment") or {}
        after = q.get("model_attachment") or {}
        prior = before.get("availability") or {}
        current = after.get("availability") or {}
        reason = None
        if old and before and not after:
            # OUT rows deliberately have no new model attachment.
            current = availability(injuries, before, tip, captured)
        issued = moment(current.get("observed_at"))
        previous = moment(prior.get("observed_at"))
        state = current.get("status")
        identity = (not before or not after or
                    (before["player_id"],before["team"])==(after["player_id"],after["team"]))
        trusted = (old and identity and issued and issued <= captured and captured-issued <= 90*MIN
                   and (not previous or issued >= previous)
                   and (not after or valid_comparison(q, now)))
        if trusted and state=="OUT" and before and not after:
            reason = "out_withheld"
        elif trusted and after and state in ("QUESTIONABLE","DOUBTFUL","conflicting"):
            if prior.get("status") != state:
                reason = "estimate_paused"
        elif trusted and after and state in ("AVAILABLE","PROBABLE"):
            if (not previous or issued > previous) and prior.get("status")!=state:
                reason = "cleared" if prior.get("status") in ("QUESTIONABLE","DOUBTFUL") else "status_updated"
            elif before:
                first = moment(before.get("forecast_captured_at"))
                latest = moment(after.get("forecast_captured_at"))
                if first and latest and previous and first < previous <= latest:
                    reason = "post_report_forecast"
                elif not before.get("probability") and after.get("probability"):
                    reason = "estimate_restored"
        # A model that did not exist at the earlier quote must wait for a
        # genuinely new provider response. Once that response is here, the
        # normal same-line save interval must not discard its first eligible
        # comparison. Earlier source/archive records remain unchanged.
        if (reason is None and old and not before and after
                and valid_comparison(q, now)):
            reason = "first_eligible_forecast"
        if normal or reason:
            changes.append(q)
            if reason:
                events[reason] += 1
                if after.get("probability"):
                    events["with_estimate"] += 1
    return changes, dict(events)


def run(publish=False, injury_refresh=False):
    state = collector.safe_state(json.loads(collector.BOARD.read_text()))
    schedule = json.loads(collector.SCHEDULE.read_text())
    now = collector.clock()
    previous = state.get("partner_coverage", {})
    last = moment(previous.get("checked_at"))
    try:
        games = fixtures(schedule, now)
        if not games:
            print("No upcoming NBA games in window")
            return
        nearest = min(k[2] for k in games)
        interval = refresh_interval(games, previous, now)
        has_gap_proof = "listed_games" in previous or previous.get("status")=="unavailable"
        # Fresh model/near-tip checks may refresh a successful observation, but
        # neither exception may bypass an explicit failure cooldown.
        refresh_exception = previous.get("status") == "observed" and (
            injury_refresh or last and last < nearest-45*MIN <= now)
        if publish and has_gap_proof and last and last > now-interval*MIN and not refresh_exception:
            print("Previous PrizePicks observation within collection interval")
            return
        rows, receipt = collect(games)
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        print("::warning::NBA partner unavailable", type(exc).__name__, getattr(exc,"code",""))
        if not publish:
            raise
        state["partner_coverage"] = dict(checked_at=collector.clock().isoformat(),
            status="unavailable", error=type(exc).__name__, provider_board_complete=False,
            last_success=previous.get("last_success"))
        code = getattr(exc, "code", None)
        if type(code) is int and 100 <= code <= 599:
            state["partner_coverage"]["http_status"] = code
        collector.persist(state)
        return
    now = collector.clock()
    existing = {collector.snapshot_key(q):q for q in state["quotes"]}
    from iphone_bot.nba_market_projection_join import published_injuries
    injuries = published_injuries(now)
    observed = collector.attach_published_models(rows, schedule, now, injuries=injuries)
    rechecks = partial_rechecks(rows, state["attempts"], now)
    changes, events = select_observations(existing, observed, injuries, now, rechecks)
    receipt["availability_refresh"] = dict(report_issued_at=injuries.get("report_issued_at"),
                                           after_model_refresh=injury_refresh, events=events)
    if not publish:
        missing = Counter((q["provider_team"], q["player"]) for q in changes if not q.get("model_attachment"))
        print("NBA_UNMATCHED", missing.most_common(30))
    receipt.update(games={}, last_success=receipt["checked_at"], new_observations=len(changes))
    print("NBA_VALIDATION", {k:v for k,v in receipt.items() if k!="raw_scope_receipt"})
    for (away, home, start), g in games.items():
        gid = str(g["id"])
        subset = [q for q in rows if q["canonical_game_id"] == gid]
        teams = sorted({q["provider_team"] for q in subset})
        counts = Counter(q["market_key"] for q in subset)
        markets = {key:counts[key] for key in MARKETS}
        receipt["games"][gid] = dict(start=start.isoformat(), teams=teams, markets=markets,
                                     listed=gid in receipt["listed_games"], raw=receipt["raw_games"].get(gid,0),
                                     missing_teams=sorted({away, home}-set(teams)))
        current = receipt["games"][gid]
        current["missing_market_since"] = missing_market_since(previous, gid, current, moment(receipt["checked_at"]))
        # Preserve original observations, but identify anything not returned
        # this time so the app cannot call a withdrawn line current.
        returned = {collector.snapshot_key(q) for q in subset}
        current["saved_only_ids"] = sorted(q["provider_projection_id"] for key,q in existing.items()
            if q.get("source")==PARTNER and q.get("canonical_game_id")==gid
            and moment(q["event_start"])==start and key not in returned)
        if not subset:
            current["reason"] = ("fixture_not_listed" if not current["listed"] else
                                 "no_offers_returned" if not current["raw"] else "no_eligible_standard_lines")
            last_game = previous.get("games",{}).get(gid,{})
            if (previous.get("status")=="observed" and last and last<now<=last+120*MIN
                    and moment(last_game.get("start"))==start and last_game.get("markets")==markets
                    and last_game.get("teams")==[]):
                current["empty_since"] = last_game.get("empty_since",last.isoformat())
            else:
                current["empty_since"] = receipt["checked_at"]
            print("NBA_GAP",gid,current["reason"],receipt["offer_types"].get(gid,{}))
        models = sum(bool(q.get("model_attachment")) for q in changes if q["canonical_game_id"] == gid)
        print("NBA_GAME", gid, away, home, teams, list(markets.values()), "new matches", models)
    state["partner_coverage"] = receipt
    if changes:
        state["quotes"] = collector.merge_snapshot(state["quotes"], changes, now)
        state["generated_at"] = now.isoformat()
    if publish:
        collector.persist(state)
    else:
        from iphone_bot.nba_prospective_comparisons import valid_comparison
        if any(not valid_comparison(q, now) for q in changes if q.get("model_attachment")):
            raise ValueError("invalid comparison")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--injury-refresh", action="store_true")
    args = parser.parse_args()
    run(args.publish, args.injury_refresh)
