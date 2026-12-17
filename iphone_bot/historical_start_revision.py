"""Recognize an exact historical tip revision without changing a saved quote."""
import re
from iphone_bot.nba_standard_quote_archive import ET, moment
from iphone_bot.nba_prospective_comparisons import TEAM_ABBREVIATIONS

SCHEMA = "NBA_VERIFIED_HISTORICAL_START_REVISIONS_V1"


def historical_revision(quote, game, document, official, now):
    """Only a separately documented same-game historical revision is eligible."""
    try:
        if document["schema"] != SCHEMA:
            return None
        gid = str(game["game_id"])
        old, new = moment(quote["event_start"]), moment(game["start"])
        captured = moment(quote["captured_at"])
        row, = [r for r in document["revisions"] if r["game_id"] == gid]
        original, revised = moment(row["original_observed_at"]), moment(row["revised_observed_at"])
        day = old.astimezone(ET).date().isoformat()
        if not (original < old < new < revised <= now and captured < old
                and old == moment(row["original_start"]) and new == moment(row["revised_start"])
                and new.astimezone(ET).date().isoformat() == day == row["date_eastern"]
                and day == game["date_eastern"]
                and str(quote["canonical_game_id"]) == gid
                and row["away"] == game["away"] and row["home"] == game["home"]
                and quote["matchup"] == row["away"]+" @ "+row["home"]
                and row["away_abbreviation"] == TEAM_ABBREVIATIONS[game["away"]]
                and row["home_abbreviation"] == TEAM_ABBREVIATIONS[game["home"]]
                and row["source_path"] == "docs/nba_season_schedule_2026_27.json"
                and row["source"] == "sportsdataverse hoopR 2026-27 ESPN-sourced regular-season schedule"
                and all(re.fullmatch("[a-f0-9]{40}", row[k]) for k in
                        ("original_commit", "revised_commit", "original_blob", "revised_blob"))
                and row["original_commit"] != row["revised_commit"] and row["original_blob"] != row["revised_blob"]):
            return None
        matches = [g for g in official["games"] if g["date"] == day and
                   g["away"] == row["away_abbreviation"] and g["home"] == row["home_abbreviation"]]
        if len(matches) != 1 or matches[0]["game_id"] != row["official_game_id"]:
            return None
        return row
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
