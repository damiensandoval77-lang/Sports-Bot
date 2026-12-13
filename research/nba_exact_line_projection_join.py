"""Offline research join only. This does not promote or generate a pick.

Caller supplies a same-game, pre-tip captured roster and an authoritative
ID crosswalk from an authorized source. Nothing is fetched or published.
"""
from datetime import datetime
from collections import Counter
import math
import unicodedata

MARKETS = {"player_points":"PTS", "player_rebounds":"REB", "player_assists":"AST",
           "player_points_rebounds_assists":"PRA"}

def date(value):
    if not isinstance(value,str):
        return None
    try:
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        return result if result.tzinfo else None
    except (ValueError,OverflowError):
        return None

def name(value):
    if not isinstance(value,str):
        return ""
    decomposed=unicodedata.normalize("NFKD",value)
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c))
                    .replace("’","'").replace("‘","'").casefold().split())

def number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0

def join_game(fixture, receipt, quotes, projections):
    """Return diagnostic-only matched count, rows, and fail-closed reasons."""
    tip=date(fixture.get("start"))
    roster_seen=date(receipt.get("observed_at"))
    teams={fixture.get("away_code"),fixture.get("home_code")}
    canonical=fixture.get("canonical_game_id")
    nba_game=fixture.get("official_game_id")
    counts=Counter()
    if (not tip or not roster_seen or roster_seen>=tip or len(teams)!=2 or None in teams
        or not canonical or not nba_game or receipt.get("official_game_id")!=nba_game
        or date(receipt.get("start"))!=tip or receipt.get("identity_source_verified") is not True
        or receipt.get("source_authorized") is not True or receipt.get("complete_two_team_roster") is not True
        or not isinstance(receipt.get("players"),list)):
        return {"status":"missing_authorized_official_roster_receipt", "rows":[], "reasons":{}}
    roster={}
    for r in receipt["players"]:
        key=name(r.get("player"))
        ident=(r.get("player_id"),r.get("team"))
        if not key or not isinstance(ident[0],str) or not ident[0].isdigit() or ident[1] not in teams:
            return {"status":"invalid_roster", "rows":[], "reasons":{}}
        roster.setdefault(key,[]).append(ident)
    if {record[1] for records in roster.values() for record in records}!=teams:
        return {"status":"invalid_roster", "rows":[], "reasons":{}}
    matched=[]
    for q in quotes:
        if str(q.get("canonical_game_id"))!=str(canonical):
            continue
        captured, observed, quote_tip=(date(q.get(k)) for k in ("captured_at","observed_at","event_start"))
        stat=MARKETS.get(q.get("market_key"))
        query=name(q.get("player"))
        if (q.get("source")!="the_odds_api" or q.get("bookmaker")!="prizepicks"
            or q.get("league")!="NBA" or q.get("is_standard") is not True or not stat
            or q.get("matchup")!=fixture.get("game") or not quote_tip or quote_tip>tip
            or not captured or not observed or not roster_seen<=captured<quote_tip
            or not observed<=captured or (captured-observed).total_seconds()>=1800 or not number(q.get("line"))):
            counts["unverified_quote"]+=1
            continue
        roster_matches=roster.get(query,[])
        if len(roster_matches)!=1:
            counts["ambiguous_or_missing_roster_name"]+=1
            continue
        player_id,team=roster_matches[0]
        eligible=[(p,stamp) for p in projections if p.get("is_pregame_prediction") is True
                  and p.get("line") is None and p.get("direction") is None
                  and p.get("calibrated_probability") is None and p.get("player_id")==player_id
                  and name(p.get("player"))==query and p.get("team")==team and p.get("stat")==stat
                  and p.get("game")==fixture.get("game") and date(p.get("start"))==tip
                  and (stamp:=date(p.get("captured_at"))) and stamp<=captured and number(p.get("projection"))]
        if not eligible:
            counts["missing_exact_pretip_projection"]+=1
            continue
        latest=max(p[1] for p in eligible)
        values={p.get("projection") for p,t in eligible if t==latest}
        if len(values)!=1:
            counts["conflicting_same_time_projection"]+=1
            continue
        matched.append({"game_id":canonical,"official_game_id":nba_game,"player_id":player_id,
                        "market":stat,"line":q["line"],"projection":values.pop(),
                        "quote_captured_at":q["captured_at"],"forecast_captured_at":latest.isoformat(),
                        "kind":"diagnostic_comparison_only","hit_estimate":None,"direction":None})
    return {"status":"research_only", "rows":matched, "reasons":dict(counts)}
