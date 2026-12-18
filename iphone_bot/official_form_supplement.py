"""Bounded official final-box supplement to a lagging public CSV.

The CSV's version is never changed. A whole missing dated slate must pass
before any appearances are appended or its coverage can prove freshness.
This module does not modify forecasts, outcomes, or the final-player cache.
"""
import copy
import datetime as dt
import hashlib
import json
import math
import re
from collections import defaultdict
from zoneinfo import ZoneInfo

from iphone_bot.fetch_final_boxscores import NBA_BOX_ALT, minutes, nba_boxscore_rows, request_json
from iphone_bot.nba_market_projection_join import name
from iphone_bot.season_schedule_baseline import instant, validate
from iphone_bot.verified_final_cache import verified_row

SCHEMA = "NBA_CURRENT_FORM_SUPPLEMENT_V1"
ET = ZoneInfo("America/New_York")
MAX_DAYS = 3
MAX_GAMES = 30
FIELDS = {"PTS":"points", "REB":"reboundsTotal", "AST":"assists",
          "FGM":"fieldGoalsMade", "FGA":"fieldGoalsAttempted",
          "FG3M":"threePointersMade", "FG3A":"threePointersAttempted",
          "FTM":"freeThrowsMade", "FTA":"freeThrowsAttempted",
          "OREB":"reboundsOffensive", "DREB":"reboundsDefensive", "TOV":"turnovers"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def _count(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value != int(value):
        raise ValueError("NONINTEGER_OFFICIAL_STAT")
    return int(value)


def _fixtures(calendar, official, first, last):
    validate(calendar)
    if not 1 <= (last-first).days+1 <= MAX_DAYS:
        raise ValueError("SUPPLEMENT_DATE_LIMIT")
    if not isinstance(official, dict) or official.get("version") != 1 or not isinstance(official.get("games"), list):
        raise ValueError("OFFICIAL_GAME_MAPPING_UNAVAILABLE")
    result = []
    for offset in range((last-first).days+1):
        day = (first+dt.timedelta(days=offset)).isoformat()
        scheduled = [g for g in calendar["games"] if g["date_eastern"] == day]
        mapped = [g for g in official["games"] if g.get("date") == day]
        by_pair = defaultdict(list)
        for g in mapped:
            by_pair[g.get("away"), g.get("home")].append(g)
        pairs = [(g["away_abbreviation"], g["home_abbreviation"]) for g in scheduled]
        if len(pairs) != len(set(pairs)) or set(pairs) != set(by_pair):
            raise ValueError("OFFICIAL_SCHEDULE_COVERAGE_MISMATCH")
        for g in scheduled:
            matches = by_pair[g["away_abbreviation"], g["home_abbreviation"]]
            if len(matches) != 1 or not re.fullmatch(r"00226\d{5}", str(matches[0].get("game_id", ""))):
                raise ValueError("AMBIGUOUS_OFFICIAL_GAME_ID")
            result.append({**g, "official_game_id":str(matches[0]["game_id"])})
    if len(result) > MAX_GAMES or len({g["official_game_id"] for g in result}) != len(result):
        raise ValueError("SUPPLEMENT_GAME_LIMIT_OR_DUPLICATE")
    return result


def _compact_box(payload):
    """Retain every player and all inputs required to replay validation."""
    raw = payload["game"]
    box = {k:raw.get(k) for k in ("gameId", "gameStatus", "gameTimeUTC", "period", "gameClock")}
    for side in ("awayTeam", "homeTeam"):
        team = raw[side]
        box[side] = {k:team.get(k) for k in ("teamTricode", "score", "statistics")}
        box[side]["players"] = []
        for player in team["players"]:
            row = {k:player.get(k) for k in ("name", "firstName", "familyName", "personId",
                                           "played", "status", "notPlayingReason", "position")}
            row["statistics"] = player.get("statistics")
            box[side]["players"].append(row)
    return {"game":box}


def validate_box(payload, fixture):
    """Require exact fixture headers and a complete coherent final team box."""
    game = payload["game"]
    start = instant(game.get("gameTimeUTC"))
    if (str(game.get("gameId")) != fixture["official_game_id"]
            or type(game.get("gameStatus")) is not int or game["gameStatus"] != 3
            or start is None or start != instant(fixture["start"])
            or start.astimezone(ET).date().isoformat() != fixture["date_eastern"]
            or type(game.get("period")) is not int or not 4 <= game["period"] <= 10
            or minutes(game.get("gameClock")) != 0):
        raise ValueError("OFFICIAL_FINAL_FIXTURE_MISMATCH")
    period_minutes = 48+5*(game["period"]-4)
    if _count(game["awayTeam"]["score"]) == _count(game["homeTeam"]["score"]):
        raise ValueError("TIED_FINAL_GAME")
    rows = nba_boxscore_rows(game, payload)
    parsed = {}
    for row in rows:
        pid = row.get("nba_person_id")
        if not isinstance(pid, str) or not pid.isdecimal() or pid in parsed or not verified_row(row):
            raise ValueError("OFFICIAL_PLAYER_IDENTITY_INVALID")
        parsed[pid] = row
    output, inactive, zero_minutes = [], [], []
    all_ids = set()
    for side, code in (("awayTeam", fixture["away_abbreviation"]), ("homeTeam", fixture["home_abbreviation"])):
        team = game[side]
        raw_players = team.get("players")
        if team.get("teamTricode") != code or not isinstance(raw_players, list) or not 5 <= len(raw_players) <= 25:
            raise ValueError("OFFICIAL_TEAM_ROSTER_INCOMPLETE")
        played = []
        for player in raw_players:
            pid = str(player.get("personId") or "")
            if not pid.isdecimal() or pid in all_ids:
                raise ValueError("OFFICIAL_PLAYER_ROW_MISSING_OR_DUPLICATED")
            all_ids.add(pid)
            if pid not in parsed:
                stats = player.get("statistics")
                # The official source sometimes lists an active roster row
                # with explicit played=0 and exact zero statistics but no
                # DNP reason. This proves no >=1-minute form appearance;
                # it does not create a DNP determination or settlement row.
                if (player.get("played") not in (False, 0, "0") or player.get("status") != "ACTIVE"
                        or player.get("notPlayingReason") or not isinstance(player.get("name"),str)
                        or not player["name"].strip() or not isinstance(stats,dict)
                        or not set(FIELDS.values()).issubset(stats) or minutes(stats.get("minutes")) != 0
                        or any(minutes(value) != 0 if key in ("minutes","minutesCalculated") else _count(value) != 0
                               for key,value in stats.items())):
                    raise ValueError("OFFICIAL_PLAYER_ROW_MISSING_OR_DUPLICATED")
                zero_minutes.append({"nba_person_id":pid,"player":player["name"],"team":code,
                                     "date":fixture["date_eastern"],"official_game_id":fixture["official_game_id"],
                                     "source_zero_minutes_verified":True,"not_a_dnp_determination":True})
                continue
            final = parsed[pid]
            if final["team"] != code:
                raise ValueError("OFFICIAL_PLAYER_TEAM_MISMATCH")
            if final.get("dnp_final_verified") is True:
                inactive.append(final)
                continue
            if player.get("played") not in (True, 1, "1"):
                raise ValueError("OFFICIAL_PLAYED_FLAG_CONTRADICTION")
            if final["MIN"] > period_minutes+.001:
                raise ValueError("PLAYER_MINUTES_EXCEED_FINAL_GAME_DURATION")
            stats = player["statistics"]
            values = {key:_count(stats[field]) for key,field in FIELDS.items()}
            if (values["PTS"] != 2*values["FGM"]+values["FG3M"]+values["FTM"]
                    or values["REB"] != values["OREB"]+values["DREB"]
                    or values["FGM"] > values["FGA"] or values["FTM"] > values["FTA"]
                    or values["FG3M"] > values["FG3A"] or values["FG3M"] > values["FGM"]
                    or values["FG3A"] > values["FGA"]
                    or values["FGM"]-values["FG3M"] > values["FGA"]-values["FG3A"]):
                raise ValueError("OFFICIAL_PLAYER_COMPONENT_MISMATCH")
            row = {"id":pid, "player":final["player"], "team":code, "opponent":final["opponent"],
                   "date":final["date"], **values, "PRA":values["PTS"]+values["REB"]+values["AST"],
                   "MIN":final["MIN"], "position":str(player.get("position") or ""),
                   "history_source":"NBA_CDN_FINAL", "official_game_id":fixture["official_game_id"]}
            played.append(row)
        if (len(played) < 5 or abs(sum(r["MIN"] for r in played)-period_minutes*5) > .1
                or sum(r["PTS"] for r in played) != _count(team["score"])):
            raise ValueError("OFFICIAL_TEAM_TOTALS_INCOMPLETE")
        output.extend(played)
    if all_ids != set(parsed) | {r["nba_person_id"] for r in zero_minutes}:
        raise ValueError("OFFICIAL_ROSTER_PARSE_MISMATCH")
    return output, inactive, zero_minutes


def _box_fixture(payload, fixture, official, revisions, now):
    raw_start = instant(payload["game"].get("gameTimeUTC"))
    if raw_start == instant(fixture["start"]):
        return fixture, None
    # An independently documented historical reschedule is an exact identity
    # proof. Reuse its established verifier; never admit a time tolerance.
    from iphone_bot.historical_start_revision import historical_revision
    candidates = [r for r in (revisions or {}).get("revisions", [])
                  if r.get("game_id") == str(fixture["id"])]
    if len(candidates) != 1:
        raise ValueError("OFFICIAL_FINAL_START_MISMATCH")
    row = candidates[0]
    proof = historical_revision(
        {"event_start":payload["game"].get("gameTimeUTC"), "captured_at":row.get("original_observed_at"),
         "canonical_game_id":str(fixture["id"]), "matchup":fixture["game"]},
        {**fixture, "game_id":str(fixture["id"])}, revisions, official, now)
    if proof is None or proof["official_game_id"] != fixture["official_game_id"]:
        raise ValueError("OFFICIAL_FINAL_START_MISMATCH")
    return {**fixture,"start":proof["original_start"]}, proof


def _receipt_rows(receipt, fixture, now, official, revisions):
    captured = instant(receipt.get("captured_at"))
    if (captured is None or not instant(fixture["start"]) < captured <= now
            or receipt.get("source_url") != NBA_BOX_ALT.format(fixture["official_game_id"])
            or receipt.get("canonical_game_id") != str(fixture["id"])
            or not re.fullmatch(r"[a-f0-9]{64}", str(receipt.get("raw_sha256", "")))
            or receipt.get("receipt_sha256") != digest({k:v for k,v in receipt.items() if k != "receipt_sha256"})):
        raise ValueError("OFFICIAL_RECEIPT_INVALID")
    box_fixture, revision = _box_fixture(receipt["box"], fixture, official, revisions, now)
    if receipt.get("verified_start_revision") != revision:
        raise ValueError("OFFICIAL_START_REVISION_RECEIPT_MISMATCH")
    return validate_box(receipt["box"], box_fixture)


def collect(games, source_version, calendar, official, previous, now, request=None, revisions=None):
    """Return new played rows and a replayable whole-slate coverage receipt.

    Previously captured valid boxes retain their original capture time. Only
    missing exact IDs are fetched, and any incomplete slate prevents appends.
    """
    base = max(dt.date.fromisoformat(g["date"]) for g in games)
    last = now.astimezone(ET).date()-dt.timedelta(days=1)
    report = {"schema":SCHEMA, "status":"NOT_NEEDED", "base_source_version":str(source_version),
              "base_latest_game_date":base.isoformat(), "requested_through":last.isoformat(),
              "complete_through":None, "coverage_complete":False, "days":[], "receipts":[],
              "errors":[], "added_player_games":0, "explicit_dnps":0,
              "zero_minute_without_dnp_reason":0,
              "excluded_under_one_minute":0, "provider_requests":0,
              "coverage_scope":"PUBLISHED_FIXED_REGULAR_SEASON_GAMES",
              "does_not_change_csv_source_version":True}
    if last <= base:
        return [], report
    try:
        fixtures = _fixtures(calendar, official, base+dt.timedelta(days=1), last)
        observed = instant(calendar.get("generated_at"))
        if observed is None or observed > now:
            raise ValueError("SCHEDULE_OBSERVATION_INVALID")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        report.update(status="UNVERIFIED", errors=[str(error)])
        return [], report
    prior = (previous.get("official_form_supplement") or {}).get("receipts", []) if isinstance(previous, dict) else []
    added, inactive, zero_minutes, seen = [], [], [], set()
    source = request or request_json
    for fixture in fixtures:
        matches = [r for r in prior if isinstance(r, dict) and r.get("canonical_game_id") == str(fixture["id"])]
        receipt = None
        if len(matches) == 1:
            try:
                _receipt_rows(matches[0], fixture, now, official, revisions)
                receipt = copy.deepcopy(matches[0])
            except (ValueError, TypeError, KeyError, AttributeError):
                pass
        if receipt is None:
            try:
                url = NBA_BOX_ALT.format(fixture["official_game_id"])
                report["provider_requests"] += 1
                raw = source(url)
                observed = dt.datetime.now(dt.timezone.utc) if request is None else now
                _,revision = _box_fixture(raw, fixture, official, revisions, observed)
                receipt = {"canonical_game_id":str(fixture["id"]), "source_url":url,
                           "captured_at":observed.isoformat(), "verified_start_revision":revision,
                           "raw_sha256":digest(raw), "box":_compact_box(raw)}
                receipt["receipt_sha256"] = digest(receipt)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
                report["errors"].append(f"{fixture['official_game_id']}:{type(error).__name__}:{error}")
                continue
        try:
            checked_now = dt.datetime.now(dt.timezone.utc) if request is None else now
            rows, dnps, zero = _receipt_rows(receipt, fixture, checked_now, official, revisions)
            for row in rows+dnps+zero:
                key = (str(row.get("id") or row.get("nba_person_id")), row["date"])
                if key in seen:
                    raise ValueError("DUPLICATE_PLAYER_DATE_ACROSS_GAMES")
                seen.add(key)
            report["receipts"].append(receipt)
            added.extend(rows); inactive.extend(dnps); zero_minutes.extend(zero)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            report["errors"].append(f"{fixture['official_game_id']}:{type(error).__name__}:{error}")
    for offset in range((last-base).days):
        day = (base+dt.timedelta(days=offset+1)).isoformat()
        expected = sorted(str(g["id"]) for g in fixtures if g["date_eastern"] == day)
        complete = sorted(r["canonical_game_id"] for r in report["receipts"]
                          if r["box"]["game"]["gameTimeUTC"] and
                          instant(r["box"]["game"]["gameTimeUTC"]).astimezone(ET).date().isoformat() == day)
        report["days"].append({"date":day, "expected_game_ids":expected,
                               "verified_game_ids":complete, "complete":complete == expected})
    if report["errors"] or len(report["receipts"]) != len(fixtures):
        report["status"] = "PARTIAL_OFFICIAL_FINALS"
        return [], report
    # Preserve the source CSV's existing >=1 minute appearance convention.
    excluded = sum(r["MIN"] < 1 for r in added)
    added = [r for r in added if r["MIN"] >= 1]
    known = defaultdict(set)
    for game in games:
        known[str(game["id"])].add(name(game["player"]))
    if any(r["id"] in known and known[r["id"]] != {name(r["player"])} for r in added):
        report.update(status="UNVERIFIED", errors=["OFFICIAL_CSV_PLAYER_IDENTITY_CONFLICT"])
        return [], report
    report.update(status="COMPLETE_OFFICIAL_FINAL_SLATES", coverage_complete=True,
                  complete_through=last.isoformat(), added_player_games=len(added),
                  explicit_dnps=len(inactive), excluded_under_one_minute=excluded,
                  zero_minute_without_dnp_reason=len(zero_minutes),
                  added_rows_sha256=digest(added))
    return added, report


def verified_through(snapshot, calendar, official, now, revisions=None):
    """Recheck coverage and exact appended observations; never trust a flag."""
    try:
        proof = snapshot["official_form_supplement"]
        at = instant(snapshot["updated_at"])
        base = dt.date.fromisoformat(proof["base_latest_game_date"])
        through = dt.date.fromisoformat(proof["complete_through"])
        if (proof["schema"] != SCHEMA or proof["status"] != "COMPLETE_OFFICIAL_FINAL_SLATES"
                or proof["coverage_complete"] is not True or proof["errors"]
                or proof["base_source_version"] != snapshot["source_version"]
                or proof["base_latest_game_date"] != snapshot["csv_latest_game_date"]
                or not base <= dt.date.fromisoformat(snapshot["source_version"]) <= through
                or not re.fullmatch(r"[a-f0-9]{64}", snapshot["csv_source_sha256"])
                or snapshot["observed_player_games"] != snapshot["csv_observed_player_games"]+proof["added_player_games"]
                or at is None or at > now or through >= at.astimezone(ET).date()
                or instant(calendar.get("generated_at")) is None or instant(calendar["generated_at"]) > now
                or dt.date.fromisoformat(snapshot["latest_game_date"]) > through):
            return None
        fixtures = _fixtures(calendar, official, base+dt.timedelta(days=1), through)
        receipts = proof["receipts"]
        if len(receipts) != len(fixtures):return None
        rows, dnps, zero_minutes = [], [], []
        for fixture in fixtures:
            receipt, = [r for r in receipts if r["canonical_game_id"] == str(fixture["id"])]
            played, inactive, zero = _receipt_rows(receipt, fixture, at, official, revisions)
            rows.extend(played);dnps.extend(inactive);zero_minutes.extend(zero)
        if len({(r.get("id") or r.get("nba_person_id"),r["date"]) for r in rows+dnps+zero_minutes}) != len(rows)+len(dnps)+len(zero_minutes):
            return None
        excluded = sum(r["MIN"] < 1 for r in rows)
        rows = [r for r in rows if r["MIN"] >= 1]
        if (proof["added_rows_sha256"] != digest(rows) or proof["added_player_games"] != len(rows)
                or proof["explicit_dnps"] != len(dnps) or proof["excluded_under_one_minute"] != excluded):
            return None
        if proof["zero_minute_without_dnp_reason"] != len(zero_minutes):return None
        players = {p["player_id"]:p for p in snapshot["players"]}
        if len(players) != len(snapshot["players"]):return None
        expected = defaultdict(dict)
        latest = {}
        for row in rows:
            player = players[row["id"]]
            if name(player["player"]) != name(row["player"]):return None
            if row["id"] not in latest or latest[row["id"]]["date"] < row["date"]:
                latest[row["id"]] = row
            expected[row["id"]][row["date"]] = [row["date"],row["opponent"]]+[
                int(row[k]) if float(row[k]).is_integer() else round(row[k],2)
                for k in ("PTS","REB","AST","PRA","MIN")]
        for pid,player in players.items():
            actual = [r for r in player["log"] if base.isoformat() < r[0] <= through.isoformat()]
            wanted = expected.get(pid,{})
            if len(actual) != len(wanted) or {r[0]:r for r in actual} != wanted:return None
            if pid in latest and (player["team"] != latest[pid]["team"]
                                  or player["latest_game"] != latest[pid]["date"]):return None
        # The proof must contain each contiguous dated slate, including a
        # verified calendar day with no games; no skipped date can advance it.
        days = []
        for offset in range((through-base).days):
            day = (base+dt.timedelta(days=offset+1)).isoformat()
            ids = sorted(str(g["id"]) for g in fixtures if g["date_eastern"] == day)
            days.append({"date":day,"expected_game_ids":ids,"verified_game_ids":ids,"complete":True})
        return through if proof["days"] == days else None
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        return None
