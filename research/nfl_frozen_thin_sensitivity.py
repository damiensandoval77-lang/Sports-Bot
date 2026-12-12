#!/usr/bin/env python3
"""Research-only NFL exact frozen thin-gap sensitivity. No provider calls."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from math import isfinite
from random import Random
import subprocess

PIN = "6c41a2a7dc381f9877c1d3dba31292bb5921eb8a"
EXPECTED = {
    "schedule_2026.json": "ce8017acce783f56fc457b01901e0fd68b3f40d36fdd3a93093b18ec1668042d",
    "pp_graded_2026.csv": "a077706c9560d25bcd886f6d420794d4a9cc4028f0fad75fc2de06321135b387",
    "pp_grading_pending_2026.csv": "7ca38453311510008a881bfdd20fea62255c85264360d9e7849b990df338d797",
}
POLICIES = {"fixed_quarter": lambda line: 0.25, "quarter_or_4pct": lambda line: max(0.25, 0.04 * abs(line))}
FIXED_THRESHOLD = "exclude abs(original_projection - line) <= threshold; preserve every remaining frozen side"


def load(repo, name):
    data = subprocess.check_output(["git", "-C", repo, "show", f"{PIN}:docs/nfl/data/{name}"])
    if sha256(data).hexdigest() != EXPECTED[name]:
        raise ValueError(f"Unexpected bytes for {name}")
    return data.decode()


def utc(s):
    v = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if v.utcoffset() is None:
        raise ValueError("Missing timezone")
    return v


def team(s):
    return {"LAR": "LA", "JAC": "JAX", "WFT": "WAS", "WSH": "WAS"}.get(s, s)


def decisions(repo):
    games = {r["game_id"]: r for r in json.loads(load(repo, "schedule_2026.json"))["games"]}
    seen = set()
    for name in ("pp_graded_2026.csv", "pp_grading_pending_2026.csv"):
        for r in csv.DictReader(io.StringIO(load(repo, name))):
            if r["odds_type"] != "standard":
                continue
            game = games[r["game_id"]]
            week = int(game["week"])
            if week not in range(12, 15):
                continue
            line, proj = float(r["line"]), float(r["proj"])
            side = r["pick"]
            identity = (r["game_id"], r["player_id"], r["target"])
            if (identity in seen or game["status"] != "final" or game["home_score"] is None
                    or game["away_score"] is None or utc(r["captured_at"]) >= utc(game["kickoff_utc"])
                    or {team(r["team"]), team(r["opponent"])} != {team(game["home"]), team(game["away"])}
                    or side not in ("More", "Less") or not r["player_id"] or not r["target"]
                    or not isfinite(line) or not isfinite(proj)):
                raise ValueError(f"Invalid or duplicate frozen row: {identity}")
            seen.add(identity)
            if r["grade_status"] != "graded":
                status = "void" if r["grade_status"] == "void_verified_inactive" else "pending"
            else:
                actual = float(r["actual"])
                if not isfinite(actual):
                    raise ValueError(f"Invalid graded actual: {identity}")
                result = "More" if actual > line else "Less" if actual < line else "Push"
                status = "push" if result == "Push" else "win" if result == side else "loss"
                if r["won"] != {"push": "", "win": "1", "loss": "0"}[status]:
                    raise ValueError(f"Inconsistent grade: {identity}")
            yield week, r["game_id"], r["target"], status, line, abs(proj - line)


def rate(wins, n):
    return wins/n if n else None


def paired_ci(games):
    if len(games) < 7:
        return None
    weeks = defaultdict(list)
    for (week, _), counts in games.items():
        weeks[week].append(counts)
    rng = Random(20261212)
    changes = []
    for _ in range(5000):
        draws = [rng.choice(group) for group in weeks.values() for _ in group]
        b_win, b_n, c_win, c_n = map(sum, zip(*draws))
        if b_n and c_n:
            changes.append(c_win/c_n - b_win/b_n)
    if len(changes) != 5000:
        return None
    changes.sort()
    return [changes[125], changes[4874]]


def compare(rows, rule):
    clusters = defaultdict(lambda: [0,0,0,0])
    ledger, removed = Counter(), Counter()
    kept_games = set()
    for week, game, metric, status, line, gap in rows:
        ledger[status] += 1
        skip = gap <= rule(line)
        if skip:
            removed[status] += 1
        if status not in ("win", "loss"):
            continue
        win = status == "win"
        pair = clusters[week, game]
        pair[0] += win
        pair[1] += 1
        if not skip:
            pair[2] += win
            pair[3] += 1
            kept_games.add(game)
    bw, bn, cw, cn = map(sum, zip(*clusters.values())) if clusters else (0,0,0,0)
    return dict(total=dict(ledger), passed=dict(removed), baseline_games=len(clusters), retained_games=len(kept_games),
                baseline_wins=bw, baseline_decisions=bn, kept_wins=cw, kept_decisions=cn,
                baseline_hit_rate=rate(bw,bn), retained_hit_rate=rate(cw,cn), coverage=rate(cn,bn),
                delta=rate(cw,cn)-rate(bw,bn) if bn and cn else None, paired_game_cluster_95_ci=paired_ci(clusters))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default=".")
    args = ap.parse_args()
    rows=list(decisions(args.repo))
    markets=sorted(set(row[2] for row in rows))
    print(json.dumps(dict(scope="RETROSPECTIVE_SENSITIVITY_ALREADY_USED_COHORT_NOT_PROMOTION_EVIDENCE", frozen_pin=PIN,
                          verified_file_hashes=EXPECTED, weeks=[12,13,14], policy=FIXED_THRESHOLD,
                          policies={k:{"overall":compare(rows,rule),
                                       "markets":{m:compare([r for r in rows if r[2]==m],rule) for m in markets}}
                                    for k,rule in POLICIES.items()}), indent=2))


if __name__ == "__main__":
    main()
