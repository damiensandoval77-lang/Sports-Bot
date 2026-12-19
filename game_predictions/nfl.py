"""Research-only NFL team-score forecasts from observed, completed games.

Score rates separate opponent-adjusted scoring from scrimmage-play volume. A
score-only fallback is explicit when verified play counts are absent. Sportsbook
prices never enter the predictor and outputs are not calibrated probabilities.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import mean, pvariance

MODEL = "NFL_GAME_V2"
UTC = dt.timezone.utc
TEAMS = frozenset("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LA LAC LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split())
ALIASES = {"LAR": "LA", "STL": "LA", "JAC": "JAX", "WSH": "WAS", "OAK": "LV", "SD": "LAC"}
HISTORY_DAYS = 400
HALF_LIFE_DAYS = 42
MIN_TEAM_GAMES = 4
MIN_LEAGUE_GAMES = 24
RATE_PRIOR_GAMES = 4.0
HOME_PRIOR_GAMES = 80.0
DOMESTIC_VENUES = frozenset("ATL97 BAL00 BOS00 BUF00 CAR00 CHI98 CIN00 CLE00 DAL00 DEN00 DET00 GNB00 HOU00 IND00 JAX00 KAN00 LAX01 MIA00 MIN01 NAS00 NOR00 NYC01 PHI00 PHO00 PIT00 SEA00 SFO01 TAM00 VEG00 WAS00".split())
INTERNATIONAL_VENUES = frozenset("MEL00 RIO00 LON02 LON00 PAR00 MAD01 MUN01 MEX00".split())


def canonical_team(value):
    value = str(value or "").strip().upper()
    value = ALIASES.get(value, value)
    return value if value in TEAMS else None


def _stamp(value):
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC) if value.tzinfo else None
    try:
        result = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo else None
    except (ValueError, TypeError):
        return None


def _number(value, low=None, high=None):
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result) or (low is not None and result < low) or (high is not None and result > high):
        return None
    return result


def _read(path):
    try:
        result = json.loads(Path(path).read_text())
        return result if isinstance(result, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _rows(value):
    return value if isinstance(value, (list, tuple)) else []


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _clamp(value, low, high):
    return max(low, min(high, value))


def _weighted(items, prior, strength=RATE_PRIOR_GAMES):
    items = list(items)
    return (prior * strength + sum(value * weight for value, weight in items)) / (strength + sum(weight for _, weight in items))


def _season_type(game):
    """Only an explicit season type or a known regular-week ID proves REG."""
    value = str(game.get("season_type") or game.get("game_type") or "").upper()
    if value in ("REG", "REGULAR", "REGULAR_SEASON", "2"):
        return "REG"
    if value in ("POST", "POSTSEASON", "PLAYOFFS", "WC", "DIV", "CON", "SB", "3"):
        return "POST"
    if value in ("PRE", "PRESEASON", "1"):
        return "PRE"
    match = re.fullmatch(r"\d{4}_(\d{2})_[A-Z]{2,3}_[A-Z]{2,3}", str(game.get("game_id")))
    return "REG" if not value and match and 1 <= int(match[1]) <= 18 else None


def _venue(venues, game_id, now):
    observed = _stamp(venues.get("observed"))
    row = venues.get("data", {}).get(game_id)
    if not observed or observed > now or not isinstance(row, list) or len(row) < 3 or not row[0] or not row[2]:
        return None
    from learning.feeds import SITES
    location = SITES.get(row[2])
    return dict(name=row[0], roof=row[1] or None, stadium_id=row[2],
                latitude=location[0] if location else None, longitude=location[1] if location else None,
                source="nflverse/nfldata games.csv", observed_at=observed.isoformat(),
                neutral_site=True if row[2] in INTERNATIONAL_VENUES else False if row[2] in DOMESTIC_VENUES else None)


def history_from_sources(root, now):
    """Read existing receipts, preserving actual observation clocks.

    Schedule scores must agree with complete, hash-verified PBP final receipts.
    Defensive play counts are inverted to derive the opponent's offensive tempo.
    """
    root, now = Path(root), _stamp(now)
    if now is None:
        raise ValueError("A timezone-aware observation time is required")
    schedule = _read(root / "docs/nfl/data/schedule_2026.json")
    feeds = _read(root / "data/model_lab/feeds.json")
    football = feeds.get("football", {})
    observed, schedule_at = _stamp(football.get("observed")), _stamp(schedule.get("generated_at"))
    if not observed or not schedule_at or max(observed, schedule_at) > now:
        return []
    from learning.nfl_passing_finals import replay
    data = football.get("data", {})
    finals, defense = data.get("passing_finals", {}).get("games", {}), data.get("defense", {})
    games = _rows(schedule.get("games"))
    ids = Counter(g.get("game_id") for g in games if isinstance(g, dict))
    output = []
    for game in games:
        if not isinstance(game, dict):
            continue
        game_id, start = game.get("game_id"), _stamp(game.get("kickoff_utc"))
        if ids[game_id] != 1 or game.get("status") != "final" or not start or start >= min(now, observed, schedule_at):
            continue
        home, away = canonical_team(game.get("home")), canonical_team(game.get("away"))
        if not home or not away or home == away:
            continue
        receipt = finals.get(game_id)
        if not isinstance(receipt, dict):
            continue
        try:
            if receipt.get("digest") != _digest({k: v for k, v in receipt.items() if k != "digest"}) or replay(receipt, game) != receipt.get("actuals"):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        venue = _venue(feeds.get("stadiums", {}), game_id, now)
        row = dict(sport="NFL", game_id=game_id, start=start.isoformat(), home=home, away=away,
                   home_score=game["home_score"], away_score=game["away_score"], status="final", season_type=_season_type(game),
                   neutral_site=bool(venue and venue["neutral_site"]), venue=venue,
                   source="nflverse schedule + reconciled complete PBP final", verified_final=True,
                   observed_at=max(observed, schedule_at).isoformat(), source_digest=receipt["digest"])
        for side, team, opponent in (("home", home, away), ("away", away, home)):
            counts = defense.get(f"{game_id}|{opponent}", {})
            passes, runs = _number(counts.get("passes"), 0, 110), _number(counts.get("runs"), 0, 110)
            plays = passes + runs if passes is not None and runs is not None else None
            if plays is not None and not 20 <= plays <= 150:
                plays = None
            quarterbacks = [p for p in receipt["passers"] if canonical_team(p.get("team")) == team]
            quarterbacks.sort(key=lambda p: float(p.get("attempts", 0)), reverse=True)
            primary = quarterbacks[0] if quarterbacks and (len(quarterbacks) == 1 or float(quarterbacks[0]["attempts"]) > float(quarterbacks[1]["attempts"])) else None
            row[side + "_stats"] = dict(plays=plays, pass_plays=passes if plays is not None else None,
                rush_plays=runs if plays is not None else None, primary_qb=primary.get("player_id") if primary else None,
                primary_qb_attempts=float(primary["attempts"]) if primary else None)
        output.append(row)
    return sorted(output, key=lambda r: (r["start"], r["game_id"]))


def context_from_sources(root, game, now):
    """Observed venue/weather and exact-game official availability only."""
    root, now = Path(root), _stamp(now)
    if now is None:
        raise ValueError("A timezone-aware observation time is required")
    game_id = str(game.get("game_id", ""))
    feeds = _read(root / "data/model_lab/feeds.json")
    inactives = _read(root / "docs/nfl/data/verified_inactives_2026.json")
    optional = _read(root / "docs/nfl/data/game_availability_2026.json")
    injury_rows = []
    for item in _rows(inactives.get("inactives")):
        if isinstance(item, dict) and item.get("game_id") == game_id:
            injury_rows.append(dict(item, status="out", verified=True,
                observed_at=item.get("published_at"), source=item.get("source_url")))
    return dict(game_id=game_id, venue=_venue(feeds.get("stadiums", {}), game_id, now),
        weather=feeds.get("weather", {}).get(game_id), injuries=injury_rows,
        starting_qbs=[r for r in _rows(optional.get("starting_qbs")) if isinstance(r, dict) and r.get("game_id") == game_id])


def _history(history, game, now):
    accepted, quarantined, excluded = {}, set(), Counter()
    target_start, target_id = _stamp(game.get("start")), str(game.get("game_id", ""))
    for raw in _rows(history):
        if not isinstance(raw, dict):
            excluded["malformed"] += 1
            continue
        start, observed = _stamp(raw.get("start")), _stamp(raw.get("observed_at"))
        home, away = canonical_team(raw.get("home")), canonical_team(raw.get("away"))
        scores = [_number(raw.get(side + "_score"), 0, 100) for side in ("home", "away")]
        completed = _stamp(raw.get("completed_at")) if raw.get("completed_at") else None
        if (raw.get("sport") != "NFL" or raw.get("status") != "final" or not raw.get("source")
                or not raw.get("game_id") or not home or not away or home == away
                or any(v is None or not v.is_integer() for v in scores) or not start or not observed
                or start >= now or observed > now or observed < start or start >= target_start
                or str(raw["game_id"]) == target_id or now - start > dt.timedelta(days=HISTORY_DAYS)
                or _season_type(raw) == "PRE"
                or (_season_type(raw) == "POST" and scores[0] == scores[1])
                or any(raw.get(side + "_stats") is not None and not isinstance(raw.get(side + "_stats"), dict) for side in ("home", "away"))
                or (raw.get("completed_at") and (not completed or not start <= completed <= observed))):
            excluded["not_usable_prior_final"] += 1
            continue
        row = dict(raw, home=home, away=away, home_score=scores[0], away_score=scores[1],
                   start=start.isoformat(), observed_at=observed.isoformat(), _start=start)
        identity = (start.isoformat(), home, away)
        signature = (str(raw["game_id"]), *scores, _season_type(raw), bool(raw.get("neutral_site")),
            json.dumps(raw.get("home_stats", {}), sort_keys=True), json.dumps(raw.get("away_stats", {}), sort_keys=True))
        if identity in quarantined:
            continue
        old = accepted.get(identity)
        if old:
            if signature != old[0]:
                quarantined.add(identity); accepted.pop(identity); excluded["conflicting_fixture"] += 1
            else:
                excluded["duplicate"] += 1
            continue
        accepted[identity] = (signature, row)
    identifiers = Counter(str(r[1]["game_id"]) for r in accepted.values())
    rows = [r[1] for r in accepted.values() if identifiers[str(r[1]["game_id"])] == 1]
    excluded["conflicting_game_id"] += sum(v for v in identifiers.values() if v > 1)
    return sorted(rows, key=lambda r: (r["start"], str(r["game_id"]))), dict(excluded)


def _coordinates(venue):
    if not isinstance(venue, dict):
        return None
    lat, lon = _number(venue.get("latitude"), -90, 90), _number(venue.get("longitude"), -180, 180)
    return (lat, lon) if lat is not None and lon is not None else None


def _valid_venue(venue, now, game_id=None):
    if not isinstance(venue, dict) or not venue.get("source"):
        return {}
    observed = _stamp(venue.get("observed_at"))
    if not observed or observed > now or (game_id is not None and venue.get("game_id") and str(venue["game_id"]) != str(game_id)):
        return {}
    return venue


def _distance(a, b):
    if a is None or b is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    value = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(_clamp(value, 0, 1)))


def _trusted_context(row, game, now, *, max_hours=48):
    if not isinstance(row, dict) or row.get("verified") is not True or not row.get("source"):
        return False
    observed = _stamp(row.get("observed_at") or row.get("published_at"))
    return (str(row.get("game_id", "")) == str(game.get("game_id", ""))
        and canonical_team(row.get("team")) in (game["home"], game["away"])
        and observed is not None and now - dt.timedelta(hours=max_hours) <= observed <= now
        and observed < _stamp(game["start"])
        and (not row.get("start") or _stamp(row["start"]) == _stamp(game["start"])))


def forecast(game, history, context=None, *, now=None):
    """Forecast a not-yet-started game using observed prior finals only.

    Fixed rest/travel/weather priors are bounded, versioned research assumptions;
    core team rates and predictive dispersion come from historical finals.
    """
    now = _stamp(now) if now is not None else dt.datetime.now(UTC)
    context = context if isinstance(context, dict) else {}
    start = _stamp(game.get("start")) if isinstance(game, dict) else None
    home = canonical_team(game.get("home")) if isinstance(game, dict) else None
    away = canonical_team(game.get("away")) if isinstance(game, dict) else None
    unavailable = dict(status="unavailable", model=MODEL, reason="Invalid or already-started NFL fixture")
    if (now is None or not start or start <= now or not home or not away or home == away
            or game.get("sport") != "NFL" or not game.get("game_id")
            or game.get("status") not in ("scheduled", "pre", "upcoming")
            or any(game.get(side + "_score") not in (None, 0, 0.0, "0") for side in ("home", "away"))):
        return unavailable
    game = dict(game, home=home, away=away)
    if context.get("game_id") and str(context["game_id"]) != str(game["game_id"]):
        context = {}
    rows, excluded = _history(history, game, now)
    by_team = defaultdict(list)
    for row in rows:
        weight = 2 ** (-(now - row["_start"]).total_seconds() / (86400 * HALF_LIFE_DAYS))
        for side, opponent in (("home", row["away"]), ("away", row["home"])):
            other = "away" if side == "home" else "home"
            stats = row.get(side + "_stats", {}) or {}
            opposite_stats = row.get(other + "_stats", {}) or {}
            by_team[row[side]].append(dict(game=row, weight=weight, side=side, opponent=opponent,
                score=row[side + "_score"], allowed=row[other + "_score"],
                plays=_number(stats.get("plays"), 20, 150), faced=_number(opposite_stats.get("plays"), 20, 150),
                pass_plays=_number(stats.get("pass_plays"), 0, 110), qb=stats.get("primary_qb")))
    training = dict(games=len(rows), home_games=len(by_team[home]), away_games=len(by_team[away]),
        latest_game_start=max((r["start"] for r in rows), default=None), excluded=excluded,
        as_of=now.isoformat(), window_days=HISTORY_DAYS)
    if len(rows) < MIN_LEAGUE_GAMES or min(len(by_team[home]), len(by_team[away])) < MIN_TEAM_GAMES:
        return dict(status="insufficient_history", model=MODEL,
            reason="Need 24 verified prior NFL games and four for each team", training=training)
    if any(now - by_team[t][-1]["game"]["_start"] > dt.timedelta(days=42) for t in (home, away)):
        return dict(status="insufficient_history", model=MODEL,
            reason="Recent same-season NFL team history is unavailable", training=training)

    observations = [r for team in by_team.values() for r in team]
    play_support = [r for r in observations if r["plays"] is not None and r["faced"] is not None]
    per_play = (len(play_support) >= .8 * len(observations)
        and all(sum(r["plays"] is not None and r["faced"] is not None for r in by_team[t]) >= 4 for t in (home, away)))
    usable = play_support if per_play else observations
    for r in usable:
        r["denominator"] = r["plays"] if per_play else 1.0
    league_rate = sum(r["weight"] * r["score"] / r["denominator"] for r in usable) / sum(r["weight"] for r in usable)
    league_plays = sum(r["plays"] * r["weight"] for r in play_support) / sum(r["weight"] for r in play_support) if play_support else None
    offense = {t: league_rate for t in by_team}
    defense, home_edge = dict(offense), 0.0
    usable_team = defaultdict(list)
    for r in usable:
        usable_team[r["game"][r["side"]]].append(r)
    for _ in range(24):
        new_offense, new_defense = {}, {}
        for team, games in usable_team.items():
            values = []
            for r in games:
                loc = 0 if r["game"].get("neutral_site") else .5 if r["side"] == "home" else -.5
                values.append(((r["score"] - loc * home_edge) / r["denominator"]
                               - defense[r["opponent"]] + league_rate, r["weight"]))
            new_offense[team] = _weighted(values, league_rate)
        for team, games in usable_team.items():
            values = []
            for r in games:
                loc = 0 if r["game"].get("neutral_site") else -.5 if r["side"] == "home" else .5
                denom = r["faced"] if per_play else 1.0
                values.append(((r["allowed"] - loc * home_edge) / denom
                               - offense[r["opponent"]] + league_rate, r["weight"]))
            new_defense[team] = _weighted(values, league_rate)
        offense.update(new_offense); defense.update(new_defense)
        edge_values = []
        for r in usable:
            if r["side"] != "home" or r["game"].get("neutral_site"):
                continue
            h, a = r["game"]["home"], r["game"]["away"]
            hmean = (offense[h] + defense[a] - league_rate) * r["denominator"]
            amean = (offense[a] + defense[h] - league_rate) * (r["faced"] if per_play else 1.0)
            edge_values.append((r["score"] - r["allowed"] - hmean + amean, r["weight"]))
        home_edge = _clamp(_weighted(edge_values, 0.0, HOME_PRIOR_GAMES), -3.0, 5.0)

    venue = _valid_venue(context.get("venue") or game.get("venue"), now, game["game_id"])
    neutral = game.get("neutral_site") is True or venue.get("neutral_site") is True
    target_location = _coordinates(venue)
    features = dict(efficiency={"status": "observed_opponent_adjusted",
        "unit": "full_game_points_per_scrimmage_play" if per_play else "points_per_game",
        "league": round(league_rate, 5), "home_offense": round(offense[home], 5), "home_defense": round(defense[home], 5),
        "away_offense": round(offense[away], 5), "away_defense": round(defense[away], 5),
        "note": "Full-team points include defense and special teams; this is not offensive EPA."},
        home_field={"status": "neutral_venue" if neutral else "estimated_from_prior_finals", "margin_points": round(0.0 if neutral else home_edge, 4)},
        tempo={"status": "observed_scrimmage_plays" if per_play else "unavailable_score_only_fallback"},
        recent_form={"status": "exponential_weighting", "half_life_days": HALF_LIFE_DAYS},
        rest={}, travel={}, quarterback={}, injuries={}, weather={})
    predicted, rest, travel, volumes = {}, {}, {}, {}
    for team, opponent, side in ((home, away, "home"), (away, home, "away")):
        own, opp = by_team[team], by_team[opponent]
        if per_play:
            own_plays = _weighted(((r["plays"], r["weight"]) for r in own if r["plays"] is not None), league_plays)
            opp_faced = _weighted(((r["faced"], r["weight"]) for r in opp if r["faced"] is not None), league_plays)
            volume = _clamp((own_plays + opp_faced) / 2, 40, 90)
        else:
            volume = 1.0
        volumes[team] = volume
        predicted[team] = (offense[team] + defense[opponent] - league_rate) * volume
        rest[team] = (start - own[-1]["game"]["_start"]).total_seconds() / 86400
        home_locations = [_coordinates(_valid_venue(r["game"].get("venue"), now)) for r in own if r["side"] == "home" and not r["game"].get("neutral_site")]
        origin = next((p for p in reversed(home_locations) if p is not None), None)
        travel[team] = _distance(origin, target_location)
        features["tempo"][side + "_projected_plays"] = round(volume, 2) if per_play else None
        features["rest"][side + "_days"] = round(rest[team], 2)
        features["travel"][side + "_km"] = round(travel[team], 1) if travel[team] is not None else None
    rest_edge = _clamp((min(rest[home], 14) - min(rest[away], 14)) * .15, -1.0, 1.0)
    travel_edge = _clamp((travel[away] - travel[home]) * .00012, -.5, .5) if all(travel[t] is not None for t in (home, away)) else 0.0
    features["rest"].update(status="bounded_research_prior", margin_points=round(rest_edge, 4))
    features["travel"].update(status="home_base_distance_proxy" if all(travel[t] is not None for t in (home, away)) else "unavailable_coordinates",
        margin_points=round(travel_edge, 4), note="Distance from the observed home venue, not a verified travel itinerary.")
    margin_adjustment = (0 if neutral else home_edge) + rest_edge + travel_edge
    predicted[home] += margin_adjustment / 2
    predicted[away] -= margin_adjustment / 2

    injuries = [r for r in _rows(context.get("injuries")) if _trusted_context(r, game, now)]
    starters = [r for r in _rows(context.get("starting_qbs")) if _trusted_context(r, game, now) and r.get("confirmed") is True and r.get("player_id")]
    holds, warnings = [], []
    for team, side in ((home, "home"), (away, "away")):
        team_injuries = [r for r in injuries if canonical_team(r.get("team")) == team]
        recent_qb = next((r["qb"] for r in reversed(by_team[team]) if r["qb"]), None)
        confirmed = {r["player_id"] for r in starters if canonical_team(r.get("team")) == team}
        q = dict(status="unconfirmed", confirmed_player_id=None, recent_primary_qb=recent_qb, adjustment_points=0.0)
        excluded_qbs = {r.get("player_id") for r in team_injuries if str(r.get("status", "")).lower() in ("out", "inactive", "suspended")}
        if len(confirmed) > 1:
            q["status"] = "conflicting_confirmations"; holds.append(side + "_qb_conflict")
        elif confirmed:
            pid = next(iter(confirmed)); q["confirmed_player_id"] = pid
            if pid in excluded_qbs:
                q["status"] = "confirmed_qb_inactive_conflict"; holds.append(side + "_qb_conflict")
            else:
                matches = [r for r in by_team[team] if r["qb"] == pid]
                q["matched_prior_games"] = len(matches)
                if pid == recent_qb:
                    q["status"] = "confirmed_recent_primary"
                elif len(matches) >= 2:
                    own_mean = _weighted(((r["score"], r["weight"]) for r in by_team[team]), predicted[team])
                    qb_mean = _weighted(((r["score"], r["weight"]) for r in matches), own_mean, 6.0)
                    change = _clamp(qb_mean - own_mean, -4, 4)
                    predicted[team] += change
                    q.update(status="confirmed_change_historical_adjustment", adjustment_points=round(change, 4))
                else:
                    q["status"] = "confirmed_change_insufficient_history"; holds.append(side + "_qb_change_unmodeled")
        elif recent_qb and recent_qb in excluded_qbs:
            q["status"] = "recent_primary_inactive_replacement_unconfirmed"; holds.append(side + "_qb_replacement_unconfirmed")
        features["quarterback"][side] = q
        features["injuries"][side] = dict(status="observed_exact_game" if team_injuries else "unavailable",
            records=len(team_injuries), inactive_players=[r.get("player_id") for r in team_injuries if r.get("player_id") in excluded_qbs],
            numeric_non_qb_adjustment=False)
    if not starters:
        warnings.append("Starting quarterbacks are unconfirmed; historical starter performance is not a lineup confirmation.")
    if injuries:
        warnings.append("Non-QB injury effects are not estimated without replacement-value evidence.")

    weather = context.get("weather")
    roof = str(venue.get("roof") or "").lower() if isinstance(venue, dict) else ""
    features["weather"] = dict(status="unavailable", score_multiplier=1.0)
    if roof in ("dome", "closed"):
        features["weather"]["status"] = "covered_venue"
    elif isinstance(weather, dict):
        seen, issued = _stamp(weather.get("at") or weather.get("observed_at")), _stamp(weather.get("issued"))
        wind, temp = _number(weather.get("wind"), 0, 100), _number(weather.get("temp"), -80, 140)
        if (roof in ("outdoors", "open") and seen and now - dt.timedelta(hours=8) <= seen <= now
                and (not weather.get("issued") or issued and issued <= seen)
                and _stamp(weather.get("start")) == start and weather.get("source") and wind is not None and temp is not None):
            multiplier = 1 - min(.06, max(0, wind - 15) * .003) - min(.02, max(0, 25 - temp) * .001)
            predicted[home] *= multiplier; predicted[away] *= multiplier
            features["weather"] = dict(status="observed_bounded_research_prior", wind_mph=wind, temperature_f=temp,
                observed_at=seen.isoformat(), source=weather["source"], score_multiplier=round(multiplier, 4))
        else:
            features["weather"]["status"] = "unavailable_or_stale"

    paired = [r for r in rows if {r["home"], r["away"]} == {home, away}]
    features["head_to_head"] = dict(status="descriptive_only", games=len(paired),
        home_team_average_margin=round(mean(r["home_score"] - r["away_score"] if r["home"] == home else r["away_score"] - r["home_score"] for r in paired), 3) if paired else None,
        adjustment_points=0.0, note="These games already inform opponent ratings; no duplicated matchup bonus.")
    residuals = {"home": [], "away": []}
    paired_residuals = []
    for row in rows:
        values = []
        for side, other in (("home", "away"), ("away", "home")):
            team, opponent = row[side], row[other]
            plays = _number((row.get(side + "_stats") or {}).get("plays"), 20, 150)
            if per_play and plays is None:
                break
            loc = 0 if row.get("neutral_site") else .5 if side == "home" else -.5
            fitted = (offense[team] + defense[opponent] - league_rate) * (plays if per_play else 1) + loc * home_edge
            values.append(row[side + "_score"] - fitted)
        if len(values) == 2:
            residuals["home"].append(values[0]); residuals["away"].append(values[1]); paired_residuals.append(values)
    global_scores = [int(r[side + "_score"]) for r in rows for side in ("home", "away")]
    prior_variance = max(36, pvariance(global_scores))
    variances = {}
    for team, side in ((home, "home"), (away, "away")):
        series = residuals[side]
        variance = (30 * prior_variance + len(series) * pvariance(series)) / (30 + len(series))
        variance *= 1 + 4 / max(4, len(by_team[team]))
        if any(h.startswith(side + "_") for h in holds):
            variance *= 1.3
        variances[side] = _clamp(variance, 36, 324)
    residual_home_mean, residual_away_mean = mean(residuals["home"]), mean(residuals["away"])
    covariance = mean((h - residual_home_mean) * (a - residual_away_mean) for h, a in paired_residuals)
    correlation = _clamp(covariance / math.sqrt(variances["home"] * variances["away"]) * len(rows) / (len(rows) + 100), -.25, .4)
    hscore, ascore = round(_clamp(predicted[home], 3, 55), 3), round(_clamp(predicted[away], 3, 55), 3)
    training["play_count_games"] = sum(_number((r.get("home_stats") or {}).get("plays"), 20, 150) is not None
        and _number((r.get("away_stats") or {}).get("plays"), 20, 150) is not None for r in rows)
    season_type = _season_type(game)
    if season_type == "REG":
        tie_allowed = True
    elif season_type == "POST":
        tie_allowed = False
    else:
        tie_allowed = None
        holds.append("season_type_unknown")
    regular_finals = [r for r in rows if _season_type(r) == "REG"]
    tied_finals = sum(r["home_score"] == r["away_score"] for r in regular_finals)
    regular_tie_probability = (tied_finals + .5) / (len(regular_finals) + 1) if len(regular_finals) >= MIN_LEAGUE_GAMES else None
    if tie_allowed and regular_tie_probability is None:
        holds.append("insufficient_regular_season_final_tie_evidence")
    tie_evidence = dict(method="jeffreys_smoothed_prior_regular_season_finals", games=len(regular_finals),
        ties=tied_finals, prior_ties=.5, prior_non_ties=.5, minimum_games=MIN_LEAGUE_GAMES,
        regular_season_probability=regular_tie_probability,
        probability_scope="historical_league_final_tie_rate_research_prior", calibrated=False)
    training["regular_season_final_tie_games"] = len(regular_finals)
    score_support = {str(score): count for score, count in sorted(Counter(global_scores).items())}
    return dict(status="ready", model=MODEL, research_only=True, calibrated=False,
        projection=dict(home_score=hscore, away_score=ascore, total=round(hscore + ascore, 3), home_margin=round(hscore - ascore, 3)),
        uncertainty=dict(home_sd=round(math.sqrt(variances["home"]), 4), away_sd=round(math.sqrt(variances["away"]), 4),
            score_correlation=round(correlation, 5), correlation_role="latent_normal_copula_parameter",
            method="shrunk_prior_final_score_residuals", calibrated=False,
            score_support=score_support, tie_allowed=tie_allowed,
            final_tie_probability=regular_tie_probability if tie_allowed else 0.0 if tie_allowed is False else None,
            tie_evidence=tie_evidence),
        tie_allowed=tie_allowed, features=features, training=training,
        availability_hold=bool(holds), hold_reasons=holds, warnings=warnings,
        reason="Research score forecast; future-game accuracy and probability calibration are unproven",
        source=dict(kind="observed_prior_final_games", digests=sorted({r.get("source_digest") for r in rows if r.get("source_digest")}),
            latest_observation=max(r["observed_at"] for r in rows),
            history_digest=_digest([{k: v for k, v in r.items() if k != "_start"} for r in rows])),
        baseline=dict(home_score=round(mean(r["home_score"] for r in rows), 3), away_score=round(mean(r["away_score"] for r in rows), 3)),
        score_distribution_note="NFL V2 fits both empirical score means and variances, then conditions whole score pairs on a smoothed observed regular-season final-tie rate. Scores include final overtime; individual drives are not simulated.")
