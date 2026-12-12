"""Research-only NBA rotation scenario veto. No publishing or provider calls."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import unicodedata

from iphone_bot.nba_joint_opportunity import LANES, MARKETS, MODEL, played_pairs
from iphone_bot.workload_ablation import ET, stamp

CONFIRMED = "if_player_plays_confirmed_out_context"
UNCERTAIN = "if_relevant_questionable_or_doubtful_teammates_sit"
VERSION = "NBA_ROTATION_VETO_V1"
THIN = .25  # existing backup comparison policy, not tuned on outcomes
ROUND_GUARD = .0011  # scenarios store three decimals; PRA sums rounded components


def nonnegative(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def normalized(value):
    if not isinstance(value, str):
        return ""
    # Accent and punctuation differences only. Do not drop suffixes or guess aliases.
    name = unicodedata.normalize("NFKD", value.casefold())
    return re.sub(r"[^a-z0-9]", "", name)


def key(candidate):
    return (str(candidate.get("event_id") or ""), str(candidate.get("player_id") or ""),
            candidate.get("team"), stamp(candidate.get("start")))


def get_lanes(candidate, label):
    lanes = (candidate.get(label) or {}).get("lanes") or {}
    if set(lanes) != set(LANES):
        raise ValueError("missing rotation lanes")
    values = []
    for lane in LANES:
        row = lanes[lane]
        if not all(nonnegative(row.get(m)) for m in (*MARKETS, "minutes")):
            raise ValueError("invalid rotation lane")
        if (row["minutes"] > 48 or
                abs(row["PRA"] - sum(row[m] for m in MARKETS[:3])) > ROUND_GUARD):
            raise ValueError("incoherent PRA or minutes scenario")
        values.append(row)
    if any([r[m] for r in values] != sorted(r[m] for r in values)
           for m in (*MARKETS, "minutes")):
        raise ValueError("disordered rotation lanes")
    return values


def decision(projection, line, candidate, market, *, anchor=False):
    """Either preserve the original side or veto it; never swap sides."""
    if market not in MARKETS or not nonnegative(projection) or not nonnegative(line):
        raise ValueError("invalid comparison")
    baseline = ("MORE" if projection > line else "LESS") if abs(projection - line) > THIN else "PASS"
    confirmed = get_lanes(candidate, CONFIRMED)
    alternative = get_lanes(candidate, UNCERTAIN) if UNCERTAIN in candidate else None
    groups = [confirmed] + ([alternative] if alternative else [])
    # The attribution control holds the displayed forecast fixed, adding only
    # each frozen scenario's deviation from the confirmed-context center.
    # PRA deviations come from coherent component sums; the original displayed
    # standalone PRA center is not silently replaced by their sum.
    offset = projection - confirmed[1][market] if anchor else 0
    grid = [[max(0, row[market] + offset) for row in group] for group in groups]
    sides = {1 if value > line + ROUND_GUARD else -1 if value < line - ROUND_GUARD else 0
             for group in grid for value in group}
    centers = [group[1] for group in grid]
    teammate_center_crosses = len(centers) == 2 and (min(centers) <= line <= max(centers)) and centers[0] != centers[1]
    reason = "retained"
    if baseline == "PASS":
        reason = "already_thin"
    elif teammate_center_crosses:
        reason = "teammate_status_flips_typical_projection"
    elif len(sides) > 1 or 0 in sides:
        reason = "rotation_range_touches_or_crosses_line"
    elif (baseline == "MORE" and sides == {-1}) or (baseline == "LESS" and sides == {1}):
        reason = "rotation_range_disagrees_with_original_side"
    return {
        "baseline_decision": baseline, "rotation_decision": baseline if reason == "retained" else "PASS",
        "reason": reason, "rotation_contexts": len(groups),
        "range": [min(v for g in grid for v in g), max(v for g in grid for v in g)],
    }


def freeze(scenario, backup, crosswalk, as_of):
    """Read only an exact, pretip verified backup sample. Never infer a full board."""
    t, publish = stamp(scenario.get("captured_at")), stamp(backup.get("publishedAt"))
    if (scenario.get("model") != MODEL or scenario.get("line_backed") is not False
            or backup.get("status") != "VERIFIED_BACKUP_COMPARISONS"
            or not t or not publish or not as_of or not max(t, publish) <= as_of
            or backup.get("date") != as_of.astimezone(ET).date().isoformat()):
        raise ValueError("unaligned pregame inputs")
    events = defaultdict(set)
    candidates = {}
    for p in scenario["candidates"]:
        k = key(p)
        if (k in candidates or not all(k) or not t < k[-1] or p.get("conditional_on_playing") is not True
                or p.get("player_status") == "OUT"):
            raise ValueError("ambiguous or non-pregame scenario")
        candidates[k] = p
        events[(k[0], k[2], k[-1])].add((p["game"], p["opponent"]))
    names = defaultdict(set)
    crosswalk_time = stamp(crosswalk.get("generated_at"))
    for p in crosswalk["predictions"]:
        start = stamp(p.get("start"))
        captured = stamp(p["captured_at"]) if "captured_at" in p else crosswalk_time
        identity = str(p.get("player_id") or "")
        spelling = normalized(p.get("player"))
        if (start and captured and captured <= t < start and spelling and identity.isdecimal()
                and p.get("is_pregame_prediction") is True):
            names[(p.get("game"), p.get("team"), start, spelling)].add(identity)

    counters = Counter()
    input_counts = Counter()
    rows, seen, joined = [], set(), set()
    for raw in backup["rows"]:
        tip, observed = stamp(raw.get("start")), stamp(raw.get("observed"))
        team, home, away = raw.get("team"), raw.get("home"), raw.get("away")
        gid, market = str(raw.get("gameId") or ""), raw.get("stat")
        spelling = normalized(raw.get("player"))
        ident = (gid, team, tip, spelling, market)
        if ident in seen:
            raise ValueError("ambiguous duplicate quote")
        seen.add(ident)
        if market in MARKETS:
            input_counts[market] += 1
        if (market not in MARKETS or not spelling or not tip or not observed or
                not observed <= publish <= as_of < tip or as_of - observed > timedelta(minutes=90)
                or tip.astimezone(ET).date().isoformat() != backup["date"]
                or not home or not away or home == away or team not in (home, away)
                or not nonnegative(raw.get("line")) or not nonnegative(raw.get("projection"))):
            counters["invalid_or_stale_quote"] += 1
            continue
        scope = events[gid, team, tip]
        other = home if team == away else away
        if len(scope) != 1 or next(iter(scope))[1] != other:
            counters["event_mismatch"] += 1
            continue
        game = next(iter(scope))[0]
        ids = names[game, team, tip, spelling]
        if len(ids) != 1:
            counters["no_unique_canonical_player"] += 1
            continue
        pid = next(iter(ids))
        p = candidates.get((gid, pid, team, tip))
        if not p:
            counters["no_matching_scenario"] += 1
            continue
        if (gid, pid, team, tip, market) in joined:
            raise ValueError("canonical player maps to duplicate quote")
        joined.add((gid, pid, team, tip, market))
        research_baseline = p["baseline"].get(market)
        if not nonnegative(research_baseline):
            raise ValueError("missing original research baseline")
        row = {"event_id": gid, "player_id": pid, "team": team, "start": tip.isoformat(),
               "stat": market, "line": raw["line"], "observed": observed.isoformat(),
               "backup_projection": raw["projection"], "research_baseline": research_baseline,
               "same_baseline": raw["projection"] == research_baseline}
        unanchored = decision(raw["projection"], raw["line"], p, market)
        anchored = decision(raw["projection"], raw["line"], p, market, anchor=True)
        rows.append({**row, **anchored, "raw_rotation_diagnostic": unanchored})
    per_market = {m: {"input": input_counts[m], "matched": 0, "already_pass": 0,
                      "added_pass": 0, "retained": 0} for m in MARKETS}
    why = Counter()
    for row in rows:
        v = per_market[row["stat"]]
        v["matched"] += 1
        reason = row["reason"]
        why[reason] += 1
        v[("already_pass" if reason == "already_thin" else
           "retained" if reason == "retained" else "added_pass")] += 1
    def counts_for(bag):
        b = Counter(retained=0, already_thin=0, added_pass=0)
        for outcome in bag:
            reason = outcome["reason"]
            b[reason if reason in {"retained", "already_thin"} else "added_pass"] += 1
        return dict(b)
    sensitivity = {
        "backup_and_research_baseline_different": sum(not r["same_baseline"] for r in rows),
        "anchored_equal_baseline_only": counts_for(r for r in rows if r["same_baseline"]),
        "unanchored_equal_baseline_only": counts_for(
            r["raw_rotation_diagnostic"] for r in rows if r["same_baseline"]),
        "unanchored_all_matched": counts_for(r["raw_rotation_diagnostic"] for r in rows),
    }
    return {"policy": VERSION, "scope": "VERIFIED_BACKUP_SAMPLE_DIAGNOSTIC_ONLY",
            "as_of": as_of.isoformat(), "scenario_at": t.isoformat(), "promotion_eligible": False,
            "sample_input_rows": len(backup["rows"]), "matched_rows": len(rows),
            "unmatched_reasons": dict(counters), "reasons": dict(why),
            "market_coverage": per_market, "sensitivity": sensitivity, "rows": rows}


def settle(frozen, verified):
    """Compare settled baseline decisions on retained/vetoed sets; no DNP zero."""
    if frozen.get("policy") != VERSION or frozen.get("promotion_eligible") is not False:
        raise ValueError("not an original diagnostic freeze")
    counts = {m: {b: Counter() for b in ("baseline", "retained", "vetoed")} for m in MARKETS}
    seen = set()
    for row in frozen["rows"]:
        k = key(row)
        m = row["stat"]
        if (k, m) in seen or not all(k) or m not in MARKETS:
            raise ValueError("duplicate or invalid frozen comparison")
        seen.add((k, m))
        base, alt = row["baseline_decision"], row["rotation_decision"]
        if base == "PASS" and alt == "PASS":
            continue
        if base not in {"MORE", "LESS"} or alt not in {base, "PASS"} or not nonnegative(row["line"]):
            raise ValueError("invalid frozen decision")
        value = (verified.get(k) or {}).get(m)
        line = row["line"]
        result = ("pending_or_not_played" if not nonnegative(value) else
                  "push" if value == line else
                  "win" if (value > line) == (base == "MORE") else "loss")
        counts[m]["baseline"][result] += 1
        counts[m]["vetoed" if alt == "PASS" else "retained"][result] += 1
    return {"scope": frozen["scope"], "promotion_eligible": False,
            "markets": {m: {arm: {**results, "n": sum(results.values()),
                                  "hit_rate": (results["win"]/(results["win"]+results["loss"])
                                               if results["win"]+results["loss"] else None)}
                            for arm, results in arms.items()} for m, arms in counts.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    lock = sub.add_parser("freeze")
    for arg in ("scenario", "backup", "crosswalk", "output"):
        lock.add_argument(arg, type=Path)
    replay = sub.add_parser("settle")
    for arg in ("frozen", "scenario", "schedule", "cache", "results"):
        replay.add_argument(arg, type=Path)
    args = parser.parse_args()
    read = lambda p: json.loads(p.read_bytes())
    if args.action == "freeze":
        from datetime import datetime, timezone
        # UTC wall clock only; do not backdate a delayed run for eligibility.
        paths = {name: getattr(args, name) for name in ("scenario", "backup", "crosswalk")}
        blobs = {name: p.read_bytes() for name, p in paths.items()}
        out = freeze(*(json.loads(blobs[k]) for k in paths), datetime.now(timezone.utc))
        out["input_sha256"] = {k: sha256(b).hexdigest() for k, b in blobs.items()}
        with args.output.open("x") as f:
            json.dump(out, f, indent=2)
            f.write("\n")
        print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=2))
    else:
        frozen = read(args.frozen)
        if frozen.get("input_sha256", {}).get("scenario") != sha256(args.scenario.read_bytes()).hexdigest():
            raise ValueError("scenario does not match original diagnostic freeze")
        schedule = read(args.schedule)
        results = read(args.results)
        actual = {key(p): facts for p, facts in played_pairs(
            read(args.scenario), schedule["games"], read(args.cache)["rows"], results["records"]
        ) if facts is not None}
        print(json.dumps(settle(frozen, actual), indent=2))


if __name__ == "__main__":
    main()
