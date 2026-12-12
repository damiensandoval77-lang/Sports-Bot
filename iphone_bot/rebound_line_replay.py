"""Exploratory threshold test of the rebound challenger against archived quotes.

No current lines, live candidates, or future observations are generated. Older
historical input boxes are from date-matched public logs, not tracking.
"""
from collections import Counter,defaultdict
from pathlib import Path
from statistics import mean
import json
import sys
from iphone_bot.workload_ablation import ET, MARKETS, factors, stamp, identity, prepare_cache

def check_earliest(rows):
    ranked=sorted(rows,key=lambda r:stamp(r["captured_at"]))
    t=stamp(ranked[0]["captured_at"])
    same={ (x["line"],x["estimated_hit_chance"]["modeled_direction"])
           for x in ranked if stamp(x["captured_at"])==t }
    return ranked[0] if len(same)==1 else None

def replay(sch,archive,cache,forms):
    # Attribute a log only if that player's current team and recorded opponent
    # identify a unique NBA meeting that day; reject conflicting source rows.
    games=defaultdict(list); events=defaultdict(list)
    for g in sch:
        if not stamp(g.get("start")):continue
        events[(g["game"],stamp(g["start"]).timestamp())].append(g)
        for team,other in ((g["away_abbreviation"],g["home_abbreviation"]),(g["home_abbreviation"],g["away_abbreviation"])):
            games[(team,g["date_eastern"],other)].append(g)
    metrics=defaultdict(lambda:defaultdict(set))
    for form in forms:
        if form.get("log_fields")!=["date","opponent","PTS","REB","AST","PRA","MIN"]:continue
        for player in form["players"]:
            pid,team=str(player.get("player_id","")),player.get("team")
            if not pid or not team:continue
            for day,opp,pts,reb,ast,pra,mins in player.get("log",[]):
                if (type(mins) not in (int,float) or not 0<mins<=60 or any(type(x) not in (float,int) or x<0 for x in (pts,reb,ast,pra)) or pts+reb+ast!=pra):continue
                if len(games[(team,day,opp)])!=1:continue
                metrics[(pid,team)][day].add(tuple(float(x) for x in (mins,pts,reb,ast,pra)))
    sides,final_rows,_=prepare_cache(cache)
    locked=defaultdict(list)
    excluded=Counter()
    for r in archive:
        if r.get("stat") not in MARKETS or r.get("pickem_tier")!="standard" or r.get("standard_line_two_sided_verified") is not True:
            continue
        seen,captured,tip=(stamp(r.get(x)) for x in ("market_updated","captured_at","start"))
        if not all((seen,captured,tip)) or not seen<=captured<tip or r.get("estimated_hit_chance",{}).get("modeled_direction") not in ("More","Less"):
            excluded["invalid_original_pretip_quote"]+=1;continue
        locked[identity(r)].append(r)
    groups=defaultdict(list)
    variant=["minutes_only","rate_only","combined","frozen_blend"]
    for key, originals in locked.items():
        r=check_earliest(originals)
        if not r:
            excluded["conflicting_earliest_quote"]+=1;continue
        evt=events[(key[2],key[3])]
        if len(evt)!=1 or r.get("grade")!="GRADED":
            excluded["no_unique_played_final_or_schedule"]+=1;continue
        g=evt[0]
        day=g["date_eastern"]
        base=(day,r.get("final_source"),str(r.get("source_game_id","")))
        team=r["team"];opp=r["opponent"];pid=str(r["player_id"]);stat=r["stat"]
        if set(sides[base])!={g["away_abbreviation"],g["home_abbreviation"]} or any(len(s)<7 for s in sides[base].values()) or final_rows[(*base,team,opp,pid,stat)]!={float(r["actual"])}:
            excluded["final_source_not_independently_confirmed"]+=1;continue
        cutoff=stamp(r["captured_at"]).astimezone(ET).date().isoformat()
        history=metrics[(pid,team)]
        prior=[dict(zip(("MIN",*MARKETS),next(iter(v)))) for d,v in sorted(history.items()) if d<cutoff and len(v)==1]
        preds=factors(prior,stat,r["projection"])
        if preds is None:
            excluded["insufficient_prior_games"]+=1;continue
        line=r["line"];actual=r["actual"]
        group={"game":g["id"],"push":actual==line,"actual":actual,"line":line,
               "baseline_more":r["estimated_hit_chance"]["modeled_direction"]=="More","preds":preds}
        groups[(day,stat)].append(group)
    def describe(rows):
        eligible=[r for r in rows if not r["push"]]
        res={}
        for k in variant:
            usable=[r for r in eligible if r["preds"][k]!=r["line"]]
            n=len(usable)
            win=sum((r["preds"][k]>r["line"])==(r["actual"]>r["line"]) for r in usable)
            orig=sum(r["baseline_more"]==(r["actual"]>r["line"]) for r in usable)
            res[k]={"pairs":n,"baseline_wins":orig,"challenger_wins":win,
                    "abstained":len(eligible)-n,"pushes":len(rows)-len(eligible),
                    "baseline_hit":round(orig/n,5) if n else None,"challenger_hit":round(win/n,5) if n else None}
        return res
    result={"scope":"EXPLORATORY_ARCHIVED_ORIGINAL_STANDARD_NBA_FOUR_MARKETS",
            "production_changed":False,"excluded":dict(excluded),"distinct_dates":len({day for day,_ in groups}),
            "first_quote_only":True,"results":{stat:describe([r for (day,s),rr in groups.items() if s==stat for r in rr]) for stat in MARKETS},
            "by_date":{day:{stat:describe(groups[(day,stat)]) for stat in MARKETS} for day in sorted({d for d,_ in groups})},
            "note":"Post hoc challenger on archived exact lines. No change to published grades. No current PrizePicks availability. Past log availability as of the original capture is not proven."}
    return result

if __name__=="__main__":
    root=Path(sys.argv[1])
    get=lambda n:json.loads((root/(n+".json")).read_text())
    forms=[get(p.stem) for p in root.glob("form_111*.json")]
    print(json.dumps(replay(get("full_schedule")["games"],get("standard_archive")["records"],get("full_cache")["rows"],forms),indent=2))
