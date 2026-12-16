"""Collect standard full-game NBA lines without credentials. Dry run unless --publish."""
import argparse
import re
from collections import defaultdict
from iphone_bot import nba_odds_github_collector as collector
from iphone_bot.nba_standard_quote_archive import PARTNER, moment, valid_quote
from iphone_bot.nba_market_projection_join import MARKETS
import json
from collections import Counter
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from iphone_bot.nba_odds_standard_source_probe import NoRedirect

URL="https://partner-api.prizepicks.com/projections"
def read_page(page, single_stat=True):
    scope = "&single_stat=true" if single_stat else ""
    url=f"{URL}?per_page=1000{scope}&league_id=7&page={page}"
    req=Request(url,headers={"User-Agent":"DamesPicks-NBA-Research/1.0","Accept":"application/json"})
    with build_opener(NoRedirect()).open(req,timeout=25) as reply:
        data=reply.read(16000001)
        if len(data)>16000000:raise ValueError("response too large")
        return json.loads(data)

MIN = collector.MIN
STATS = dict(zip(("Points", "Rebounds", "Assists", "Pts+Rebs+Asts"), collector.STANDARD_MARKETS))
LOOKAHEAD = 30 * 60 * MIN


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


def parse(row, included, games, now):
    def related(obj, key, kind):
        ref = obj["relationships"][key]["data"]
        if ref["type"] != kind:
            raise ValueError("unexpected relationship")
        return included[kind, str(ref["id"])]

    a = row["attributes"]
    market = STATS.get(a.get("stat_type"))
    if not market or a.get("odds_type") != "standard":
        return None, "other_market_or_tier"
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
    return (q, None) if valid_quote(q, now) else (None, "invalid_quote_or_timestamp")


def collect(games, fetch=read_page, clock=collector.clock):
    """Fail closed on an incomplete pagination sequence. Never follow payload URLs."""
    grouped = defaultdict(list)
    reasons = Counter()
    raw = Counter()
    raw_by_team = Counter()
    listed = set()
    raw_types = Counter()
    seen = set()
    page = 1
    while True:
        body = fetch(page)
        now = clock()
        meta = body["meta"]
        if page == 1:
            pages, total = meta["total_pages"], meta.get("total_count")
        if (type(pages) is not int or not 1 <= pages <= 6 or meta["current_page"] != page
                or meta["total_pages"] != pages or meta.get("total_count") != total
                or not isinstance(body["data"], list) or (pages > 1 and not body["data"])):
            raise ValueError("invalid pagination")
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
            try:
                ref = str(row["relationships"]["game"]["data"]["id"])
                if ref in fixtures_by_id:
                    raw[fixtures_by_id[ref]] += 1
                raw_types[str(row["attributes"].get("allowed_wager_types"))] += 1
                raw_by_team[str(row["attributes"].get("description"))] += 1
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
                        raw_games=dict(raw), listed_games=sorted(listed),
                        raw_sides=dict(raw_types), opponents=dict(raw_by_team))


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


def run(publish=False):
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
        interval = 12 if nearest-now <= 360*MIN else 55
        if publish and last and last > now-interval*MIN and not last < nearest-45*MIN <= now:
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
        collector.persist(state)
        return
    now = collector.clock()
    existing = {collector.snapshot_key(q):q for q in state["quotes"]}
    changes = [q for q in rows if due(existing.get(collector.snapshot_key(q)), q, now)]
    changes = collector.attach_published_models(changes, schedule, now)
    if not publish:
        missing = Counter((q["provider_team"], q["player"]) for q in changes if not q.get("model_attachment"))
        print("NBA_UNMATCHED", missing.most_common(30))
        unfiltered, diagnostic = collect(games,fetch=lambda page:read_page(page,False))
        print("NBA_UNFILTERED", diagnostic, dict(Counter(q["canonical_game_id"] for q in unfiltered)))
    receipt.update(games={}, last_success=receipt["checked_at"], new_observations=len(changes))
    print("NBA_VALIDATION", receipt)
    for (away, home, start), g in games.items():
        gid = str(g["id"])
        subset = [q for q in rows if q["canonical_game_id"] == gid]
        teams = sorted({q["provider_team"] for q in subset})
        counts = Counter(q["market_key"] for q in subset)
        markets = {key:counts[key] for key in MARKETS}
        receipt["games"][gid] = dict(start=start.isoformat(), teams=teams, markets=markets,
                                     listed=gid in receipt["listed_games"], raw=receipt["raw_games"].get(gid,0),
                                     missing_teams=sorted({away, home}-set(teams)))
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
    run(parser.parse_args().publish)
