"""Rotation-envelope sensitivity on one already-locked backup sample.

For research only: the same directional choices, no final outcomes, no new quote calls.
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean

from iphone_bot.workload_ablation import stamp

from iphone_bot.nba_rotation_veto import MARKETS, ROUND_GUARD, VERSION


def evaluate(freeze):
    if (freeze.get("policy") != VERSION or freeze.get("promotion_eligible") is not False
            or freeze.get("scope") != "VERIFIED_BACKUP_SAMPLE_DIAGNOSTIC_ONLY"):
        raise ValueError("Not a locked research-only backup sample")
    result = {}
    for cohort, f in (("all_joined", lambda r: True), ("same_baseline_only", lambda r: r["same_baseline"])):
        cs = [r for r in freeze["rows"] if f(r)]
        subset = {}
        for scope in ("ALL", *MARKETS):
            rows = [r for r in cs if (scope == "ALL" or r["stat"] == scope)]
            rated = [r for r in rows if r["baseline_decision"] != "PASS"]
            idx_order = sorted(range(len(rated)), key=lambda i: (
                round(abs(rated[i]["backup_projection"] - rated[i]["line"]), 9), rated[i]["event_id"],
                rated[i]["player_id"], rated[i]["stat"]))
            levels = {}
            for factor in (.5, .75, 1., 1.25, 1.5):
                dropped = set()
                for i, r in enumerate(rated):
                    center = r["backup_projection"]
                    a, b = [max(0, center + (v-center)*factor) for v in r["range"]]
                    if a-ROUND_GUARD <= r["line"] <= b+ROUND_GUARD:
                        dropped.add(i)
                fixed_n = set(idx_order[:len(dropped)])
                overlap = dropped & fixed_n
                boundary_tie = (0 < len(dropped) < len(rated) and
                    len({round(abs(rated[idx_order[j]]["backup_projection"] -
                                   rated[idx_order[j]]["line"]),9)
                         for j in (len(dropped)-1,len(dropped))}) == 1)
                levels[str(factor)] = {
                    "extra_pass": len(dropped), "kept": len(rated)-len(dropped),
                    "near_line_control_also_passes": len(overlap),
                    "each_control_only_passes": len(dropped - overlap),
                    "near_line_boundary_tie": boundary_tie
                }
            subset[scope] = {"joined":len(rows), "already_thin":len(rows)-len(rated),
                             "baseline_directional":len(rated), "levels":levels}
        result[cohort] = subset
    return {"policy": "NBA_ROTATION_WIDTH_SENSITIVITY_V1", "market_local_controls": True,
            "fixed_width_factors": [0.5, 0.75, 1, 1.25, 1.5], "promotion_eligible": False,
            "interpretation": "Scale the whole anchored envelope around the fixed displayed forecast; no outcomes examined. For equal-count near-line control, pass the N smallest absolute gaps in each market and cohort. ALL pools incomparable stat scales and is descriptive only.",
            "cohorts": result}


def evaluate_ledger(ledger):
    """Descriptive follow-up to a different immutable November minutes experiment."""
    if ledger.get("version") != 1:
        raise ValueError("Unknown injury minutes ledger")
    games = defaultdict(list)
    status = Counter()
    identities = set()
    for row in ledger["records"]:
        k = (str(row.get("player_id") or ""), row.get("team"), row.get("game"),
             stamp(row.get("event_start")))
        issued = stamp(row.get("injury_report_issued_at"))
        captured = stamp(row.get("captured_at"))
        settled = stamp(row.get("settled_at"))
        if (not all(k) or k in identities or not issued or not captured or
                not issued <= captured < k[-1]
                or row.get("research_only") is not True
                or row.get("live_model_unchanged") is not True
                or not (row.get("injury_source_pdf") or "").startswith(
                    "https://ak-static.cms.nba.com/referee/injury/")):
            status["invalid_or_not_pregame"] += 1
            continue
        identities.add(k)
        if row.get("status") != "SETTLED":
            status[row.get("status") or "UNCLASSIFIED"] += 1
            continue
        values = [row.get(name) for name in ("baseline_minutes", "scenario_minutes", "actual_minutes")]
        if (not settled or settled < k[-1] or not all(
                type(v) in (int, float) and 0 <= v <= 60 for v in values) or values[2] <= 0):
            status["invalid_or_not_settled"] += 1
            continue
        status["settled_played"] += 1
        games[k[2:]].append(values)

    result = {}
    keys = sorted(games)
    for scale in (0, .25, .5, .75, 1):
        deltas = {g: [abs(y-(before+scale*(after-before)))-abs(y-before)
                      for before, after, y in games[g]] for g in keys}
        flat = [v for g in keys for v in deltas[g]]
        rng = Random(20261212)
        cloud = sorted(mean(v for g in rng.choices(keys,k=len(keys)) for v in deltas[g])
                       for _ in range(2000)) if len(keys) > 1 else []
        result[str(scale)] = {"delta_minutes_mae": round(mean(flat),5) if flat else None,
                              "game_bootstrap_95": [round(cloud[i],5) for i in (49,1949)] if cloud else None,
                              "players_improved": sum(v < -1e-8 for v in flat),
                              "players_worsened": sum(v > 1e-8 for v in flat)}
    return {"scope": "NOVEMBER_IMMUTABLE_MINUTES_ONLY_LEDGER_SENSITIVITY",
            "matched_game_count": len(keys), "rows": dict(status), "scales": result,
            "promotion_eligible": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("locked", type=Path)
    parser.add_argument("--minutes-ledger", type=Path)
    args = parser.parse_args()
    output = {"backup": evaluate(json.loads(args.locked.read_bytes()))}
    if args.minutes_ledger:
        output["older_minutes_ledger"] = evaluate_ledger(json.loads(args.minutes_ledger.read_bytes()))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
