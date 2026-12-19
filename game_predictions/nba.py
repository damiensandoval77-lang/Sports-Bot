"""Independent, uncalibrated NBA full-game scoring model.

The model consumes completed boxscores, never bookmaker prices or player-prop
forecasts.  Fixed design choices are declared here; none is a claimed measured
advantage.  ``context_from_sources(root, game, now)`` reads only saved sources.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

MODEL = "NBA_GAME_V1"
UTC = timezone.utc
EASTERN = ZoneInfo("America/New_York")
TEAMS = frozenset("ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS".split())
ALIASES = {"BRK": "BKN", "NO": "NOP", "NY": "NYK", "GS": "GSW", "SA": "SAS", "UTAH": "UTA", "PHO": "PHX", "WSH": "WAS"}
MIN_GAMES = 30
MIN_TEAM_GAMES = 5
MAX_AGE_DAYS = 240
HALF_LIFE_DAYS = 35.0
SOURCE = "https://github.com/sportsdataverse/hoopR-nba-data"
DEFINITION_SOURCE = "https://www.nba.com/stats/help/glossary"


def _stamp(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def _num(value):
    return (float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) else None)


def _team(value):
    name = str(value or "").upper()
    return ALIASES.get(name, name)


def _clip(value, lower, upper):
    return min(upper, max(lower, value))


def _load(path):
    try:
        value = json.loads(Path(path).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _coordinates(venue):
    if not isinstance(venue, dict):
        return None
    lat, lon = _num(venue.get("latitude")), _num(venue.get("longitude"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _distance(a, b):
    a, b = _coordinates(a), _coordinates(b)
    if not a or not b:
        return None
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    delta_lat, delta_lon = lat2 - lat1, math.radians(b[1] - a[1])
    arc = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(_clip(arc, 0, 1)))


def _possessions(row):
    stats = [row.get(side + "_stats", {}) for side in ("home", "away")]
    if any(not isinstance(s, dict) for s in stats):
        return None
    values = [_num(s.get("possessions")) for s in stats]
    if any(x is None or not 50 <= x <= 180 for x in values):
        return None
    return sum(values) / 2


def _minutes(row):
    value = _num(row.get("game_minutes", 48))
    return value if value is not None and 48 <= value <= 98 else None


def _history(history, cutoff, game_id=None):
    """One exact final per fixture; conflicting finals are withheld entirely."""
    rows, conflicts = {}, set()
    for raw in history if isinstance(history, (list, tuple)) else []:
        if not isinstance(raw, dict) or raw.get("sport") != "NBA" or raw.get("status") != "final":
            continue
        row = dict(raw)
        gid = str(row.get("game_id", ""))
        start, seen, finished = _stamp(row.get("start")), _stamp(row.get("observed_at")), _stamp(row.get("completed_at"))
        home, away = _team(row.get("home")), _team(row.get("away"))
        hs, aws = _num(row.get("home_score")), _num(row.get("away_score"))
        if (not gid or gid == str(game_id) or not start or not seen or not row.get("source")
                or not start < cutoff or not start <= seen <= cutoff
                or (cutoff - start).total_seconds() > MAX_AGE_DAYS * 86400
                or (row.get("completed_at") is not None and (not finished or not start <= finished <= seen))
                or home not in TEAMS or away not in TEAMS or home == away
                or any(x is None or int(x) != x or not 30 <= x <= 250 for x in (hs, aws))
                or hs == aws):
            continue
        row.update(game_id=gid, home=home, away=away, start=start.isoformat(),
                   observed_at=seen.isoformat(), home_score=int(hs), away_score=int(aws))
        # Source refresh times may differ. Conflicting measurements may not be
        # resolved by list order or whichever one improves the model.
        try:
            signature = _digest({k: row.get(k) for k in ("start", "home", "away", "home_score", "away_score",
                                                         "home_stats", "away_stats", "game_minutes", "neutral_site")})
        except (TypeError, ValueError):
            continue
        if gid in rows and rows[gid][0] != signature:
            conflicts.add(gid)
        if gid not in rows or seen < _stamp(rows[gid][1]["observed_at"]):
            rows[gid] = (signature, row)
    return sorted((row for gid, (_, row) in rows.items() if gid not in conflicts), key=lambda r: (r["start"], r["game_id"]))


def history_from_sources(root, now):
    """Normalize the existing validated, free hoopR boxscore cache.

    The upstream importer reconciles player points against team scores and uses
    a six-hour completion guard. We retain that source contract and do not invent
    an exact final-whistle timestamp. The cache observation time is preserved.
    """
    now = _stamp(now)
    if not now:
        return []
    feed = _load(Path(root) / "data/model_lab/feeds.json").get("hoops", {})
    if not isinstance(feed, dict) or not isinstance(feed.get("data"), dict):
        return []
    observed = _stamp(feed.get("observed"))
    if not observed or observed > now:
        return []
    rows = []
    for gid, raw in feed.get("data", {}).items():
        if not isinstance(raw, dict):
            continue
        home, away, start = _team(raw.get("home")), _team(raw.get("away")), _stamp(raw.get("start"))
        if home == away or home not in TEAMS or away not in TEAMS or not start or start + timedelta(hours=6) > observed:
            continue
        sides = raw.get("teams", {})
        normalized = {}
        for team in (home, away):
            t = sides.get(team, {})
            players = t.get("players", {})
            if not isinstance(players, dict) or len(players) < 5:
                break
            ps = list(players.values())
            if any(not isinstance(p, dict) or _num(p.get("PTS")) is None or _num(p.get("m")) is None for p in ps):
                break
            score, poss = _num(t.get("score")), _num(t.get("poss"))
            minutes = sum(p["m"] for p in ps)
            if score is None or poss is None or sum(p["PTS"] for p in ps) != score or not 229 <= minutes <= 495:
                break
            normalized[team] = dict(possessions=poss, player_minutes=minutes, players=players,
                                    complete_player_boxscore=True)
        if len(normalized) != 2:
            continue
        # Displayed player minutes are rounded; infer only regulation/OT length
        # and document it as an estimate, rather than assert an observed period.
        mean_minutes = sum(t["player_minutes"] for t in normalized.values()) / 10
        duration = 48 + 5 * max(0, round((mean_minutes - 48) / 5))
        rows.append(dict(sport="NBA", game_id=str(gid), start=start.isoformat(), home=home, away=away,
                         status="final", home_score=sides[home]["score"], away_score=sides[away]["score"],
                         home_stats=normalized[home], away_stats=normalized[away], game_minutes=duration,
                         game_minutes_method="estimated_from_reconciled_player_minutes",
                         source=SOURCE, observed_at=observed.isoformat(), completed_at=None,
                         final_evidence="reconciled_boxscore_with_six_hour_source_guard",
                         neutral_site=raw.get("neutral_site", False),
                         **({"venue": raw["venue"]} if isinstance(raw.get("venue"), dict) else {})))
    return _history(rows, now)


def context_from_sources(root, game, now):
    """Return saved verified inputs; ``forecast`` independently checks their age."""
    root = Path(root)
    feed = _load(root / "data/model_lab/feeds.json")
    report = _load(root / "docs/injury_context.json")
    lineups = []
    for team, receipt in feed.get("lineups", {}).items():
        if isinstance(receipt, dict):
            lineups.append(dict(team=_team(team), player_ids=receipt.get("ids"),
                                start=receipt.get("tip"), observed_at=receipt.get("at"),
                                confirmed=True, source="https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"))
    departures = _load(root / "docs/verified_nba_roster_departures.json")
    return dict(injury_report=report, lineups=lineups, roster_departures=departures.get("roster_departures", []))


def _schedule_context(team, rows, target):
    previous = next((r for r in reversed(rows) if team in (r["home"], r["away"])), None)
    if previous is None:
        return dict(rest_hours=None, rest_feature=0.0, travel_km=None, travel_feature=0.0, previous_game=None)
    hours = (_stamp(target["start"]) - _stamp(previous["start"])).total_seconds() / 3600
    distance = _distance(previous.get("venue"), target.get("venue"))
    # Straight-line venue distance is a schedule proxy, not a claim about a
    # team's actual itinerary. Missing coordinates do not become zero miles.
    travel = (math.log1p(distance / 1000) * math.exp(-max(0, hours - 24) / 48)) if distance is not None else 0.0
    return dict(rest_hours=round(hours, 3), rest_feature=_clip((hours - 48) / 24, -1, 2),
                travel_km=round(distance, 2) if distance is not None else None,
                travel_feature=travel, previous_game=previous["game_id"])


def _records(rows, cutoff):
    prior, output = [], []
    for game in rows:
        poss, minutes = _possessions(game), _minutes(game)
        if poss is not None and minutes is not None:
            for side, opponent_side in (("home", "away"), ("away", "home")):
                team, opponent = game[side], game[opponent_side]
                ctx = _schedule_context(team, prior, game)
                output.append(dict(game=game, side=side, team=team, opponent=opponent,
                                   points=game[side + "_score"], allowed=game[opponent_side + "_score"],
                                   rating=game[side + "_score"] * 100 / poss,
                                   defensive_rating=game[opponent_side + "_score"] * 100 / poss,
                                   poss=poss, pace=poss * 48 / minutes,
                                   home=(0 if game.get("neutral_site") is True else 1 if side == "home" else -1),
                                   weight=2 ** (-max(0, (cutoff - _stamp(game["start"])).total_seconds() / 86400) / HALF_LIFE_DAYS),
                                   **ctx))
        prior.append(game)
    return output


def _mean(items, key, prior=0.0, prior_weight=0.0):
    denominator = sum(r["weight"] for r in items) + prior_weight
    return ((sum(r["weight"] * r[key] for r in items) + prior * prior_weight) / denominator) if denominator else prior


def _fit(records):
    teams = sorted({r["team"] for r in records})
    positions = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    league = _mean(records, "rating")
    x = np.zeros((len(records), 2 * n + 3), dtype=float)
    y, weights = [], []
    for i, r in enumerate(records):
        x[i, positions[r["team"]]] = 1
        x[i, n + positions[r["opponent"]]] = 1
        x[i, 2 * n:] = (r["home"], r["rest_feature"], r["travel_feature"])
        y.append(r["rating"] - league)
        weights.append(r["weight"])
    weights = np.asarray(weights)
    penalty = np.diag([8.0] * (2 * n) + [30.0, 30.0, 50.0])
    coeff = np.linalg.solve(x.T @ (weights[:, None] * x) + penalty, x.T @ (weights * np.asarray(y)))
    predicted = league + x @ coeff
    for r, value in zip(records, predicted):
        r["residual_rating"] = r["rating"] - float(value)
        r["residual_points"] = r["residual_rating"] * r["poss"] / 100
    return league, positions, coeff


def _effect(records, player_id, field):
    complete = [r for r in records if r["game"].get(r["side"] + "_stats", {}).get("complete_player_boxscore") is True]
    def present(r):
        p = r["game"][r["side"] + "_stats"].get("players", {}).get(player_id, {})
        return (p.get("s") == 1 if field == "starter" else (_num(p.get("m")) or 0) >= 8)
    with_player = [r for r in complete if present(r)]
    without_player = [r for r in complete if not present(r)]
    if len(with_player) < 3 or len(without_player) < 3:
        return None
    effective = len(with_player) * len(without_player) / len(complete)
    estimate = (_mean(with_player, "residual_rating") - _mean(without_player, "residual_rating")) * effective / (effective + 12)
    return dict(estimate=_clip(estimate, -4, 4), baseline_presence=sum(r["weight"] for r in with_player) / sum(r["weight"] for r in complete),
                with_games=len(with_player), without_games=len(without_player), observational=True)


def _availability(team, game, records, context, now):
    report = context.get("injury_report", {})
    report = report if isinstance(report, dict) else {}
    start = _stamp(game["start"])
    date = start.astimezone(EASTERN).date().isoformat()
    seen, issued = _stamp(report.get("generated_at")), _stamp(report.get("report_issued_at"))
    verified = (report.get("status") == "OFFICIAL_NBA_REPORT_VERIFIED" and report.get("injury_data_verified") is True
                and bool(report.get("source_pdf")) and seen and issued and issued <= seen <= now < start
                and now - issued <= timedelta(hours=6))
    statuses = {}
    if verified:
        for p in report.get("players", []) or []:
            if not isinstance(p, dict) or _team(p.get("team")) != team or p.get("game_date") != date:
                continue
            pid, status = str(p.get("player_id") or ""), str(p.get("status") or "").upper()
            if not pid.isdigit() or status not in ("OUT", "AVAILABLE", "QUESTIONABLE", "DOUBTFUL", "PROBABLE"):
                continue
            statuses[pid] = status if pid not in statuses or statuses[pid] == status else "CONFLICTING"
    departure_ids = set()
    for p in context.get("roster_departures", []) or []:
        if not isinstance(p, dict):
            continue
        observed, effective = _stamp(p.get("observed_at")), _stamp(p.get("effective_at"))
        if (p.get("status") == "OFFICIAL_TRADE_VERIFIED" and _team(p.get("departed_team")) == team
                and str(p.get("player_id", "")).isdigit() and observed and effective
                and effective <= observed <= now and p.get("sources")):
            departure_ids.add(str(p["player_id"]))
    unavailable = {pid for pid, status in statuses.items() if status == "OUT"} | departure_ids
    adjustments, unsupported = [], []
    for pid in sorted(unavailable):
        effect = _effect(records, pid, "present")
        if effect:
            adjustments.append(dict(player_id=pid, reason="roster_departure" if pid in departure_ids else "verified_out",
                                    rating_change=round(-effect["baseline_presence"] * effect["estimate"], 5), **effect))
        else:
            unsupported.append(pid)
    injury_change = _clip(sum(r["rating_change"] for r in adjustments), -6, 6)
    # Questionable/Doubtful is uncertainty, never a guessed participation probability.
    uncertain = sorted(pid for pid, status in statuses.items() if status in ("QUESTIONABLE", "DOUBTFUL", "PROBABLE", "CONFLICTING"))
    lineup_candidates = []
    for row in context.get("lineups", []) or []:
        if not isinstance(row, dict) or _team(row.get("team")) != team or row.get("confirmed") is not True:
            continue
        at = _stamp(row.get("observed_at"))
        ids = row.get("player_ids", [])
        if (row.get("source") and _stamp(row.get("start")) == start and at and at <= now < start
                and now - at <= timedelta(minutes=90) and isinstance(ids, list)
                and all(isinstance(x, str) and x.isdigit() for x in ids) and len(ids) == len(set(ids)) == 5):
            lineup_candidates.append((at, set(ids)))
    lineup = max(lineup_candidates, key=lambda row: row[0]) if lineup_candidates else None
    lineup_conflict = bool(lineup and (lineup[1] & unavailable or any(at == lineup[0] and ids != lineup[1] for at, ids in lineup_candidates)))
    lineup_effects = []
    if lineup and not lineup_conflict:
        for pid in sorted(lineup[1]):
            effect = _effect(records, pid, "starter")
            if effect:
                lineup_effects.append(dict(player_id=pid, rating_change=round((1 - effect["baseline_presence"]) * effect["estimate"], 5), **effect))
    report_status = "verified_report" if verified and statuses else "no_matching_team_rows" if verified else "unavailable_or_stale"
    return dict(status=report_status, source=report.get("source_pdf") if verified else None,
                report_issued_at=issued.isoformat() if verified else None, listed_players=len(statuses),
                out_player_ids=sorted(pid for pid in unavailable if pid not in departure_ids),
                departure_player_ids=sorted(departure_ids), uncertain_player_ids=uncertain,
                unsupported_impact_player_ids=unsupported, effects=adjustments,
                rating_change=round(injury_change, 5), impact_method="shrunk_same_team_presence_residual_association",
                causal_effect_established=False, unlisted_players_are_not_confirmed_available=True,
                lineup=dict(status="conflicting" if lineup_conflict else "confirmed" if lineup else "unconfirmed",
                            player_ids=sorted(lineup[1]) if lineup and not lineup_conflict else [], effects=lineup_effects,
                            rating_change=round(_clip(sum(r["rating_change"] for r in lineup_effects), -2, 2), 5)))


def forecast(game, history, context=None, *, now=None):
    """Forecast final scores from pregame evidence; probabilities remain uncalibrated.

    ``home_margin`` means home score minus away score. ``uncertainty`` describes
    estimated full-game residual scales, not confidence intervals on the mean.
    """
    now = _stamp(now or datetime.now(UTC))
    game = dict(game) if isinstance(game, dict) else {}
    context = context if isinstance(context, dict) else {}
    start, home, away = _stamp(game.get("start")), _team(game.get("home")), _team(game.get("away"))
    result = dict(sport="NBA", model=MODEL, status="unavailable", reason=None, projection=None,
                  uncertainty=None, features={}, training={}, calibrated=False, research_only=True,
                  sources=[SOURCE, DEFINITION_SOURCE])
    if (not now or not start or not now < start or game.get("sport") != "NBA" or not game.get("game_id")
            or game.get("status") not in ("scheduled", "pre", "upcoming")
            or home not in TEAMS or away not in TEAMS or home == away):
        result["reason"] = "An exact upcoming NBA fixture and pregame evaluation time are required."
        return result
    game.update(home=home, away=away, start=start.isoformat())
    rows = _history(history, now, game["game_id"])
    records = _records(rows, now)
    sides = {team: [r for r in records if r["team"] == team] for team in (home, away)}
    result["training"] = dict(games=len(records) // 2, home_games=len(sides[home]), away_games=len(sides[away]),
                               latest_game_start=max((r["game"]["start"] for r in records), default=None),
                               latest_observation_at=max((r["observed_at"] for r in rows), default=None),
                               minimum_games=MIN_GAMES, minimum_team_games=MIN_TEAM_GAMES,
                               half_life_days=HALF_LIFE_DAYS, all_results_available_by=now.isoformat())
    if len(records) // 2 < MIN_GAMES or min(map(len, sides.values())) < MIN_TEAM_GAMES:
        result.update(status="insufficient_history", reason="Need 30 completed games with possessions and five for each team.")
        return result
    league, positions, coeff = _fit(records)
    n = len(positions)
    league_pace = _mean(records, "pace")
    pace = {team: _mean(rs, "pace", league_pace, 8) for team, rs in sides.items()}
    projected_pace = _clip((pace[home] + pace[away]) / 2, 80, 120)
    # Final-score forecasts include the historically observed mean overtime
    # duration, while pace remains a regulation-length measure.
    minutes = _mean([dict(weight=r["weight"], duration=_minutes(r["game"])) for r in records], "duration")
    projected_possessions = projected_pace * minutes / 48
    features = dict(league=dict(offensive_rating=round(league, 3), pace=round(league_pace, 3)),
                    projected_pace=round(projected_pace, 3), projected_possessions=round(projected_possessions, 3),
                    estimated_overtime_minutes=round(minutes - 48, 3),
                    home_court=dict(status="neutral_site" if game.get("neutral_site") is True else "estimated_from_history",
                                    rating_effect_per_side=0.0 if game.get("neutral_site") is True else round(float(coeff[2*n]), 4),
                                    fitted_rating_coefficient=round(float(coeff[2*n]), 4)),
                    rest_coefficient=round(float(coeff[2*n+1]), 4), travel_coefficient=round(float(coeff[2*n+2]), 4), teams={})
    points, scales = {}, {}
    league_variance = _mean([dict(r, square=r["residual_points"]**2) for r in records], "square")
    pair_residuals = defaultdict(dict)
    for r in records:
        pair_residuals[r["game"]["game_id"]][r["side"]] = r["residual_points"]
    paired = [r for r in pair_residuals.values() if set(r) == {"home", "away"}]
    corr = float(np.corrcoef([r["home"] for r in paired], [r["away"] for r in paired])[0, 1]) if len(paired) > 20 else 0.0
    if not math.isfinite(corr):
        corr = 0.0
    for team, opponent, sign in ((home, away, 1), (away, home, -1)):
        rs = sides[team]
        schedule = _schedule_context(team, rows, game)
        home_effect = 0 if game.get("neutral_site") is True else sign * float(coeff[2*n])
        rest_effect = schedule["rest_feature"] * float(coeff[2*n+1])
        travel_effect = schedule["travel_feature"] * float(coeff[2*n+2])
        availability = _availability(team, game, rs, context, now)
        h2h = [r for r in rs if r["opponent"] == opponent]
        matchup = _clip(_mean(h2h, "residual_rating", 0, 12), -2, 2) if len(h2h) >= 2 else 0.0
        rating = (league + float(coeff[positions[team]]) + float(coeff[n + positions[opponent]])
                  + home_effect + rest_effect + travel_effect + matchup
                  + availability["rating_change"] + availability["lineup"]["rating_change"])
        points[team] = _clip(rating * projected_possessions / 100, 65, 170)
        variance = _mean([dict(r, square=r["residual_points"]**2) for r in rs], "square", league_variance, 12)
        context_uncertainty = min(4, len(availability["uncertain_player_ids"])) * 0.25
        scales[team] = _clip(max(10, math.sqrt(max(0, variance)) * 1.1) + context_uncertainty, 10, 22)
        features["teams"][team] = dict(offensive_rating=round(league + float(coeff[positions[team]]), 3),
                                      defensive_rating=round(league + float(coeff[n + positions[team]]), 3),
                                      pace=round(pace[team], 3), recent_games=min(len(rs), 5),
                                      recent_offensive_rating=round(_mean(rs[-5:], "rating"), 3),
                                      recent_defensive_rating=round(_mean(rs[-5:], "defensive_rating"), 3),
                                      rest=dict(status="available" if schedule["rest_hours"] is not None else "unavailable",
                                                hours=schedule["rest_hours"], rating_change=round(rest_effect, 4)),
                                      travel=dict(status="venue_distance_proxy" if schedule["travel_km"] is not None else "venue_coordinates_unavailable",
                                                  kilometers=schedule["travel_km"], rating_change=round(travel_effect, 4), actual_itinerary_verified=False),
                                      matchup=dict(games=len(h2h), rating_change=round(matchup, 4), method="shrunk_prior_meeting_residual"),
                                      availability=availability)
    hs, aws = round(points[home], 3), round(points[away], 3)
    result.update(status="ready", reason="Uncalibrated full-game model; prospective evidence is required for promotion.",
                  projection=dict(home_score=hs, away_score=aws, total=round(hs+aws, 3), home_margin=round(hs-aws, 3)),
                  uncertainty=dict(home_sd=round(scales[home], 4), away_sd=round(scales[away], 4),
                                   score_correlation=round(_clip(corr, -0.25, 0.45), 4),
                                   method="shrunk_unvalidated_score_residuals", calibrated=False), features=features)
    return result
