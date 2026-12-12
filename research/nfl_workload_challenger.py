"""Research only: replay a dated, source-joined NFL workload adjustment."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
from random import Random
from statistics import mean

VERSION="nfl-prior-workload-blend-v1"
SPORTS_BOT_PIN="6c41a2a7dc381f9877c1d3dba31292bb5921eb8a"
TARGETS={"RUSH_ATT":"carries","RUSH_YDS":"carries","TGT":"targets","REC":"targets","REC_YDS":"targets"}
LAG_HOURS=8
SHORT=3
LONG=8
BLEND=.25
FACTOR_MIN=.75
FACTOR_MAX=1.25
PRIOR_MIN=4

def utc(x):
    t=datetime.fromisoformat(x.replace("Z","+00:00"))
    if t.tzinfo is None:raise ValueError("Timezone unavailable")
    return t

def fixed(x):
    try:
        n=float(x)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError):return None

def team(value):
    return {"LAR":"LA","JAC":"JAX","WFT":"WAS","WSH":"WAS"}.get(value,value)

def read_csv(f):
    with f.open() as source:yield from csv.DictReader(source)

def source_identity(value):
    return isinstance(value,str) and value.strip() not in ("","NA","None","nan")

def only_unique(rows):
    keys=defaultdict(list)
    for k,r in rows:keys[k].append(r)
    return {k:r[0] for k,r in keys.items() if len(r)==1}

def make_panels(games, registry, snaps, stats, team_stats):
    pfr=defaultdict(set); reverse=defaultdict(set); audit=Counter()
    for r in registry:
        if source_identity(r["pfr_id"]) and source_identity(r["gsis_id"]):
            pfr[r["pfr_id"]].add(r["gsis_id"]);reverse[r["gsis_id"]].add(r["pfr_id"])
    exact={k:next(iter(v)) for k,v in pfr.items() if len(v)==1 and reverse[next(iter(v))]=={k}}

    def known(r,own,opp):
        g=games.get(r["game_id"],{})
        return (g.get("status")=="final" and g.get("home_score") is not None and g.get("away_score") is not None
                and r.get("season")=="2026" and int(r["week"])==int(g["week"])
                and (team(own),team(opp)) in {(team(g["away"]),team(g["home"])),(team(g["home"]),team(g["away"]))})

    opportunity=only_unique(((r["game_id"],team(r["team"]),r["player_id"]),r) for r in stats
                            if r.get("season_type")=="REG" and known(r,r["team"],r["opponent_team"]))
    volume_rows=[]
    for r in team_stats:
        if r.get("season_type")!="REG" or not known(r,r["team"],r["opponent_team"]):continue
        values=[fixed(r[k]) for k in ("attempts","carries","sacks_suffered")]
        if any(v is None or v<0 for v in values):continue
        plays=sum(values)
        if not 20<=plays<=110:continue
        volume_rows.append(((r["game_id"],team(r["team"])),plays))
    volume=only_unique(volume_rows)
    # A partial team stats publication cannot stand in for a matched final game.
    volume={k:v for k,v in volume.items() if len({team(games[k[0]][side]) for side in ("away","home")})==2
            and all((k[0],team(games[k[0]][side])) in volume for side in ("away","home"))}
    used=defaultdict(list);vol_by_team=defaultdict(list)
    snaps_rows=[]
    for r in snaps:
        if r.get("game_type")!="REG" or not known(r,r["team"],r["opponent"]):continue
        if r.get("position") not in ("QB","RB","FB","WR","TE"):continue
        who=exact.get(r["pfr_player_id"])
        n,pct=fixed(r["offense_snaps"]),fixed(r["offense_pct"])
        if not who or not n or n<1 or pct is None or not 0<=pct<=1:continue
        snaps_rows.append(((r["game_id"],team(r["team"]),who),(n,pct)))
    for (gid,t,who),(n,pct) in only_unique(snaps_rows).items():
        stats=opportunity.get((gid,t,who))
        if stats is None:audit["positive_offense_snap_games_without_stat_row"]+=1
        values={key:fixed(stats.get(key)) if stats is not None else None for key in ("targets","carries")}
        # Do not turn a missing player-stat row (or blank column) into zero.
        values={key:x if x is not None and 0<=x<=n else None for key,x in values.items()}
        used[t,who].append((utc(games[gid]["kickoff_utc"]),gid,n,pct,values))
    for (gid,t),plays in volume.items():
        vol_by_team[t].append((utc(games[gid]["kickoff_utc"]),gid,plays))
    audit.update(prior_participation_rows=sum(map(len,used.values())),
                 exact_player_team_histories=len(used), team_play_volume_rows=len(volume))
    return used,vol_by_team,audit

def workload(captured,gid,t,who,kind,used,team_panels):
    boundary=captured-timedelta(hours=LAG_HOURS)
    # Never use a current-game actual, even if a bad source re-stamps a row.
    panel=sorted((v for v in used.get((t,who),[]) if v[0]<boundary and v[1]!=gid),reverse=True)
    team_games=sorted((v for v in team_panels.get(t,[]) if v[0]<boundary and v[1]!=gid),reverse=True)
    if len(panel)<PRIOR_MIN or len(team_games)<PRIOR_MIN:return None,"INSUFFICIENT_PRIOR_PARTICIPATION_OR_TEAM_GAMES"
    pri=panel[:LONG];recent=pri[:SHORT]
    team_recent,team_prior=team_games[:SHORT],team_games[:LONG]
    def opportunity(seq):
        recorded=[x for x in seq if x[-1][kind] is not None]
        ratio=len(recorded)/len(seq)
        if ratio<.75 or len(recorded)<2:return None
        return sum(x[-1][kind] for x in recorded)/sum(x[2] for x in recorded)
    recent_usage,long_usage=opportunity(recent),opportunity(pri)
    if not long_usage or recent_usage is None:return None,"PRIOR_OPPORTUNITIES_MISSING_OR_NO_BASELINE"
    snap_recent,snap_prior=mean(x[3] for x in recent),mean(x[3] for x in pri)
    if not snap_prior:return None,"PRIOR_ROLE_BASELINE_UNAVAILABLE"
    pace_recent,pace_prior=mean(x[2] for x in team_recent),mean(x[2] for x in team_prior)
    ratio=(snap_recent/snap_prior)*(recent_usage/long_usage)*(pace_recent/pace_prior)
    bounded=max(FACTOR_MIN,min(FACTOR_MAX,ratio))
    return dict(multiplier=1+BLEND*(bounded-1),raw_workload_ratio=ratio,
                short_role_share=snap_recent,long_role_share=snap_prior,
                short_opportunities_per_snap=recent_usage,long_opportunities_per_snap=long_usage,
                expected_team_snaps_prior_average=pace_recent,
                latest_prior_kickoff=max(recent[0][0],team_recent[0][0]).isoformat(),
                prior_player_games=len(pri),prior_team_games=len(team_prior)),None

def replay(graded,pending,games,used,team_panels):
    out=[]; seen=set();blocked=Counter()
    for f in (graded,pending):
        for r in read_csv(f):
            if r["odds_type"]!="standard":continue
            g=games.get(r["game_id"])
            if not g or g["status"]!="final" or g["home_score"] is None or g["away_score"] is None:
                raise ValueError("Frozen final does not have verified score")
            week=int(g["week"])
            if week not in range(9,15):continue
            p,l=map(float,(r["proj"],r["line"])); cap,kick=map(utc,(r["captured_at"],g["kickoff_utc"]))
            pk=r["pick"]; gid=r["game_id"]; t=team(r["team"]);who=r["player_id"];k=r["target"]
            if not (math.isfinite(p) and math.isfinite(l) and cap<kick and pk in ("More","Less")
                    and (t,team(r["opponent"])) in {(team(g["home"]),team(g["away"])),(team(g["away"]),team(g["home"]))}):
                raise ValueError("Invalid exact frozen line")
            key=gid,who,k
            if key in seen:raise ValueError("Multiple closing standard picks for "+repr(key))
            seen.add(key)
            status=r["grade_status"]; actual=None
            if status=="graded":
                actual=float(r["actual"])
                if not math.isfinite(actual):raise ValueError("Invalid verified actual")
                settled="More" if actual>l else "Less" if actual<l else "Push"
                outcome="PUSH" if settled=="Push" else "WIN" if settled==pk else "LOSS"
                if r["won"]!={"PUSH":"","WIN":"1","LOSS":"0"}[outcome]:
                    raise ValueError("Archive outcome does not match original line and side")
            else:outcome="VOID" if status=="void_verified_inactive" else "PENDING"
            feature,error=workload(cap,gid,t,who,TARGETS[k],used,team_panels) if k in TARGETS else (None,"UNSUPPORTED_MARKET")
            if error:
                blocked[f"{week}:{k}:{error}"]+=1
            candidate=p*feature["multiplier"] if feature else p
            raw_side="More" if p>l else "Less" if p<l else None
            intended="More" if candidate>l else "Less" if candidate<l else pk
            cand_side=intended if pk==raw_side and feature else pk
            bw=outcome=="WIN"
            cw=(("More" if actual>l else "Less")==cand_side) if outcome in ("WIN","LOSS") else None
            out.append(dict(game=gid,week=week,target=k,position=r["position"],original=pk,candidate=cand_side,
                original_projection=p,candidate_projection=candidate,actual=actual,outcome=outcome,bw=bw,cw=cw,
                eligible=bool(feature), feature=feature, captured=cap.isoformat()))
    return out,blocked

def summary(rr):
    settled=[r for r in rr if r["outcome"] in ("WIN","LOSS")]
    n=len(settled); c=Counter(r["outcome"] for r in rr)
    single_stat=len({r["target"] for r in settled})==1
    bw=sum(r["bw"] for r in settled);cw=sum(r["cw"] for r in settled)
    return dict(rows=len(rr),decisions=n,baseline_wins=bw,challenger_wins=cw,
                net_wins=cw-bw,paired_rate_change=(cw-bw)/n if n else None,
                flipped=sum(r["original"]!=r["candidate"] for r in settled),games=len({r["game"] for r in settled}),
                pushes=c["PUSH"],voids=c["VOID"],pending=c["PENDING"],
                baseline_mae=mean(abs(r["actual"]-r["original_projection"]) for r in settled) if n and single_stat else None,
                challenger_mae=mean(abs(r["actual"]-r["candidate_projection"]) for r in settled) if n and single_stat else None)

def ci(rr):
    groups=defaultdict(lambda: defaultdict(lambda:[0,0]))
    for r in rr:
        if r["outcome"] in ("WIN","LOSS"):
            cell=groups[r["week"]][r["game"]];cell[0]+=r["cw"]-r["bw"];cell[1]+=1
    if sum(len(w) for w in groups.values())<7:return None
    week=[list(w.values()) for w in groups.values()]
    rng=Random(20261212); rates=[]
    for _ in range(5000):
        ds=[g[rng.randrange(len(g))] for g in week for __ in g]
        rates.append(sum(x[0] for x in ds)/sum(x[1] for x in ds))
    rates.sort()
    return [rates[125],rates[4874]]

def split(rr):
    return dict(all=summary(rr),supported=summary([r for r in rr if r["target"] in TARGETS]),
                eligible=summary([r for r in rr if r["eligible"]]),
                game_cluster_paired_95_ci_all=ci(rr),
                game_cluster_paired_95_ci_eligible=ci([r for r in rr if r["eligible"]]),
                target={k:dict(all=summary(a),eligible=summary([r for r in a if r["eligible"]]),
                               paired_eligible_95_ci=ci([r for r in a if r["eligible"]]))
                        for k in sorted(TARGETS) if (a:=[r for r in rr if r["target"]==k])})

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("data",type=Path); d=ap.parse_args().data
    f={n:d/n for n in ("schedule_2026.json","players.csv","snap_counts_2026.csv","stats_player_week_2026.csv","stats_team_week_2026.csv","pp_graded_2026.csv","pp_grading_pending_2026.csv")}
    games={g["game_id"]:g for g in json.loads(f["schedule_2026.json"].read_text())["games"]}
    used,vol,audit=make_panels(games,*(read_csv(f[n]) for n in ("players.csv","snap_counts_2026.csv","stats_player_week_2026.csv","stats_team_week_2026.csv")))
    rows,blocked=replay(f["pp_graded_2026.csv"],f["pp_grading_pending_2026.csv"],games,used,vol)
    print(json.dumps(dict(version=VERSION,research_only=True,model_line_pin=SPORTS_BOT_PIN,
        source_input_sha256={k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in f.items()},
        config=dict(short=SHORT,long=LONG,minimum_prior=PRIOR_MIN,final_hours=LAG_HOURS,weight=BLEND,
                    raw_ratio_clip=[FACTOR_MIN,FACTOR_MAX],training_fixed_not_estimated=True,
                    missing_route_policy="not used",missing_game_script_policy="not used"),
        source_join_audit=audit,blocked_by_week_target=blocked,
        previous_weeks_descriptive=split([r for r in rows if r["week"]<=11]),
        holdout=split([r for r in rows if r["week"]>=12])),indent=2))
if __name__=="__main__":main()
