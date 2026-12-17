"""Historical shadow projections for players the same-team model excludes.

Evaluate transfer and long-absence candidates only on completed appearances,
using prior completed games. Never create retroactive props or primary picks.
"""
from collections import defaultdict
from statistics import fmean
from . import policy
from .feeds import stamp, dt

STATS=("PTS","REB","AST","PRA")
CANDIDATES=("recent_all","team_shrinkage","minutes_rate_shrinkage")


def estimates(prior,team,stat):
    all_recent=prior[-10:]
    local=[r for r in prior if r["team"]==team][-5:]
    recent=fmean(r[stat] for r in all_recent)
    shrink=(sum(r[stat] for r in local)+5*recent)/(len(local)+5)
    minutes=fmean(r["m"] for r in all_recent)
    minutes=(sum(r["m"] for r in local)+5*minutes)/(len(local)+5)
    rate=sum(r[stat] for r in all_recent)/sum(r["m"] for r in all_recent)
    own_minutes=sum(r["m"] for r in local)
    rate=(sum(r[stat] for r in local)+120*rate)/(own_minutes+120)
    return {"recent_all":recent,"team_shrinkage":shrink,"minutes_rate_shrinkage":minutes*rate}


def observations(games,now):
    history=defaultdict(list)
    result=defaultdict(list)
    ordered=sorted((g for g in games.items() if stamp(g[1].get("start"))),
                   key=lambda x:stamp(x[1]["start"]))
    for gid,g in ordered:
        tip=stamp(g["start"])
        if tip+dt.timedelta(hours=6)>=now:
            continue
        for team,box in g["teams"].items():
            for pid,p in box["players"].items():
                if not str(pid).isdigit() or p.get("m",0)<=0:
                    continue
                if not all(type(p.get(s)) in (int,float) and p[s]>=0 for s in STATS):
                    continue
                prior=[r for r in history[pid] if r["tip"]+dt.timedelta(hours=6)<tip]
                same=[r for r in prior if r["team"]==team]
                if len(prior)>=5:
                    if len(same)<5:
                        reason="sparse_same_team"
                    elif tip-same[-1]["tip"]>dt.timedelta(days=9):
                        reason="return_after_gap"
                    else:
                        reason=None
                    if reason:
                        for stat in STATS:
                            result[reason+"|"+stat].append(dict(game=gid,start=g["start"],
                                actual=p[stat],models=estimates(prior,team,stat)))
                history[pid].append(dict(p,team=team,tip=tip))
    return result


def evaluate(games,now):
    reports={}
    for key,rows in sorted(observations(games,now).items()):
        train,test=policy.chronological(rows)
        report={"samples":len(rows),"train":len(train),"holdout":len(test),
                "train_games":len({r["game"] for r in train}),
                "holdout_games":len({r["game"] for r in test}),
                "candidate_passed":False}
        if not policy.ample(train,test):
            report["reason"]="insufficient independent games or examples"
            reports[key]=report
            continue
        def mae(data,c):
            return fmean(abs(r["models"][c]-r["actual"]) for r in data)
        chosen=min(CANDIDATES,key=lambda c:mae(train,c))
        base=mae(test,"recent_all")
        new=mae(test,chosen)
        gain=lambda r:abs(r["models"]["recent_all"]-r["actual"])-abs(r["models"][chosen]-r["actual"])
        passed=(chosen!="recent_all" and new<.98*base and
                mae(train,chosen)<.98*mae(train,"recent_all") and policy.stable(test,gain))
        report.update(candidate=chosen,candidate_passed=passed,
                      train_mae={c:round(mae(train,c),5) for c in CANDIDATES},
                      holdout_mae={c:round(mae(test,c),5) for c in CANDIDATES},
                      reason="shadow improvement; independent promotion review required" if passed else "no stable improvement")
        reports[key]=report
    return {"research_only":True,"applied_to_picks":False,
            "scope":"conditional_on_appearance_only; no availability or hit probability",
            "groups":reports}
