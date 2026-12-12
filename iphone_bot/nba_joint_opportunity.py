"""Observed pre-tip NBA minutes, shot and team opportunity scenarios.

Research only: no lines, tracking imputation, status probabilities, or changes
to production outputs. Shared minutes/pace scenarios generate coherent PRA.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean, median

from iphone_bot.assist_opportunity_trial import candidate as assist_candidate, prepare as assist_inputs
from iphone_bot.assist_opportunity_trial import team_boxes, team, num, NBA_CUP_FINALS
from iphone_bot.points_shot_trial import candidate as shot_candidate, prepare as shot_inputs, shot_row
from iphone_bot.workload_ablation import ET, stamp, identity, prepare_cache, verified_outcome
from iphone_bot.reconcile_grading_production import observed_final
from iphone_bot.verified_final_cache import verified_row

MODEL="NBA_JOINT_MINUTES_TEAM_OPPORTUNITY_V1"
MARKETS=("PTS","REB","AST","PRA")
STATUSES={"OUT","DOUBTFUL","QUESTIONABLE","PROBABLE","AVAILABLE"}
LANES=("lower_minutes","typical_minutes","higher_minutes")
ABLATION_VERSION="NBA_JOINT_LOCKED_ABLATION_V1"
ABLATION_ARMS=("unchanged_baseline","recomposed_baseline_control","minutes_only",
               "workload_only_control","opportunity_only","combined")


def freeze_arms(baseline,workload_blend,opportunity,unadjusted_minutes,conditional_minutes):
    """Separate the new inputs at capture time, never derive arms from results."""
    def joint(components,multiplier=1):
        values={m:round(components[m]*multiplier,3) for m in MARKETS[:3]}
        return {**values,"PRA":round(sum(values.values()),3)}
    multiplier=conditional_minutes/unadjusted_minutes
    return {"unchanged_baseline":dict(baseline),"recomposed_baseline_control":joint(baseline),
            "minutes_only":joint(baseline,multiplier),"workload_only_control":joint(workload_blend),
            "opportunity_only":joint(opportunity),"combined":joint(opportunity,multiplier)}


def quantile(values,fraction):
    s=sorted(values)
    i=(len(s)-1)*fraction
    a=math.floor(i);b=math.ceil(i)
    return s[a]+(s[b]-s[a])*(i-a)


def clamp(n,lo,hi):
    return max(lo,min(hi,n))


def scope_report(report, now, day, team_events):
    """Reports identify a team/date; require exactly one scheduled event."""
    if (report.get("status")!="OFFICIAL_NBA_REPORT_VERIFIED"
            or report.get("injury_data_verified") is not True
            or not str(report.get("source_pdf","")).startswith("https://ak-static.cms.nba.com/referee/injury/")):
        return {}, "OFFICIAL_STATUS_NOT_VERIFIED"
    issued,seen=stamp(report.get("report_issued_at")),stamp(report.get("generated_at"))
    if not issued or not seen or not issued<=seen<=now or now-issued>timedelta(hours=12):
        return {}, "OFFICIAL_STATUS_NOT_AVAILABLE_AS_OF_FREEZE"
    values=defaultdict(set)
    for p in report.get("players",[]):
        own,pid,status=p.get("team"),str(p.get("player_id") or ""),str(p.get("status","")).upper()
        if p.get("game_date")==day and pid and len(team_events.get(own,[]))==1 and status in STATUSES:
            values[(own,pid)].add(status)
    # A conflicting status fails closed rather than looking like absence.
    return {k:next(iter(v)) for k,v in values.items() if len(v)==1}, "OFFICIAL_REPORT_PARTIAL_UNLISTED_UNKNOWN"


def preparation(espn,schedule,cache,forms=()):
    boxes=team_boxes(espn,schedule)
    team_events=defaultdict(list)
    for e in schedule:
        d,away,home=e["date_eastern"],e["away_abbreviation"],e["home_abbreviation"]
        team_events[(d,away,home)].append(e.get("id"))
        team_events[(d,home,away)].append(e.get("id"))
    current=defaultdict(lambda:defaultdict(set)); appearances=defaultdict(lambda:defaultdict(set))
    for r in cache:
        if not verified_row(r) or r.get("dnp_final_verified") or not r.get("nba_person_id"):
            continue
        game=team_events[(r["date"],r["team"],r["opponent"])]
        if (len(game)!=1 or str(game[0]) in NBA_CUP_FINALS or
                (r["source"]=="ESPN_FINAL" and str(game[0])!=str(r["source_game_id"]))):
            continue
        pid=str(r["nba_person_id"])
        current[(pid,r["team"])][r["date"]].add(tuple(float(r[k]) for k in ("MIN","PTS","REB","AST")))
        group=(r["date"],r["team"],r["opponent"])
        appearances[group][(r["source"],str(r["source_game_id"]))].add(pid)
    # Require reciprocal complete official roster rows to evaluate a split.
    contexts=defaultdict(lambda:defaultdict(dict))
    for (day,own,opp), streams in appearances.items():
        for key,pids in streams.items():
            if len(pids)>=8 and len(appearances.get((day,opp,own),{}).get(key,set()))>=8:
                contexts[own][day][key]=pids

    by_game=defaultdict(lambda:defaultdict(dict))
    bad=set()
    for r in espn:
        sid,own=r.get("game_id"),team(r.get("team_abbreviation"))
        if sid not in boxes or r.get("did_not_play")=="true":
            continue
        x=shot_row(r)
        try:
            if x is None:
                raise ValueError()
            fga,fta,orb,to,fgm=(int(r[k]) for k in ("field_goals_attempted","free_throws_attempted",
                         "offensive_rebounds","turnovers","field_goals_made"))
            if min(fga,fta,orb,to,fgm)<0 or fgm>fga:
                raise ValueError()
        except (KeyError,ValueError,TypeError):
            bad.add(sid);continue
        player=r.get("athlete_id")
        v=(fga,fta,orb,to,fgm)
        if by_game[sid][own].setdefault(player,v)!=v:
            bad.add(sid)
    pace=defaultdict(list)
    for sid,sides in by_game.items():
        e,length,_,present=boxes[sid]
        if (sid in bad or len(sides)!=2 or any(set(sides[t])!=set(present[t]) for t in present)):
            continue
        scores={}
        for own,values in sides.items():
            fga,fta,orb,to,fgm=map(sum,zip(*values.values()))
            scores[own]=(fga+.44*fta-orb+to,fga-fgm)
        a,b=scores.values()
        possessions=(a[0]+b[0])/2 * 48/length
        if not 75<=possessions<=130:
            continue
        for own,opp in (tuple(scores),tuple(reversed(scores))):
            pace[own].append((e["date_eastern"],possessions,scores[own][1]*48/length,scores[opp][1]*48/length))
    assist_hist,assist_clubs,_=assist_inputs(espn,schedule,cache,forms)
    shot_proof,shot_games=shot_inputs(espn,schedule,cache)
    return current,contexts,pace,assist_hist,assist_clubs,shot_proof,shot_games,len(boxes)


def role_scenarios(rows, contexts, pid, affected, team, model_day, scenario):
    if len(rows)<8:
        return None
    values=[r[1] for r in rows[-12:]]
    typical=.7*mean(values[-5:])+.3*mean(values[:-5])
    shifts={}
    for tid,status in affected.items():
        if tid==pid or (status!="OUT" and (scenario!="uncertain_teammates_out"
                      or status not in {"QUESTIONABLE","DOUBTFUL"})):
            continue
        # Only compare days with one unambiguous complete roster, and require
        # actual prior same-team appearances by the teammate to prove identity.
        with_t,without_t=[],[]
        for d,m,*_ in rows[-20:]:
            variants=contexts.get(team,{}).get(d,{})
            sets={frozenset(x) for x in variants.values()}
            if d>=model_day or len(sets)!=1:
                continue
            ids=next(iter(sets))
            if pid not in ids:
                continue
            (with_t if tid in ids else without_t).append(m)
        if min(len(with_t),len(without_t))>=5:
            shifts[tid]=round(clamp(.25*(mean(without_t)-mean(with_t)),-1.5,1.5),3)
    shift=clamp(sum(shifts.values()),-2,2)
    center=clamp(typical+shift,0,48)
    return {
        "minutes":[clamp(center+min(0,quantile(values,.2)-median(values)),0,48),
                   center,clamp(center+max(0,quantile(values,.8)-median(values)),0,48)],
        "observational_teammate_shift_minutes":round(shift,3),
        "qualified_teammates":shifts,
    }


def matchup(pace,own,opp,day):
    a,b=(sorted(r for r in pace.get(t,[]) if r[0]<day)[-6:] for t in (own,opp))
    if min(len(a),len(b))<5:
        return None
    a_p,b_p=(mean(r[1] for r in x) for x in (a,b))
    pace_factor=clamp((a_p+b_p)/(2*a_p),.94,1.06)
    own_misses=mean(r[2] for r in a)
    opposing_misses=mean(r[3] for r in a)
    expected_misses=(own_misses+mean(r[3] for r in b)+opposing_misses+mean(r[2] for r in b))/2
    historic=own_misses+opposing_misses
    if not historic:
        return None
    return {"pace_factor":pace_factor,"estimated_possessions_per_48":(a_p+b_p)/2,
            "team_field_goal_miss_environment_factor":clamp(expected_misses/historic,.92,1.08),
            "own_context_games":len(a),"opponent_context_games":len(b)}


def build(schedule,forecast,report,data,now,published_at,report_published_at=None, *, freeze_ablations=False):
    pub=stamp(published_at)
    if now.tzinfo is None or not pub or pub>now:
        raise ValueError("Baseline original publication must be observed as of freeze")
    if report_published_at is not None:
        observed=stamp(report_published_at)
        if not observed or observed>now or not stamp(report.get("generated_at")) or stamp(report.get("generated_at"))>observed:
            report={}
    else:
        report={}
    history,contexts,pace,assist_hist,assist_clubs,shot_proof,shot_games,box_count=data
    date_et=now.astimezone(ET).date().isoformat()
    es=defaultdict(list); teams=defaultdict(list)
    for e in schedule:
        tip=stamp(e.get("start"))
        if not tip or tip.astimezone(ET).date().isoformat()!=date_et:
            continue
        es[(e["game"],tip)].append(e)
        for squad in (e["away_abbreviation"],e["home_abbreviation"]):
            teams[squad].append(e)
    status,injury_mode=scope_report(report,now,date_et,teams)
    rows=defaultdict(list); excluded=Counter()
    for r in forecast:
        tip,cap=stamp(r.get("start")),stamp(r.get("captured_at"))
        if r.get("stat") not in MARKETS or r.get("line") is not None:
            continue
        if not tip or not cap or not cap<=pub<=now<tip or len(es[(r["game"],tip)])!=1:
            continue
        if r.get("is_pregame_prediction") is True and num(r.get("projection")) and r.get("player_id"):
            rows[(str(r["player_id"]),r["team"],r["game"],tip)].append(r)

    out=[]
    for (pid,own,game,tip),records in sorted(rows.items()):
        e=es[game,tip][0]
        if own not in (e["away_abbreviation"],e["home_abbreviation"]):
            continue
        opp=e["home_abbreviation"] if own==e["away_abbreviation"] else e["away_abbreviation"]
        by_stat=defaultdict(list)
        for r in records:
            by_stat[r["stat"]].append(r)
        frozen={}
        for k,vs in by_stat.items():
            earliest=min(stamp(r["captured_at"]) for r in vs)
            u={r["projection"] for r in vs if stamp(r["captured_at"])==earliest}
            if len(u)==1:
                frozen[k]=(earliest,next(iter(u)))
        if set(frozen)!=set(MARKETS):
            excluded["no_unique_four_market_baseline"]+=1;continue
        # Do not use a prior box from the baseline capture day, even when
        # its current archive now says final. Injury report uses its own clock.
        day=min(t for t,_ in frozen.values()).astimezone(ET).date().isoformat()
        pri=[(d,*next(iter(x))) for d,x in sorted(history.get((pid,own),{}).items())
             if d<day and len(x)==1]
        if str(e["id"]) in NBA_CUP_FINALS:
            excluded["non_regular_season_event"]+=1;continue
        player_status=status.get((own,pid),"NOT_LISTED_OR_UNVERIFIED")
        if player_status=="OUT":
            excluded["official_player_out"]+=1;continue
        context=matchup(pace,own,opp,day)
        injuries={tid:s for (t,tid),s in status.items() if t==own and tid!=pid}
        role=role_scenarios(pri,contexts,pid,injuries,own,day,"current_verified_out")
        if not role or not context:
            excluded["insufficient_prior_role_or_matchup"]+=1;continue
        baseline={k:x for k,(_,x) in frozen.items()}
        shot=shot_candidate(pid,own,day,shot_proof,shot_games) if pid in shot_proof else None
        ast=assist_candidate(pid,own,opp,day,baseline["AST"],assist_hist,assist_clubs)
        hist=pri[-10:]
        typical_unadjusted=role_scenarios(pri,contexts,pid,{},own,day,"none")["minutes"][1]
        if typical_unadjusted<=0:
            excluded["invalid_role"]+=1;continue
        workload={k:typical_unadjusted*sum(r[i] for r in hist)/sum(r[1] for r in hist)
                  for k,i in (("PTS",2),("REB",3),("AST",4))}
        expected={
          "PTS":((shot if shot is not None else workload["PTS"])*context["pace_factor"]+2*baseline["PTS"])/3,
          "REB":(workload["REB"]*context["team_field_goal_miss_environment_factor"]+2*baseline["REB"])/3,
          "AST":(ast["opportunity"] if ast else (workload["AST"]+2*baseline["AST"])/3),
        }
        def lanes(role):
            ans={}
            for label,m in zip(LANES,role["minutes"]):
                comp={k:round(v*m/typical_unadjusted,3) for k,v in expected.items()}
                ans[label]={"minutes":round(m,3),**comp,"PRA":round(sum(comp.values()),3)}
            return {"lanes":ans,"qualified_teammates":role["qualified_teammates"],
                    "observational_teammate_shift_minutes":role["observational_teammate_shift_minutes"]}
        player={"event_id":str(e["id"]),"player_id":pid,"team":own,"opponent":opp,"start":tip.isoformat(),
                "game":game,"player_status":player_status,"conditional_on_playing":True,
                "baseline_capture_times":{k:t.isoformat() for k,(t,_ ) in frozen.items()},
                "baseline":baseline,"prior_role_games":len(pri[-20:]),"last_prior_game":pri[-1][0],
                "points_input":"VERIFIED_SHOT_VOLUME" if shot is not None else "BOX_SCORE_POINTS_RATE_PROXY",
                "assists_input":"TEAM_ASSISTED_BASKET_CONTEXT" if ast else "BOX_SCORE_ASSISTS_RATE_PROXY",
                "rebounds_input":"TEAM_FIELD_GOAL_MISS_ENVIRONMENT_PROXY","team_context":context,
                "if_player_plays_confirmed_out_context":lanes(role)}
        alternative=role_scenarios(pri,contexts,pid,injuries,own,day,"uncertain_teammates_out")
        if alternative["qualified_teammates"]!=role["qualified_teammates"]:
            player["if_relevant_questionable_or_doubtful_teammates_sit"]=lanes(alternative)
        if player_status in {"QUESTIONABLE","DOUBTFUL","PROBABLE"}:
            player["if_player_does_not_play"]="NO_FORECAST_DNP_EXCLUDED"
        if freeze_ablations:
            workload_blend={k:(2*baseline[k]+workload[k])/3 for k in MARKETS[:3]}
            if ast:
                workload_blend["AST"]=ast["workload_only"]
            player["locked_ablation_forecasts"]=freeze_arms(
                baseline,workload_blend,expected,typical_unadjusted,role["minutes"][1])
            player["locked_ablation_minutes"]={
                "unadjusted_typical":round(typical_unadjusted,6),
                "confirmed_out_context_typical":round(role["minutes"][1],6),
            }
        out.append(player)

    return {"scope":"NBA_JOINT_PRETIP_MODEL_ONLY_RESEARCH","model":MODEL,"captured_at":now.isoformat(),
            "baseline_published_at":pub.isoformat(),"line_backed":False,"promotion_eligible":False,
            "injury_context_status":injury_mode,"official_injury_report_issued_at":report.get("report_issued_at"),
            "official_injury_report_published_at":report_published_at if report else None,"complete_box_count":box_count,
            "candidates":out,"exclusions":dict(excluded),
            **({"locked_ablation_version":ABLATION_VERSION,
                "overlap_warning":"Do not pool with joint scenario, assist or other trial snapshots for the same player-event."}
               if freeze_ablations else {})}


def played_pairs(snapshot,schedule,cache,results):
    """Yield verified same-event full outcomes or an explicit missing outcome."""
    when=stamp(snapshot.get("captured_at"))
    if not when or snapshot.get("model")!=MODEL or snapshot.get("line_backed") is not False:
        raise ValueError("Expected original model-only joint freeze")
    es=defaultdict(list);actuals=defaultdict(list);seen=set()
    sides,facts,_=prepare_cache(cache)
    for e in schedule:
        t=stamp(e.get("start"))
        if t:es[(str(e["id"]),e["game"],t.timestamp())].append(e)
    for r in results:
        if r.get("stat") in MARKETS and r.get("status")=="GRADED" and observed_final(r):
            actuals[identity(r)].append(r)
    for p in snapshot["candidates"]:
        k=identity({**p,"stat":"AST"})[:4]
        tip=stamp(p["start"]); caps=[stamp(t) for t in p["baseline_capture_times"].values()]
        if k in seen or not tip or not caps or any(not c or not c<=when<tip for c in caps):
            raise ValueError("Duplicate or non-pregame candidate")
        seen.add(k)
        ee=es[p["event_id"],k[2],k[3]]
        if len(ee)!=1:
            yield p,None
            continue
        e=ee[0]
        actual={}
        for m in MARKETS:
            key=(*k,m)
            checks=[r for r in actuals[key] if r["final_source"]!="ESPN_FINAL"
                    or str(r["source_game_id"])==str(e["id"])]
            n=verified_outcome(checks,key,e,sides,facts)
            if n is not None:actual[m]=n
        yield p,(actual if len(actual)==4 and actual["PRA"]==sum(actual[m] for m in MARKETS[:3]) else None)


def evaluate(snapshot,schedule,cache,results):
    """Retain the original full-candidate evaluation independently."""
    scores=defaultdict(list)
    frozen=paired=0
    for p,actual in played_pairs(snapshot,schedule,cache,results):
        frozen+=1
        if actual is None:
            continue
        paired+=1
        lanes=p["if_player_plays_confirmed_out_context"]["lanes"]
        for m in MARKETS:
            a=actual[m]
            scores[m].append((abs(a-p["baseline"][m]),abs(a-lanes["typical_minutes"][m]),
                              lanes["lower_minutes"][m]<=a<=lanes["higher_minutes"][m]))
    return {"scope":"FROZEN_JOINT_FORECAST_ERROR_ONLY","model":MODEL,"frozen":frozen,"paired":paired,
            "unmatched_or_not_played":frozen-paired,"hit_rate":None,
            "metrics":{m:{"baseline_mae":round(mean(x[0] for x in a),4),
                          "candidate_mae":round(mean(x[1] for x in a),4),
                          "observed_scenario_range_share":round(mean(x[2] for x in a),4)}
                       for m,a in scores.items()}}


def evaluate_ablations(snapshot,schedule,cache,results):
    """Score all pretip arms from the same played, verified player-event pairs."""
    if snapshot.get("locked_ablation_version")!=ABLATION_VERSION:
        raise ValueError("No frozen independent ablation arms; use original full-candidate settlement")
    markets={m:defaultdict(list) for m in MARKETS}
    changed={m:Counter() for m in MARKETS}
    frozen=paired=0
    games=set()
    for p,actual in played_pairs(snapshot,schedule,cache,results):
        frozen+=1
        arms=p.get("locked_ablation_forecasts") or {}
        if (set(arms)!=set(ABLATION_ARMS) or any(
                set(row)!=set(MARKETS) or not all(num(x) for x in row.values()) for row in arms.values())
                or arms.get("unchanged_baseline")!=p.get("baseline")
                or arms.get("combined")!= {m:p["if_player_plays_confirmed_out_context"]["lanes"]["typical_minutes"][m] for m in MARKETS}
                or any(abs(row["PRA"]-sum(row[m] for m in MARKETS[:3]))>0.001000001
                       for name,row in arms.items() if name!="unchanged_baseline")):
            raise ValueError("Incomplete or inconsistent locked ablation arms")
        if actual is None:
            continue
        paired+=1
        games.add(p["event_id"])
        for market in MARKETS:
            for arm in ABLATION_ARMS:
                markets[market][arm].append(abs(arms[arm][market]-actual[market]))
                reference="recomposed_baseline_control" if market=="PRA" else "unchanged_baseline"
                changed[market][arm]+=arms[arm][market]!=arms[reference][market]
    metrics={}
    for market,arms in markets.items():
        reference=arms["recomposed_baseline_control"] if market=="PRA" else arms["unchanged_baseline"]
        original=arms["unchanged_baseline"]
        metrics[market]={
            arm:{"pairs":paired,"mae":round(mean(values),5) if paired else None,
                 "delta_vs_unchanged_baseline_mae":round(mean(a-b for a,b in zip(values,original)),5) if paired else None,
                 "delta_vs_attribution_control_mae":round(mean(a-b for a,b in zip(values,reference)),5) if paired else None,
                 "forecasts_changed_vs_attribution_control":changed[market][arm],
                 "delta_vs_workload_control_mae":round(mean(a-b for a,b in zip(values,arms["workload_only_control"])),5) if paired else None,
                 "wins_vs_attribution_control":sum(a<b for a,b in zip(values,reference)),
                 "losses_vs_attribution_control":sum(a>b for a,b in zip(values,reference))}
            for arm in ABLATION_ARMS for values in (arms[arm],)}
    return {"scope":"FROZEN_PAIRED_NBA_MODEL_ONLY_ABLATION","version":ABLATION_VERSION,
            "frozen":frozen,"paired":paired,"verified_games":len(games),
            "unmatched_or_not_played":frozen-paired,"hit_rate":None,"promotion_eligible":False,
            "role_definition":"Minutes-only isolates the supported injury-context shift, not the baseline minutes algorithm.",
            "pra_attribution_control":"Sum archived PTS, REB and AST without changing any component.",
            "by_market":metrics}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("bundle",type=Path)
    p.add_argument("--official-injuries",type=Path)
    p.add_argument("--official-injuries-published-at")
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--settle",type=Path)
    mode.add_argument("--settle-ablations",type=Path)
    mode.add_argument("--freeze-ablations",action="store_true")
    a=p.parse_args()
    digests={}
    def read(path):
        data=path.read_bytes()
        digests[path.name]=sha256(data).hexdigest()
        return json.loads(data)
    root=a.bundle
    sch=read(root/"full_schedule.json")["games"]
    cache=read(root/"full_cache.json")["rows"]
    if a.settle or a.settle_ablations:
        saved=read(a.settle or a.settle_ablations)
        actual=read(root/"full_actual.json")["records"]
        result=(evaluate_ablations(saved,sch,cache,actual) if a.settle_ablations
                else evaluate(saved,sch,cache,actual))
    else:
        now=datetime.now(ET)
        espn=root/"espn_player_box_2027.csv"
        digests[espn.name]=sha256(espn.read_bytes()).hexdigest()
        with espn.open() as f:
            x=list(csv.DictReader(f))
        forms=[read(root/f"form_{d}.json") for d in ("1116","1117","1118") if (root/f"form_{d}.json").is_file()]
        refs=read(root/"refs_times.json")
        # Require the same bytes as one previously pinned immutable source; a
        # user-supplied time alone cannot be used to backdate a freeze.
        raw=(root/"current_pinned.json").read_bytes()
        options=[(ref,t) for ref,t in refs.items() if (root/(ref+".json")).is_file()
                 and (root/(ref+".json")).read_bytes()==raw]
        if len(options)!=1:
            raise ValueError("No unique byte-identical immutable source publication in supplied bundle")
        ref,published=options[0]
        source=read(root/"current_pinned.json")
        if source.get("status")!="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE":
            raise ValueError("Expected immutable observed baseline archive")
        result=build(sch,source["predictions"],read(a.official_injuries) if a.official_injuries else {},
                     preparation(x,sch,cache,forms),now,published,a.official_injuries_published_at,
                     freeze_ablations=a.freeze_ablations)
        result["baseline_source_commit"]=ref
    print(json.dumps({**result,"input_sha256":digests},separators=(",",":")))


if __name__=="__main__":
    main()
