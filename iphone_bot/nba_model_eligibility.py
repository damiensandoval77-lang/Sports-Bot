"""Verify deliberate model abstentions from independent pregame evidence."""
import datetime as dt
from zoneinfo import ZoneInfo
from iphone_bot.nba_market_projection_join import name, MARKETS
from iphone_bot.nba_standard_quote_archive import moment, identity, validate_archive
from iphone_bot.verified_final_cache import verified_row
from iphone_bot.verified_roster_departures import departed_before

ET = ZoneInfo("America/New_York")
MIN_APPEARANCES = 5


def short_history(quote, fixture, inputs, now):
    """Missing, ambiguous or contradictory evidence remains a coverage gap."""
    try:
        return _proof(quote, fixture, inputs, now)
    except (KeyError, ValueError, AttributeError, TypeError, IndexError, OverflowError):
        return None


def _proof(q, game, inputs, now):
    tip = moment(q["event_start"])
    day = tip.astimezone(ET).date()
    season = day.year if day.month >= 9 else day.year - 1
    if ("model_attachment" in q or not now < tip or game["game_state"] != "pre"
            or moment(game["start"]) != tip or str(game["id"]) != q["canonical_game_id"]):
        return None
    shard = inputs[f"nba/standard-quotes/{day}.json"]
    original = validate_archive(shard, day.isoformat())[identity(q)]
    if original["quote"] != q or moment(original["archived_at"]) > now:
        return None
    form = inputs["current_form.json"]
    if (not dt.timedelta() <= now-moment(form["updated_at"]) <= dt.timedelta(hours=12)
            or form["season"] != f"{season}-{str(season+1)[-2:]}"
            or form["failed_game_count"] != 0 or form["player_count"] != len(form["players"])
            or form["log_fields"] != ["date","opponent","PTS","REB","AST","PRA","MIN"]
            or not day-dt.timedelta(days=1) <= dt.date.fromisoformat(form["source_version"]) <= day):
        return None
    player, = [p for p in form["players"] if name(p["player"]) == name(q["player"])]
    pid, team, count = player["player_id"], player["team"], player["games"]
    if (inputs["verified_nba_roster_departures.json"]["status"] != "OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED"
            or not pid.isdecimal() or team not in (game["away_abbreviation"],game["home_abbreviation"])
            or type(count) is not int or not 0 < count < MIN_APPEARANCES or count != len(player["log"])
            or sum(p["player_id"] == pid for p in form["players"]) != 1
            or departed_before(pid, team, game["start"], [inputs["verified_nba_roster_departures.json"]], now)):
        return None
    fresh = inputs["ai_projection_fallback.json"]
    archive = inputs["ai_no_line_pregame_archive.json"]
    if (fresh["status"] != "PREGAME_PROJECTIONS_NO_LINES" or not fresh["predictions"]
            or archive["status"] != "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE" or not archive["predictions"]):
        return None
    for p in fresh["predictions"] + archive["predictions"] + archive["prediction_versions"]:
        if moment(p["start"]) == tip and (str(p["player_id"]) == pid or name(p["player"]) == name(q["player"])):
            return None
    # Cross-check each appearance against official final box scores by ID.
    finals = {}
    for r in inputs["verified_final_player_cache.json"]["rows"]:
        if (r.get("source") != "NBA_CDN_FINAL" or r.get("team") != team
                or not f"{season}-09-01" <= r["date"] < day.isoformat()
                or (str(r.get("nba_person_id")) != pid and name(r["player"]) != name(q["player"]))):
            continue
        if not verified_row(r) or str(r.get("nba_person_id")) != pid or name(r["player"]) != name(q["player"]):
            return None
        if r.get("dnp_final_verified") is True:
            continue
        if r["date"] in finals:
            return None
        finals[r["date"]] = r
    if (len(finals) != count or set(finals) != {row[0] for row in player["log"]}
            or max(finals) != player["latest_game"]):
        return None
    for row in player["log"]:
        r = finals[row[0]]
        if row[1:6] != [r[key] for key in ("opponent","PTS","REB","AST","PRA")] or row[6] <= 0:
            return None
    return dict(reason="INSUFFICIENT_SAME_TEAM_HISTORY", quote_id=identity(q),
                player=q["player"], player_id=pid, team=team, stat=MARKETS[q["market_key"]],
                appearances=count, required=MIN_APPEARANCES, form_at=form["updated_at"],
                verified_game_ids=sorted(r["source_game_id"] for r in finals.values()))
