"""Research only: test past-role conditioning of a coherent NBA error distribution.

The box-score benchmark does not reuse the production point-model artifact,
show official starter tags where sources lack them, or produce betting picks.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

import numpy as np

STATS = ("PTS", "REB", "AST", "PRA")
CENTER = "FIXED_65PCT_LAST3_35PCT_LAST8_COMPONENT_MEANS"
SEASONS = ("2024-25", "2025-26")
PINNED = {
    "2024-25": "a4cc538112a7c4c7a4f42476022726159907ed71fc13cdd9a070c9950c2b50d6",
    "2025-26": "2119a573915ebcd548a290e9d2d9c509921adb85b7e01e570908f423d60cb3a3",
}
STABLE_START = "STABLE_STARTER"
HIGH_UNKNOWN = "STABLE_HIGH_MINUTES_START_UNKNOWN"
STABLE_OTHER = "STABLE_OTHER"
VOLATILE = "VOLATILE_ROTATION"
NEW = "NEW_OR_SHIFTING_ROLE"
MISSING = "MISSING_PRIOR_ROLE"
ROLES = (STABLE_START, HIGH_UNKNOWN, STABLE_OTHER, VOLATILE, NEW, MISSING)


def numeric(v, hi=120):
    return type(v) in (float, int) and np.isfinite(v) and 0 <= v <= hi


def role_for(prior, cutoff):
    """Only strictly earlier appearances; no actual target minutes or future status."""
    rows = sorted((r for r in prior if r["day"] < cutoff), key=lambda r: r["day"])[-8:]
    if len(rows) < 3 or len({r["day"] for r in rows}) != len(rows):
        return MISSING
    m = [r["minutes"] for r in rows]
    if not all(numeric(x, 65) and x > 0 for x in m):
        return MISSING
    if len(rows) < 8 or abs(mean(m[-3:]) - mean(m[:5])) >= 7:
        return NEW
    if float(np.quantile(m, .75) - np.quantile(m, .25)) >= 8:
        return VOLATILE
    stamps = [r.get("starter") for r in rows]
    if mean(m) >= 28:
        if all(type(flag) is bool for flag in stamps):
            return STABLE_START if sum(stamps) >= 7 else STABLE_OTHER
        return HIGH_UNKNOWN
    return STABLE_OTHER


def read_season(path, season):
    import pyarrow.parquet as pq

    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != PINNED[season]:
        raise ValueError("Historical box-score input does not match its pinned SHA-256")
    table = pq.read_table(path)
    row_groups = defaultdict(list)
    rejected = Counter()
    for r in table.to_pylist():
        date_value = r["game_date"].date()
        # The public benchmark uses regular-season NBA ids only; standalone Cup final excluded.
        span = (date(2024, 10, 1), date(2025, 4, 30)) if season == SEASONS[0] else (
            date(2025, 10, 1), date(2026, 4, 30))
        sts = (r["pts"], r["reb"], r["ast"])
        g, p, team, opp = r["game_id"], str(r["player_id"]), r["team"], r["opponent"]
        if (r["season"] != season or not span[0] <= date_value <= span[1]
                or not isinstance(g, str) or len(g) != 10 or not g.startswith("002")
                or not g.isdecimal() or not p.isdecimal() or not team or not opp or team == opp
                or not numeric(r["minutes"], 65) or not r["minutes"]
                or not all(numeric(x) and int(x) == x for x in sts)):
            rejected["invalid_or_not_regular_season"] += 1
            continue
        row_groups[p].append({"team": team, "opponent": opp, "day": date_value.isoformat(),
                              "game_id": g, "minutes": r["minutes"], "starter": r.get("starter"),
                              "actual": sts})
    return row_groups, rejected, digest


def pairs(row_groups, rejected):
    for pid, games in sorted(row_groups.items()):
        days = defaultdict(list)
        for row in games:
            days[row["day"]].append(row)
        prior = []
        last_team = None
        for day, same_day in sorted(days.items()):
            if len(same_day) != 1:
                rejected["ambiguous_player_date"] += len(same_day)
                # Conflicting chronology breaks continuity rather than silently skipping history.
                prior, last_team = [], None
                continue
            row = same_day[0]
            if row["team"] != last_team:
                prior, last_team = [], row["team"]
            h = prior[-8:]
            role = role_for(h, day)
            if role == MISSING:
                rejected["fewer_than_three_verified_prior_games"] += 1
            else:
                center = tuple(.65*mean(r["actual"][i] for r in h[-3:]) +
                               .35*mean(r["actual"][i] for r in h) for i in range(3))
                yield (day, row["game_id"], pid, role, center, row["actual"])
            prior.append(row)


def residual_pool(reference, target, *, min_total=1000, min_local=250, min_games=50):
    """Only earlier reference outcomes are eligible; role weights shrink to global."""
    if not reference or not target or max(r[0] for r in reference) >= min(r[0] for r in target):
        raise ValueError("Reference outcomes must predate every evaluated forecast")
    ids = [(r[1], r[2]) for r in reference]
    if len(set(ids)) != len(ids) or set(ids) & {(r[1], r[2]) for r in target}:
        raise ValueError("Duplicate/leaking player-game residual")
    triplets = np.array([[a-b for a, b in zip(r[5], r[4])] for r in reference], dtype=float)
    if triplets.shape != (len(reference), 3) or len(reference) < min_total or not np.isfinite(triplets).all():
        raise ValueError("Incomplete verified joint reference")
    labels = np.array([r[3] for r in reference])
    locals_ = {}
    for role in ROLES:
        mask = labels == role
        n = int(mask.sum())
        g = len({r[1] for r in reference if r[3] == role})
        weight = min(.65, n/(n+400.)) if role != MISSING and n >= min_local and g >= min_games else 0.
        locals_[role] = {"mask": mask, "weight": weight, "observations": n, "games": g}
    return triplets, locals_


def draw_stats(centers, joint):
    # Same original residual row supplies all three component deviations.
    components = np.maximum(0, np.rint(np.array(centers) + joint)).astype(np.int64)
    return (*components.T, components.sum(axis=1))


def _crps(pmf, actual):
    cdf = np.cumsum(pmf)
    return float(np.sum((cdf - (np.arange(len(cdf)) >= actual))**2))


def _pmfs(draw, mask, w, actual, threshold):
    size = max(int(draw.max()), int(actual), int(threshold))+1
    prior = np.bincount(draw, minlength=size) / len(draw)
    pmf = prior
    if w:
        pmf = (1-w)*prior + w*np.bincount(draw[mask], minlength=size) / int(mask.sum())
    return prior, pmf


def shadow_line_probabilities(center, threshold, market, joint, local):
    """Research probability arms for one threshold, not a production data writer."""
    if (market not in STATS or not numeric(threshold, 200)
            or len(center) != 3 or not all(numeric(x) for x in center)
            or joint.shape[1:] != (3,) or not len(joint) or not np.isfinite(joint).all()
            or not 0 <= local["weight"] <= .65
            or local["mask"].shape != (len(joint),) or local["mask"].dtype != bool
            or (local["weight"] and not np.any(local["mask"]))):
        raise ValueError("Invalid paired research distribution")
    drawn = draw_stats(center, joint)[STATS.index(market)]
    pooled, role = _pmfs(drawn, local["mask"], local["weight"], 0, threshold)
    def counts(p):
        support = np.arange(len(p))
        return {"more": float(p[support > threshold].sum()),
                "less": float(p[support < threshold].sum()),
                "push": float(p[support == threshold].sum())}
    return {"pooled": counts(pooled), "role_conditioned": counts(role),
            "calibrated": False, "promotion_eligible": False}


def _scores(draw, mask, w, actual, threshold):
    prior, pmf = _pmfs(draw, mask, w, actual, threshold)
    indexes = np.arange(len(prior))
    def score(p):
        # This is a mathematical cutoff near the common point forecast,
        # not a bookmaker line or a wagering outcome.
        brier = (p[indexes > threshold].sum() - (actual > threshold))**2
        return _crps(p, actual), float(brier)
    return score(prior), score(pmf)


def _bootstrap(values):
    days = sorted(values)
    total = np.array([values[d][0] for d in days])
    count = np.array([values[d][1] for d in days])
    if len(count) < 10:
        return None
    ix = np.random.default_rng(20261212).integers(0, len(count), size=(2000, len(count)))
    return [round(float(v),6) for v in np.quantile(total[ix].sum(axis=1)/count[ix].sum(axis=1), [.025, .975])]


def score(reference, target):
    triplets, roles = residual_pool(reference, target)
    aggs = defaultdict(lambda: np.zeros(5, dtype=float))
    dates = defaultdict(lambda: defaultdict(lambda: [0., 0]))
    for day, _, _, role, center, actual in target:
        local = roles[role]
        mask, weight = local["mask"], local["weight"]
        for m, a, p, drawn in zip(STATS, (*actual, sum(actual)), (*center, sum(center)), draw_stats(center, triplets)):
            (g, b), (r, t) = _scores(drawn, mask, weight, a, np.floor(p)+.5)
            for k in (("all_roles", m), (role, m)):
                aggs[k] += (1, g, r, b, t)
                dates[k][day][0] += r-g
                dates[k][day][1] += 1
    items = defaultdict(dict)
    for (role, market), (n, global_, local, brier0, brier1) in sorted(aggs.items()):
        items[role][market] = {
            "paired": int(n), "dates": len(dates[role, market]),
            "pooled_crps": round(global_/n,6), "role_crps": round(local/n,6),
            "role_minus_pool_crps": round((local-global_)/n,6),
            "paired_date_cluster_crps_95": _bootstrap(dates[role, market]),
            "synthetic_near_center_brier_pooled": round(brier0/n,6),
            "synthetic_near_center_brier_role": round(brier1/n,6),
        }
    return dict(items), {k: {f:v for f,v in r.items() if f != "mask"} for k,r in roles.items()}


def exact_archive_audit(archive):
    """Count why existing frozen offers cannot prove a role-aware replay.

    Timestamp/label fields alone do not prove pretip information; existing
    rows would also need their original role snapshot attestation and a
    role-tagged error pool for the same earlier point-model identity.
    """
    counts = Counter()
    for r in archive["records"]:
        counts["rows_examined"] += 1
        if r.get("pickem_tier") == "standard" and r.get("standard_line_two_sided_verified") is True:
            counts["verified_standard_flag"] += 1
            if not r.get("pretip_role_attestation"):
                counts["no_pretip_role_attestation"] += 1
    return {**counts, "replayed": 0, "promotion_eligible": False,
            "blocker": "No validated role-attested original replay input and same point-model residual provenance"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("data_directory", type=Path)
    p.add_argument("--exact-archive", type=Path)
    args = p.parse_args()
    cohorts, sources = {}, {}
    for season in SEASONS:
        rows, exclusions, digest = read_season(args.data_directory/(season+".parquet"), season)
        cohorts[season] = list(pairs(rows, exclusions))
        sources[season] = {"sha256": digest, "paired_candidates": len(cohorts[season]),
                           "role_counts": dict(Counter(r[3] for r in cohorts[season])),
                           "excluded_box_rows": dict(exclusions)}
    metrics, pools = score(cohorts[SEASONS[0]], cohorts[SEASONS[1]])
    result = {
        "scope": "HISTORICAL_POOLED_VS_ROLE_JOINT_DISTRIBUTION_DIAGNOSTIC", "shared_center": CENTER,
        "reference_season": SEASONS[0], "previously_seen_diagnostic_season": SEASONS[1],
        "both_arms_same_evaluation_rows": True, "production_changed": False, "live_probabilities": False,
        "promotion_eligible": False, "authentic_lines_scored": 0, "prop_hit_rate": None,
        "sources": sources, "role_pools": pools, "metrics": metrics}
    if args.exact_archive:
        exact_bytes = args.exact_archive.read_bytes()
        result["exact_archive_intake"] = {**exact_archive_audit(json.loads(exact_bytes)),
                                          "source_sha256": sha256(exact_bytes).hexdigest()}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
