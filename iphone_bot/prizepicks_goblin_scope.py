"""Retain explicitly designated Goblin sides from an already fetched partner page.

This module never fetches a provider or changes the standard quote contract.
Difficulty belongs to a side: a lower line is not proof of a Goblin, and a
two-sided top-level Goblin without a side designation is intentionally rejected.
"""
import copy
import datetime as dt
import re

from iphone_bot.nba_market_projection_join import MARKETS, finite, when
from iphone_bot.nba_standard_quote_archive import PARTNER, digest

SCHEMA = "PRIZEPICKS_GOBLIN_OBSERVATIONS_V1"
STAT_NAMES = dict(zip(("Points", "Rebounds", "Assists", "Pts+Rebs+Asts"), MARKETS))
SIDES = {"over": "More", "more": "More", "under": "Less", "less": "Less"}


def designated_sides(attributes):
    """Only explicit side/tier metadata establishes an available Goblin side."""
    allowed = attributes.get("allowed_wager_types")
    permitted = {"More", "Less"} if allowed == "under_or_over" else (
        {SIDES[allowed]} if allowed in SIDES else set())
    if not permitted:
        return [], "side_availability_unverified"
    declarations = {}
    explicit = False
    selections = attributes.get("selections", [])
    if not isinstance(selections, list):
        return [], "malformed_side_designation"
    for item in selections:
        if not isinstance(item, dict) or item.get("side") not in SIDES:
            return [], "malformed_side_designation"
        side = SIDES[item["side"]]
        if side in declarations:
            return [], "conflicting_side_designation"
        declarations[side] = (item.get("tier"), item.get("available") is True)
        explicit = True
    for side in ("More", "Less"):
        key = side.lower()
        if key+"_tier" in attributes or key+"_available" in attributes:
            value = (attributes.get(key+"_tier"), attributes.get(key+"_available") is True)
            if side in declarations and declarations[side] != value:
                return [], "conflicting_side_designation"
            declarations[side] = value
            explicit = True
    if explicit:
        if any(available and side not in permitted for side, (_, available) in declarations.items()):
            return [], "conflicting_side_availability"
        if attributes.get("odds_type") == "goblin" and len(permitted) == 1:
            single = next(iter(permitted))
            if single in declarations and declarations[single] != ("goblin", True):
                return [], "conflicting_side_designation"
        result = sorted(side for side, value in declarations.items()
                        if value == ("goblin", True) and side in permitted)
        return result, None if result else "no_explicit_goblin_side"
    if attributes.get("odds_type") != "goblin":
        return [], "no_explicit_goblin_side"
    if len(permitted) != 1:
        return [], "ambiguous_goblin_side"
    return sorted(permitted), None


def quote_id(quote):
    # Reobserving an unchanged line never manufactures another prediction.
    return digest([quote.get(k) for k in ("sport", "game_id", "start", "source",
        "provider_projection_id", "provider_player_id", "team", "stat", "line", "side")])


def valid_quote(quote, now):
    if not isinstance(quote, dict) or not isinstance(now, dt.datetime) or now.tzinfo is None:
        return False
    seen, captured, tip, updated, lock = (when(quote.get(k)) for k in
        ("observed_at", "captured_at", "start", "provider_updated_at", "provider_start_time"))
    proof = quote.get("source_proof")
    if not isinstance(proof, dict):
        return False
    sides, reason = designated_sides(proof)
    return (quote.get("sport") == "NBA" and quote.get("source") == PARTNER
        and quote.get("tier") == "goblin" and quote.get("side") in sides and reason is None
        and quote.get("stat") in MARKETS.values() and quote.get("market_key") in MARKETS
        and quote["stat"] == MARKETS[quote["market_key"]]
        and bool(re.fullmatch(r"(?:401\d{6}|002\d{7})", str(quote.get("game_id", ""))))
        and all(re.fullmatch(r"\d{1,20}", str(quote.get(k, ""))) for k in
                ("provider_projection_id", "provider_player_id", "provider_game_id"))
        and all(re.fullmatch(r"[A-Z]{3}", str(quote.get(k, ""))) for k in ("team", "opponent"))
        and quote["team"] != quote["opponent"]
        and isinstance(quote.get("player"), str) and bool(quote["player"].strip())
        and isinstance(quote.get("fixture"), str) and len(quote["fixture"].split(" @ ")) == 2
        and finite(quote.get("line")) and 0 <= quote["line"] < 200
        and all((seen, captured, tip, updated, lock))
        and updated <= seen == captured <= now < tip <= lock <= tip+dt.timedelta(minutes=15)
        and quote.get("id") == quote_id(quote))


def parse(row, included, games, now):
    a = row["attributes"]
    sides, reason = designated_sides(a)
    if reason:
        return [], reason
    market = STAT_NAMES.get(a.get("stat_type"))
    if (not market or row.get("type") != "projection" or a.get("is_live") is not False
            or a.get("in_game") is not False or a.get("is_promo") is not False
            or a.get("status") != "pre_game" or a.get("projection_type") != "Single Stat"
            or a.get("event_type") != "team" or any(a.get(k) is not None for k in
                ("discount_name", "discount_percentage", "flash_sale_line_score"))):
        return [], "ineligible_goblin_offer"

    def related(obj, key, kind):
        ref = obj["relationships"][key]["data"]
        if ref["type"] != kind:
            raise ValueError("unexpected relationship")
        return included[kind, str(ref["id"])]

    player = related(row, "new_player", "new_player")
    p = player["attributes"]
    game = related(row, "game", "game")
    g = game["attributes"]
    if (str(related(row, "league", "league")["id"]) != "7" or p.get("league") != "NBA"
            or p.get("combo") is not False or related(row, "duration", "duration")["attributes"]["name"] != "Full"
            or g.get("is_live") is not False or g.get("status") not in ("scheduled", "created")):
        return [], "not_full_game_single_player"
    away, home = (related(game, side+"_team_data", "team")["attributes"]["abbreviation"]
                  for side in ("away", "home"))
    tip = when(g.get("start_time"))
    fixture = games.get((away, home, tip))
    if not fixture or not now+dt.timedelta(minutes=2) <= tip or {p.get("team"), a.get("description")} != {away, home}:
        return [], "fixture_or_team"
    label = p.get("name")
    if (not isinstance(label, str) or not 1 < len(label.strip()) <= 100
            or not all(c.isalpha() or c in " .-'’ʼ" for c in label)):
        return [], "invalid_label"
    proof = {key: copy.deepcopy(a[key]) for key in ("odds_type", "allowed_wager_types", "selections",
        "more_tier", "less_tier", "more_available", "less_available") if key in a}
    quotes = []
    for side in sides:
        q = dict(sport="NBA", source=PARTNER, game_id=str(fixture["id"]),
            fixture=fixture["away"]+" @ "+fixture["home"], start=tip.isoformat(),
            team=p["team"], opponent=a["description"], away_team=away, home_team=home,
            player=label.strip(), provider_player_id=str(player["id"]),
            provider_projection_id=str(row["id"]), provider_game_id=str(game["id"]),
            provider_updated_at=a.get("updated_at"), provider_start_time=a.get("start_time"),
            stat=MARKETS[market], market_key=market, line=a.get("line_score"), side=side,
            tier="goblin", observed_at=now.isoformat(), captured_at=now.isoformat(), source_proof=proof)
        q["id"] = quote_id(q)
        if not valid_quote(q, now):
            return [], "invalid_quote_or_timestamp"
        quotes.append(q)
    return quotes, None
