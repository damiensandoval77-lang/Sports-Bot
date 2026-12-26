"""Prospective, source-preserving sportsbook receipts from the guarded collector.

No network calls, prices inferred from lines, fuzzy player joins, or historical
backfill. These are reference prices for research, never offered DFS payouts.
"""
import copy
import datetime as dt
from iphone_bot.odds_credit_policy import base_daily_limit, MONTHLY_LIMIT
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from iphone_bot.nba_market_projection_join import MARKETS, name, team
from iphone_bot.nba_prospective_comparisons import valid_comparison
from iphone_bot.nba_standard_quote_archive import moment

SCHEMA = "DAMES_MARKET_QUOTES_V1"
RECEIPT_SCHEMA = "DAMES_MARKET_QUOTE_RECEIPT_V1"
STATUS_SCHEMA = "DAMES_MARKET_QUOTE_COLLECTION_V1"
BOOKMAKERS = ("prizepicks", "fanduel", "draftkings", "betmgm")
SPORTSBOOKS = BOOKMAKERS[1:]
NFL_MARKETS = {"player_reception_yds": "REC_YDS"}
SPORT_MARKETS = {"NBA": MARKETS, "NFL": NFL_MARKETS}
SPORT_KEYS = {"NBA": "basketball_nba", "NFL": "americanfootball_nfl"}
# Exact official team names, shared with the existing verified gamebook path.
# LA is nflverse's current Rams code; there are no fuzzy franchise joins.
NFL_TEAMS = {"ARI":"Arizona Cardinals","ATL":"Atlanta Falcons","BAL":"Baltimore Ravens","BUF":"Buffalo Bills",
    "CAR":"Carolina Panthers","CHI":"Chicago Bears","CIN":"Cincinnati Bengals","CLE":"Cleveland Browns",
    "DAL":"Dallas Cowboys","DEN":"Denver Broncos","DET":"Detroit Lions","GB":"Green Bay Packers",
    "HOU":"Houston Texans","IND":"Indianapolis Colts","JAX":"Jacksonville Jaguars","KC":"Kansas City Chiefs",
    "LA":"Los Angeles Rams","LAC":"Los Angeles Chargers","LV":"Las Vegas Raiders","MIA":"Miami Dolphins",
    "MIN":"Minnesota Vikings","NE":"New England Patriots","NO":"New Orleans Saints","NYG":"New York Giants",
    "NYJ":"New York Jets","PHI":"Philadelphia Eagles","PIT":"Pittsburgh Steelers","SEA":"Seattle Seahawks",
    "SF":"San Francisco 49ers","TB":"Tampa Bay Buccaneers","TEN":"Tennessee Titans","WAS":"Washington Commanders"}
# Official v4: up to ten explicit bookmakers count as one region; the billed
# markets are the unique markets returned. Same maximum is not zero marginal cost.
COST_DOC = "https://the-odds-api.com/liveapi/guides/v4/"
BOOK_DOC = "https://the-odds-api.com/sports-odds-data/bookmaker-apis.html"
PRICE_FORMAT = "american"
QUOTE_PATH = Path("data/model_lab/market_quotes.json")
RAW_FOLDER = Path("data/model_lab/market_quote_receipts")
STATUS_PATH = Path("docs/market_quote_collection.json")
RETENTION_DAYS = 90
MAX_QUOTES = 20000
MAX_RAW_FILES = 1500
UTC = dt.timezone.utc


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _fixture(schedule, gid):
    games = schedule.get("games", []) if isinstance(schedule, dict) else []
    matches = [g for g in games if isinstance(g, dict) and str(g.get("id")) == str(gid)]
    return matches[0] if len(matches) == 1 else None


def identity_pool(rows, schedule, now, sport="NBA"):
    """Reuse verified prospective identities, independently of a moved threshold.

    The source row's original attachment is validated in full. A previously
    attached player/stat identity does not need to be bought again merely
    because the sportsbook and PrizePicks now offer different thresholds.
    """
    if sport == "NFL":
        return nfl_identity_pool(rows, schedule, now)
    if sport != "NBA":
        return {}
    pool = defaultdict(dict)
    for q in rows if isinstance(rows, list) else []:
        if not isinstance(q, dict):
            continue
        try:
            if not valid_comparison(q, now):
                continue
            x = q["model_attachment"]
            gid = str(q["canonical_game_id"])
            g = _fixture(schedule, gid)
            tip = moment(g.get("start")) if g else None
            if (not g or g.get("game_state") != "pre" or not tip or now >= tip
                    or moment(x["forecast_start"]) != tip
                    or [x.get("away_team"), x.get("home_team")] !=
                       [g.get("away_abbreviation"), g.get("home_abbreviation")]):
                continue
            proof = dict(pid=str(x["player_id"]), team=x["team"], stat=x["stat"],
                player=x["forecast_player"], game=gid, start=tip.isoformat(),
                identity_method=x["identity_method"], model_reference=x.get("model_reference"),
                identity_observed_at=x["attached_at"], source_player=q["player"],
                source_quote_digest=digest(q))
            # Both names are verified by the existing full-name/explicit-alias
            # proof. Suffixes and nicknames are never removed automatically.
            for label in {name(q["player"]), name(x["forecast_player"])}:
                if label:
                    key = (gid, q["market_key"], label)
                    pool[key][(proof["pid"], proof["team"])] = proof
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return {key: next(iter(matches.values())) for key, matches in pool.items() if len(matches) == 1}


def read_frozen_identity_rows(root, now):
    """Use actual original source proofs if the current PP board drops a player.

    This reads the existing prospective source archive, including PASS rows. It
    does not recreate an old price from today's model or attach a postgame ID.
    """
    from iphone_bot.nba_prospective_comparisons import ARCHIVE, SCHEMA as ORIGINAL_SCHEMA, identity
    try:
        archive = json.loads((Path(root) / ARCHIVE).read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(archive, dict) or archive.get("schema") != ORIGINAL_SCHEMA:
        return []
    rows = []
    for record in archive.get("records", []) if isinstance(archive.get("records"), list) else []:
        if not isinstance(record, dict):
            continue
        q, frozen = record.get("quote"), moment(record.get("frozen_at"))
        try:
            if (frozen and frozen <= now and valid_comparison(q, frozen) and valid_comparison(q, now)
                    and record.get("source_sha256") == digest(q)
                    and record.get("comparison_id") == identity(q)):
                rows.append(q)
        except (TypeError, ValueError, KeyError):
            continue
    return rows


def nfl_identity_pool(rows, schedule, now):
    """Exact scheduled fixture + full player name + upstream canonical player ID."""
    pool = defaultdict(dict)
    for card in rows if isinstance(rows, list) else []:
        if not isinstance(card, dict):
            continue
        gid = card.get("game")
        game = _fixture(schedule, gid)
        start = moment(game.get("start")) if game else None
        observed, captured, frozen = (moment(card.get(k)) for k in ("observed", "capture", "identity_frozen_at"))
        if (not game or game.get("game_state") != "pre" or not start or moment(card.get("start")) != start
                or not all((observed, captured, frozen)) or not observed <= captured <= frozen <= now < start
                or now-frozen > dt.timedelta(days=7)
                or card.get("sport") != "NFL" or card.get("stat") != "REC_YDS"
                or card.get("is_standard") is not True or card.get("bookmaker") != "prizepicks"
                or card.get("period") != "full_game" or str(card.get("source", "")).casefold() not in ("prizepicks", "prizepicks_partner")
                or not re.fullmatch(r"00-\d{7}", str(card.get("pid", "")))
                or not isinstance(card.get("player"), str) or len(card["player"].split()) < 2
                or not isinstance(card.get("quote_id"), str) or not card["quote_id"]
                or not isinstance(card.get("identity_source_digest"), str)
                or not finite(card.get("line")) or not 0 <= card["line"] < 500
                or card.get("team") not in (game.get("away_abbreviation"), game.get("home_abbreviation"))):
            continue
        expected_opp=game["home_abbreviation"] if card["team"]==game["away_abbreviation"] else game["away_abbreviation"]
        if card.get("opp") is not None and card["opp"] != expected_opp:
            continue
        proof=dict(pid=card["pid"],team=card["team"],stat="REC_YDS",player=card["player"],game=gid,
            start=start.isoformat(),identity_method="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_START_FROM_VERIFIED_UPSTREAM",
            identity_observed_at=frozen.isoformat(),source_player=card["player"],
            source_quote_digest=card["identity_source_digest"],identity_source=card.get("identity_source"),
            source_quote_id=card["quote_id"])
        pool[(gid,"player_reception_yds",name(card["player"]))][(card["pid"],card["team"])]=proof
    return {key:next(iter(values.values())) for key,values in pool.items() if len(values)==1}


def read_nfl_context(root, now):
    """Read the existing verified NFL schedule/cards; never scrape a new roster."""
    root=Path(root)
    unavailable=dict(status="unavailable_inputs",reason="Verified NFL schedule and exact source identities are unavailable",schedule=None,identities=[])
    try:
        saved=json.loads((root/"docs/nfl/data/schedule_2026.json").read_text())
    except (OSError,ValueError):
        return unavailable
    at=moment(saved.get("generated_at")) if isinstance(saved,dict) else None
    if (not at or not at<=now<=at+dt.timedelta(hours=24) or saved.get("source")!="nflverse/nfldata games.csv"
            or not isinstance(saved.get("games"),list) or saved.get("game_count")!=len(saved["games"])):
        return dict(unavailable,reason="NFL schedule is stale, incomplete or has unknown provenance")
    games=[]
    for g in saved["games"]:
        if not isinstance(g,dict):continue
        gid=g.get("game_id");tip=moment(g.get("kickoff_utc"));home=g.get("home");away=g.get("away")
        if (not isinstance(gid,str) or not re.fullmatch(r"\d{4}_\d{2}_[A-Z]{2,3}_[A-Z]{2,3}",gid)
                or not isinstance(home,str) or not isinstance(away,str)
                or gid.split("_")[-2:]!=[away,home] or home not in NFL_TEAMS or away not in NFL_TEAMS
                or home==away or not tip or g.get("status")!="scheduled"
                or g.get("home_score") is not None or g.get("away_score") is not None):
            continue
        games.append(dict(id=gid,start=tip.isoformat(),home=NFL_TEAMS[home],away=NFL_TEAMS[away],
            home_abbreviation=home,away_abbreviation=away,game_state="pre"))
    # Duplicate canonical fixtures are ambiguity, never silently last-write-wins.
    counts=Counter(g["id"] for g in games)
    games=[g for g in games if counts[g["id"]]==1]
    schedule=dict(generated_at=at.isoformat(),coverage_complete=True,games=games,source=saved["source"])
    identities=[]
    try:
        report=json.loads((root/"docs/model_learning.json").read_text())
        generated=moment(report.get("generated")) if isinstance(report,dict) else None
        if (report.get("schema")=="DAMES_LEARNING_V1" and generated and generated<=now<=generated+dt.timedelta(hours=12)
                and isinstance(report.get("cards"),list)):
            for card in report["cards"]:
                if isinstance(card,dict) and card.get("sport")=="NFL" and card.get("stat")=="REC_YDS":
                    identities.append(dict(card,identity_frozen_at=generated.isoformat(),
                        identity_source="docs/model_learning.json",identity_source_digest=digest(card)))
    except (OSError,ValueError,TypeError,AttributeError):
        pass
    # A prospective PASS candidate remains usable as identity evidence after its
    # current PP line disappears. Verify its immutable digest before reuse.
    try:
        from learning.slip_learning import digest as selection_digest, _candidate_id
        ledger=json.loads((root/"data/model_lab/slips.json").read_text())
        if ledger.get("schema")=="DAMES_PAPER_SLIPS_V1" and isinstance(ledger.get("candidate_records"),list):
            for record in ledger["candidate_records"]:
                if not isinstance(record,dict) or not isinstance(record.get("leg"),dict):continue
                leg=record["leg"];frozen=moment(record.get("frozen_at"))
                if (leg.get("sport")!="NFL" or leg.get("stat")!="REC_YDS" or not frozen or frozen>now
                        or record.get("selection_digest")!=selection_digest({k:v for k,v in record.items() if k!="selection_digest"})
                        or record.get("id")!=_candidate_id(leg)):
                    continue
                identities.append(dict(leg,is_standard=True,identity_frozen_at=frozen.isoformat(),
                    identity_source="data/model_lab/slips.json:candidate_records",identity_source_digest=record["selection_digest"]))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        pass
    valid=nfl_identity_pool(identities,schedule,now)
    return dict(status="ready" if valid else "unavailable_inputs",
        reason="Exact NFL fixture and source player identities verified" if valid else "No future exact Receiving Yards source identities passed validation",
        schedule=schedule,identities=identities)


def match_nfl_events(events,schedule,now):
    if not isinstance(events,list) or not isinstance(schedule,dict):return []
    at=moment(schedule.get("generated_at"))
    if not at or not at<=now<=at+dt.timedelta(hours=24) or schedule.get("coverage_complete") is not True:return []
    result=[]
    for e in events:
        if (not isinstance(e,dict) or e.get("sport_key")!="americanfootball_nfl"
                or not re.fullmatch(r"[a-f0-9]{32}",str(e.get("id","")))
                or sum(isinstance(x,dict) and x.get("id")==e["id"] for x in events)!=1):continue
        start=moment(e.get("commence_time"))
        if not start or not dt.timedelta(minutes=2)<=start-now<=dt.timedelta(hours=6):continue
        matched=[g for g in schedule["games"] if g.get("game_state")=="pre"
            and moment(g.get("start"))==start and name(g.get("home"))==name(e.get("home_team"))
            and name(g.get("away"))==name(e.get("away_team"))]
        if len(matched)==1:result.append((e,matched[0]["id"],start))
    return sorted(result,key=lambda x:(x[2],x[1]))


def _clean(value, keys):
    return {k: copy.deepcopy(value[k]) for k in keys if k in value and
            (value[k] is None or type(value[k]) in (str, bool, int, float)) and
            (not isinstance(value[k], str) or len(value[k]) <= 250)}


def sanitized_payload(data):
    """Allowlist public odds fields; never persist URLs, auth, arbitrary metadata."""
    if not isinstance(data, dict):
        return {"payload_type": type(data).__name__}
    out = _clean(data, ("id", "sport_key", "sport_title", "commence_time", "home_team", "away_team"))
    out["bookmakers"] = []
    books = data.get("bookmakers", [])
    for b in books[:10] if isinstance(books, list) else []:
        if not isinstance(b, dict) or b.get("key") not in BOOKMAKERS:
            continue
        book = _clean(b, ("key", "title", "last_update")); book["markets"] = []
        markets = b.get("markets", [])
        for m in markets[:20] if isinstance(markets, list) else []:
            if not isinstance(m, dict) or m.get("key") not in {**MARKETS, **NFL_MARKETS}:
                continue
            market = _clean(m, ("key", "last_update")); market["outcomes"] = []
            outcomes = m.get("outcomes", [])
            for o in outcomes[:2000] if isinstance(outcomes, list) else []:
                if isinstance(o, dict):
                    market["outcomes"].append(_clean(o, ("name", "description", "point", "price",
                        "is_alternate", "alternate", "is_promo", "promo", "multiplier")))
            book["markets"].append(market)
        out["bookmakers"].append(book)
    return out


def normalize_response(data, event, gid, schedule, identity_rows, captured, requested_markets,
                       receipt=None, purpose="core", stage=None, sport="NBA"):
    """Normalize same-book, same-threshold pairs after exact event/player proof."""
    clean = sanitized_payload(data)
    audit = dict(schema=RECEIPT_SCHEMA, captured_at=captured.isoformat(), source="the_odds_api",
        sport=sport, provider_event_id=event.get("id"), canonical_game_id=str(gid),
        purpose=purpose, stage=stage, requested_markets=list(requested_markets),
        requested_bookmakers=list(BOOKMAKERS), odds_format=PRICE_FORMAT,
        maximum_region_groups=1, cost_contract_source=COST_DOC, bookmaker_source=BOOK_DOC,
        quota={k: str(receipt[k]) for k in ("x-requests-last", "x-requests-used", "x-requests-remaining")
               if isinstance(receipt, dict) and k in receipt}, payload=clean)
    rejected = Counter()
    quotes = []
    game = _fixture(schedule, gid)
    tip = moment(game.get("start")) if game else None
    provider_start = moment(event.get("commence_time"))
    market_map=SPORT_MARKETS.get(sport,{})
    time_tolerance=dt.timedelta(minutes=15 if sport=="NBA" else 0)
    if (not game or game.get("game_state") != "pre" or not tip or not provider_start
            or captured >= min(tip, provider_start) or abs(tip-provider_start) > time_tolerance
            or team(game.get("home")) != team(event.get("home_team"))
            or team(game.get("away")) != team(event.get("away_team"))
            or not market_map or not isinstance(data, dict) or data.get("sport_key") != SPORT_KEYS.get(sport)
            or event.get("sport_key") != SPORT_KEYS.get(sport)
            or not re.fullmatch(r"[a-f0-9]{32}", str(event.get("id", "")))
            or any(data.get(k) != event.get(k) for k in ("id", "home_team", "away_team"))
            or moment(data.get("commence_time")) != provider_start):
        rejected["event_identity_or_pregame_time_mismatch"] += 1
    else:
        identities = identity_pool(identity_rows, schedule, captured, sport)
        books = data.get("bookmakers", [])
        books = books if isinstance(books, list) else []
        for book in SPORTSBOOKS:
            matches = [b for b in books if isinstance(b, dict) and b.get("key") == book]
            if len(matches) != 1:
                rejected["book_missing_or_duplicate"] += 1
                continue
            markets = matches[0].get("markets", [])
            if not isinstance(markets, list):
                rejected["invalid_markets"] += 1
                continue
            for key in requested_markets:
                found = [m for m in markets if isinstance(m, dict) and m.get("key") == key]
                if key not in market_map or len(found) != 1:
                    rejected["market_missing_or_duplicate"] += 1
                    continue
                market = found[0]
                seen = moment(market.get("last_update"))
                if not seen or not captured-dt.timedelta(minutes=30) <= seen <= captured < min(tip, provider_start):
                    rejected["stale_future_or_missing_market_timestamp"] += 1
                    continue
                pairs = defaultdict(list)
                outcomes = market.get("outcomes", [])
                for o in outcomes if isinstance(outcomes, list) else []:
                    if not isinstance(o, dict):
                        rejected["invalid_outcome"] += 1; continue
                    label, line = o.get("description"), o.get("point")
                    if (not isinstance(label, str) or not label.strip() or not finite(line)
                            or not 0 <= line < (200 if sport=="NBA" else 500) or o.get("name") not in ("Over", "Under")):
                        rejected["invalid_outcome"] += 1; continue
                    pairs[(name(label), float(line))].append(o)
                for (label, line), sides in sorted(pairs.items()):
                    proof = identities.get((str(gid), key, label))
                    if proof is None:
                        rejected["player_identity_unverified_or_ambiguous"] += 1; continue
                    if (len(sides) != 2 or {o["name"] for o in sides} != {"Over", "Under"}
                            or any(any(o.get(k) not in (None, False) for k in
                                ("is_alternate", "alternate", "is_promo", "promo"))
                                or o.get("multiplier", 1) != 1 for o in sides)):
                        rejected["pair_incomplete_duplicate_or_nonstandard"] += 1; continue
                    prices = {o["name"]: o.get("price") for o in sides}
                    if any(not finite(p) or abs(p) < 100 or abs(p) > 100000 for p in prices.values()):
                        rejected["invalid_american_prices"] += 1; continue
                    quote = dict(sport=sport, game=str(gid), start=tip.isoformat(), pid=proof["pid"],
                        team=proof["team"], player=proof["player"], stat=market_map[key], line=line,
                        period="full_game", bookmaker=book, source="the_odds_api", identity_verified=True,
                        observed_at=seen.isoformat(), captured_at=captured.isoformat(),
                        over_odds=prices["Over"], under_odds=prices["Under"], odds_format=PRICE_FORMAT,
                        provider_event_id=event["id"], provider_start=provider_start.isoformat(),
                        provider_market=key, identity_proof=proof, scoring_rules=sport+"_OFFICIAL_COUNTING_STATS",
                        is_standard=True, collection_purpose=purpose, collection_stage=stage,
                        push_probability_source="unavailable" if line.is_integer() else "integer_stat_half_line",
                        closing_window_observation=tip-dt.timedelta(minutes=15) <= seen <= captured < tip)
                    # Capture time is excluded so repeated retrieval preserves the
                    # original durable receipt for the same source observation.
                    quote["quote_id"] = digest({k: quote[k] for k in ("sport", "game", "start", "pid", "team",
                        "stat", "line", "period", "bookmaker", "observed_at", "over_odds", "under_odds")})
                    quotes.append(quote)
    audit["normalized_quote_ids"] = [q["quote_id"] for q in quotes]
    audit["rejected"] = dict(sorted(rejected.items()))
    audit["receipt_id"] = digest(audit)
    for quote in quotes:
        quote["receipt_id"] = audit["receipt_id"]
    return dict(receipt=audit, quotes=quotes, status="collected" if quotes else "no_verified_pairs",
                reason="Verified prospective paired prices" if quotes else "; ".join(sorted(rejected)),
                rejected=dict(sorted(rejected.items())))


def reference_core_budget(state, now):
    """Protect eight daily core credits, including verified credits already used.

    Unknown/external usage never earns a reduction in the reserve. Only metered
    core requests in today's durable ledger count; duplicate or overlapping
    provider-counter intervals cannot spend the same allocation twice.
    """
    receipts=[]
    for claim in state.get("attempts", []):
        if not isinstance(claim, dict):
            continue
        at=moment(claim.get("claimed_at"))
        before,after,charge,reserved=(claim.get(k) for k in
            ("provider_used_before","provider_used_after","credits","maximum_reserved"))
        markets=claim.get("requested_markets")
        if (not at or not at<=now or at.date()!=now.date()
                or claim.get("purpose") not in (None,"core") or claim.get("sport","NBA")!="NBA"
                or claim.get("outcome") not in ("verified","no_verified_rows")
                or not all(type(v) is int for v in (before,after,charge,reserved))
                or not 0<=before<after<=500 or not 1<=charge<=reserved<=4 or after-before<charge
                or not isinstance(markets,list) or len(markets)!=reserved
                or not all(isinstance(m,str) for m in markets)
                or len(set(markets))!=len(markets) or any(m not in MARKETS for m in markets)):
            continue
        receipts.append((before,after,charge))
    counted=[]
    spent=0
    for before,after,charge in sorted(receipts):
        if any(before<old_after and old_before<after for old_before,old_after in counted):
            continue
        counted.append((before,after))
        spent+=charge
    return dict(verified_daily_core_credits=spent,protected_remaining_core_credits=max(0,8-spent))


def collection_status(state, now, quotes=(), storage=None):
    all_info = state.get("market_reference_collection", {})
    all_info = all_info if isinstance(all_info, dict) else {}
    attempts = [a for a in state.get("attempts", []) if isinstance(a, dict)
                and a.get("purpose") == "market_reference" and (t := moment(a.get("claimed_at")))
                and t.date() == now.date()]
    current = [q for q in quotes if isinstance(q, dict)]
    def sport_status(sport):
        info=all_info.get(sport,all_info if sport=="NBA" and "status" in all_info else {})
        info=info if isinstance(info,dict) else {}
        rows=[q for q in current if q.get("sport")==sport]
        inputs=state.get("reference_inputs",{})
        inputs=inputs.get(sport,{}) if isinstance(inputs,dict) else {}
        inputs=inputs if isinstance(inputs,dict) else {}
        default="awaiting_collection" if sport=="NBA" or inputs.get("status")=="ready" else inputs.get("status","not_connected")
        return dict(status=info.get("status",default),reason=info.get("reason",inputs.get("reason","No prospective sportsbook receipt yet")),
            checked_at=info.get("checked_at"),last_capture_at=info.get("last_capture_at"),
            last_observation_at=info.get("last_observation_at"), normalized_quotes=len(rows),
            matched_players=len({(q.get("game"),q.get("pid")) for q in rows}),
            books=sorted({q.get("bookmaker") for q in rows if q.get("bookmaker")}),
            pilot_market="PTS" if sport=="NBA" else "REC_YDS",
            coverage="limited_points_pilot_with_core_request_piggyback" if sport=="NBA" else "limited_receiving_yards_pilot",
            closing_window_minutes=15,closing_quotes=sum(q.get("closing_window_observation") is True for q in rows),
            rejected=info.get("rejected",{}))
    return dict(schema=STATUS_SCHEMA, generated_at=now.isoformat(), research_only=True,
        budget=dict(monthly_cap=MONTHLY_LIMIT, daily_cap=base_daily_limit(now), provider_plan_credits=500,
            optional_daily_cap=2, protected_daily_credits=8,
            **reference_core_budget(state,now),
            optional_daily_reserved=sum(a.get("maximum_reserved", 1) for a in attempts),
            optional_daily_used=sum(a.get("credits", a.get("maximum_reserved", 1)) for a in attempts),
            core_priority=True, cost_contract_source=COST_DOC),
        NBA=sport_status("NBA"), NFL=sport_status("NFL"),
        storage=storage or dict(retention_days=RETENTION_DAYS, maximum_quotes=MAX_QUOTES, maximum_raw_receipts=MAX_RAW_FILES))


def _write_json(path, payload):
    text=json.dumps(payload,indent=2,ensure_ascii=False,allow_nan=False)+"\n"
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def _saved_quote(q):
    return (isinstance(q,dict) and all(isinstance(q.get(k),str) and q[k] for k in
        ("quote_id","sport","game","start","pid","team","stat","bookmaker","source","period","observed_at","captured_at"))
        and q["sport"] in SPORT_KEYS and q["period"]=="full_game" and q.get("identity_verified") is True
        and finite(q.get("line")) and all(finite(q.get(k)) and abs(q[k])>=100 for k in ("over_odds","under_odds"))
        and all(moment(q[k]) for k in ("start","observed_at","captured_at"))
        and moment(q["observed_at"])<=moment(q["captured_at"])<moment(q["start"]))


def save_collections(root, state, now):
    """Write append/dedup files alongside the collector's single durable commit.

    A malformed existing archive raises rather than replacing prior evidence.
    The caller keeps the core PrizePicks publication independent of this sidecar.
    """
    root = Path(root)
    path = root / QUOTE_PATH
    previous = json.loads(path.read_text()) if path.exists() else dict(schema=SCHEMA, quotes=[])
    if (not isinstance(previous, dict) or previous.get("schema") != SCHEMA
            or not isinstance(previous.get("quotes"), list)
            or any(not _saved_quote(q) for q in previous["quotes"])
            or len({q["quote_id"] for q in previous["quotes"]})!=len(previous["quotes"])):
        raise ValueError("Invalid existing sportsbook archive; refusing replacement")
    batches = state.get("_market_reference_batches", [])
    if not isinstance(batches, list):
        raise ValueError("Invalid pending sportsbook receipts")
    records = {q["quote_id"]: q for q in previous["quotes"]}
    raw_paths = []
    for batch in batches:
        receipt = batch["receipt"]
        captured = moment(receipt.get("captured_at"))
        if not captured or captured > now or receipt.get("schema") != RECEIPT_SCHEMA:
            raise ValueError("Invalid prospective receipt timestamp")
        raw = root / RAW_FOLDER / captured.date().isoformat() / (receipt["receipt_id"] + ".json")
        raw.parent.mkdir(parents=True, exist_ok=True)
        if not raw.exists():
            _write_json(raw,receipt)
        elif json.loads(raw.read_text())!=receipt:
            raise ValueError("Raw sportsbook receipt collision; refusing replacement")
        raw_paths.append(raw)
        for q in batch["quotes"]:
            # A post-start save must never create fresh prospective evidence.
            if not moment(q.get("start")) or not captured <= now < moment(q["start"]):
                continue
            records.setdefault(q["quote_id"], q)
    cutoff = now - dt.timedelta(days=RETENTION_DAYS)
    kept = sorted((q for q in records.values() if moment(q["captured_at"]) >= cutoff),
                  key=lambda q: (moment(q["captured_at"]), q["quote_id"]))
    removed = len(records) - min(len(kept), MAX_QUOTES)
    kept = kept[-MAX_QUOTES:]
    storage = dict(retention_days=RETENTION_DAYS, maximum_quotes=MAX_QUOTES, maximum_raw_receipts=MAX_RAW_FILES,
                   quotes_removed_by_retention_or_bound=removed)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = dict(schema=SCHEMA, generated_at=now.isoformat(), source="guarded_existing_free_plan_collector",
                    research_only=True, retention=storage, quotes=kept)
    _write_json(path,document)
    folder = root / RAW_FOLDER
    files = sorted(folder.glob("*/*.json")) if folder.exists() else []
    fresh = []
    for raw in files:
        try:
            old = dt.date.fromisoformat(raw.parent.name) < cutoff.date()
        except ValueError:
            continue
        if old:
            raw.unlink()
        else:
            fresh.append(raw)
    for raw in fresh[:-MAX_RAW_FILES]:
        raw.unlink()
    status = root / STATUS_PATH
    status.parent.mkdir(parents=True, exist_ok=True)
    _write_json(status,collection_status(state, now, kept, storage))
    state.pop("_market_reference_batches", None)
    # Add the folder too, so documented retention deletions are staged.
    return [path, status] + ([folder] if folder.exists() else [])
