"""Fixed, no-fit NBA confidence shrink and Pass sensitivity on a later archive slice."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from audit_frozen_standard_cluster_calibration import NBA_BASELINE, cluster, normalize_nba, number, scored
from audit_nba_frozen_misses import dedup, count_outcomes

FIRST_TEST_DAY = "2026-11-13"
LAST_TEST_DAY = "2026-11-15"
WEIGHTS = (0., .25, .50, .75, 1.)  # 0 is a neutral negative control, not a candidate
FLOORS = (.55, .60, .65, .70, .75)


def shrink(p_win, p_push, weight):
    """Return unconditional P(original side wins). Leave push mass untouched."""
    if not (0 <= p_win <= 1 and 0 <= p_push <= 1 and p_win + p_push <= 1.00001 and weight in WEIGHTS):
        raise ValueError("Unsupported probability model")
    return ((1 - p_push) / 2) * (1 - weight) + p_win * weight


def evaluate(rows):
    result = {}
    available = [r for r in rows if scored(r)]
    for w in WEIGHTS:
        values = [(r, shrink(r["p"], r["push_p"], w)) for r in rows]
        scored_values = [(r, p) for r, p in values if scored(r)]
        pairs = [(r, (p - (r["outcome"] == "win")) ** 2) for r, p in scored_values]
        differences = [(r, loss - (r["p"] - (r["outcome"] == "win")) ** 2) for r, loss in pairs]
        result[str(w)] = {
            "all": count_outcomes(rows), "brier": cluster(pairs),
            "delta_brier_vs_original": cluster(differences),
            "pass": [
                {"floor": floor, "eligible": len(rows), "kept_coverage": len(kept) / len(rows) if rows else None,
                 "retained": count_outcomes(kept), "passed": count_outcomes(passed),
                 "resolved_with_probability": len(available)}
                for floor in FLOORS
                for kept in [[r for r, p in values if p >= floor]]
                for passed in [[r for r, p in values if p < floor]]
            ],
        }
    return result


def build(ledger):
    if ledger.get("status") != "FROZEN_NEW_AI_ALL_MARKET":
        raise ValueError("Invalid frozen ledger")
    excluded = Counter()
    values = []
    for raw in ledger["records"]:
        for r in normalize_nba({"status": ledger["status"], "records": [raw]}, excluded):
            if r["version"] != NBA_BASELINE:
                excluded["wrong_original_version"] += 1
                continue
            if r["p"] is None:
                excluded["probability_missing"] += 1
                continue
            r["push_p"] = number(raw["estimated_hit_chance"]["modeled_push_probability"])
            if r["p"] + r["push_p"] > 1.00001:
                excluded["inconsistent_original_probability"] += 1
                continue
            values.append(r)
    all_rows = list(dedup(values).values())
    earlier = [r for r in all_rows if r["day"] < FIRST_TEST_DAY]
    later = [r for r in all_rows if FIRST_TEST_DAY <= r["day"] <= LAST_TEST_DAY]
    return {
        "schema": "NBA_FIXED_CONFIDENCE_SHRINK_HOLDOUT_V1",
        "research_only": True,
        "learned": False,
        "prospective": False,
        "exclusions": dict(excluded),
        "context_before_test": {"outcomes": count_outcomes(earlier), "days": sorted({r["day"] for r in earlier})},
        "later_slice_dates": sorted({r["day"] for r in later}),
        "held_out": {
            market: {
                tier: evaluate([
                    r for r in later if (market == "ALL" or r["market"] == market)
                    and (tier == "ALL" or (int(r["key"][3]) == r["key"][3]) == (tier == "INTEGER"))])
                for tier in ("ALL", "INTEGER", "NON_INTEGER")}
            for market in ("ALL", *sorted({r["market"] for r in later}))
        },
        "warning": "Fixed engineering sensitivity on previously archived dates, not a new prospective or independent replication. No fit or cutoff selection. Negative Brier change favors shrink. Hit rate excludes pushes and voids; push is a non-win for unconditional probability.",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ledger", type=Path, default=Path("docs/lagged_matchup_all_market_ledger.json"))
    args = p.parse_args(argv)
    data = args.ledger.read_bytes()
    report = build(json.loads(data))
    report["ledger_sha256"] = hashlib.sha256(data).hexdigest()
    print(json.dumps(report, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
