"""Frozen-evidence challengers. Never modify a live pick or qualification gate."""
from collections import Counter, defaultdict
from math import isfinite
from statistics import fmean, median
from . import policy


def numeric(x):
    return type(x) in (int, float) and isfinite(x)


def requirements(train, test):
    return {"train_examples_needed":max(0,200-len(train)),
            "train_games_needed":max(0,20-len({r["game"] for r in train})),
            "holdout_examples_needed":max(0,50-len(test)),
            "holdout_games_needed":max(0,8-len({r["game"] for r in test}))}


def shrinkage(train):
    """Fit a bounded affine probability challenger on training only.
    Never extrapolate to a bin without the incumbent's 25 examples.
    """
    bins=Counter(policy.bucket(r["p"]) for r in train)
    supported={k for k,n in bins.items() if n>=25}
    rows=[r for r in train if policy.bucket(r["p"]) in supported]
    if not rows:
        return None, lambda p:None
    def transform(p,a,b):
        return min(1.0,max(0.0,0.5+a+b*(p-0.5)))
    # Fixed grid, regularization toward the identity. Equal game weight.
    grouped=defaultdict(list)
    for r in rows:
        grouped[r["game"]].append(r)
    def objective(a,b):
        return fmean(fmean((r["win"]-transform(r["p"],a,b))**2 for r in g)
                     for g in grouped.values())+0.002*(a*a+(b-1)**2)
    a,b=min(((i/20,j/4) for i in range(-4,5) for j in range(1,7)),
            key=lambda pair:(objective(*pair),abs(pair[0]),abs(pair[1]-1),pair))
    def apply(p):
        return transform(p,a,b) if numeric(p) and 0<=p<=1 and policy.bucket(p) in supported else None
    return {"offset":a,"slope":b,"supported_bins":sorted(supported)},apply


def calibration_challenger(rows, incumbent_report):
    report={"method":"bounded_probability_shrinkage_v1","research_only":True,
            "applied_to_picks":False,"candidate_passed":False}
    if incumbent_report.get("reason")=="invalid probability or inconsistent fixture":
        return {**report,"reason":"invalid source"}
    train,test=policy.chronological(rows)
    report.update(requirements(train,test),train=len(train),holdout=len(test),
                  train_games=len({r["game"] for r in train}),holdout_games=len({r["game"] for r in test}))
    if not policy.ample(train,test):
        return {**report,"reason":"insufficient independent games or examples"}
    params,apply=shrinkage(train)
    incumbent=(policy.monotone_fit if incumbent_report.get("method")=="monotone" else policy.fit)(train)
    paired=[r for r in test if apply(r["p"]) is not None and incumbent(r["p"]) is not None]
    report.update(parameters=params,tested=len(paired),tested_games=len({r["game"] for r in paired}),
                  supported_holdout_shortfall=requirements(train,paired))
    if not policy.ample(train,paired):
        return {**report,"reason":"insufficient supported later evidence"}
    raw=policy.brier(paired,lambda p:p)
    baseline=policy.brier(paired,incumbent)
    adjusted=policy.brier(paired,apply)
    def gain(r):
        return (r["win"]-incumbent(r["p"]))**2-(r["win"]-apply(r["p"]))**2
    passed=raw-adjusted>0.001 and baseline-adjusted>0.001 and policy.stable(paired,gain)
    return {**report,"candidate_passed":passed,
            "raw_brier":round(raw,6),"incumbent_brier":round(baseline,6),
            "candidate_brier":round(adjusted,6),
            "reason":"passed shadow comparison; independent promotion review required" if passed else "not consistently better than incumbent"}


def outcomes(rows, projection=None):
    wins=losses=pushes=no_side=0
    for r in rows:
        value=r["side"] if projection is None else ((projection(r)>r["line"])-(projection(r)<r["line"]))
        if not value:
            no_side+=1
        elif r["actual"]==r["line"]:
            pushes+=1
        elif (r["actual"]-r["line"])*value>0:
            wins+=1
        else:
            losses+=1
    return {"rows":len(rows),"games":len({r["game"] for r in rows}),
            "wins":wins,"losses":losses,"pushes":pushes,"no_side":no_side}


def disagreement_review(rows):
    """Train candidate choice on earlier disagreement cases; test on later ones."""
    report={"research_only":True,"applied_to_picks":False,"candidate_passed":False}
    valid=[r for r in rows if r.get("side") in (-1,0,1) and numeric(r.get("line"))
           and numeric(r.get("actual")) and r.get("game") and policy.stamp(r.get("start"))
           and r.get("chosen") in policy.CANDIDATES and isinstance(r.get("models"),dict)
           and all(numeric(r["models"].get(k)) for k in policy.CANDIDATES)]
    flagged=[r for r in valid if "model disagreement" in r.get("reasons",[])]
    by_reason=defaultdict(list)
    for r in valid:
        for reason in set(r.get("reasons",[])):
            by_reason[reason].append(r)
    report.update(total=len(rows),eligible=len(valid),excluded=len(rows)-len(valid),
        disagreement=outcomes(flagged),agreement=outcomes([r for r in valid if "model disagreement" not in r.get("reasons",[])]),
        reason_outcomes={k:outcomes(v) for k,v in sorted(by_reason.items())})
    train,test=policy.chronological(flagged)
    report.update(requirements(train,test))
    if not policy.ample(train,test):
        return {**report,"reason":"insufficient independent disagreement cases"}
    candidates={k:(lambda r,k=k:r["models"][k]) for k in policy.CANDIDATES}
    candidates["median"]=lambda r:median(r["models"].values())
    def baseline(r):return r["models"][r["chosen"]]
    def mae(seq,f):return fmean(abs(f(r)-r["actual"]) for r in seq)
    chosen=min(candidates,key=lambda k:mae(train,candidates[k]))
    f=candidates[chosen]
    train_base,train_new=mae(train,baseline),mae(train,f)
    test_base,test_new=mae(test,baseline),mae(test,f)
    def gain(r):return abs(baseline(r)-r["actual"])-abs(f(r)-r["actual"])
    passed=train_new<0.98*train_base and test_new<0.98*test_base and policy.stable(test,gain)
    return {**report,"candidate":chosen,"candidate_passed":passed,
        "train_mae":{"baseline":round(train_base,6),"candidate":round(train_new,6)},
        "holdout_mae":{"baseline":round(test_base,6),"candidate":round(test_new,6)},
        "holdout_baseline":outcomes(test,baseline),"holdout_candidate":outcomes(test,f),
        "reason":"passed shadow comparison; no promotion" if passed else "no stable held-out improvement"}
