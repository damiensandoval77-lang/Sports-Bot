#!/usr/bin/env python3
"""Research-only opportunity input coverage. Reads local evidence, never calls providers."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

METRICS = {
    ("NBA", "potential_assists"): "AST",
    ("NBA", "rebound_chances"): "REB",
    ("NFL", "routes_run"): "REC/REC_YDS",
}
UNSUITABLE_ORIGINS = {"nba_public_stats", "fantasy_life_public", "nflverse_participation"}
MIN_PRIOR = 5


def timestamp(value):
    try:
        raw = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return raw if raw.utcoffset() is not None else None
    except (AttributeError, ValueError, OverflowError):
        return None


def identity(row):
    fields = ("sport", "event_id", "player_id", "team")
    if any(not isinstance(row.get(f), str) or not row[f].strip() for f in fields):
        raise ValueError("Expected exact canonical sport/event/player/team strings")
    return tuple(row[f] for f in fields)


def assess(targets, observations, complete_finals, authorized_sources):
    finals = {}
    for row in complete_finals:
        key = identity(row)
        when = timestamp(row.get("final_at"))
        if key in finals or not when:
            raise ValueError("Complete verified finals require unique identities and zoned final timestamps")
        finals[key] = when
    grouped = defaultdict(list)
    for row in observations:
        grouped[(*identity(row), row["metric"])].append(row)

    report = {
        metric: {"market": market, "candidates": 0, "usable_targets": 0,
                 "usable_prior_games": 0, "reasons": Counter()}
        for (_, metric), market in METRICS.items()
    }
    seen = set()
    for target in targets:
        sport, event, player, team = identity(target)
        cutoff = timestamp(target.get("capture_at"))
        start = timestamp(target.get("start"))
        if (sport, event, player, team) in seen or not cutoff or not start or cutoff >= start:
            raise ValueError("Targets require unique identities and a capture strictly before tip/kickoff")
        seen.add((sport, event, player, team))
        for league, metric in METRICS:
            if league != sport:
                continue
            stats = report[metric]
            stats["candidates"] += 1
            history = [(key, when) for key, when in finals.items()
                       if key[0] == sport and key[1] != event and key[2:] == (player, team) and when < cutoff]
            # Both challenger and proxy must later use these same most recent complete games.
            # Missing coverage does not cause a substitution of older source-favorable games.
            window = sorted(history, key=lambda item: (item[1], item[0]), reverse=True)[:MIN_PRIOR]
            if len(window) < MIN_PRIOR:
                stats["reasons"]["INSUFFICIENT_VERIFIED_SAME_TEAM_HISTORY"] += 1
            usable = 0
            for key, final_at in window:
                rows = grouped.get((*key, metric), [])
                eligible = {}
                rejections = Counter()
                for row in rows:
                    source_id = row.get("source_id")
                    source = authorized_sources.get(source_id, {})
                    when = timestamp(row.get("observed_at"))
                    record_hash = row.get("record_sha256")
                    if source_id in UNSUITABLE_ORIGINS or source.get("origin") in UNSUITABLE_ORIGINS:
                        rejections["RESTRICTED_OR_WRONG_SCOPE_SOURCE"] += 1
                    elif (not source.get("permission_reference") or metric not in source.get("metric_scopes", [])
                          or source.get("usage_review") != "PERMITTED_FOR_PROP_MODEL"
                          or source.get("data_class") != "TRUE_PER_PLAYER_GAME_COUNT"):
                        rejections["NO_APPROVED_EXACT_SOURCE"] += 1
                    elif not when or not final_at <= when < cutoff:
                        rejections["NO_POINT_IN_TIME_EVIDENCE"] += 1
                    elif (not isinstance(record_hash, str) or len(record_hash) != 64
                          or any(c not in "0123456789abcdef" for c in record_hash)
                          or type(row.get("count")) is not int or row["count"] < 0):
                        rejections["INVALID_COUNT_OR_EVIDENCE_HASH"] += 1
                    else:
                        marker = (source_id, when, record_hash)
                        if marker in eligible and eligible[marker] != row["count"]:
                            rejections["CONFLICTING_ELIGIBLE_COUNTS"] += 1
                        eligible[marker] = row["count"]
                stats["reasons"].update(rejections)
                if not eligible:
                    stats["reasons"]["NO_ELIGIBLE_HISTORY_ROW"] += 1
                elif len(set(eligible.values())) != 1 or rejections["CONFLICTING_ELIGIBLE_COUNTS"]:
                    stats["reasons"]["CONFLICTING_ELIGIBLE_COUNTS"] += 1
                else:
                    usable += 1
            stats["usable_prior_games"] += usable
            if usable == MIN_PRIOR:
                stats["usable_targets"] += 1
    return {"scope": "RESEARCH_COVERAGE_ONLY", "model_evaluated": False, "by_metric": report}


def audit_existing_nba(snapshot):
    if (snapshot.get("scope") != "NBA_JOINT_PRETIP_MODEL_ONLY_RESEARCH"
            or snapshot.get("line_backed") is not False):
        raise ValueError("Expected frozen joint model-only scope")
    rows = snapshot["candidates"]
    keys = {(r["event_id"], r["player_id"], r["team"]) for r in rows}
    if len(keys) != len(rows):
        raise ValueError("Duplicate model-only candidates")
    counts = {metric: dict(Counter(r.get(field, "MISSING_TAG") for r in rows))
              for metric, field in (("potential_assists", "assists_input"),
                                    ("rebound_chances", "rebounds_input"))}
    return {"scope": "EXISTING_SNAPSHOT_SOURCE_LABEL_INVENTORY",
            "line_backed": False, "model_evaluated": False,
            "candidate_player_games": len(rows), "slate_games": len({k[0] for k in keys}),
            "source_labels": counts,
            "approved_point_in_time_tracking_rows_supplied": 0}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    kind = cli.add_mutually_exclusive_group(required=True)
    kind.add_argument("--existing-nba", type=Path)
    kind.add_argument("--manifest", type=Path)
    args = cli.parse_args(argv)
    raw = (args.existing_nba or args.manifest).read_bytes()
    src = json.loads(raw)
    result = (audit_existing_nba(src) if args.existing_nba else
              assess(src["targets"], src["observations"], src["complete_finals"], src["authorized_sources"]))
    result["input_sha256"] = sha256(raw).hexdigest()
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
