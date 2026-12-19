"""PRA research: keep points and assists fixed while changing rebounds."""
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
from statistics import mean
import math
import random
import sys

from iphone_bot.rebound_line_replay import check_earliest
from iphone_bot.workload_ablation import ET, MARKETS, factors, prepare_cache, stamp, identity, freeze_v2, verified_outcome
from iphone_bot.reconcile_grading_production import observed_final

COMPONENTS=("PTS","REB","AST")
NAME="REB_ONLY_MODEST_BLEND"
ARM_NAMES=("frozen","all_workload_blend","rebound_only")

def variants(total, old, history):
    if any(type(old.get(k)) not in (int,float) or not math.isfinite(old[k]) for k in COMPONENTS):
        return None
    reb=factors(history,"REB",old["REB"]);all_parts=factors(history,"PRA",total)
    if reb is None or all_parts is None:return None
    return {"frozen":total,"all_workload_blend":all_parts["frozen_blend"],
            "rebound_only":total+reb["frozen_blend"]-old["REB"]}

def record(out, cache_rows, base, team, opponent, player):
    xs=[cache_rows[(*base,team,opponent,player,k)] for k in COMPONENTS]
    return {k:next(iter(v)) for k,v in zip(COMPONENTS,xs)} if all(len(v)==1 for v in xs) else None

def history_from_forms(forms,games):
    team_events=Counter()
    for e in games:
        for team,other in ((e["away_abbreviation"],e["home_abbreviation"]),(e["home_abbreviation"],e["away_abbreviation"])):
            team_events[(team,e["date_eastern"],other)]+=1
    latest=defaultdict(lambda:defaultdict(set))
    for f in forms:
        if f["log_fields"]!=["date","opponent","PTS","REB","AST","PRA","MIN"]:continue
        for p in f["players"]:
            for day,opp,pts,reb,ast,pra,m in p.get("log",[]):
                if team_events[(p["team"],day,opp)]==1 and 0<m<=60 and pts+reb+ast==pra:
                    latest[(str(p["player_id"]),p["team"])][day].add((m,pts,reb,ast,pra))
    return latest

def bench(ledger,schedule,cache,forms):
    seen=defaultdict(list);events=defaultdict(list)
    for e in schedule:
        t=stamp(e.get("start"))
        if t: events[(e["game"],t.timestamp())].append(e)
    for r in ledger:
        capture,market,tip=(stamp(r.get(k)) for k in ("captured_at","market_updated","start"))
        if (r.get("stat")=="PRA" and r.get("pickem_tier")=="standard" and r.get("standard_line_two_sided_verified") is True
           and tip and market and capture and market<=capture<tip
           and r.get("estimated_hit_chance",{}).get("modeled_direction") in ("More","Less")):
            seen[identity(r)].append(r)
    sides,cache_rows,_=prepare_cache(cache)
    hist=history_from_forms(forms,schedule);rows=[];skips=Counter()
    for key,quotes in seen.items():
        r=check_earliest(quotes)
        matches=events[(key[2],key[3])]
        if not r or len(matches)!=1 or r.get("grade")!="GRADED":
            skips["no_unique_original_or_played_final"]+=1;continue
        g=matches[0];day=g["date_eastern"];base=(day,r["final_source"],str(r["source_game_id"]))
        if set(sides[base])!={g["away_abbreviation"],g["home_abbreviation"]} or any(len(x)<7 for x in sides[base].values()):
            skips["uncorroborated_event"]+=1;continue
        actual=record(r,cache_rows,base,r["team"],r["opponent"],key[0])
        if not actual or sum(actual.values())!=r["actual"] or cache_rows[(*base,r["team"],r["opponent"],key[0],"PRA")]!={float(r["actual"])}:
            skips["uncorroborated_player_components"]+=1;continue
        p=r.get("components") or {}
        total=r["projection"]
        if any(type(p.get(k)) not in (int,float) for k in COMPONENTS) or abs(sum(p[k] for k in COMPONENTS)-total)>.01:
            skips["frozen_components_missing_or_mismatch"]+=1;continue
        cutoff=stamp(r["captured_at"]).astimezone(ET).date().isoformat()
        h=[dict(zip(("MIN",*MARKETS),next(iter(v)))) for d,v in sorted(hist[(key[0],key[1])].items()) if d<cutoff and len(v)==1]
        vis=variants(total,p,h)
        if vis is None:skips["insufficient_prior_games"]+=1;continue
        if r["line"]==r["actual"]:skips["actual_push"]+=1;continue
        if any(vis[k]==r["line"] for k in ARM_NAMES[1:]):skips["challenger_no_lean"]+=1;continue
        q={"old_more":r["estimated_hit_chance"]["modeled_direction"]=="More",
           "day":day,"game":g["id"],"name":r["player"],"line":r["line"],
           "actual_pra":r["actual"],"actual_components":actual,"frozen_components":p,
           "forecasts":vis, "frozen_reb":p["REB"],
           "new_reb":p["REB"]+(vis["rebound_only"]-total)}
        rows.append(q)
    return rows,dict(skips)

def direction_if_crossed(side, old_projection, updated_projection, line):
    # Keep the original predictive-distribution lean unless a genuine
    # crossing follows the same original point-estimate side. No replacement
    # simply because a saved probabilistic direction differed from the mean.
    if old_projection==line or updated_projection==line or (old_projection>line)!=side:
        return side
    if (old_projection>line)==(updated_projection>line):return side
    return updated_projection>line

def results(rows):
    n=len(rows);tot={"decisions":n,"games":len({x["game"] for x in rows}),"dates":len({x["day"] for x in rows})}
    wins={k:[] for k in ARM_NAMES}
    illustrative=[]
    surgical_examples=[]
    surgical=defaultdict(list)
    for row in rows:
        more=row["actual_pra"]>row["line"]
        for k in ARM_NAMES:
            selected=row["old_more"] if k=="frozen" else row["forecasts"][k]>row["line"]
            wins[k].append(selected==more)
            if k!="frozen":
                side=direction_if_crossed(row["old_more"],row["forecasts"]["frozen"],row["forecasts"][k],row["line"])
                surgical[k].append(side==more)
        old_gap=abs(row["actual_components"]["REB"]-row["frozen_reb"])
        new_gap=abs(row["actual_components"]["REB"]-row["new_reb"])
        if new_gap<old_gap and wins["frozen"][-1] and not wins["rebound_only"][-1]:
            illustrative.append(row)
        if new_gap<old_gap and wins["frozen"][-1] and not surgical["rebound_only"][-1]:
            surgical_examples.append(row)
    for k in ARM_NAMES:
        h=wins[k]
        flipped_up=sum(new and not old for old,new in zip(wins["frozen"],h))
        flipped_down=sum(old and not new for old,new in zip(wins["frozen"],h))
        tot[k]={"wins":sum(h),"hit_rate":round(sum(h)/n,5) if n else None,
                "mae":round(mean(abs(row["actual_pra"]-row["forecasts"][k]) for row in rows),4) if n else None,
                "miss_to_hit":flipped_up,"hit_to_miss":flipped_down}
    tot["change_side_only_on_real_crossing"]={}
    for name, outcomes in surgical.items():
        tot["change_side_only_on_real_crossing"][name]={"wins":sum(outcomes),
          "hit_rate":round(sum(outcomes)/n,5) if n else None,
          "miss_to_hit":sum(new and not old for old,new in zip(wins["frozen"],outcomes)),
          "hit_to_miss":sum(old and not new for old,new in zip(wins["frozen"],outcomes))}
    if illustrative:tot["illustrative_rebound_improvement_pra_miss"]=illustrative[0]
    if surgical_examples:tot["illustrative_surgical_crossing"]=surgical_examples[0]
    return tot

def freeze_pra(archive,cache,schedule,now):
    # No-line provisional PRA is a separate trained forecast. Preserve its
    # existing intercept/correction rather than silently replacing it with a sum.
    all_arms=freeze_v2(archive,cache,schedule,now,MARKETS)
    groups=defaultdict(dict)
    for r in all_arms["rows"]:
        key=(r["event_id"],r["player_id"],r["team"],r["start"],r["baseline_captured_at"])
        groups[key][r["stat"]]=r
    rows=[]
    for group in groups.values():
        if not all(k in group for k in MARKETS):continue
        p=group["PRA"];reb=group["REB"]["forecast"]
        frozen=p["forecast"]["frozen"]
        point=group["PTS"]["forecast"];ast=group["AST"]["forecast"]
        rb_delta=reb["frozen_blend"]-reb["frozen"]
        rows.append({**p,"forecast":{"frozen":frozen,
                  "rebound_only":round(frozen+rb_delta,4),
                  "all_component_blend":round(frozen+rb_delta+point["frozen_blend"]-point["frozen"]+ast["frozen_blend"]-ast["frozen"],4)},
            "frozen_rebounds_component":reb["frozen"],"blended_rebounds_component":reb["frozen_blend"]})
    return {"scope":"FROZEN_PRA_COMPONENT_TEST_RESEARCH_ONLY","captured_at":now.isoformat(),
            "date_eastern":all_arms["date_eastern"],"line_backed":False,"rows":rows}

def settle(snapshot,actual,cache,schedule):
    if snapshot.get("scope")!="FROZEN_PRA_COMPONENT_TEST_RESEARCH_ONLY":raise ValueError("Unknown snapshot scope")
    captured=stamp(snapshot["captured_at"])
    if not captured:raise ValueError("Unknown capture timestamp")
    events=defaultdict(list);finals=defaultdict(list)
    for g in schedule:
        t=stamp(g.get("start"))
        if t and g.get("id"):events[(str(g["id"]),g["game"],t.timestamp())].append(g)
    for row in actual:
        if row.get("status")=="GRADED" and observed_final(row): finals[identity(row)].append(row)
    sides,cache_rows,_=prepare_cache(cache);seen=set();errors=defaultdict(list);x=0
    for r in snapshot["rows"]:
        k=identity(r);t=stamp(r["start"]);b=stamp(r["baseline_captured_at"])
        if not t or not b or not b<=captured<t or k in seen or k[-1]!="PRA":raise ValueError("Invalid or repeated pretip row")
        seen.add(k)
        g=events[(str(r["event_id"]),k[2],k[3])]
        if len(g)!=1:continue
        realized=verified_outcome(finals[k],k,g[0],sides,cache_rows)
        if realized is None:continue
        x+=1
        for arm,pred in r["forecast"].items():errors[arm].append(abs(realized-pred))
    return {"scope":"PROSPECTIVE_PRA_MODEL_ONLY","frozen":len(seen),"verified_played_pairs":x,
            "unresolved_or_not_played":len(seen)-x,"mae":{a:round(mean(v),4) for a,v in errors.items()},"hit_rate":None}

def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument("root",type=Path);p.add_argument("--freeze",action="store_true")
    p.add_argument("--settle",type=Path);a=p.parse_args()
    get=lambda n:json.loads((a.root/(n+".json")).read_text())
    sch=get("full_schedule")["games"];cache=get("full_cache")["rows"]
    if a.freeze:r=freeze_pra(get("current_pinned")["predictions"],cache,sch,datetime.now(ET))
    elif a.settle:r=settle(json.loads(a.settle.read_text()),get("full_actual")["records"],cache,sch)
    else:
        rows,skips=bench(get("standard_archive")["records"],sch,cache,[get(p.stem) for p in a.root.glob("form_111*.json")])
        r={"scope":"ARCHIVED_PRA_ORIGINAL_STANDARD_SAME_LINE_REPLAY",
           "production_changed":False,"exclusions":skips,"summary":results(rows),
           "by_date":{d:results([x for x in rows if x["day"]==d]) for d in sorted({x["day"] for x in rows})}}
    print(json.dumps(r,indent=2))

if __name__=="__main__":main()
