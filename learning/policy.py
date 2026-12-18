"""Prequential model selection. Point errors and exact-line results have different denominators."""

from collections import defaultdict
from statistics import fmean, stdev, median
from math import sqrt, isfinite, floor, log
from .feeds import stamp, dt
from .nba import avg, clamp
from . import quote_currentness
from scripts.recent_catch_rate_receipt import METHOD as POINT_ONLY_METHOD

CANDIDATES = ("A", "B", "C", "D", "E")
DEFAULT = (0.42, 0.28, 0.15, 0.15)
MEMORY_VERSION = "memory_1"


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
    train, test = chronological(rows)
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
    # Never promote a changed blend on legacy scores. Compare all five
    # on the same version once eligible, otherwise retain A-D history.
    current = [r for r in rows if r.get("revision") == MEMORY_VERSION]
    early, later = chronological(current)
    out["blend_samples"] = len(current)
    if ample(early, later):
        train, test = early, later
        a, b = mae(train), mae(test)
        out.update(holdout=len(test), selection_samples=len(current))
    else:
        a.pop("E")
    chosen = min(a, key=a.get)
    out.update(candidate=chosen, holdout_mae=b, reason="baseline retained")
    if chosen == "A" or a[chosen] >= 0.98 * a["A"] or b[chosen] >= 0.98 * b["A"]:
        return out

    def gain(r):
        return abs(r["models"]["A"] - r["actual"]) - abs(
            r["models"][chosen] - r["actual"]
        )

    if chosen == "E":
        # Improvements due solely to the old blend cannot validate the correction.
        def extra(r):
            return abs(r["memory"]["original"] - r["actual"]) - abs(
                r["models"]["E"] - r["actual"]
            )

        out["memory_gain"] = round(fmean(map(extra, test)), 5)
        if fmean(map(extra, train)) <= 0 or not stable(test, extra):
            out["reason"] = "memory has not beaten unadjusted blend"
            return out
    if not stable(test, gain):
        return out
    latest = sorted({stamp(r["start"]) for r in test})[-4:]
    recent = [gain(r) for r in test if stamp(r["start"]) in latest]
    if avg(recent) <= 0 or (chosen == "E" and
                            fmean(extra(r) for r in test if stamp(r["start"]) in latest) <= 0):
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


def monotone_fit(rows):
    """Weighted pool-adjacent-violators on supported, prior-smoothed bins."""
    bins = defaultdict(list)
    for r in rows:
        bins[bucket(r["p"])].append(r)
    blocks = []
    for k, items in sorted(bins.items()):
        if len(items) < 25:
            continue
        # Same prior strength as the incumbent. Constrain the order of
        # adjacent bins without extending support into sparse or unseen bins.
        mass = sum(r["win"] for r in items) + 30 * fmean(r["p"] for r in items)
        blocks.append(([k], mass, len(items) + 30))
        while len(blocks) >= 2:
            left, right = blocks[-2:]
            if left[1] / left[2] <= right[1] / right[2]:
                break
            blocks[-2:] = [(left[0]+right[0], left[1]+right[1], left[2]+right[2])]
    values = {k: mass/n for keys, mass, n in blocks for k in keys}
    return lambda p: values.get(bucket(p))


def chronological(rows):
    # Never split a game. Leave a buffer between the last training start
    # and the first later start so overlapping fixtures cannot teach each other.
    train, test = split(rows)
    if test:
        cutoff = min(stamp(r["start"]) for r in test) - dt.timedelta(hours=12)
        train = [r for r in train if stamp(r["start"]) <= cutoff]
    return train, test


def brier(items, apply):
    return fmean((r["win"] - apply(r["p"])) ** 2 for r in items)


def probability_diagnostics(rows, apply=None):
    """Descriptive reliability, with denominators and no promotion authority."""
    grouped = defaultdict(list)
    paired = []
    for r in rows:
        p = apply(r["p"]) if apply else r["p"]
        if type(p) not in (int, float) or not isfinite(p) or not 0 <= p <= 1:
            continue
        x = dict(r, evaluated_probability=p)
        grouped[bucket(p)].append(x)
        paired.append(x)
    bins = []
    for k, values in sorted(grouped.items()):
        n = len(values)
        wins = sum(r["win"] for r in values)
        rate = wins / n
        z = 1.959963984540054
        den = 1 + z * z / n
        mid = (rate + z * z / (2 * n)) / den
        radius = z * sqrt(rate * (1 - rate) / n + z * z / (4 * n * n)) / den
        mean = fmean(r["evaluated_probability"] for r in values)
        bins.append(dict(lower=k / 10, upper=(k + 1) / 10,
                         samples=n, games=len({r["game"] for r in values}),
                         mean_probability=round(mean, 6), observed_hit_rate=round(rate, 6),
                         gap=round(rate - mean, 6),
                         wilson95=[round(mid - radius, 6), round(mid + radius, 6)]))
    out = dict(samples=len(paired), games=len({r["game"] for r in paired}), bins=bins,
               diagnostic_only=True,
               interval_assumption="Independent rows; shared games reduce effective evidence")
    if paired:
        def loss(r):
            p = min(1 - 1e-12, max(1e-12, r["evaluated_probability"]))
            return -r["win"] * log(p) - (1 - r["win"]) * log(1 - p)
        out.update(mean_probability=round(fmean(r["evaluated_probability"] for r in paired), 6),
                   observed_hit_rate=round(fmean(r["win"] for r in paired), 6),
                   brier=round(fmean((r["win"] - r["evaluated_probability"]) ** 2 for r in paired), 6),
                   log_loss=round(fmean(map(loss, paired)), 6))
    return out


def choose_calibrator(train):
    """Only earlier games select a method. The final test stays untouched."""
    early, later = chronological(train)
    base, challenger = fit(early), monotone_fit(early)
    paired = [r for r in later if base(r["p"]) is not None and challenger(r["p"]) is not None]
    details = dict(train=len(early), tested=len(paired), games=len({r["game"] for r in paired}))
    if not ample(early, paired):
        return fit, details
    old = brier(paired, base)
    new = brier(paired, challenger)
    details.update(bin_brier=round(old, 6), monotone_brier=round(new, 6))
    return (monotone_fit if new < old else fit), details


def calibration(rows):
    games = {}
    for r in rows:
        t = stamp(r.get("start"))
        p = r.get("p")
        if (not t or not r.get("game") or games.setdefault(r["game"], t) != t
                or type(p) not in (int, float) or not 0 <= p <= 1 or r.get("win") not in (0, 1)):
            return dict(samples=len(rows), train=0, holdout=0, validated=False, train_games=0,
                        holdout_games=0, reason="invalid probability or inconsistent fixture"), None
    a, b = chronological(rows)
    report = dict(samples=len(rows), train=len(a), holdout=len(b), validated=False,
                  protocol="nested_chronological_v2", embargoed=len(rows)-len(a)-len(b),
                  train_games=len({r["game"] for r in a}), holdout_games=len({r["game"] for r in b}),
                  reason="insufficient independent games or examples")
    report["reliability"] = probability_diagnostics(rows)
    if not ample(a, b):
        return report, None
    factory, development = choose_calibrator(a)
    report.update(method="monotone" if factory is monotone_fit else "regularized_bins",
                  development=development, train_through=max(stamp(r["start"]) for r in a).isoformat(),
                  holdout_from=min(stamp(r["start"]) for r in b).isoformat())
    f, incumbent = factory(a), fit(a)
    paired = [r for r in b if f(r["p"]) is not None]
    report.update(tested=len(paired), tested_games=len({r["game"] for r in paired}))
    report["holdout_reliability"] = probability_diagnostics(paired, f)
    if not ample(a, paired):
        report["reason"]="insufficient later examples in supported probability bins"
        return report, None

    def gain(r):
        return (r["win"] - r["p"]) ** 2 - (r["win"] - f(r["p"])) ** 2

    raw = brier(paired, lambda p:p)
    adjusted = brier(paired, f)
    reference = brier(paired, incumbent)
    improvement = raw - adjusted
    ok = improvement > 0.001 and adjusted <= reference and stable(paired, gain)
    report.update(
        validated=ok,
        reason=("passed chronological validation" if ok else
                "worse than existing calibration on later games" if adjusted > reference else
                "insufficient improvement in probability error" if improvement<=0.001 else
                "improvement inconsistent across games"),
        raw_brier=round(raw, 6), incumbent_brier=round(reference, 6),
        adjusted_brier=round(adjusted, 6),
    )
    # Deploy only the tested mapping and its actual support. Later outcomes
    # can enter training in a subsequent review with a new independent test.
    return report, f if ok else None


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


def assess(q, now, ctx, models, selected, prior, scale, apply, current_quotes=None):
    line = q["line"]
    if line is None:
        return dict(side=0, p=None, calibrated=None, reasons=[])
    value = models[selected]
    side = int(value > line) - int(value < line)
    reasons = ctx["flags"].copy()
    original_observed = stamp(q.get("observed",q["capture"]))
    observed = quote_currentness.observed_at(q, now, current_quotes)
    window = dt.timedelta(minutes=30) if q["sport"]=="NBA" else dt.timedelta(hours=12)
    if (not original_observed or not original_observed <= stamp(q["capture"]) <= now
            or not observed or now-observed >= window):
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
    push_probability = None
    if selected == "A" and q.get("source_model") == POINT_ONLY_METHOD:
        # This source deliberately publishes a point forecast without a
        # distribution. Another model's pooled errors cannot fill that gap.
        reasons.append("point estimate only")
    elif selected == "A" and side == q.get("direction") and q.get("raw") is not None:
        p = q["raw"]
        push_probability = q.get("raw_push")
    elif side and len(prior) >= 100:
        # Exact integer push mass is excluded from wins, not from the denominator.
        sample = prior[-1200:]
        # NFL offensive fantasy uses .04 passing and .1 rushing/receiving
        # yards, so its attainable grid is .02; NBA fantasy uses .1.
        unit = (50 if q.get("sport") == "NFL" else 10) if q["stat"] == "FPTS" else 1
        p = avg(
            (floor((value + d) * unit + 0.5) / unit - line) * side > 0 for d in sample
        )
        push_probability = avg(
            floor((value + d) * unit + 0.5) / unit == line for d in sample
        )
    estimate = apply(p) if apply and p is not None and not q.get("research_only") else None
    if estimate is not None and (
        type(estimate) not in (int, float) or not isfinite(estimate) or not 0 <= estimate <= 1
        or type(push_probability) not in (int, float) or not isfinite(push_probability)
        or not 0 <= push_probability <= 1 or estimate + push_probability > 1 + 1e-8
    ):
        # Keep the tested mapping unchanged. An incompatible integer push
        # mass makes this estimate unavailable; clipping would invent a fit.
        estimate = None
        reasons.append("calibration distribution invalid")
    if estimate is None:
        reasons.append("calibration pending")
    elif estimate < 0.56:
        reasons.append("low confidence")
    return dict(side=side, p=p, calibrated=estimate, push_probability=push_probability, reasons=reasons)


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
