"""Read-only, time-gated workload ablation on original NBA forecasts."""
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import random
from statistics import mean

from iphone_bot.workload_challenger import ET, stamp, identity
from iphone_bot.reconcile_grading_production import observed_final
from iphone_bot.verified_final_cache import verified_row

VARIANTS=("frozen","stable_minutes_rate","minutes_only","rate_only","combined","frozen_blend")
MARKETS=("PTS","REB","AST","PRA")
HISTORY_FIELDS=("MIN",*MARKETS)

def factors(prior, stat, baseline):
    if len(prior)<8:
        return None
    all_ten=prior[-10:]
    latest, older=all_ten[-5:],all_ten[:-5]
    m0=mean(x["MIN"] for x in all_ten)
    m1=.7*mean(x["MIN"] for x in latest)+.3*mean(x["MIN"] for x in older)
    r0=sum(x[stat] for x in all_ten)/sum(x["MIN"] for x in all_ten)
    r_prior=sum(x[stat] for x in older)/sum(x["MIN"] for x in older)
    r1=(sum(x[stat] for x in latest)+60*r_prior)/(sum(x["MIN"] for x in latest)+60)
    return dict(zip(VARIANTS,(baseline,m0*r0,m1*r0,m0*r1,m1*r1,(2*baseline+m1*r1)/3)))

def prepare_cache(table):
    sides=defaultdict(lambda:defaultdict(set))
    rows=defaultdict(set)
    history=defaultdict(lambda:defaultdict(set))
    for r in table:
        if not verified_row(r) or r.get("dnp_final_verified") or not r.get("nba_person_id"):continue
        pid=str(r["nba_person_id"])
        base=(r["date"],r["source"],str(r["source_game_id"]))
        sides[base][r["team"]].add(pid)
        for stat in MARKETS:
            rows[(*base,r["team"],r["opponent"],pid,stat)].add(float(r[stat]))
        history[(pid,r["team"])][r["date"]].add(tuple(float(r[k]) for k in HISTORY_FIELDS))
    return sides,rows,history

def verified_outcome(finals, identity_key, event, sides, rows):
    when=event["date_eastern"]
    teams={event["away_abbreviation"],event["home_abbreviation"]}
    pid,team,_,_,stat=identity_key
    if len(teams)!=2 or team not in teams:return None
    opponent=next(iter(teams-{team}))
    accepted=set()
    for outcome in finals:
        base=(when,outcome["final_source"],str(outcome["source_game_id"]))
        if set(sides[base])!=teams or any(len(x)<7 for x in sides[base].values()):
            continue
        actual=float(outcome["actual"])
        if rows[(*base,team,opponent,pid,stat)]=={actual}:
            accepted.add((base[1],base[2],actual))
    # Two independently verified namespaces can agree on a number but this
    # benchmark requires a unique final source event and rejects ambiguity.
    return next(iter(accepted))[-1] if len(accepted)==1 else None

def paired(archives, actual, cache, events, start, end):
    cand=defaultdict(list)
    for ref,time,forecasts in archives:
        for p in forecasts:
            cap=stamp(p.get("captured_at")); tip=stamp(p.get("start"))
            if not cap or not tip or not cap<=time<tip or p.get("stat") not in MARKETS:
                continue
            day=tip.astimezone(ET).date().isoformat()
            if not start<=day<=end or p.get("is_pregame_prediction") is not True or p.get("line") is not None:
                continue
            cand[identity(p)].append((cap,time,ref,p))
    outcomes=defaultdict(list)
    for r in actual:
        if r.get("status")=="GRADED" and observed_final(r):
            outcomes[identity(r)].append(r)
    sched=defaultdict(list)
    day_games=Counter()
    for g in events:
        tip=stamp(g.get("start"))
        if tip and g.get("game") and g.get("id"):
            sched[(g["game"],tip.timestamp())].append(g)
            day_games[(g["date_eastern"],g["away_abbreviation"],g["home_abbreviation"])]+=1
    sides,cache_rows,history=prepare_cache(cache)
    observations=[]; rejects=Counter()
    for key, choices in cand.items():
        captured,_,ref,p=min(choices,key=lambda v:(v[0],v[1],v[2]))
        same=[x for x in choices if x[0]==captured]
        if len({x[-1].get("projection") for x in same})!=1:
            rejects["conflicting_baseline"]+=1;continue
        meeting=sched[(key[2],key[3])]
        if len(meeting)!=1:
            rejects["schedule_match_not_unique"]+=1;continue
        g=meeting[0]
        if day_games[(g["date_eastern"],g["away_abbreviation"],g["home_abbreviation"])]!=1:
            rejects["schedule_match_not_unique"]+=1;continue
        actual_value=verified_outcome(outcomes[key],key,g,sides,cache_rows)
        if actual_value is None:
            rejects["no_unique_played_final"]+=1;continue
        cutoff=captured.astimezone(ET).date().isoformat()
        player_hist=history[(key[0],key[1])]
        prior=[dict(zip(HISTORY_FIELDS,next(iter(x)))) for day,x in sorted(player_hist.items()) if day<cutoff and len(x)==1]
        projection=p.get("projection")
        if type(projection) not in (float,int):
            rejects["invalid_baseline"]+=1;continue
        values=factors(prior,key[-1],projection)
        if values is None:
            rejects["insufficient_prior_games"]+=1;continue
        observations.append((g["date_eastern"],g["id"],key[-1],g["id"]=="401909456",values,actual_value))
    return observations,dict(rejects)

def summarize(rows):
    grouped=defaultdict(list)
    for row in rows:grouped[row[0]].append(row)
    n=len(rows); days=sorted(grouped)
    mae={k:round(mean(abs(v[k]-actual) for _,_,_,_,v,actual in rows),5) if n else None for k in VARIANTS}
    ci={}
    if len(days)>=3:
        rng=random.Random(122026)
        for k in VARIANTS[1:]:
            by_day={d:(sum(abs(v[k]-actual)-abs(v["frozen"]-actual)
                           for _,_,_,_,v,actual in grouped[d]),len(grouped[d])) for d in days}
            samples=[]
            for _ in range(2000):
                picked=rng.choices(days,k=len(days))
                samples.append(sum(by_day[d][0] for d in picked)/sum(by_day[d][1] for d in picked))
            samples.sort()
            ci[k]=[round(samples[49],5),round(samples[1949],5)]
    return {"paired":n,"games":len({row[1] for row in rows}),"dates":len(days),"mae":mae,"paired_slate_bootstrap_delta_95pct":ci}

def freeze_v2(archive,cache,events,now,markets=("REB",)):
    if now.tzinfo is None:
        raise ValueError("Capture requires an explicit timezone")
    day=now.astimezone(ET).date().isoformat()
    sched=defaultdict(list)
    for g in events:
        tip=stamp(g.get("start"))
        if tip and tip>now and g.get("id") and g.get("date_eastern")==day:
            sched[(g["game"],tip.timestamp())].append(g)
    _,_,history=prepare_cache(cache)
    choices=defaultdict(list)
    for p in archive:
        key=identity(p); cap=stamp(p.get("captured_at"))
        if (p.get("stat") not in markets or p.get("is_pregame_prediction") is not True or p.get("line") is not None
                or not cap or cap>now or len(sched[(key[2],key[3])])!=1
                or type(p.get("projection")) not in (float,int)):
            continue
        choices[key].append((cap,p))
    rows=[]
    for key,pairs in choices.items():
        earliest=min(cap for cap,_ in pairs)
        exact=[p for cap,p in pairs if cap==earliest]
        if len({p["projection"] for p in exact})!=1:continue
        p=exact[0]; g=sched[(key[2],key[3])][0]
        if p["team"] not in (g["home_abbreviation"],g["away_abbreviation"]):continue
        cutoff=earliest.astimezone(ET).date().isoformat()
        before=history[(key[0],key[1])]
        prior=[(when,dict(zip(HISTORY_FIELDS,next(iter(x)))))
               for when,x in sorted(before.items()) if when<cutoff and len(x)==1]
        values=factors([x for _,x in prior],p["stat"],p["projection"])
        if values is None:continue
        rows.append({"event_id":g["id"],"game":g["game"],"team":p["team"],"player_id":key[0],
                     "player":p.get("player"),"start":p["start"],"stat":p["stat"],
                     "baseline_captured_at":p["captured_at"],"latest_history_day":prior[-1][0],
                     "forecast":{k:round(v,4) for k,v in values.items()}})
    return {"scope":"FROZEN_REBOUND_ABLATION_RESEARCH_ONLY" if tuple(markets)==("REB",) else
                    "FROZEN_FOUR_MARKET_ABLATION_RESEARCH_ONLY","captured_at":now.isoformat(),
            "date_eastern":day,"priority_candidate_by_market":{
                stat:"frozen_blend" if stat=="REB" else "needs_separate_validation" for stat in markets},
            "secondary_candidates":["minutes_only","rate_only","combined"],
            "line_backed":False,"production_changed":False,
            "rows":sorted(rows,key=lambda r:(r["start"],r["event_id"],r["team"],r["player_id"],r["stat"]))}

def settle_v2(snapshot, actual, cache, events):
    if snapshot.get("scope") not in ("FROZEN_REBOUND_ABLATION_RESEARCH_ONLY","FROZEN_FOUR_MARKET_ABLATION_RESEARCH_ONLY"):
        raise ValueError("Unknown snapshot provenance")
    captured=stamp(snapshot.get("captured_at"))
    if not captured:raise ValueError("Snapshot capture missing")
    sched=defaultdict(list)
    for g in events:
        tip=stamp(g.get("start"))
        if tip and g.get("id"):
            sched[(str(g["id"]),g.get("game"),tip.timestamp())].append(g)
    games=Counter((g.get("date_eastern"),g.get("away_abbreviation"),g.get("home_abbreviation")) for g in events)
    known=defaultdict(list)
    for f in actual:
        if f.get("status")=="GRADED" and observed_final(f):known[identity(f)].append(f)
    sides,cache_rows,_=prepare_cache(cache)
    seen=set(); scored=[]; unresolved=Counter()
    for r in snapshot["rows"]:
        key=identity(r); tip=stamp(r.get("start")); b=stamp(r.get("baseline_captured_at"))
        if not tip or not b or not b<=captured<tip or key in seen or r.get("stat") not in MARKETS:
            raise ValueError("Invalid or repeated pretip forecast")
        seen.add(key)
        matching=sched[(str(r.get("event_id")),key[2],key[3])]
        if len(matching)!=1:
            unresolved["wrong_or_ambiguous_schedule_event"]+=1;continue
        g=matching[0]
        day_key=(g.get("date_eastern"),g.get("away_abbreviation"),g.get("home_abbreviation"))
        if games[day_key]!=1:
            unresolved["multiple_same_day_team_matchups"]+=1;continue
        value=verified_outcome(known[key],key,g,sides,cache_rows)
        if value is None:
            unresolved["no_unique_played_final_or_not_played"]+=1;continue
        scored.append((g["date_eastern"],g["id"],r["stat"],g["id"]=="401909456",r["forecast"],value))
    return {"scope":"PROSPECTIVE_REBOUND_MODEL_ONLY","frozen":len(seen),"unresolved":dict(unresolved),
            "regular":{stat:summarize([r for r in scored if not r[3] and r[2]==stat]) for stat in MARKETS},
            "cup":{stat:summarize([r for r in scored if r[3] and r[2]==stat]) for stat in MARKETS},"hit_rate":None,"production_changed":False}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("--freeze", type=Path)
    p.add_argument("--settle", type=Path)
    p.add_argument("--all-markets", action="store_true")
    a=p.parse_args();root=a.source
    get=lambda name:json.loads((root/(name+".json")).read_text())
    if a.freeze:
        from datetime import datetime
        archive=json.loads(a.freeze.read_text())["predictions"]
        print(json.dumps(freeze_v2(archive,get("full_cache")["rows"],get("full_schedule")["games"],datetime.now(ET),MARKETS if a.all_markets else ("REB",)),indent=2))
        return
    if a.settle:
        snap=json.loads(a.settle.read_text())
        print(json.dumps(settle_v2(snap,get("full_actual")["records"],get("full_cache")["rows"],get("full_schedule")["games"]),indent=2))
        return
    refs=get("refs_times")
    archives=[(ref,stamp(when),get(ref)["predictions"]) for ref,when in refs.items()]
    rows,rejects=paired(archives,get("full_actual")["records"],get("full_cache")["rows"],get("full_schedule")["games"],"2026-12-01","2026-12-11")
    sets={"all_regular":lambda r:not r[3],"early_regular":lambda r:not r[3] and r[0]<"2026-12-07",
          "later_regular":lambda r:not r[3] and r[0]>="2026-12-07","cup_only":lambda r:r[3]}
    print(json.dumps({"scope":"RETROSPECTIVE_PINNED_PRETIP_ARCHIVES_NO_LINES", "production_changed":False,
          "refs":refs,"rejected":rejects,"results":{name:{stat:summarize([r for r in rows if keep(r) and r[2]==stat])
                 for stat in MARKETS} for name,keep in sets.items()},
          "note":"GitHub publication times must precede tip. Later dates are a separate replay, not prospective. No line or hit rate is inferred."},indent=2))

if __name__=="__main__":
    main()
