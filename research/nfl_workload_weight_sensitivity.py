#!/usr/bin/env python3
"""Research-only fixed 1/4 vs 1/2 workload sensitivity, offline on pinned local inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import nfl_workload_challenger as base

SOURCES = {
    "schedule_2026.json": "ce8017acce783f56fc457b01901e0fd68b3f40d36fdd3a93093b18ec1668042d",
    "players.csv": "6137cad6a341ab8e3ded983d313109bdd8207c5fa9d12d19a056264ce05a003d",
    "snap_counts_2026.csv": "f9bee6b28136ab0abc3751a4dfba1653bf4465d1e203b27a2f69e607270b8366",
    "stats_player_week_2026.csv": "b91264045fcea951040c1daf66a4a038961f319315d39cbcf1a4665fa9f94b20",
    "stats_team_week_2026.csv": "9800c32b00fd9e1691fe1610755a8e156f8dd25f34f1a4c9020355a191d68b19",
    "pp_graded_2026.csv": "a077706c9560d25bcd886f6d420794d4a9cc4028f0fad75fc2de06321135b387",
    "pp_grading_pending_2026.csv": "7ca38453311510008a881bfdd20fea62255c85264360d9e7849b990df338d797",
}
WEIGHTS = (0.25, 0.5)


def run(files):
    for name, expected in SOURCES.items():
        if sha256(files[name].read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected input SHA-256: {name}")
    games = {g["game_id"]: g for g in json.loads(files["schedule_2026.json"].read_text())["games"]}
    panel, volume, audit = base.make_panels(games, *(base.read_csv(files[n]) for n in
                                   ("players.csv", "snap_counts_2026.csv", "stats_player_week_2026.csv",
                                    "stats_team_week_2026.csv")))
    result = dict(scope="RESEARCH_ALREADY_USED_COHORT_SENSITIVITY_NOT_INDEPENDENT_HOLDOUT",
                  pinned_git_archive=base.SPORTS_BOT_PIN, verified_file_hashes=SOURCES,
                  ratio_clip=[base.FACTOR_MIN, base.FACTOR_MAX], source_join_audit=dict(audit),
                  status="DO_NOT_PROMOTE_WITHOUT_NEW_FORWARD_EVIDENCE", weights={})
    saved_weight = base.BLEND
    try:
        for weight in WEIGHTS:
            base.BLEND = weight
            rows, blocked = base.replay(files["pp_graded_2026.csv"], files["pp_grading_pending_2026.csv"],
                                        games, panel, volume)
            result["weights"][str(weight)] = {
                "weeks_9_to_11_context": base.split([r for r in rows if r["week"] <= 11]),
                "weeks_12_to_14_sensitivity": base.split([r for r in rows if r["week"] >= 12]),
            }
    finally:
        base.BLEND = saved_weight
    q, h = [result["weights"][str(w)]["weeks_12_to_14_sensitivity"] for w in WEIGHTS]
    invariants = ("rows", "decisions", "baseline_wins", "games", "pushes", "voids", "pending")
    for group in ("all", "supported", "eligible"):
        if any(q[group][metric] != h[group][metric] for metric in invariants):
            raise ValueError("Arms did not use identical paired cohort and coverage")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    data = parser.parse_args().data
    print(json.dumps(run({name: data/name for name in SOURCES}), indent=2))


if __name__ == "__main__":
    main()
