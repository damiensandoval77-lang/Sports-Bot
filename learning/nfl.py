"""Opponent, script and workload challengers for verified frozen NFL offers."""

import csv
from collections import defaultdict, Counter
import json
import math
import random
import re
from .feeds import DOCS, ROOT, read, stamp, num, dt
from .nba import avg, clamp
from scripts.recent_catch_rate_receipt import METHOD as POINT_ONLY_METHOD, valid_point_only

NFLDIR = DOCS / "nfl/data"
EXTRA = {
    "Longest Reception": "long_rec",
    "Longest Completion": "long_cmp",
    "Longest Rush": "long_rush",
    "Kicking Points": "kicking",
    "FG Made": "fg_made",
}
MAP = {
    "PASS_ATT": "attempts",
    "PASS_YDS": "passing_yards",
    "PASS_CMP": "completions",
    "RUSH_ATT": "carries",
    "RUSH_YDS": "rushing_yards",
    "REC_YDS": "receiving_yards",
    "TGT": "targets",
    "REC": "receptions",
}


def name(s):
    return re.sub("[^a-z0-9]", "", str(s).lower())


def routes(path, completed, now, timestamps=None):
    """Optional permissioned player-game counts. Never substitute snaps for routes."""
    records = {}
    if not path.exists():
        return records
    for r in csv.DictReader(path.read_text().splitlines()):
        game = completed.get(r.get("game_id"))
        observed = stamp(r.get("observed_at") or r.get("available_at_utc"))
        if (
            not game
            or game["status"] != "final"
            or not observed
            or not stamp(game["kickoff_utc"]) < observed <= now
            or r.get("team") not in (game["home"], game["away"])
            or not (
                r.get("source")
                or (r.get("available_at_utc") and r.get("team_dropbacks"))
            )
            or not r.get("player_id")
        ):
            continue
        key = r["game_id"], r["team"], r["player_id"]
        runs, backs = (
            num(r.get("routes")),
            num(r.get("dropbacks") or r.get("team_dropbacks")),
        )
        if (
            not 0 < runs <= backs <= 110
            or not runs.is_integer()
            or not backs.is_integer()
        ):
            continue
        if key in records and records[key] != (runs, backs):
            raise ValueError("conflicting route row")
        records[key] = (runs, backs)
        if timestamps is not None:
            timestamps[key] = max(timestamps.get(key, observed), observed)
    return records


def history(state, games, now):
    data = state.get("football", {})
    at = stamp(data.get("observed"))
    if not at or not dt.timedelta() <= now - at <= dt.timedelta(hours=48):
        return None
    weekly = data["data"]["weeks"]
    from .nfl_passing_finals import final_actuals as passing_actuals
    verified_passing = passing_actuals(state, games, now)
    timestamps = {}
    allowed = routes(
        ROOT / "data/nfl/private/authorized_routes.csv", games, now, timestamps
    )
    groups = defaultdict(list)
    names = defaultdict(set)
    defense = defaultdict(list)
    for row in sorted(weekly, key=lambda r: r["kick"]):
        g = games.get(row["game"])
        if (
            not g
            or g["status"] != "final"
            or stamp(row["kick"]) + dt.timedelta(hours=6) >= now
        ):
            continue
        key = row["game"], row["team"], row["id"]
        r = dict(row, kicking=3 * row["fg_made"] + row["pat_made"])
        # Older caches derived this from a receiver's yards. Only a replayed
        # complete passing-play receipt can supply this historical feature.
        passing_key = ("NFL", row["game"], stamp(row["kick"]), row["team"], row["id"], "Longest Completion")
        r.pop("long_cmp", None)
        if passing_key in verified_passing:
            r["long_cmp"] = verified_passing[passing_key]
        if key in allowed:
            r["routes"], r["dropbacks"] = allowed[key]
            r["route_at"] = timestamps[key]
        groups[row["team"], row["id"]].append(r)
        names[row["team"], name(row["player"])].add(row["id"])
    for k, d in data["data"]["defense"].items():
        gid, team = k.split("|")
        g = games.get(gid)
        if (
            g
            and g["status"] == "final"
            and g["kickoff_utc"]
            and stamp(g["kickoff_utc"]) < now
        ):
            defense[team].append((g["kickoff_utc"], d))
    return groups, names, defense


def poisson(rng, lam):
    p = math.exp(-clamp(lam, 0, 60))
    s = 1.0
    n = 0
    while s > p:
        n += 1
        s *= rng.random()
    return max(0, n - 1)


def scenario(prior, match, defense, market, wind, seed):
    rng = random.Random(seed)
    kind = EXTRA.get(market)
    vals = []
    for i in range(400):
        # A game sampled from the opponent's real defensive play mix.
        game = rng.choice(defense)
        passing = game.get("passes", 0) / max(
            1, game.get("runs", 0) + game.get("passes", 0)
        )
        adjustment = clamp((passing - 0.57) * 0.75, -0.14, 0.14)
        if kind in ("fg_made", "kicking"):
            kicks = poisson(rng, avg(p["fg_att"] for p in prior) * (1 + adjustment))
            rate = (sum(p["fg_made"] for p in prior) + 4) / (
                sum(p["fg_att"] for p in prior) + 5
            )
            made = sum(rng.random() < rate * wind for _ in range(kicks))
            pat = rng.choice(prior)["pat_made"]
            vals.append(made if kind == "fg_made" else 3 * made + pat)
        elif kind:
            volume = {
                "long_rec": "receptions",
                "long_cmp": "completions",
                "long_rush": "carries",
            }[kind]
            # Bootstrap actual game maxima conditional on sampled opportunity volume.
            count = poisson(
                rng,
                avg(p[volume] for p in prior)
                * (1 + (-adjustment if kind == "long_rush" else adjustment)),
            )
            choices = sorted(
                (p for p in prior if kind in p), key=lambda p: abs(count - p[volume])
            )[:3]
            if count and choices:
                vals.append(max(0, rng.choice(choices)[kind] * match))
    return vals


def project(q, groups, defense, feeds, now):
    hist = groups[q["team"], q["pid"]][-10:]
    if len(hist) < 4 or (now - stamp(hist[-1]["kick"])).days > 32:
        return
    recent = hist[-5:]
    defensive = [d for _, d in sorted(defense[q["opp"]])[-8:]]
    if len(defensive) < 4:
        return

    def total(field):
        return sum(p.get(field, 0) for p in recent)

    opp = Counter()
    for x in defensive:
        opp.update(x)
    passes = max(1, opp["passes"])
    pass_share = passes / max(1, passes + opp["runs"])
    deep = opp["deep"] / passes
    explosive = opp["explosive"] / passes
    rush = q["stat"] in ("RUSH_ATT", "RUSH_YDS", "Longest Rush")
    venue = feeds.get("stadiums", {}).get("data", {}).get(q["game"], ["", ""])
    forecast = feeds.get("weather", {}).get(q["game"], {})
    if (
        not forecast
        or forecast.get("start") != q["start"]
        or not stamp(forecast.get("at"))
        or not dt.timedelta() <= now - stamp(forecast["at"]) < dt.timedelta(hours=8)
        or venue[1] != "outdoors"
    ):
        forecast = {}
    wind_factor = (
        1
        - clamp((forecast.get("wind", 0) - 12) * 0.005, 0, 0.12)
        - clamp((32 - forecast.get("temp", 65)) * 0.001, 0, 0.04)
    )
    multiplier = clamp(
        1
        + (0.57 - pass_share if rush else pass_share - 0.57) * 0.6
        + (0 if rush else 0.45 * (explosive - 0.085) + 0.25 * (deep - 0.12)),
        0.85,
        1.15,
    )
    if not rush:
        multiplier *= wind_factor
        middle_share = opp["middle"] / passes
        multiplier *= clamp(
            1 + 0.2 * (middle_share - 0.25) - 0.3 * (opp["sack"] / passes - 0.065),
            0.96,
            1.04,
        )
    blitz = (
        opp["blitzes"] / opp["charted_passes"] if opp["charted_passes"] >= 80 else None
    )
    if blitz is not None and q["stat"] in (
        "PASS_YDS",
        "PASS_CMP",
        "Longest Completion",
    ):
        multiplier *= clamp(1 - 0.15 * (blitz - 0.25), 0.96, 1.04)
    scripts = {
        k: round((opp[k + "_pass"] + pass_share * 25) / (opp[k] + 25), 4)
        for k in ("leading", "trailing", "close")
        if opp[k] >= 15
    }
    runs = [
        p
        for p in recent
        if "routes" in p
        and p["routes"] >= p["targets"]
        and p["route_at"] < stamp(q["start"]) - dt.timedelta(hours=36)
    ]
    if len(runs) != len(recent):
        runs = []
    routes_n = sum(p["routes"] for p in runs)
    tgt = total("targets")
    ctx = dict(
        prior_games=len(hist),
        expected_carries=round(total("carries") / len(recent), 2),
        adot=round(total("receiving_air_yards") / tgt, 2) if tgt else None,
        air_share=round(avg(p["air_yards_share"] for p in recent), 3),
        yards_after_catch=round(
            total("receiving_yards_after_catch") / max(1, total("receptions")), 2
        ),
        red_zone_touches=total("rz_rushes") + total("rz_targets"),
        first_read_share=round(total("first") / total("charted"), 3)
        if total("charted") >= 5
        else None,
        charted_targets=total("charted"),
        opponent_deep_rate=round(deep, 3),
        opponent_middle_rate=round(opp["middle"] / passes, 3),
        opponent_pass_share=round(pass_share, 3),
        opponent_blitz_rate=round(blitz, 3) if blitz is not None else None,
        second_half_pass_rates=scripts,
        opponent_explosive_rate=round(explosive, 3),
        route_participation=round(routes_n / sum(p["dropbacks"] for p in runs), 3)
        if len(runs) >= 3
        else None,
        targets_per_route=round(sum(p["targets"] for p in runs) / routes_n, 3)
        if len(runs) >= 3
        else None,
        stadium=venue[0],
        roof=venue[1] or "unknown",
        wind_mph=forecast.get("wind"),
        temperature_f=forecast.get("temp"),
        weather_source=forecast.get("source"),
        flags=[],
    )
    market = q["stat"]
    if market in ("REC_YDS", "TGT", "REC", "Longest Reception"):
        from .receiver import compare

        trend = compare(groups[q["team"], q["pid"]], q, now, stamp)
        if trend:
            ctx["receiver_trend"] = trend
            ctx["yards_per_route_run"] = trend["last5"].get("yards_per_route_run")
    extra = EXTRA.get(market)
    if extra:
        if extra in ("kicking", "fg_made") and hist[-1]["pos"] != "K":
            return
        observed = [p[extra] for p in hist if extra in p]
        if len(observed) < 4:
            return
        base = avg(observed)
        b = avg(observed[-3:])
        c = base * multiplier
        sim = scenario(
            hist,
            multiplier,
            defensive,
            market,
            wind_factor,
            q["game"]
            + q["pid"]
            + ("kicker" if extra in ("kicking", "fg_made") else market),
        )
        if len(sim) < 100:
            return
        d = avg(sim)
        ctx["simulation_draws"] = len(sim)
        ctx["simulated_more"] = round(avg(v > q["line"] for v in sim), 3)
        if extra in ("kicking", "fg_made"):
            ctx["field_goal_attempt_probability"] = round(
                1 - math.exp(-avg(p["fg_att"] for p in hist)), 3
            )
        else:
            ctx["explosive_probability"] = round(avg(v >= 20 for v in sim), 3)
        ctx["flags"].append("experimental market")
    else:
        base = q["base"]
        field = MAP.get(market)
        last = q.get("last", [])
        b = avg((p[field] for p in recent), base) if field else avg(last[:5], base)
        c = base * multiplier
        rate = (total("receptions") + 4) / (tgt + 7)
        target = tgt / len(recent)
        if len(runs) >= 3:
            target = 0.6 * target + 0.4 * ctx["targets_per_route"] * ctx[
                "route_participation"
            ] * avg(x.get("passes", 0) for x in defensive)
        role = clamp(
            1
            + 0.18 * (ctx["air_share"] - avg(p["target_share"] for p in recent))
            + 0.06
            * (
                (
                    ctx["first_read_share"]
                    if ctx["first_read_share"] is not None
                    else 0.6
                )
                - 0.6
            ),
            0.94,
            1.06,
        )
        target *= role
        ypc = (total("receiving_yards") + 36) / (total("receptions") + 3)
        if tgt >= 10 and total("receptions") >= 4:
            ypc = 0.8 * ypc + 0.2 * max(0, ctx["adot"] + ctx["yards_after_catch"])
        receive = rate * target * ypc
        rush_yards = (
            ctx["expected_carries"]
            * (total("rushing_yards") + 20)
            / (total("carries") + 5)
        )
        d = {
            "REC_YDS": receive,
            "TGT": target,
            "REC": target * rate,
            "RUSH_YDS": rush_yards,
            "RUSH_ATT": ctx["expected_carries"],
            "RUSH_REC_YDS": receive + rush_yards,
            "PASS_RUSH_YDS": avg(p["passing_yards"] for p in recent) + rush_yards,
            "FPTS": 0.7 * b
            + 0.3 * base
            + clamp((ctx["red_zone_touches"] / len(recent) - 1) * 0.3, -0.3, 1.2),
            "ANY_TD": max(
                0,
                0.6 * b
                + 0.4 * base
                + clamp(
                    (ctx["red_zone_touches"] / len(recent) - 1) * 0.04, -0.06, 0.15
                ),
            ),
            "PASS_ATT": avg(g.get("passes", 0) for g in defensive) * 0.4 + b * 0.6,
        }.get(market, 0.5 * b + 0.5 * base)
        # Simulate volume variation using observed defensive game scripts and recent roles.
        rng = random.Random(q["game"] + q["pid"] + market)
        opportunities = [g.get("runs" if rush else "passes", 0) for g in defensive]
        mixes = [scripts[k] for k in scripts for _ in range(opp[k])]
        sims = []
        for _ in range(400):
            rate = rng.choice(mixes) if mixes else pass_share
            script = clamp(
                1 + 0.5 * (rate - pass_share) * (-1 if rush else 1), 0.85, 1.15
            )
            volume = 0.5 + 0.5 * rng.choice(opportunities) / max(1, avg(opportunities))
            sims.append(
                max(0, d * volume * script * (0.9 + 0.2 * rng.random()) * multiplier)
            )
        ctx["simulated_p10"] = round(sorted(sims)[39], 2)
        ctx["simulated_p90"] = round(sorted(sims)[359], 2)
        d = avg(sims)
        ctx["simulation_draws"] = len(sims)
        if q.get("uncertain"):
            ctx["flags"].append("availability")
    return [base, b, c, d], ctx


def offers(games, now, groups, names):
    manifest = read(NFLDIR / "latest_2026.json")
    for path in manifest["files"]:
        if not re.fullmatch("latest_2026_[0-9]+.csv", path):
            raise ValueError("unexpected export")
        with (NFLDIR / path).open() as f:
            for r in csv.DictReader(f):
                g = games.get(r["game_id"])
                if (
                    not g
                    or r["odds_type"] != "standard"
                    or not now < stamp(g["kickoff_utc"])
                ):
                    continue
                try:
                    e = json.loads(r["matchup_evidence"])
                    base = float(r["proj"])
                    line = float(r["line"])
                except (ValueError, TypeError):
                    continue
                if (
                    not math.isfinite(base + line)
                    or not isinstance(e, dict)
                    or not e.get("provider_game_id")
                    or not stamp(r["captured_at"])
                    or stamp(r["captured_at"]) > now
                    or stamp(e.get("provider_start_time")) != stamp(g["kickoff_utc"])
                    or e.get("provider_team") != r["team"]
                    or {r["team"], r["opponent"]} != {g["home"], g["away"]}
                    or any(
                        r[k] != e.get(k)
                        for k in ("game_id", "player_id", "target", "team", "opponent")
                    )
                    or num(e.get("original_line")) != line
                ):
                    continue
                if (r["team"], r["player_id"]) not in groups:
                    continue
                if e.get("method") == POINT_ONLY_METHOD and not valid_point_only(r, e):
                    continue
                if (
                    stamp(e.get("captured_at")) != stamp(r["captured_at"])
                    or not stamp(e.get("observed_at"))
                    or stamp(e["observed_at"]) > stamp(r["captured_at"])
                ):
                    continue
                direction = {"MORE": 1, "LESS": -1}.get(e.get("direction"), 0)
                support = e.get("training_support") or {}
                raw = None
                if (
                    e.get("schema") == "NFL_OPPONENT_FEATURES_V2"
                    and support.get("verified") is True
                    and support.get("target") == r["target"]
                    and support.get("position") == r["position"]
                    and support.get("source") == "NFL_TRAINING_RULES_V1"
                    and direction
                    and e.get("method") != "NFL_RECENT_CATCH_RATE_ONLY_V1"
                    and r["pick"].upper() == e["direction"]
                ):
                    probs = [
                        e.get("modeled_" + k + "_probability")
                        for k in ("more", "less", "push")
                    ]
                    if (
                        all(type(p) in (int, float) and 0 <= p <= 1 for p in probs)
                        and abs(sum(probs) - 1) < 1e-8
                        and e.get("selected_probability") == probs[int(direction == -1)]
                    ):
                        raw = e["selected_probability"]
                yield dict(
                    sport="NFL",
                    game=g["game_id"],
                    team=r["team"],
                    opp=r["opponent"],
                    start=g["kickoff_utc"],
                    player=r["player"],
                    pid=r["player_id"],
                    stat=r["target"],
                    label=r["stat"],
                    line=line,
                    base=base,
                    raw=raw,
                    direction=direction,
                    source_model=e.get("model_id"),
                    capture=r["captured_at"],
                    observed=e["observed_at"],
                    bookmaker="prizepicks",
                    source="PrizePicks",
                    is_standard=True,
                    period="full_game",
                    quote_id=r.get("projection_id") or None,
                    raw_push=e.get("modeled_push_probability") if raw is not None else None,
                    scoring_rules=("PRIZEPICKS_NFL_KICKER_FPTS_V1" if r["position"] == "K"
                                   else "PRIZEPICKS_NFL_OFFENSIVE_PPR_V1") if r["target"] == "FPTS" else None,
                    uncertain=r["injury"].upper()
                    not in ("", "ACTIVE", "HEALTHY", "AVAILABLE", "NONE")
                    or (e.get("eligibility_context") or {}).get(
                        "playing_time_uncertain"
                    )
                    is True,
                    last=[
                        num(x.get("actual"))
                        for x in json.loads(r["season_game_log"] or "[]")
                        if int(x["week"]) < int(r["week"])
                    ],
                )
    source = read(NFLDIR / "standard_quote_only_2026.json")
    for q in source["records"]:
        g = games.get(q["game_id"])
        ids = names[q["team"], name(q["player"])]
        if (
            q["stat"] not in EXTRA
            or not g
            or len(ids) != 1
            or not now < stamp(g["kickoff_utc"])
            or q.get("source") != "PrizePicks"
            or q.get("quote_only") is not True
            or q.get("odds_type") != "standard"
            or q.get("verification") != "PINNED_PROVIDER_RECEIPT_AND_EXACT_SCHEDULE"
            or not q.get("provider_is_pregame")
            or {q["team"], q["opponent"]} != {g["away"], g["home"]}
            or not stamp(q.get("captured_at"))
            or not q.get("provider_player_id")
            or not q.get("provider_game_id")
            or not q.get("provider_projection_id")
            or type(q.get("line")) not in (float, int)
            or not 0 <= q["line"] < 1000
            or stamp(q["captured_at"]) > now
            or stamp(q["provider_start_time"]) != stamp(g["kickoff_utc"])
        ):
            continue
        yield dict(
            sport="NFL",
            game=g["game_id"],
            team=q["team"],
            opp=q["opponent"],
            start=g["kickoff_utc"],
            player=q["player"],
            pid=next(iter(ids)),
            stat=q["stat"],
            line=q["line"],
            capture=q["captured_at"],
            observed=q.get("observed_at", q["captured_at"]),
            bookmaker="prizepicks",
            source=q["source"],
            is_standard=True,
            period="full_game",
            quote_id=str(q["provider_projection_id"]),
        )
