"""NBA minutes regression and pregame opportunities built only from earlier completed games."""

from collections import defaultdict, Counter
from statistics import fmean, pstdev
import numpy as np
from .feeds import stamp, ET, dt, DOCS, read

STATS = ("PTS", "REB", "AST", "PRA")


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def avg(seq, default=0.0):
    x = list(seq)
    return fmean(x) if x else default


def local(t):
    return t.astimezone(ET).date()


def ridge(x, y):
    X = np.asarray(x, float)
    penalty = 15 * np.eye(X.shape[1])
    penalty[0, 0] = 0
    return np.linalg.solve(X.T @ X + penalty, X.T @ np.asarray(y))


def fit_minutes(games, now):
    players = defaultdict(list)
    teams = defaultdict(list)
    features = []
    outcomes = []
    dates = []
    for g in sorted(games.values(), key=lambda g: g["start"]):
        t = stamp(g["start"])
        if t + dt.timedelta(hours=6) >= now:
            continue
        for team in (g["home"], g["away"]):
            opp = g["away"] if team == g["home"] else g["home"]
            box, against = g["teams"][team], g["teams"][opp]
            roster = box["players"]
            starters = {pid for pid, p in roster.items() if p["s"]}
            for pid, p in roster.items():
                hist = players[pid, team]
                if len(hist) >= 5:
                    # Status is projected from previous starts. Never train with actual target-day lineup.
                    x = rotation(hist, teams[team], t, opp, team == g["home"])
                    features.append(x)
                    outcomes.append(p["m"])
                    dates.append(local(t))
                hist.append(
                    dict(
                        p,
                        t=t,
                        opp=opp,
                        roster=set(roster),
                        margin=box["score"] - against["score"],
                    )
                )
            zones = Counter()
            for p in against["players"].values():
                zones.update(p.get("zones", {}))
            teams[team].append(
                dict(
                    t=t,
                    margin=box["score"] - against["score"],
                    poss=(box["poss"] + against["poss"]) / 2,
                    allowed=against["players"],
                    starters=starters,
                    roster=roster,
                    zones=zones,
                )
            )
    if len(features) < 200:
        raise ValueError("insufficient minutes histories")
    pivot = dates[int(len(dates) * 0.8)]
    cut = next(i for i, d in enumerate(dates) if d >= pivot)
    if cut < 100:
        raise ValueError("no training window")
    model = ridge(features[:cut], outcomes[:cut])
    test = np.asarray(features[cut:])
    residual = np.asarray(outcomes[cut:]) - np.clip(test @ model, 2, 44)
    return (
        players,
        teams,
        ridge(features, outcomes),
        dict(
            samples=len(test),
            from_day=str(pivot),
            mae=round(float(np.abs(residual).mean()), 3),
            prior_five_mae=round(
                float(np.abs(np.asarray(outcomes[cut:]) - test[:, 2] * 30).mean()), 3
            ),
        ),
    )


def rotation(hist, club, tip, opp, home):
    recent = hist[-10:]
    gap = (local(tip) - local(hist[-1]["t"])).days
    # Coach rotation patterns inferred from substitution timing and bench distribution.
    first = [r["stint"] for r in recent if "stint" in r]
    bench = [
        sum(p["m"] for p in g["roster"].values() if not p["s"]) / 240
        for g in club[-10:]
    ]
    mean = avg(p["m"] for p in recent)
    return [
        1,
        mean / 30,
        avg(p["m"] for p in recent[-5:]) / 30,
        avg(p["m"] for p in recent[-3:]) / 30,
        hist[-1]["m"] / 30,
        pstdev(p["m"] for p in recent) / 10,
        avg(p["s"] for p in recent),
        avg(p["s"] for p in recent[-3:]),
        int(gap == 1),
        min(14, gap) / 7,
        int(gap >= 7),
        avg(p["f"] >= 4 for p in recent),
        avg(p["f"] for p in recent) / 4,
        avg(first, 6) / 10,
        avg(bench, 0.36),
        avg(abs(g["margin"]) >= 16 for g in club[-10:]),
        int(home),
        avg((p["m"] - mean) / 10 for p in hist if p["opp"] == opp),
        sum(0 < (local(tip) - local(p["t"])).days <= 7 for p in recent) / 4,
        int(
            bool(
                len(recent) > 2
                and (local(hist[-1]["t"]) - local(hist[-2]["t"])).days >= 10
            )
        ),
    ]


def split_effect(hist, missing, stat):
    """Observed without-vs-with teammate split with shrinkage toward zero."""
    effects = []
    for pid in missing:
        off = [p for p in hist if pid not in p["roster"]]
        on = [p for p in hist if pid in p["roster"]]
        if min(len(off), len(on)) < 2:
            continue

        def rate(seq):
            return sum(p[stat] for p in seq) / max(1, sum(p["m"] for p in seq))

        effects.append(
            (rate(off) - rate(on))
            * min(len(off), len(on))
            / (min(len(off), len(on)) + 8)
        )
    return sum(effects), len(effects)


def load_tracking(now):
    # Optional authorized per-game input. No website scraping, no substitute box-score counts.
    from iphone_bot.tracking_opportunity_features import load_tracking

    data, _ = load_tracking()
    return data


def build_context(now, feeds):
    raw = feeds.get("hoops", {})
    at = stamp(raw.get("observed"))
    if not at or not dt.timedelta() <= now - at < dt.timedelta(hours=48):
        return None
    players, teams, coef, metrics = fit_minutes(raw["data"], now)
    injuries = read(DOCS / "injury_context.json", {})
    issued = stamp(injuries.get("report_issued_at"))
    verified = (
        injuries.get("status") == "OFFICIAL_NBA_REPORT_VERIFIED"
        and injuries.get("injury_data_verified") is True
        and issued
        and dt.timedelta() <= now - issued <= dt.timedelta(minutes=90)
    )
    statuses = defaultdict(set)
    if verified:
        for x in injuries["players"]:
            statuses[x["team"], x["game_date"], str(x["player_id"])].add(
                x["status"].upper()
            )
    starters = {
        t: x
        for t, x in feeds.get("lineups", {}).items()
        if stamp(x.get("at"))
        and dt.timedelta() <= now - stamp(x["at"]) < dt.timedelta(minutes=90)
    }
    return players, teams, coef, metrics, statuses, load_tracking(now), starters


def matchup(hist, team_games, defense, stat, teams):
    position = hist[-1]["pos"]

    def allowed(g):
        ps = [p for p in g["allowed"].values() if p["pos"] == position]
        return 30 * sum(p[stat] for p in ps) / max(sum(p["m"] for p in ps), 1)

    pace = avg(g["poss"] for g in team_games[-10:] + defense[-10:])
    factor = clamp(
        1
        + 0.35
        * (
            avg(allowed(g) for g in defense[-10:])
            / max(1, avg(allowed(g) for group in teams.values() for g in group[-10:]))
            - 1
        ),
        0.88,
        1.12,
    )
    own = Counter()
    opp = Counter()
    for p in hist[-10:]:
        own.update(p.get("zones", {}))
    for g in defense[-10:]:
        opp.update(g["zones"])
    total = sum(own[z] for z in ("rim", "mid", "arc"))
    shot = 0
    for zone, mean in [("rim", 0.64), ("mid", 0.42), ("arc", 0.36)]:
        shot += (
            own[zone]
            / max(total, 1)
            * (opp[zone + "_made"] - opp[zone] * mean)
            / (opp[zone] + 100)
        )
    if stat in ("PTS", "PRA"):
        factor *= 1 + clamp(shot, -0.05, 0.05)
    return factor, pace, shot


def make(row, game, context):
    players, teams, coef, _, statuses, tracking, lineups = context
    team, pid, stat = row["team"], str(row["player_id"]), row["stat"]
    tip = stamp(row["start"])
    day = str(local(tip))
    home = team == game["home_abbreviation"]
    opp = game["away_abbreviation"] if home else game["home_abbreviation"]
    hist = players[pid, team]
    club = teams[team]
    other = teams[opp]
    if (
        len(hist) < 5
        or min(len(club), len(other)) < 5
        or (local(tip) - local(hist[-1]["t"])).days > 9
    ):
        return
    states = statuses[team, day, pid]
    if "OUT" in states:
        return
    missing = {
        p
        for (t, d, p), s in statuses.items()
        if t == team and day == d and s == {"OUT"}
    }
    unavailable = not any(
        t == team and d == day and s for (t, d, p), s in statuses.items()
    )
    uncertain = bool(states - {"AVAILABLE", "PROBABLE"}) or unavailable
    prior = hist[-10:]
    x = rotation(hist, club, tip, opp, home)
    expected = float(np.dot(x, coef))
    starters = lineups.get(team, {})
    confirmed = (
        starters.get("tip") == tip.isoformat()
        and stamp(starters.get("at")) is not None
        and stamp(starters["at"]) < tip
        and len(set(starters.get("ids", []))) == 5
    )
    start_prob = int(pid in starters["ids"]) if confirmed else (0.6 * x[7] + 0.4 * x[6])
    if confirmed:
        expected += clamp((start_prob - x[7]) * 5, -5, 5)
    lost = [
        avg(p["m"] for p in players[i, team][-5:]) for i in missing if players[i, team]
    ]
    vacant = min(100, sum(lost))
    expected += min(4, vacant / 20) * (1.1 - 0.5 * start_prob)
    blow = avg(abs(g["margin"]) >= 16 for g in club[-10:] + other[-10:])
    close = clamp(expected + blow * (3 * start_prob - 1), 3, 42)
    runaway = clamp(close + 4 - 10 * start_prob, 2, 42)
    minutes = close * (1 - blow) + runaway * blow
    split, n = split_effect(hist, missing, stat)
    rate = sum(p[stat] for p in prior) / sum(p["m"] for p in prior)
    usage = sum(p["fg"] + 0.44 * p["ft"] + p["to"] for p in prior) / sum(
        p["m"] for p in prior
    )
    extra = (
        clamp(split, -0.16 * rate, 0.16 * rate)
        if n
        else rate * min(0.08, vacant / 850) * min(1, usage / 0.45)
    )
    tracked = {}
    sample = [a for a in tracking.get((pid, team), []) if a["date"] < day][-10:]
    if (
        len(sample) >= 5
        and (local(tip) - dt.date.fromisoformat(sample[-1]["date"])).days < 15
    ):
        for key in (
            "potential_assists",
            "rebound_chances",
            "touches",
            "time_of_possession",
            "drives",
            "catch_shoot_fga",
        ):
            values = [z[key] for z in sample if z.get(key) != None]
            if len(values) >= 5:
                tracked[key] = round(avg(values), 2)
        chance = {"AST": "potential_assists", "REB": "rebound_chances"}.get(stat)
        if chance and tracked.get(chance):
            paired = [
                (p, z[chance])
                for p in hist
                for z in sample
                if str(local(p["t"])) == z["date"] and z.get(chance)
            ]
            if len(paired) >= 5:
                conversion = clamp(
                    sum(p[stat] for p, v in paired) / sum(v for p, v in paired), 0, 1
                )
                rate = (
                    0.7 * rate
                    + 0.3 * avg(v / p["m"] for p, v in paired[-5:]) * conversion
                )
            # Shift scoring rate only when observed opportunities per minute have changed.
        if stat in ("PTS", "PRA"):
            trends = []
            for key in ("touches", "time_of_possession", "drives", "catch_shoot_fga"):
                obs = [
                    z[key] / p["m"]
                    for p in hist
                    for z in sample
                    if str(local(p["t"])) == z["date"] and z.get(key) is not None
                ]
                if len(obs) >= 6 and avg(obs) > 0:
                    trends.append(avg(obs[-3:]) / avg(obs) - 1)
            rate *= 1 + clamp(0.2 * avg(trends), -0.08, 0.08)
    factor, pace, zone = matchup(hist, club, other, stat, teams)
    base = row["projection"]
    recent = avg(p[stat] for p in prior[-5:])
    adjusted = base * factor * clamp(1 + 0.45 * (pace / 100 - 1), 0.94, 1.06)
    opportunity = max(0, minutes * (rate + extra))
    flags = []
    if uncertain:
        flags.append("availability")
    if x[5] > 0.85 or (x[10] and x[18] < 0.5):
        flags.append("rotation")
    return [base, recent, adjusted, opportunity], dict(
        minutes=round(minutes, 1),
        starter=round(start_prob, 2),
        lineup="confirmed" if confirmed else "estimated",
        back_to_back=bool(x[8]),
        foul_risk=round(x[11], 2),
        bench_share=round(x[14], 3),
        appearance_rate=round(avg(pid in g["roster"] for g in club[-10:]), 2),
        prior_stint=round(x[13] * 10, 1) if any("stint" in r for r in prior) else None,
        vacated_minutes=round(vacant, 1),
        on_off_pairs=n,
        absence_rate_change=round(extra, 3),
        actions_per_minute=round(usage, 3),
        projected_possessions=round(pace, 1),
        position_factor=round(factor, 3),
        shot_zone_effect=round(zone, 3),
        blowout_frequency=round(blow, 2),
        close_minutes=round(close, 1),
        blowout_minutes=round(runaway, 1),
        tracking=tracked,
        prior_games=len(hist),
        flags=flags,
        head_to_head_games=sum(p["opp"] == opp for p in hist),
        return_after_gap=bool(x[10]),
        usage_change=round(
            usage - avg((p["fg"] + 0.44 * p["ft"] + p["to"]) / p["m"] for p in hist), 4
        ),
    )


def allocate(forecasts):
    """Budget each team's regulation rotation once per fixture and player, across all markets."""
    rotations = defaultdict(dict)
    for q, (_, ctx) in forecasts.values():
        if q["sport"] == "NBA":
            rotations[q["game"], q["team"]].setdefault(q["pid"], ctx)
    assignments = {}
    for key, group in rotations.items():
        versions = defaultdict(dict)
        for field in ("close_minutes", "blowout_minutes"):
            total = sum(x[field] for x in group.values())
            # Leave spare minutes unassigned if part of the roster is unavailable.
            # Apply the largest reductions to less established rotation players.
            weights = {
                i: x[field]
                * (1.35 - 0.65 * x["starter"])
                * (2 - x.get("appearance_rate", 1))
                for i, x in group.items()
            }
            excess = max(0, total - 240)
            for i, x in group.items():
                versions[i][field] = max(
                    0, x[field] - excess * weights[i] / max(1, sum(weights.values()))
                )
            scale = min(1, 240 / max(1, sum(v[field] for v in versions.values())))
            for v in versions.values():
                v[field] *= scale
        for pid, v in versions.items():
            chance = group[pid]["blowout_frequency"]
            v["minutes"] = (
                v["close_minutes"] * (1 - chance) + v["blowout_minutes"] * chance
            )
            assignments[*key, pid] = v
    for q, (values, ctx) in forecasts.values():
        if q["sport"] != "NBA":
            continue
        v = assignments[q["game"], q["team"], q["pid"]]
        scale = v["minutes"] / max(0.1, ctx["minutes"])
        values[3] *= scale
        ctx["pre_allocation_minutes"] = ctx["minutes"]
        ctx.update({k: int(x * 10 + 1e-6) / 10 for k, x in v.items()})
        ctx["script_low"] = round(
            min(v["close_minutes"], v["blowout_minutes"])
            * values[3]
            / max(0.1, v["minutes"]),
            2,
        )
        ctx["script_high"] = round(
            max(v["close_minutes"], v["blowout_minutes"])
            * values[3]
            / max(0.1, v["minutes"]),
            2,
        )
