"""No-network chronological NFL/NBA replay of market-specific PASS thresholds."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite
from pathlib import Path
from random import Random
from zoneinfo import ZoneInfo
import csv
import json

PIN = "d1d0fbf43330145a48eba28b473b996f16de51ce"
VERSION = "pass-threshold-chronological-v1"
ET = ZoneInfo("America/New_York")
GRID = (0.5, 1.0, 1.5, 2.0)
MIN_DECISIONS = 60
MIN_GAMES = 7
MIN_DECISIONS_PASSED = 10
MIN_RETAINED = 0.70
MIN_DELTA = 0.01
DRAWS = 3000

def time(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("Timezone required")
    return t

def bin_outcome(actual,line,side):
    if actual==line: return "PUSH"
    return "WIN" if ("MORE" if actual>line else "LESS")==side else "LOSS"

def row(stat,g,kick,original,proj,line,side,outcome):
    if not (isfinite(proj) and isfinite(line) and original<kick and side in ("MORE","LESS")):
        raise ValueError("Invalid frozen line")
    return dict(stat=stat, game=g, kick=kick, captured=original,
                date=kick.astimezone(ET).date().isoformat(), outcome=outcome,
                gap=abs(proj-line)/max(.25,.04*abs(line)))

def nba(path):
    data=json.loads(path.read_text()); groups=defaultdict(list); bad=Counter()
    assert data["status"]=="FROZEN_NEW_AI_ALL_MARKET"
    for r in data["records"]:
        try:
            if r.get("pickem_tier")!="standard" or r.get("standard_line_two_sided_verified") is not True: raise ValueError("unverified_standard")
            if not all(r.get(k) for k in ("player_id","game","team","stat")): raise ValueError("missing_identity")
            start,cap,observed=map(time,(r["start"],r["captured_at"],r["market_updated"]))
            if not observed<=cap<start: raise ValueError("not_original_pretip")
            side=r["estimated_hit_chance"]["modeled_direction"].upper()
            line,proj=map(float,(r["line"],r["projection"]))
            grade=r["grade"]
            if grade=="GRADED":
                if r.get("final_source")!="NBA_CDN_FINAL" or not r.get("source_game_id"): raise ValueError("nonofficial_actual")
                actual=float(r["actual"])
                if not isfinite(actual): raise ValueError("nonfinite_actual")
                outcome=bin_outcome(actual,line,side)
                if outcome!="PUSH" and r.get("direction_hit") is not (outcome=="WIN"): raise ValueError("published_directions_mismatch")
            elif grade=="EXCLUDED_VERIFIED_DNP":
                if not r.get("final_source") or not r.get("source_game_id"): raise ValueError("unverified_dnp")
                outcome="VOID"
            else:
                outcome="PENDING"
            game=(start,r["game"])
            key=(*game,r["team"],r["player_id"],r["stat"])
            rec=row(r["stat"],game,start,cap,proj,line,side,outcome)
            groups[key].append((cap,observed,proj,line,side,outcome,rec))
        except (KeyError,TypeError,AttributeError,ValueError) as error:
            bad[str(error)]+=1
    outcomes=[]
    for pool in groups.values():
        latest=max((x[0],x[1]) for x in pool)
        top=[x for x in pool if x[:2]==latest]
        if len({x[2:6] for x in top})!=1:
            bad["ambiguous_latest_exact_market"]+=1
            continue
        outcomes.append(top[0][-1])
        bad["earlier_or_repeat_observations_not_independent"]+=len(pool)-1
    return outcomes,bad

def nfl(graded,pending,fixture):
    games={g["game_id"]:g for g in json.loads(fixture.read_text())["games"]}
    records=[]; seen=set(); bad=Counter()
    for f in (graded,pending):
        with f.open() as stream:
            for r in csv.DictReader(stream):
                if r["odds_type"]!="standard": continue
                gid=r["game_id"];g=games.get(gid)
                if not g or g["status"]!="final" or {None} & {g["away_score"],g["home_score"]}:
                    bad["no_verified_team_final"]+=1
                    continue
                if (r["team"],r["opponent"]) not in {(g["away"],g["home"]),(g["home"],g["away"])}:
                    bad["schedule_team_mismatch"]+=1
                    continue
                key=(gid,r["player_id"],r["target"])
                if key in seen: raise ValueError("Duplicate closing NFL standard observation: "+repr(key))
                seen.add(key)
                status=r["grade_status"]; side=r["pick"].upper(); line=float(r["line"]);proj=float(r["proj"])
                if status=="graded":
                    actual=float(r["actual"])
                    if not isfinite(actual): raise ValueError("Invalid result")
                    outcome=bin_outcome(actual,line,side)
                    assert r["won"]=={"WIN":"1","LOSS":"0","PUSH":""}[outcome]
                elif status=="void_verified_inactive": outcome="VOID"
                else: outcome="PENDING"
                rec=row(r["target"],gid,time(g["kickoff_utc"]),time(r["captured_at"]),proj,line,side,outcome)
                records.append({**rec,"week":int(g["week"])})
    return records,bad

def tally(rows):
    c=Counter(r["outcome"] for r in rows); n=c["WIN"]+c["LOSS"]
    return dict(total=len(rows),wins=c["WIN"],losses=c["LOSS"],decisions=n,
                pushes=c["PUSH"],voids=c["VOID"],pending=c["PENDING"],
                games=len({r["game"] for r in rows}),slates=len({r["date"] for r in rows}),
                hit=c["WIN"]/n if n else None)

def partition(rows,t):
    keep=[r for r in rows if r["gap"]>t] if t is not None else rows
    drop=[r for r in rows if r["gap"]<=t] if t is not None else []
    a,k,d=map(tally,(rows,keep,drop))
    return dict(all=a,retained=k,passed=d,
                coverage=k["decisions"]/a["decisions"] if a["decisions"] else 0,
                delta=k["hit"]-a["hit"] if a["hit"] is not None and k["hit"] is not None else None)

def interval(rows,t,tail):
    if t is None: return None
    by=defaultdict(lambda:[0,0,0,0])
    for r in rows:
        if r["outcome"] not in ("WIN","LOSS"): continue
        c=by[r["game"]]
        c[0]+=int(r["outcome"]=="WIN"); c[1]+=1
        if r["gap"]>t: c[2]+=int(r["outcome"]=="WIN"); c[3]+=1
    clusters=list(by.values())
    if len(clusters)<MIN_GAMES: return None
    rng=Random(20261212); values=[]
    for _ in range(DRAWS):
        a=n=b=m=0
        for _ in clusters:
            x,y,z,w=clusters[rng.randrange(len(clusters))]
            a+=x; n+=y; b+=z; m+=w
        if m: values.append(b/m-a/n)
    values.sort()
    if not values: return None
    return [values[int(tail*(len(values)-1))],values[int((1-tail)*(len(values)-1))]]

def split(sport,records):
    if sport=="NBA":
        train=[r for r in records if r["date"]<="2026-11-12"]
        valid=[r for r in records if r["date"]>="2026-11-13"]
    else:
        train=[r for r in records if 9<=r["week"]<=11]
        valid=[r for r in records if 12<=r["week"]<=14]
    # One model/market tuning time before every test capture. An 8h post-tip
    # guard is a conservative proxy when final publication timestamps are absent.
    first=min(r["captured"] for r in valid)
    fit=[r for r in train if r["kick"]+timedelta(hours=8)<first]
    assert max(r["kick"]+timedelta(hours=8) for r in fit)<first
    assert set(r["game"] for r in fit).isdisjoint(r["game"] for r in valid)
    return fit,valid,len(train)-len(fit),first

def explore(sport,records,metrics_family):
    fit,valid,omissions,first=split(sport,records)
    output={}
    for stat in sorted({r["stat"] for r in records}):
        a=[r for r in fit if r["stat"]==stat];b=[r for r in valid if r["stat"]==stat]
        at,bt=tally(a),tally(b)
        choices=[]
        enough_fit=at["decisions"]>=MIN_DECISIONS and at["games"]>=MIN_GAMES
        if enough_fit:
            for t in GRID:
                loss=partition(a,t)
                if (loss["coverage"]>=MIN_RETAINED and loss["passed"]["decisions"]>=MIN_DECISIONS_PASSED
                    and loss["delta"] is not None and loss["delta"]>=MIN_DELTA):
                    choices.append((loss["delta"],loss["coverage"],-t,t))
        threshold=max(choices)[-1] if choices else None
        train,holdout=partition(a,threshold),partition(b,threshold)
        ci=interval(b,threshold,.025)
        family_ci=interval(b,threshold,.025/metrics_family)
        verdict="RETAIN_CURRENT"
        reason="NO_TRAINING_THRESHOLD_WITH_MIN_GAIN_AND_COVERAGE"
        if not enough_fit:
            reason="INSUFFICIENT_TRAINING_DECISIONS_OR_GROUPS"
        elif threshold is not None:
            if bt["decisions"]<MIN_DECISIONS or bt["games"]<MIN_GAMES or holdout["passed"]["decisions"]<MIN_DECISIONS_PASSED:
                reason="INSUFFICIENT_HOLDOUT_DECISIONS_GAMES_OR_PASS_COUNT"
            elif holdout["coverage"]<MIN_RETAINED:
                reason="HOLDOUT_COVERAGE_BELOW_MINIMUM"
            elif holdout["delta"]<MIN_DELTA or not family_ci or family_ci[0]<=0:
                reason="HOLDOUT_FAILED_GAIN_OR_FAMILY_INTERVAL"
            else:
                verdict="ELIGIBLE_FOR_FORWARD_SHADOW_ONLY"
                reason="HISTORICAL_GATES_PASS_NO_LIVE_PROMOTION"
        output[stat]=dict(threshold_frozen_before_holdout=threshold,fit=train,holdout=holdout,
                          paired_game_cluster_95_interval=ci,family_adjusted_interval=family_ci,
                          verdict=verdict,reason=reason)
    return dict(fit=tally(fit),holdout=tally(valid),training_rows_excluded_to_protect_time_order=omissions,
                first_holdout_frozen_at=first.isoformat(),market=output)

def main():
    ap=ArgumentParser(description=__doc__);ap.add_argument("data",type=Path);args=ap.parse_args()
    paths=[args.data/x for x in ("lagged_matchup_all_market_ledger.json","pp_graded_2026.csv","pp_grading_pending_2026.csv","schedule_2026.json")]
    basketball,nba_bad=nba(paths[0])
    football,nfl_bad=nfl(*paths[1:])
    family=len({r["stat"] for r in basketball})+len({r["stat"] for r in football})
    print(json.dumps(dict(version=VERSION,research_only=True,baseline_commit=PIN,
        thresholds=GRID,relative_pass_ruler="gap / max(.25, .04*abs(line)); never flips direction",
        parameters=dict(min_decisions_each_split=MIN_DECISIONS,min_distinct_games_each_split=MIN_GAMES,
             min_decisions_passed=MIN_DECISIONS_PASSED,min_coverage=MIN_RETAINED,min_gain=MIN_DELTA,
             family_of_markets=family,cluster_draws=DRAWS,training_final_lag_hours=8),
        input_sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in paths},
        NBA=dict(**explore("NBA",basketball,family),dedupe_or_exclusion=nba_bad),
        NFL=dict(**explore("NFL",football,family),dedupe_or_exclusion=nfl_bad)),indent=2))

if __name__=="__main__":
    main()
