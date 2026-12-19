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
    def valid_form(snapshot):
        at = moment(snapshot["updated_at"])
        source_current = day-dt.timedelta(days=1) <= dt.date.fromisoformat(snapshot["source_version"]) <= day
        if not source_current:
            from iphone_bot.official_form_supplement import verified_through
            through = verified_through(snapshot, inputs.get("nba_season_schedule_2026_27.json", {}),
                                       inputs.get("official_nba_game_ids.json", {}), now,
                                       revisions=inputs.get("nba/verified_historical_start_revisions.json", {}))
            source_current = through is not None and day-dt.timedelta(days=1) <= through < day
        return (at is not None and dt.timedelta() <= now-at <= dt.timedelta(hours=12)
                and snapshot["season"] == f"{season}-{str(season+1)[-2:]}"
                and snapshot["failed_game_count"] == 0
                and snapshot["player_count"] == len(snapshot["players"])
                and snapshot["log_fields"] == ["date","opponent","PTS","REB","AST","PRA","MIN"]
                and source_current)
    if not valid_form(form):
        return None
    player, = [p for p in form["players"] if name(p["player"]) == name(q["player"])]
    # A verified trade does not make old-team statistics new-team history.
    if q.get("provider_team") and q["provider_team"] != player["team"]:
        return _new_team_history(q, game, inputs, now, form, player)
    # A stats-only refresh can replace the timestamp without changing the
    # observations. Preserve the original model input, not a relabeled copy.
    # Refuse the old hold if the latest independent form disagrees about this
    # player, or if the paired snapshot is missing or does not match the hold.
    fresh = inputs["ai_projection_fallback.json"]
    if fresh.get("history_exclusions"):
        holds = [r for r in fresh["history_exclusions"]
                 if r["player_id"] == player["player_id"] and moment(r["start"]) == tip]
        if len(holds) == 1 and moment(holds[0]["form_at"]) != moment(form["updated_at"]):
            pinned = inputs.get("ai_projection_form_evidence.json")
            if (not isinstance(pinned, dict) or not valid_form(pinned)
                    or moment(pinned["updated_at"]) != moment(holds[0]["form_at"])
                    or moment(pinned["updated_at"]) > moment(form["updated_at"])
                    or pinned["source_version"] != form["source_version"]):
                return None
            original_player, = [p for p in pinned["players"]
                                 if name(p["player"]) == name(q["player"])]
            if (original_player != player
                    or sum(p["player_id"] == player["player_id"] for p in pinned["players"]) != 1):
                return None
            form, player = pinned, original_player
    pid, team, count = player["player_id"], player["team"], player["games"]
    if (inputs["verified_nba_roster_departures.json"]["status"] != "OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED"
            or not pid.isdecimal() or team not in (game["away_abbreviation"],game["home_abbreviation"])
            or q.get("provider_team",team) != team
            or type(count) is not int or count < 1 or not player["log"]
            or min(count,form.get("log_games",count)) != len(player["log"])
            or sum(p["player_id"] == pid for p in form["players"]) != 1
            or departed_before(pid, team, game["start"], [inputs["verified_nba_roster_departures.json"]], now)):
        return None
    archive = inputs["ai_no_line_pregame_archive.json"]
    if (fresh["status"] != "PREGAME_PROJECTIONS_NO_LINES" or not fresh["predictions"]
            or archive["status"] != "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE" or not archive["predictions"]):
        return None
    for p in fresh["predictions"] + archive["predictions"] + archive["prediction_versions"]:
        if moment(p["start"]) == tip and (str(p["player_id"]) == pid or name(p["player"]) == name(q["player"])):
            return None
    # Cross-check each appearance against official final box scores by ID.
    finals, inactive = {}, {}
    # Some older official cache rows predate person-ID enrichment. They
    # cannot prove an appearance, but must not invalidate a long-gap hold
    # when the latest appearance and recent DNPs are independently ID-verified.
    holds = [h for h in fresh.get("history_exclusions", [])
             if h.get("player_id") == pid and moment(h.get("start")) == tip]
    gap_hold = len(holds) == 1 and holds[0].get("reason") == "GAP_OVER_NINE_DAYS"
    log_by_day = {row[0]: row for row in player["log"]}
    legacy_unidentified = set()
    for r in inputs["verified_final_player_cache.json"]["rows"]:
        if (r.get("source") != "NBA_CDN_FINAL" or r.get("team") != team
                or not f"{season}-09-01" <= r["date"] < day.isoformat()
                or (str(r.get("nba_person_id")) != pid and name(r["player"]) != name(q["player"]))):
            continue
        if not verified_row(r) or name(r["player"]) != name(q["player"]):
            return None
        if not r.get("nba_person_id"):
            d = r["date"]
            row = log_by_day.get(d)
            if (not gap_hold or not row or d >= player["latest_game"]
                    or d not in holds[0]["same_team_dates"]
                    or r.get("dnp_final_verified") is True or d in legacy_unidentified
                    or row[1:6] != [r[k] for k in ("opponent", "PTS", "REB", "AST", "PRA")]
                    or row[6] <= 0):
                return None
            legacy_unidentified.add(d)
            continue
        if str(r["nba_person_id"]) != pid:
            return None
        if r["date"] in finals or r["date"] in inactive:
            return None
        if r.get("dnp_final_verified") is True:
            inactive[r["date"]] = r
            continue
        finals[r["date"]] = r
    if legacy_unidentified and (player["latest_game"] not in finals
            or legacy_unidentified.intersection(set(finals) | set(inactive))):
        return None
    if fresh.get("history_exclusions"):
        proof = _recorded_hold(q, tip, day, player, form, fresh, finals, inactive, now)
        if proof and legacy_unidentified:
            proof["older_unidentified_cache_dates_not_used"] = sorted(legacy_unidentified)
        return proof
    if (count >= MIN_APPEARANCES or len(finals) != count or set(finals) != {row[0] for row in player["log"]}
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



def _new_team_history(q, game, inputs, now, form, player):
    """Prove a recent trade-related history shortage without relabeling games.

    Require official two-team trade receipts, complete dated game-ID mapping,
    and one exact independently verified final appearance/DNP for every
    destination game since the trade. Missing rows are not evidence of DNP.
    This is an abstention, not a projection or retroactive pick.
    """
    from iphone_bot.official_form_supplement import _fixtures
    from iphone_bot.verified_roster_departures import merge_departures
    if q.get("source") != "prizepicks_partner":
        return None
    pid, previous = player["player_id"], player["team"]
    team, opponent = q.get("provider_team"), q.get("provider_opponent")
    tip, captured = moment(q["event_start"]), moment(q["captured_at"])
    day = tip.astimezone(ET).date()
    if (not isinstance(pid, str) or not pid.isdecimal() or previous == team
            or {team, opponent} != {game["away_abbreviation"], game["home_abbreviation"]}
            or sum(p.get("player_id") == pid for p in form["players"]) != 1):
        return None
    roster = inputs["verified_nba_roster_departures.json"]
    if roster.get("status") != "OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED":
        return None
    moves = [r for r in merge_departures(roster, now=now) if r["player_id"] == pid]
    if not moves:
        return None
    latest = max(moment(r["effective_at"]) for r in moves)
    move, = [r for r in moves if moment(r["effective_at"]) == latest]
    observed = moment(move["observed_at"])
    first = latest.astimezone(ET).date()
    if (name(move["player"]) != name(q["player"]) or move["departed_team"] != previous
            or move["destination_team"] != team or not latest <= observed <= captured <= now < tip
            or not 1 <= (day-first).days <= 3
            or dt.date.fromisoformat(player["latest_game"]) >= first):
        return None
    fresh, archive = inputs["ai_projection_fallback.json"], inputs["ai_no_line_pregame_archive.json"]
    issued = moment(fresh["generated_at"])
    if (not issued or not moment(form["updated_at"]) or not issued <= now
            or now-issued > dt.timedelta(hours=12)
            or fresh["status"] != "PREGAME_PROJECTIONS_NO_LINES" or not fresh["predictions"]
            or archive["status"] != "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"
            or not archive["predictions"]):
        return None
    if any(moment(p["start"]) == tip and (str(p["player_id"]) == pid
            or name(p["player"]) == name(q["player"]))
            for p in fresh["predictions"] + archive["predictions"] + archive["prediction_versions"]):
        return None
    calendar = inputs["nba_season_schedule_2026_27.json"]
    generated = moment(calendar["generated_at"])
    if not generated or generated > now:
        return None
    prior = _fixtures(calendar, inputs["official_nba_game_ids.json"], first, day-dt.timedelta(days=1))
    target, = [g for g in calendar["games"] if str(g["id"]) == str(game["id"])]
    if (moment(target["start"]) != tip or target["away_abbreviation"] != game["away_abbreviation"]
            or target["home_abbreviation"] != game["home_abbreviation"]
            or any(g["date_eastern"] == day.isoformat()
                   and team in (g["away_abbreviation"], g["home_abbreviation"])
                   and moment(g["start"]) < tip for g in calendar["games"])):
        return None
    played = [g for g in prior if latest <= moment(g["start"]) < tip
              and team in (g["away_abbreviation"], g["home_abbreviation"])]
    # Do not infer zero from an empty calendar or an unconfirmed game.
    if not played or any(moment(g["start"]) >= now for g in played):
        return None
    cache = inputs["verified_final_player_cache.json"]
    if cache.get("version") != 1 or not isinstance(cache.get("rows"), list):
        return None
    finals = []
    for g in played:
        gid = g["official_game_id"]
        other = g["home_abbreviation"] if g["away_abbreviation"] == team else g["away_abbreviation"]
        rows = [r for r in cache["rows"] if r.get("source") == "NBA_CDN_FINAL"
                and r.get("source_game_id") == gid
                and (str(r.get("nba_person_id")) == pid or name(r.get("player")) == name(q["player"]))]
        row, = rows
        if (not verified_row(row) or str(row.get("nba_person_id")) != pid
                or name(row["player"]) != name(q["player"]) or row["team"] != team
                or row["opponent"] != other or row["date"] != g["date_eastern"]):
            return None
        finals.append(row)
    appearances = sum(r.get("dnp_final_verified") is not True for r in finals)
    if appearances >= MIN_APPEARANCES:
        return None
    return dict(reason="VERIFIED_NEW_TEAM_INSUFFICIENT_HISTORY", quote_id=identity(q),
                player=q["player"], player_id=pid, team=team, stat=MARKETS[q["market_key"]],
                appearances=appearances, required=MIN_APPEARANCES, form_at=form["updated_at"],
                previous_team=previous, trade_effective_at=move["effective_at"],
                trade_observed_at=move["observed_at"], trade_sources=move["sources"],
                verified_game_ids=sorted(r["source_game_id"] for r in finals),
                verified_dnp_game_ids=sorted(r["source_game_id"] for r in finals
                                            if r.get("dnp_final_verified") is True))


def _recorded_hold(q, tip, day, player, form, report, finals, inactive, now):
    """Cross-check a real model hold with current form and independent NBA finals."""
    pid = player["player_id"]
    proof, = [r for r in report["history_exclusions"]
              if r["player_id"] == pid and moment(r["start"]) == tip]
    issued = moment(report["generated_at"])
    if (not moment(form["updated_at"]) == moment(proof["form_at"]) <= issued <= now < tip
            or proof["game_id"] != q["canonical_game_id"] or proof["team"] != player["team"]
            or name(proof["player"]) != name(q["player"])):
        return None
    dates = proof["same_team_dates"]
    log = {row[0]:row for row in player["log"]}
    if (not dates or dates != sorted(set(dates)) or len(dates) > player["games"]
            or len(log) != len(player["log"]) or max(log) != player["latest_game"] or max(log) != dates[-1]
            or any(dt.date.fromisoformat(d) >= day for d in dates)
            or set(finals)-set(dates) or set(inactive).intersection(dates)):
        return None
    gap = (day-dt.date.fromisoformat(dates[-1])).days
    discrepancies = []
    for d in sorted(set(log).intersection(finals)):
        if log[d][1] != finals[d]["opponent"] or log[d][6] <= 0:
            return None
        if log[d][2:6] != [finals[d][k] for k in ("PTS","REB","AST","PRA")]:
            # An older stat correction cannot change days since the last
            # appearance. Surface it separately and never use it for grading.
            if gap <= 9 or d == dates[-1]:
                return None
            discrepancies.append(d)
    reason = "INSUFFICIENT_SAME_TEAM_HISTORY" if len(dates)<MIN_APPEARANCES else "GAP_OVER_NINE_DAYS"
    if proof["reason"] != reason or (len(dates)>=MIN_APPEARANCES and gap<=9):
        return None
    if gap > 9:
        # Finals cache may not reach an early-season appearance. Verify the
        # long gap with recent official DNPs, never from missing rows alone.
        evidence = [r for d,r in inactive.items() if 0 < (day-dt.date.fromisoformat(d)).days <= 9]
        if not evidence:
            return None
        reason = "GAP_OVER_NINE_DAYS"
    else:
        # All appearances on the new team must have exact official finals.
        if set(dates) != set(finals) or set(dates)-set(log):
            return None
        evidence = list(finals.values())
    return dict(reason=reason, quote_id=identity(q), player=q["player"], player_id=pid,
                team=player["team"], stat=MARKETS[q["market_key"]], appearances=len(dates),
                required=MIN_APPEARANCES, days_since_last_game=gap, form_at=form["updated_at"],
                earlier_stat_discrepancies=discrepancies,
                verified_game_ids=sorted(r["source_game_id"] for r in evidence))
