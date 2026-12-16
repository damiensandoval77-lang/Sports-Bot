"""Rebuild bounded corrections from verified pregame errors on every learning run."""

from collections import defaultdict
from statistics import fmean, median, quantiles
from . import policy
from .feeds import stamp, dt
from .nba import clamp

VERSION = policy.MEMORY_VERSION


def context_key(sport, ctx):
    if sport == "NBA":
        if ctx.get("starter") is None:
            return None
        role = "starter" if ctx["starter"] >= .5 else "bench"
        return role + (" short rotation" if ctx.get("vacated_minutes", 0) >= 25 else " regular")
    roof = ctx.get("roof")
    if roof == "outdoors" and ctx.get("wind_mph") is not None:
        return "windy" if ctx["wind_mph"] > 12 else "light wind"
    return roof if roof in ("dome", "closed") else None


def fit_group(rows, boundary=None):
    """One vote per game. Learn only from earlier games and keep that exact fit."""
    if boundary is None:
        train, test = policy.chronological(rows)
    else:
        train = [r for r in rows if stamp(r["start"]) <= boundary - dt.timedelta(hours=12)]
        test = [r for r in rows if stamp(r["start"]) >= boundary]
    report = dict(samples=len(rows), train=len(train), holdout=len(test),
                  games=len({r["game"] for r in rows}), shift=0.,
                  reason="collecting independent games")
    if not policy.ample(train, test):
        return report
    games = defaultdict(list)
    for r in train:
        games[r["game"]].append(r["error"])
    errors = [median(v) for v in games.values()]
    scale = median(abs(r["error"]) for r in train)
    delta = round(clamp(median(errors) * len(errors) / (len(errors) + 20),
                        -.25 * scale, .25 * scale), 5)

    def gain(r):
        return abs(r["error"]) - abs(r["error"] - delta)

    old = fmean(abs(r["error"]) for r in test)
    new = fmean(abs(r["error"] - delta) for r in test)
    latest = sorted({stamp(r["start"]) for r in test})[-4:]
    recent = [gain(r) for r in test if stamp(r["start"]) in latest]
    report.update(candidate=delta, mae=round(old, 5), adjusted_mae=round(new, 5),
                  holdout_from=min(stamp(r["start"]) for r in test).isoformat())
    if new >= .98 * old or not policy.stable(test, gain):
        report["reason"] = "insufficient consistent improvement"
    elif fmean(recent) <= 0:
        report["reason"] = "recent deterioration"
    else:
        report.update(shift=delta, reason="validated on later games")
    return report


def band(value, cuts):
    return str(sum(value > cut for cut in cuts))


def fit(history, frozen):
    # Cuts come exclusively from earlier forecasts. Use the SAME outer
    # time boundary for every band even when a band is sparse.
    train, test = policy.chronological(history)
    cuts = sorted(set(quantiles([r["base"] for r in train], n=4, method="inclusive"))) if len(train) >= 200 else []
    bands, contexts = defaultdict(list), defaultdict(list)
    if cuts and test:
        for r in history:
            bands[band(r["base"], cuts)].append(r)
    for r in frozen:
        key = context_key(r["sport"], r.get("context", {}))
        if key and r.get("revision") in ("rotation_2", VERSION):
            # Recover the original uncorrected blend to avoid chasing our own shifts.
            base = r["models"]["E"] if r["revision"] == "rotation_2" else r["memory"]["original"]
            contexts[key].append(dict(game=r["game"], start=r["start"], error=r["actual"]-base))
    boundary = min((stamp(r["start"]) for r in test), default=None)
    return dict(version=VERSION, cuts=cuts,
                bands={k: fit_group(v, boundary) for k, v in bands.items()},
                contexts={k: fit_group(v) for k, v in contexts.items()})


def apply(report, sport, stat, ctx, models, weight, scale):
    original = models["E"]
    key = context_key(sport, ctx)
    level = band(models["A"], report["cuts"])
    context = report["contexts"].get(key, {}).get("shift", 0)
    component = report["bands"].get(level, {}).get("shift", 0)
    # A band residual belongs only to A's share. Never stack overlapping corrections.
    delta = clamp(context or weight * component, -.25 * scale, .25 * scale)
    value = original + delta
    if delta and (sport == "NBA" or stat == "ANY_TD"):
        value = max(0, value)
        if stat == "ANY_TD":
            value = min(1, value)
    models["E"] = round(value, 5)
    return dict(original=original, adjustment=round(models["E"]-original, 5),
                source="context" if context else "band" if component else "none",
                band=level, situation=key)
