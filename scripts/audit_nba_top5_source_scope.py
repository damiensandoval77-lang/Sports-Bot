"""Inventory strict pre-slate NBA confidence archives by immutable model."""
import argparse
import csv
import hashlib
import io
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from audit_frozen_standard_cluster_calibration import (
    NBA_BASELINE, NY, normalize_nba_shadow, number, timestamp,
)
from audit_nba_frozen_misses import count_outcomes, dedup
from audit_nba_frozen_top5 import (
    SIZE, chosen_rows, earliest_market, fixture_index, git, numeric_rows, summarize_selection,
)
from audit_nfl_prospective_calibration import observation

PIN = "e88b398ed0ab2b280d8b78a94beaa843e66db6c8"
CORRECTION = "NBA_POOLED_LOGIT_CONFIDENCE_V1"
INELIGIBLE = {
    "ai_forecast_actual_ledger.json": ("records", "final evidence only; no versioned selected-side probability/line guarantee"),
    "ai_no_line_pregame_archive.json": ("predictions", "genuine model-only forecast without quote/probability"),
    "ai_pregame_archive.json": ("comparisons", "mixed-book quote archive, not exact verified native standard"),
    "assist_v2_shadow_ledger.json": ("records", "mixed-book lines, not exact verified native standard"),
    "frozen_baseline_pregame_line_ledger.json": ("records", "exact lines but no versioned selected-side probability"),
    "lagged_matchup_points_ledger.json": ("records", "points projections lack versioned selected-side probability"),
    "paper_pick_ledger.json": ("records", "mixed-book lines and model scope, not exact verified native standard"),
    "pra_coherence_shadow.json": ("records", "component projection research, no official probability"),
    "prizepicks_pregame_line_archive.json": ("quotes", "provider quotes only, no frozen model confidence"),
    "prizepicks_research_ledger.json": ("records", "mixed quote tier and no compatible confidence"),
    "short_history_prospective_archive.json": ("records", "research-only short-history outputs lack compatible confidence"),
    "standard_quote_ai_research_archive.json": ("records", "exact native paired lines but no compatible confidence; projection gap is separate"),
}


def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def strict_pool(ledger, schedule):
    fixes = fixture_index(schedule)
    cutoffs = {d: min(g[0] for g in f.values()) for d, f in fixes.items()}
    excluded = Counter()
    rows = numeric_rows(ledger, fixes, excluded)
    if excluded:
        # Preserve all failures separately even if valid candidates remain.
        strict_failures = dict(excluded)
    else:
        strict_failures = {}
    pool = {r["key"]: r for r in earliest_market([r for r in rows if r["capture"] < cutoffs[r["day"]]])}
    days = sorted({r["day"] for r in rows})
    return pool, days, cutoffs, strict_failures


def shadow_candidates(doc, pool, cutoffs):
    excluded = Counter()
    before_tip = []
    for r in doc["forecasts"]:
        start, archived = timestamp(r.get("start")), timestamp(r.get("research_snapshot_captured_at"))
        d = start.astimezone(NY).date().isoformat() if start else None
        if not start or not archived or d not in cutoffs:
            excluded["missing_receipt_or_scheduled_slate"] += 1
        elif archived >= cutoffs[d]:
            excluded["after_first_league_tip"] += 1
        else:
            before_tip.append(r)
    versions = defaultdict(list)
    for r in normalize_nba_shadow({**doc, "forecasts": before_tip}, list(pool.values()), excluded):
        if r["p"] is None:
            excluded["invalid_selected_probability"] += 1
        else:
            versions[r["version"]].append(r)
    pools = {m: dedup(xs) for m, xs in sorted(versions.items())}
    repeated = sum(len(v) for v in versions.values()) - sum(len(v) for v in pools.values())
    if repeated:
        excluded["repeated_receipts_for_same_model_and_exact_pick"] += repeated
    return pools, dict(excluded)


def corrections(doc, spec_blob, ledger, pool, cutoffs):
    if doc.get("status") != "FROZEN_PRETIP_NBA_CONFIDENCE_CORRECTIONS" or doc.get("model") != CORRECTION:
        raise ValueError("Unsupported confidence receipt archive")
    s = json.loads(spec_blob)
    if s.get("model") != CORRECTION or s.get("base_method") != NBA_BASELINE or s.get("preserve_original_direction") is not True:
        raise ValueError("Unsupported correction spec")
    spec_hash = hashlib.sha256(spec_blob).hexdigest()
    excluded = Counter()
    versions = defaultdict(list)
    originals = {}
    for raw in ledger["records"]:
        stamps = tuple(timestamp(raw.get(k)) for k in ("start", "captured_at", "market_updated"))
        source = (*stamps, str(raw.get("player_id") or ""), raw.get("team"), raw.get("opponent"),
                  raw.get("stat"), number(raw.get("line")))
        old = originals.setdefault(source, raw)
        if old != raw:
            raise ValueError("Conflicting exact correction source records")
    for r in doc["records"]:
        start, capture, quote, applied = map(timestamp, (r.get("start"), r.get("source_captured_at"),
                                                         r.get("source_market_updated"), r.get("applied_at")))
        if not all((start, capture, quote, applied)) or not quote <= capture <= applied < start:
            excluded["missing_or_late_receipt"] += 1
            continue
        day = start.astimezone(NY).date().isoformat()
        if day not in cutoffs or applied >= cutoffs[day]:
            excluded["after_first_league_tip"] += 1
            continue
        pid, team, opp, stat, line = str(r.get("player_id") or ""), r.get("team"), r.get("opponent"), r.get("stat"), number(r.get("line"))
        source = originals.get((start, capture, quote, pid, team, opp, stat, line))
        if source is None:
            excluded["no_exact_original_source"] += 1
            continue
        side = r.get("original_side")
        key = ((start.isoformat(), tuple(sorted((team, opp)))), pid, stat, line, side)
        base = pool.get(key)
        if not base or base["capture"] != capture or base["quote"] != quote or base["team"] != team:
            excluded["not_same_earliest_frozen_line_and_side"] += 1
            continue
        chance = source["estimated_hit_chance"]
        source_hash = digest(chance)
        receipt_input = [CORRECTION, spec_hash, *(str(source[k]) for k in ("player_id", "team", "opponent", "game", "start", "stat", "line", "captured_at")), source_hash]
        if (r.get("model") != CORRECTION or r.get("calibration_spec_sha256") != spec_hash
                or r.get("source_estimate_sha256") != source_hash or chance != r.get("raw_estimated_hit_chance")
                or r.get("receipt_key") != digest(receipt_input) or r.get("game") != source["game"]
                or number(r.get("raw_original_side_probability")) != base["p"]
                or r.get("source_method") != NBA_BASELINE or chance.get("draws") != s.get("base_draws")
                or r.get("original_direction_preserved") is not True
                or r.get("historical_forecast_modified") is not False or r.get("grade_modified") is not False
                or line % 1 != .5 or chance.get("modeled_push_probability") != 0):
            excluded["unverified_immutable_receipt"] += 1
            continue
        raw_p = max(1e-5, min(1-1e-5, chance["modeled_more_probability"]))
        revised_more = 1 / (1 + math.exp(-(s["intercept"] + s["slope"] * math.log(raw_p / (1 - raw_p)))))
        revised = revised_more if side == "MORE" else 1 - revised_more
        triple = (r.get("probability_more"), r.get("probability_less"), r.get("corrected_original_side_probability"))
        if (r.get("probability_push") != 0 or any(number(v) is None or abs(float(v) - expected) > 1e-10
                for v, expected in zip(triple, (revised_more, 1 - revised_more, revised)))):
            excluded["correction_probability_does_not_match_spec"] += 1
            continue
        model = f"{CORRECTION}/{spec_hash}"
        versions[model].append({**base, "p": revised, "capture": applied, "version": model})
    return {m: dedup(xs) for m, xs in versions.items()}, dict(excluded)


def rank_partitions(base, shadow, days):
    by_date = {}
    score = lambda r: r["p"]
    arms = defaultdict(list)
    for d in days:
        matches = [k for k, r in base.items() if r["day"] == d and k in shadow]
        raw = [base[k] for k in matches]
        alt = [shadow[k] for k in matches]
        cap = min(SIZE, len({r["key"][1] for r in raw}))
        day_arms = {
            "original_matched_top5": chosen_rows(raw, score, cap=cap),
            "original_matched_top5_one_per_player": chosen_rows(raw, score, cap=cap, unique=True),
            "version_top5": chosen_rows(alt, score, cap=cap),
            "version_top5_one_per_player": chosen_rows(alt, score, cap=cap, unique=True),
            "all_matched": alt,
            "version_one_per_player_uncapped": chosen_rows(alt, score, cap=len(alt), unique=True),
            "original_matched_one_per_player_uncapped": chosen_rows(raw, score, cap=len(raw), unique=True),
        }
        for arm, vals in day_arms.items():
            arms[arm].extend(vals)
        by_date[d] = {"exact_common": len(matches), "equal_card_cap": cap,
                      "arms": {a: count_outcomes(v) for a, v in day_arms.items()}}
    result = {a: (summarize_selection(v, len(days) * SIZE) if "top5" in a else count_outcomes(v))
              for a, v in arms.items()}
    return {"dates": by_date, "arms": result,
            "paired_rows": len(shadow), "paired_populated_dates": sum(bool(v["exact_common"]) for v in by_date.values())}


def nfl_inventory(documents, schedule):
    """Inventory only; using a settlement-required validator to rank would bias selection."""
    games = {g["game_id"]: g for g in schedule["games"]}
    first = {}
    for g in games.values():
        t = timestamp(g["kickoff_utc"])
        if t:
            d = t.astimezone(NY).date().isoformat()
            first[d] = min(first.get(d, t), t)
    partitions = Counter()
    observations = {}
    for label, rows in documents.items():
        counts, excluded = Counter(), Counter()
        for r in rows:
            counts["all"] += 1
            if r.get("odds_type") != "standard":
                counts["nonstandard"] += 1
                continue
            counts["standard"] += 1
            e, issue = observation(r, games)
            if issue:
                excluded[issue] += 1
                continue
            counts["probability_with_verified_grade"] += 1
            start = timestamp(games[e["game"]]["kickoff_utc"])
            day = start.astimezone(NY).date().isoformat()
            if timestamp(e["capture"]) >= first[day]:
                counts["after_first_kickoff"] += 1
                continue
            counts["pre_first_kickoff_with_verified_grade"] += 1
            partitions[(day, e["model"], e["artifact"], e["evidence_cohort"])] += 1
        observations[label] = {"counts": dict(counts), "excluded_standard_rows": dict(excluded)}
    return {"file_counts": observations,
            "pre_first_kickoff_grade_conditioned_partitions": [
                {"date": d, "model": m, "artifact": h, "evidence_cohort": e, "rows": n}
                for (d, m, h, e), n in sorted(partitions.items())],
            "replay": "WITHHELD: settlement-required evidence validator excludes pending/void at selection; artifacts and evidence cohorts are distinct."}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--git-repo", type=Path, default=Path("."))
    args = p.parse_args(argv)
    source_hashes = {}
    def get(path):
        content = git(args.git_repo, "show", f"{PIN}:{path}")
        source_hashes[path] = hashlib.sha256(content).hexdigest()
        return content
    def js(path):
        return json.loads(get(path))
    def rows(path):
        return csv.DictReader(io.StringIO(get(path).decode("utf-8-sig")))
    native = js("docs/lagged_matchup_all_market_ledger.json")
    pool, days, cutoffs, failures = strict_pool(native, js("docs/nba_season_schedule_2026_27.json"))
    shadow = js("docs/matchup_shadow_archive.json")
    correction = js("docs/nba_confidence_calibration.json")
    s_p, s_excluded = shadow_candidates(shadow, pool, cutoffs)
    c_p, c_excluded = corrections(correction, get("iphone_bot/nba_confidence_calibration_spec.json"), native, pool, cutoffs)
    no = {}
    for name, (field, because) in INELIGIBLE.items():
        value = js("docs/" + name)
        a = value.get(field)
        if not isinstance(a, list):
            candidates = [x for x in value.values() if isinstance(x, list) and x and isinstance(x[0], dict)]
            if len(candidates) != 1:
                raise ValueError(f"Unrecognized source schema, refusing to invent counts: {name}")
            a = candidates[0]
        no[name] = {"rows": len(a), "reason": because}
    nfl = nfl_inventory({f: rows("docs/nfl/data/" + f) for f in ("pp_graded_2026.csv", "pp_grading_pending_2026.csv")},
                        js("docs/nfl/data/schedule_2026.json"))
    result = {
        "pinned_git_commit": PIN,
        "nba": {"native_raw_rows": len(native["records"]), "native_baseline_strict_pool": count_outcomes(list(pool.values())),
                "native_source_failures": failures,
                "native_first_tip_by_eastern_date": {d: cutoffs[d].isoformat() for d in days},
                "position_shadow_rows": len(shadow["forecasts"]), "position_shadow_not_used": s_excluded,
                "pooled_receipt_rows": len(correction["records"]), "pooled_receipts_not_used": c_excluded,
                "separate_versions": {m: rank_partitions(pool, v, days) for m, v in (s_p | c_p).items()},
                "archives_not_compatible": no},
        "nfl_inventory": nfl,
        "source_sha256": source_hashes,
        "research_only": True,
    }
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
