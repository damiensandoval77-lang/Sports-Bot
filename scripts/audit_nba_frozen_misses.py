"""Read-only NBA confidence miss diagnosis and equal-coverage ranking replay."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from audit_frozen_standard_cluster_calibration import (
    NBA_BASELINE, cluster, normalize_nba, normalize_nba_shadow, number, summarize, timestamp,
)

HIGH_CONFIDENCE = .70
COVERAGE_PCT = (50, 75, 90)


def dedup(rows):
    """Do not silently replace the first provable freeze or accept a conflicting final."""
    values = {}
    for r in sorted(rows, key=lambda row: row["capture"]):
        k = r["key"]
        old = values.get(k)
        if old is None:
            values[k] = r
        else:
            if (old["team"], old["day"]) != (r["team"], r["day"]):
                raise ValueError("Conflicting exact frozen identity")
            grade = old["outcome"], r["outcome"]
            if "pending" not in grade and (grade[0] != grade[1] or old["actual"] != r["actual"]):
                raise ValueError("Conflicting exact frozen grade")
            if old["capture"] == r["capture"] and old["p"] != r["p"]:
                raise ValueError("Conflicting exact frozen probability")
            if old["outcome"] == "pending" and r["outcome"] != "pending":
                # Evidence may arrive later; pregame projection metadata never changes.
                values[k] = {**old, **{f: r.get(f) for f in ("outcome", "actual", "source", "source_game_id")}}
    return values


def box_index(cache):
    if cache.get("version") != 1:
        raise ValueError("Not a verified NBA final box cache")
    found = defaultdict(set)
    for w in cache["rows"]:
        if (w.get("source") not in {"NBA_CDN_FINAL", "ESPN_FINAL"}
                or w.get("final_confirmed") is not True or w.get("dnp_final_verified")):
            continue
        pid = str(w.get("nba_person_id") or "")
        minutes = number(w.get("MIN"))
        stats = tuple(number(w.get(k)) for k in ("PTS", "REB", "AST", "PRA"))
        ident = (w.get("source"), str(w.get("source_game_id") or ""), pid, w.get("team"), w.get("opponent"), w.get("date"))
        if (all(ident) and minutes is not None and 0 < minutes <= 60
                and all(v is not None and 0 <= v <= 250 for v in stats)
                and abs(sum(stats[:3]) - stats[3]) < .01):
            found[ident].add((minutes, *stats))
    return found


def classify(row, boxes):
    """Descriptive same-rate substitution, not a causal estimate."""
    ident = (row["source"], row["source_game_id"], row["key"][1], row["team"], row["opponent"], row["day"])
    box = boxes.get(ident, set())
    diagnosis = {"actual_minutes": None, "frozen_minutes": None}
    if len(box) != 1:
        return {**diagnosis, "classification": "FINAL_MINUTES_CONFLICT" if box else "EXACT_FINAL_MINUTES_MISSING"}
    actual_min, *stats = next(iter(box))
    if dict(zip(("PTS", "REB", "AST", "PRA"), stats))[row["market"]] != row["actual"]:
        return {**diagnosis, "classification": "FINAL_STAT_DISAGREES_WITH_GRADE"}
    diagnosis["actual_minutes"] = actual_min
    evidence = row.get("minutes_diagnostic") or {}
    pred_min = number(evidence.get("expected_minutes"))
    observed = timestamp(evidence.get("observed_at"))
    # Accept only explicit minutes documented as belonging to this same forecast.
    # A later reconstruction or another algorithm's estimated minutes is not evidence.
    if (evidence.get("schema") != "SAME_FROZEN_FORECAST_MINUTES_V1"
            or evidence.get("projection_method") != row["version"]
            or timestamp(evidence.get("forecast_captured_at")) != row["capture"]
            or observed is None or observed > row["capture"]
            or pred_min is None or not 0 < pred_min <= 60
            or row["projection"] is None or row["projection"] < 0):
        return {**diagnosis, "classification": "NO_PROVEN_FROZEN_MINUTES"}
    diagnosis["frozen_minutes"] = pred_min
    adjusted = row["projection"] * actual_min / pred_min
    actual, line, side = row["actual"], row["key"][3], row["key"][4]
    supportive_line = lambda value: value > line if side == "MORE" else value < line
    # Use an exact side crossing and absolute error, not a posthoc threshold fit.
    if abs(actual_min - pred_min) < 4:
        label = "WITHIN_FOUR_MINUTES_CAUSE_UNKNOWN"
    elif (supportive_line(row["projection"]) and not supportive_line(adjusted)
          and abs(adjusted - actual) < abs(row["projection"] - actual)):
        label = "MINUTES_SENSITIVE_COUNTERFACTUAL"
    else:
        label = "MINUTES_ONLY_DOES_NOT_EXPLAIN_SIDE"
    return {**diagnosis, "classification": label, "same_rate_at_actual_minutes": round(adjusted, 3)}


def count_outcomes(rows):
    c = Counter(r["outcome"] for r in rows)
    decisions = c["win"] + c["loss"]
    return {"picks": len(rows), "wins": c["win"], "losses": c["loss"], "pushes": c["push"],
            "voids": c["void"], "pending": c["pending"], "decisions": decisions,
            "hit_rate": c["win"] / decisions if decisions else None}


def policy(left, right, percent):
    """Equal kept count per exact game/market; rank with point-in-time values only."""
    games = defaultdict(list)
    common = {k for k in left.keys() & right.keys() if left[k]["p"] is not None and right[k]["p"] is not None}
    for k in common:
        a, b = left[k], right[k]
        if (a["day"], a["game"], a["team"], a["outcome"], a["actual"]) != (
                b["day"], b["game"], b["team"], b["outcome"], b["actual"]):
            raise ValueError("Paired models disagree on exact game or final")
        games[a["day"], a["game"]].append(k)

    kept = [[], []]
    dated = defaultdict(lambda: [[], [], []])
    for (day, _), keys in sorted(games.items()):
        size = len(keys) * percent // 100
        dated[day][2].extend(left[k] for k in keys)
        for i, versions in enumerate((left, right)):
            ranks = sorted(keys, key=lambda k: (-versions[k]["p"], k))
            selected = [versions[k] for k in ranks[:size]]
            kept[i].extend(selected)
            dated[day][i].extend(selected)

    coverage = len(kept[0]) / len(common) if common else None
    selected_sets = [{r["key"] for r in group} for group in kept]
    # Use per-game win yield on the same full resolved denominator. Passed
    # decisions count as zero wins, and never turn into recorded losses.
    deltas = []
    for k in sorted(common):
        r = left[k]
        if r["outcome"] in {"win", "loss"}:
            deltas.append((r, int(r["outcome"] == "win" and k in selected_sets[1])
                              - int(r["outcome"] == "win" and k in selected_sets[0])))
    return {"target_pct": percent, "exact_common_rankable": len(common),
            "exact_union": len(left.keys() | right.keys()), "baseline_rankable": sum(r["p"] is not None for r in left.values()),
            "challenger_rankable": sum(r["p"] is not None for r in right.values()),
            "actual_common_coverage": coverage, "retained_overlap": len(selected_sets[0] & selected_sets[1]),
            "original_common": count_outcomes([left[k] for k in common]),
            "baseline_retained": count_outcomes(kept[0]), "challenger_retained": count_outcomes(kept[1]),
            "challenger_minus_baseline_wins_per_common_decision": cluster(deltas),
            "walk_forward": [
                {"test_date": d, "baseline": count_outcomes(a), "challenger": count_outcomes(b),
                 "eligible": count_outcomes(e)} for d, (a, b, e) in sorted(dated.items())
            ]}


def audit(ledger, shadow, cache):
    excluded = Counter()
    rows = []
    if ledger.get("status") != "FROZEN_NEW_AI_ALL_MARKET":
        raise ValueError("Not a frozen NBA standard-line ledger")
    for r in ledger["records"]:
        # Attach companion fields only to their own normalized valid freeze.
        # An alternate/post-tip row with the same key cannot contaminate that row.
        for row in normalize_nba({"status": ledger["status"], "records": [r]}, excluded):
            rows.append({**row, "source": r.get("final_source"), "source_game_id": str(r.get("source_game_id") or ""),
                         "opponent": r.get("opponent"), "projection": number(r.get("projection")),
                         "minutes_diagnostic": r.get("minutes_diagnostic"), "player": r.get("player")})
    base = dedup([r for r in rows if r["version"] == NBA_BASELINE])
    challengers = defaultdict(list)
    for r in normalize_nba_shadow(shadow, list(base.values()), excluded):
        challengers[r["market"], r["version"]].append(r)
    boxes = box_index(cache)
    markets = {}
    for market in sorted({r["market"] for r in base.values()}):
        original = {k: r for k, r in base.items() if r["market"] == market}
        hc = [r for r in original.values() if r["p"] is not None and r["p"] >= HIGH_CONFIDENCE]
        misses = []
        for r in hc:
            if r["outcome"] != "loss":
                continue
            item = classify(r, boxes)
            _, pid, _, line, direction = r["key"]
            misses.append({**item, "date": r["day"], "source_game_id": r["source_game_id"],
                           "player_id": pid, "team": r["team"], "opponent": r["opponent"],
                           "player": r["player"], "line": line, "direction": direction,
                           "unconditional_win_estimate": r["p"], "projection": r["projection"],
                           "actual": r["actual"], "captured_at": r["capture"].isoformat()})
        markets[market] = {
            "calibration": summarize(list(original.values())),
            "high_confidence": count_outcomes(hc),
            "miss_diagnostics": dict(Counter(r["classification"] for r in misses)),
            "misses": misses,
            "equal_coverage": {version: [policy(original, dedup(values), p) for p in COVERAGE_PCT]
                               for (m, version), values in sorted(challengers.items()) if m == market}}
    return {"schema": "NBA_FROZEN_MISS_AUDIT_V1", "high_confidence_floor": HIGH_CONFIDENCE,
            "exclusions": dict(excluded), "markets": markets, "research_only": True,
            "attribution": "Verified minutes-sensitive counterfactual is descriptive; missed shots, role changes, injuries and shooting variance are not inferred.",
            "policy": "Archive replay, not prospective improvement. Within each game and market, rank the same original sides by pregame unconditional probability before grading, keep the same number for both. Floor can be below target in sparse games."}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("."))
    args = p.parse_args(argv)
    paths = ("docs/lagged_matchup_all_market_ledger.json", "docs/matchup_shadow_archive.json",
             "docs/verified_final_player_cache.json")
    data = [(args.root / path).read_bytes() for path in paths]
    report = audit(*(json.loads(x) for x in data))
    report["source_sha256"] = {k: hashlib.sha256(v).hexdigest() for k, v in zip(paths, data)}
    print(json.dumps(report, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
