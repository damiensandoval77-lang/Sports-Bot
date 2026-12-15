"""Time-safe receiver context. No route counts derived from substitute statistics."""

from collections import Counter
from math import isfinite
import datetime as dt


def enrich(source, games):
    """Aggregate the full team before position filters. Reject ambiguous denominators."""
    totals = Counter()
    air = Counter()
    seen = set()
    invalid = set()
    epa = {}
    for r in source:
        game = r["game_id"]
        g = games.get(game)
        if not g or r["season_type"] != "REG":
            continue
        key = game, r["team"]
        who = game, r["player_id"]
        try:
            t = float(r["targets"])
            yards = float(r["receiving_air_yards"])
            if not t.is_integer() or t < 0 or not isfinite(yards):
                raise ValueError
        except (TypeError, ValueError):
            invalid.add(game)
            continue
        if not r["player_id"] and not t and not yards:
            continue
        if (
            not r["player_id"]
            or who in seen
            or {r["team"], r["opponent_team"]} != {g["home"], g["away"]}
            or r["week"] != str(g["week"])
            or r["season"] != str(g["season"])
        ):
            invalid.add(game)
            continue
        seen.add(who)
        totals[key] += t
        air[key] += yards
        try:
            v = float(r["receiving_epa"]) if t else 0
            if isfinite(v):
                epa[who] = v
        except (ValueError, TypeError):
            pass
    return {
        (game, team): dict(team_targets=n, team_air=air[game, team])
        for (game, team), n in totals.items()
        if game not in invalid
    }, epa


def window(rows, cut):
    def total(field):
        if not rows or any(r.get(field) is None for r in rows):
            return None
        return sum(r[field] for r in rows)

    def ratio(a, b):
        return round(a / b, 6) if a is not None and b and b > 0 else None

    t = total("targets")
    c = total("receptions")
    y = total("receiving_yards")
    values = dict(
        games=len(rows),
        targets_per_game=ratio(t, len(rows)),
        target_share=ratio(t, total("team_targets")),
        adot=ratio(total("receiving_air_yards"), t),
        catch_rate=ratio(c, t),
        yards_per_target=ratio(y, t),
        yards_per_catch=ratio(y, c),
        yac_per_catch=ratio(total("receiving_yards_after_catch"), c),
        air_share=ratio(total("receiving_air_yards"), total("team_air")),
        epa_per_target=ratio(total("receiving_epa"), t),
        team_targets=ratio(total("team_targets"), len(rows)),
    )
    if rows and all(
        r.get("route_at")
        and r["route_at"] < cut
        and 0 <= r["targets"] <= r["routes"] <= r["dropbacks"]
        for r in rows
    ):
        routes = total("routes")
        values.update(
            route_participation=ratio(routes, total("dropbacks")),
            targets_per_route=ratio(t, routes),
            yards_per_route_run=ratio(y, routes),
            team_dropbacks=ratio(total("dropbacks"), len(rows)),
        )
    return values


def compare(history, offer, now, stamp):
    season, week = offer["game"].split("_")[:2]
    cutoff = min(now, stamp(offer["start"]) - dt.timedelta(hours=36))
    prior = [
        r
        for r in history
        if (r["team"], r["id"]) == (offer["team"], offer["pid"])
        and r["game"].split("_")[0] == season
        and int(r["game"].split("_")[1]) < int(week)
        and stamp(r["kick"]) + dt.timedelta(hours=6) < cutoff
    ]
    if len(prior) < 5 or len(set(p["game"] for p in prior)) != len(prior):
        return None
    short, five, long = (window(s, cutoff) for s in (prior[-3:], prior[-5:], prior))

    def change(ref):
        return {
            k: round(n - ref[k], 5)
            for k, n in short.items()
            if k != "games" and n is not None and ref.get(k) is not None
        }

    result = dict(
        last3=short,
        last5=five,
        season=long,
        change_vs_5=change(five),
        change_vs_season=change(long),
    )
    if (
        long["catch_rate"] is not None
        and short["target_share"] is not None
        and long["team_targets"] is not None
    ):
        catch = (sum(r["receptions"] for r in prior[-3:]) + 8 * long["catch_rate"]) / (
            sum(r["targets"] for r in prior[-3:]) + 8
        )
        target = long["team_targets"] * short["target_share"]
        result.update(
            expected_targets=round(target, 3), expected_catches=round(target * catch, 3)
        )
        if long["yards_per_catch"] is not None:
            result["target_based_yards"] = round(
                target * catch * long["yards_per_catch"], 3
            )
            if short.get("targets_per_route") is not None and five.get(
                "team_dropbacks"
            ):
                result["route_based_yards"] = round(
                    five["team_dropbacks"]
                    * short["route_participation"]
                    * short["targets_per_route"]
                    * catch
                    * long["yards_per_catch"],
                    3,
                )
    return result
