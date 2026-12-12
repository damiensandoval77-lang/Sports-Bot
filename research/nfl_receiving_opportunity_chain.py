#!/usr/bin/env python3
"""Offline receiving-opportunity chain research on exact frozen standard lines."""
import argparse
from collections import defaultdict
import csv
from datetime import timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
from random import Random
from statistics import mean

import nfl_workload_challenger as pinned

HASHES = {
    "schedule_2026.json": "ce8017acce783f56fc457b01901e0fd68b3f40d36fdd3a93093b18ec1668042d",
    "players.csv": "6137cad6a341ab8e3ded983d313109bdd8207c5fa9d12d19a056264ce05a003d",
    "snap_counts_2026.csv": "f9bee6b28136ab0abc3751a4dfba1653bf4465d1e203b27a2f69e607270b8366",
    "stats_player_week_2026.csv": "b91264045fcea951040c1daf66a4a038961f319315d39cbcf1a4665fa9f94b20",
    "stats_team_week_2026.csv": "9800c32b00fd9e1691fe1610755a8e156f8dd25f34f1a4c9020355a191d68b19",
    "pp_graded_2026.csv": "a077706c9560d25bcd886f6d420794d4a9cc4028f0fad75fc2de06321135b387",
    "pp_grading_pending_2026.csv": "7ca38453311510008a881bfdd20fea62255c85264360d9e7849b990df338d797",
}
MARKETS = ("TGT", "REC", "REC_YDS")
STAGES = ("pass_volume", "target_share", "catch_rate", "yards_per_catch")
ARMS = {"long_chain": (), **{f"recent_{s}_only": (s,) for s in STAGES}, "recent_all": STAGES}
DRAW_COUNT = 1500


def records(file):
    with file.open() as f:
        return list(csv.DictReader(f))


def coverage_rows(games, registry, snaps, player_stats, team_stats):
    usage, _, _ = pinned.make_panels(games, registry, snaps, player_stats, team_stats)
    # The exact snap registry and possession/team validators in the original research remain reused.
    def eligible(r):
        g = games.get(r["game_id"], {})
        own, opp = map(pinned.team, (r["team"], r["opponent_team"]))
        return (g.get("status") == "final" and r["season_type"] == "REG" and r["season"] == "2026"
                and g.get("away_score") is not None and g.get("home_score") is not None
                and int(g["week"]) == int(r["week"])
                and own != opp and {own, opp} == {pinned.team(g["home"]), pinned.team(g["away"])})
    def whole(raw):
        v = pinned.fixed(raw)
        return int(v) if v is not None and v.is_integer() else None
    candidates = pinned.only_unique(((r["game_id"], pinned.team(r["team"])), whole(r["attempts"]))
                                    for r in team_stats if eligible(r))
    volumes = {}
    for (gid, t), attempts in candidates.items():
        teamset = {pinned.team(games[gid][s]) for s in ("home", "away")}
        if attempts is not None and 0 < attempts <= 100 and all(
            candidates.get((gid, club)) is not None and 0 < candidates[(gid, club)] <= 100 for club in teamset
        ):
            volumes[gid, t] = attempts
    opportunities = pinned.only_unique(((r["game_id"], pinned.team(r["team"]), r["player_id"]),
                                        tuple(whole(r[k]) for k in ("targets", "receptions", "receiving_yards")))
                                       for r in player_stats if eligible(r))
    team_panel = defaultdict(list)
    for (gid, t), attempts in volumes.items():
        team_panel[t].append((pinned.utc(games[gid]["kickoff_utc"]), gid, attempts))
    histories = defaultdict(list)
    for (club, who), history in usage.items():
        for kickoff, gid, n, _, _ in history:
            stats = opportunities.get((gid, club, who))
            a = volumes.get((gid, club))
            if (a is None or not stats or None in stats or not 0 <= stats[1] <= stats[0] <= min(a, n)
                    or (stats[1] == 0 and stats[2] != 0)):
                histories[club, who].append((kickoff, gid, None))
            else:
                histories[club, who].append((kickoff, gid, (a, *stats)))
    return histories, team_panel, volumes


def features(cap, event, team_games, player_games):
    border = cap - timedelta(hours=8)
    team = sorted((r for r in team_games if r[0] < border and r[1] != event), reverse=True)[:8]
    player = sorted((r for r in player_games if r[0] < border and r[1] != event), reverse=True)[:8]
    if len(team) < 4 or len(player) < 4:
        return None, "INSUFFICIENT_PRIOR_APPEARANCES"
    def scope(rows):
        used = [r[2] for r in rows if r[2] is not None]
        return used if len(used) / len(rows) >= .75 else None
    long, short = scope(player), scope(player[:3])
    if not long or not short:
        return None, "INCOMPLETE_MEASURED_OPPORTUNITIES"
    def rates(rr):
        return [sum(r[i] for r in rr) for i in range(4)]
    a,t,c,y = rates(long)
    ra,rt,rc,ry = rates(short)
    if not a or t < 3 or c < 2:
        return None, "INSUFFICIENT_TARGET_OR_CATCH_SUPPORT"
    a0 = [r[2] for r in team]
    ar = a0[:3]
    # Recent rates are partially pooled toward the player's own long rate. No same-game outcomes.
    # Offset constants fixed before evaluation and do not depend on current/future labels.
    anchor = dict(pass_volume=mean(a0), target_share=t/a, catch_rate=c/t, yards_per_catch=y/c)
    recent = dict(pass_volume=mean(ar), target_share=(rt+20*anchor["target_share"])/(ra+20),
                  catch_rate=(rc+8*anchor["catch_rate"])/(rt+8),
                  yards_per_catch=(ry+5*anchor["yards_per_catch"])/(rc+5))
    # Histograms are game summaries, NOT measured individual catch yard distribution.
    per_catch = [r[3]/r[2] for r in long if r[2] > 0]
    return (anchor, recent, a0, ar, per_catch), None


def expected(p):
    t = p["pass_volume"] * p["target_share"]
    c = t * p["catch_rate"]
    return {"TGT": t, "REC": c, "REC_YDS": c * p["yards_per_catch"]}


def simulated(p, attempts_history, yards_history, seed, count=DRAW_COUNT):
    """Correlated count draws; yards average spread is a coarse prior-game proxy."""
    rng = Random(seed)
    m = mean(attempts_history)
    ya = mean(yards_history)
    observations = []
    for _ in range(count):
        n_real = max(0., p["pass_volume"] + rng.choice(attempts_history) - m)
        n = math.floor(n_real)
        n += rng.random() < n_real - n
        t = sum(rng.random() < p["target_share"] for __ in range(n))
        c = sum(rng.random() < p["catch_rate"] for __ in range(t))
        per_catch = p["yards_per_catch"] + 0.5 * (rng.choice(yards_history) - ya)
        yreal = c * per_catch
        y = math.floor(yreal)
        y += rng.random() < yreal - y
        observations.append((t,c,y))
    return observations


def verify_ledger(files, games):
    # The existing validator reconciles every original price/side/result, including non-decisions.
    checked, _ = pinned.replay(files["pp_graded_2026.csv"], files["pp_grading_pending_2026.csv"], games, {}, {})
    by_market = [(r, v) for file in ("pp_graded_2026.csv","pp_grading_pending_2026.csv")
                 for r in records(files[file]) if r["odds_type"]=="standard"
                 and int(games[r["game_id"]]["week"]) in range(9, 15)
                 for v in (r["line"],)]
    if len(checked) != len(by_market):
        raise ValueError("Original ledger and replay length mismatch")
    for valid, (r, line) in zip(checked, by_market):
        if (valid["game"],valid["target"],valid["original"],valid["captured"]) != (
            r["game_id"],r["target"],r["pick"],pinned.utc(r["captured_at"]).isoformat()
        ):
            raise ValueError("Original ledger and replay ordering mismatch")
        if r["target"] in MARKETS:
            yield valid, r, float(line)


def run(files):
    for name, digest in HASHES.items():
        if sha256(files[name].read_bytes()).hexdigest() != digest:
            raise ValueError(f"Invalid pinned input {name}")
    games = {r["game_id"]: r for r in json.loads(files["schedule_2026.json"].read_text())["games"]}
    panels, team, actual_volume = coverage_rows(games,*[records(files[n]) for n in
                           ("players.csv","snap_counts_2026.csv","stats_player_week_2026.csv","stats_team_week_2026.csv")])
    runs=defaultdict(list)
    probabilities=defaultdict(list)
    pass_errors=defaultdict(dict)
    blocks=defaultdict(int)
    cache={}
    for valid, source, line in verify_ledger(files,games):
        gid, who, club = valid["game"],source["player_id"],pinned.team(source["team"])
        cap = pinned.utc(valid["captured"])
        split = "weeks12_14_reused_holdout" if valid["week"] >= 12 else "weeks9_11_descriptive"
        market, final = valid["target"],valid["actual"]
        key=(gid,who,club,cap.isoformat())
        feature, reason=features(cap,gid,team.get(club,[]),panels.get((club,who),[]))
        if reason:
            blocks[split,market,reason]+=1
        for arm, stages in ARMS.items():
            if feature:
                long,short,a0,ar,observed=feature
                p={s:(short if s in stages else long)[s] for s in STAGES}
                point=expected(p)[market]
                team_key=(gid,club)
                actual=actual_volume.get(team_key)
                previous=pass_errors[split,arm].get(team_key)
                if actual is not None and (previous is None or cap<previous[0]):
                    pass_errors[split,arm][team_key]=(cap,abs(actual-p["pass_volume"]))
                if final is not None:
                    if (key,arm) not in cache:
                        seed=int.from_bytes(sha256(repr(key).encode()).digest()[:8],"big")
                        cache[key,arm]=simulated(p,ar if "pass_volume" in stages else a0,observed,seed)
                    ix=MARKETS.index(market)
                    values=[r[ix] for r in cache[key,arm]]
                    composition=[sum(v>line for v in values),sum(v==line for v in values),sum(v<line for v in values)]
                    probabilities[split,arm,market].append((composition,0 if final>line else 1 if final==line else 2))
            else:
                point=valid["original_projection"]
            original=valid["original"]
            side=("More" if point>line else "Less" if point<line else original) if feature else original
            win=(("More" if final>line else "Less")==side) if valid["outcome"] in ("WIN","LOSS") else None
            runs[split,arm].append({**valid,"candidate":side,"cw":win,"candidate_projection":point,"eligible":bool(feature)})
    report=dict(scope="RESEARCH_ONLY_REUSED_COHORT_NO_PROMOTION", hashes=HASHES, simulation_draws=DRAW_COUNT,
                policy="unchanged side on missing inputs and exact projection ties; no line/pick/grade writes",
                blocks={"|".join(k):v for k,v in blocks.items()}, arms={})
    for (split,arm), rows in runs.items():
        stats=pinned.split(rows)
        team_err=pass_errors[split,arm].values()
        stats["pass_volume_mae"]={"n_team_games":len(team_err),"mae":mean(e for _,e in team_err) if team_err else None}
        for market in MARKETS:
            items=probabilities[split,arm,market]
            if items:
                stats["target"][market]["experimental_three_way_brier"]={
                    "predictions_including_push":len(items),
                    "brier":mean(sum((n/DRAW_COUNT-(ix==result))**2 for ix,n in enumerate(probs))
                                 for probs,result in items),
                    "actual_pushes":sum(result==1 for probs,result in items),
                    "mean_predicted_push":mean(probs[1]/DRAW_COUNT for probs,result in items),
                }
        report["arms"].setdefault(split,{})[arm]=stats
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",type=Path)
    args=p.parse_args()
    print(json.dumps(run({n:args.inputs/n for n in HASHES}),indent=2))


if __name__=="__main__":
    main()
