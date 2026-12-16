"""Prequential model selection. Point errors and exact-line results have different denominators."""

from collections import defaultdict
from statistics import fmean, stdev, median
from math import sqrt, isfinite, floor
from .feeds import stamp, dt
from .nba import avg, clamp

CANDIDATES = ("A", "B", "C", "D", "E")
DEFAULT = (0.42, 0.28, 0.15, 0.15)


def split(rows):
    # Group all simultaneous games and all rows from a single fixture together.
    times = sorted({stamp(r["start"]) for r in rows})
    if len(times) < 2:
        return rows, []
    t = times[int(0.75 * len(times))]
    return [r for r in rows if stamp(r["start"]) < t], [
        r for r in rows if stamp(r["start"]) >= t
    ]


def ample(train, test):
    return (
        len(train) >= 200
        and len({x["game"] for x in train}) >= 20
        and len(test) >= 50
        and len({x["game"] for x in test}) >= 8
    )


def stable(test, gain):
    # Equal weight per game, with an extra margin for correlated player markets.
    games = defaultdict(list)
    for r in test:
        games[r["game"]].append(gain(r))
    delta = [fmean(v) for v in games.values()]
    return len(delta) >= 8 and fmean(delta) > 2.6 * stdev(delta) / sqrt(len(delta))


def mae(items):
    return (
        {
            k: round(fmean(abs(r["models"][k] - r["actual"]) for r in items), 5)
            for k in CANDIDATES
        }
        if items
        else {}
    )


def select(rows, enabled=True):
    train, test = split(rows)
    scores = mae(rows)
    out = dict(
        samples=len(rows),
        games=len({r["game"] for r in rows}),
        holdout=len(test),
        mae=scores,
        selected="A",
        reason="collecting verified finals",
        weights=list(DEFAULT),
    )
    if len(rows) >= 50 and out["games"] >= 8:
        raw = [p / max(0.05, scores[k]) for k, p in zip(CANDIDATES, DEFAULT)]
        out["weights"] = [
            round(0.5 * p + 0.5 * w / sum(raw), 6) for p, w in zip(DEFAULT, raw)
        ]
    if not enabled:
        out["reason"] = "baseline override"
        return out
    if not ample(train, test):
        return out
    a, b = mae(train), mae(test)
    chosen = min(a, key=a.get)
    out.update(candidate=chosen, holdout_mae=b, reason="baseline retained")
    if chosen == "A" or a[chosen] >= 0.98 * a["A"] or b[chosen] >= 0.98 * b["A"]:
        return out

    def gain(r):
        return abs(r["models"]["A"] - r["actual"]) - abs(
            r["models"][chosen] - r["actual"]
        )

    if not stable(test, gain):
        return out
    latest = sorted({stamp(r["start"]) for r in test})[-4:]
    recent = [gain(r) for r in test if stamp(r["start"]) in latest]
    if avg(recent) <= 0:
        out.update(reason="recent deterioration")
        return out
    out.update(selected=chosen, reason="paired out-of-time improvement")
    return out


def bucket(p):
    return min(9, int(10 * p))


def fit(rows):
    bins = defaultdict(list)
    for r in rows:
        bins[bucket(r["p"])].append(r["win"])

    # Regularize each bin toward the supplied forecast. Avoid extrapolation.
    def apply(p):
        obs = bins[bucket(p)]
        return (sum(obs) + 30 * p) / (len(obs) + 30) if len(obs) >= 25 else None

    return apply


def calibration(rows):
    a, b = split(rows)
    report = dict(samples=len(rows), train=len(a), holdout=len(b), validated=False,
                  train_games=len({r["game"] for r in a}), holdout_games=len({r["game"] for r in b}),
                  reason="insufficient independent games or examples")
    if not ample(a, b):
        return report, None
    f = fit(a)
    paired = [r for r in b if f(r["p"]) is not None]
    report.update(tested=len(paired), tested_games=len({r["game"] for r in paired}))
    if not ample(a, paired):
        report["reason"]="insufficient later examples in supported probability bins"
        return report, None

    def gain(r):
        return (r["win"] - r["p"]) ** 2 - (r["win"] - f(r["p"])) ** 2

    raw = avg((r["win"] - r["p"]) ** 2 for r in paired)
    improvement = avg(gain(r) for r in paired)
    ok = improvement > 0.001 and stable(paired, gain)
    report.update(
        validated=ok,
        reason=("passed chronological validation" if ok else
                "insufficient improvement in probability error" if improvement<=0.001 else
                "improvement inconsistent across games"),
        raw_brier=round(raw, 5),
        adjusted_brier=round(raw - improvement, 5),
    )
    return report, fit(rows) if ok else None


def compare(items):
    """Report the frozen policy against taking every directional lean on the same pool."""

    def count(use_pass):
        bets = [r for r in items if r["side"] and (not use_pass or not r["reasons"])]
        push = sum(r["line"] == r["actual"] for r in bets)
        wins = sum((r["actual"] - r["line"]) * r["side"] > 0 for r in bets)
        return dict(
            wins=wins,
            losses=len(bets) - push - wins,
            pushes=push,
            skipped=len(items) - len(bets),
        )

    return dict(lines=len(items), unfiltered=count(False), filtered=count(True))


def learn(values, weights, prior, personal):
    if len(values) != 4 or not all(isfinite(x) for x in values):
        raise ValueError("invalid candidates")
    # Residuals are actual minus forecast. Cap both individual misses and the learned shift.
    scale = max(0.1, median(abs(d) for d in prior)) if prior else 1.0

    def bias(seq, k):
        return sum(clamp(d, -3 * scale, 3 * scale) for d in seq) / (len(seq) + k)

    shift = clamp(
        0.5 * bias(prior[-600:], 80) + 0.5 * bias(personal[-12:], 8),
        -0.35 * scale,
        0.35 * scale,
    )
    blend = sum(w * x for w, x in zip(weights, values)) + shift
    return (
        {c: round(float(x), 5) for c, x in zip(CANDIDATES, [*values, blend])},
        round(shift, 4),
        scale,
    )


def assess(q, now, ctx, models, selected, prior, scale, apply):
    line = q["line"]
    if line is None:
        return dict(side=0, p=None, calibrated=None, reasons=[])
    value = models[selected]
    side = int(value > line) - int(value < line)
    reasons = ctx["flags"].copy()
    observed = stamp(q.get("observed",q["capture"]))
    window = dt.timedelta(minutes=30) if q["sport"]=="NBA" else dt.timedelta(hours=12)
    if not observed or not observed <= stamp(q["capture"]) <= now or now-observed >= window:
        reasons.append("old line")
    if q.get("research_only"):
        reasons.append("research only")
    if (
        min(abs(value - line) / scale, abs(value - line) / max(0.1, abs(line))) < 0.045
        or abs(value - line) < 0.25 * scale
    ):
        reasons.append("thin edge")
    if (
        sum((v - line) * side > 0 for v in models.values()) < 4
        or max(models.values()) - min(models.values()) > 1.5 * scale
    ):
        reasons.append("model disagreement")
    if not side:
        reasons.append("at line")
    p = None
    if selected == "A" and side == q.get("direction") and q.get("raw") is not None:
        p = q["raw"]
    elif side and len(prior) >= 100:
        # Exact integer push mass is excluded from wins, not from the denominator.
        sample = prior[-1200:]
        unit = 10 if q["stat"] == "FPTS" else 1
        p = avg(
            (floor((value + d) * unit + 0.5) / unit - line) * side > 0 for d in sample
        )
    estimate = apply(p) if apply and p is not None and not q.get("research_only") else None
    if estimate is None:
        reasons.append("calibration pending")
    elif estimate < 0.56:
        reasons.append("low confidence")
    return dict(side=side, p=p, calibrated=estimate, reasons=reasons)


def breakdown(rows):
    """Diagnose recurrent mistakes using only information known at forecast time."""
    groups = defaultdict(list)
    for r in rows:
        ctx = r.get("context", {})
        bins = list(ctx.get("flags", []))
        if r.get("sport") == "NBA":
            bins.append("starter" if ctx.get("starter", 0) >= 0.5 else "bench")
            if ctx.get("back_to_back"):
                bins.append("back to back")
            if ctx.get("vacated_minutes", 0) >= 25:
                bins.append("absent teammates")
            if ctx.get("return_after_gap"):
                bins.append("return from absence")
        else:
            bins.append(ctx.get("roof") or "unknown")
            if (ctx.get("wind_mph") or 0) > 12:
                bins.append("wind above 12 mph")
        for name in set(bins):
            groups[name].append(r)
    return {
        name: dict(
            samples=len(items),
            mae=mae(items),
            average_miss=round(
                avg(r["actual"] - r["models"][r["chosen"]] for r in items), 4
            ),
        )
        for name, items in groups.items()
        if len(items) >= 10
    }
