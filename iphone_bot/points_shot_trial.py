"""Test an NBA points challenger using real shot attempts on verified player joins."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
from statistics import mean
import unicodedata

from iphone_bot.workload_ablation import ET, identity, stamp, prepare_cache, verified_outcome
from iphone_bot.reconcile_grading_production import observed_final
from iphone_bot.verified_final_cache import verified_row
from iphone_bot.rebound_line_replay import check_earliest

TEAM_ALIASES={"GS":"GSW","SA":"SAS","NO":"NOP","NY":"NYK","WSH":"WAS","UTAH":"UTA","UTAHJAZZ":"UTA","PHO":"PHX","BKN":"BKN","BRK":"BKN"}
CATS=((2,.54,20),(3,.36,24),(1,.78,16))

def team(raw):
    return TEAM_ALIASES.get(raw,raw)

def name_key(raw):
    return "".join(c for c in unicodedata.normalize("NFKD",str(raw or "").casefold())
                   if c.isalnum() and not unicodedata.combining(c))

def shot_row(r):
    if r.get("did_not_play")=="true":return None
    try:
        m=float(r["minutes"])
        fgm,fga,thm,tha,ftm,fta,pts,reb,ast=(int(r[k]) for k in
            ("field_goals_made","field_goals_attempted","three_point_field_goals_made",
             "three_point_field_goals_attempted","free_throws_made","free_throws_attempted",
             "points","rebounds","assists"))
    except (KeyError,ValueError,TypeError):return None
    made=(fgm-thm,thm,ftm); attempts=(fga-tha,tha,fta)
    if (not 0<m<=60 or any(not 0<=v<=a for v,a in zip(made,attempts))
        or 2*fgm+thm+ftm!=pts or min(reb,ast)<0):
        return None
    return (m, made, attempts, pts, reb, ast)

def prepare(espn, schedule, verified):
    events={str(g["id"]):g for g in schedule}
    evidence=defaultdict(set)
    for row in verified:
        if not verified_row(row) or row.get("dnp_final_verified") or not row.get("nba_person_id"):continue
        key=(row["date"],row["team"],row["opponent"],name_key(row["player"]),
             int(row["PTS"]),int(row["REB"]),int(row["AST"]))
        evidence[key].add(str(row["nba_person_id"]))
    proof=defaultdict(lambda:defaultdict(set)); games=defaultdict(lambda:defaultdict(set))
    for row in espn:
        sid=row.get("game_id"); player=row.get("athlete_id")
        g=events.get(sid); x=shot_row(row)
        if not g or not player or not x:continue
        day=g["date_eastern"];squad=team(row.get("team_abbreviation"));opp=team(row.get("opponent_team_abbreviation"))
        if (day!=row.get("game_date") or {squad,opp}!={g["home_abbreviation"],g["away_abbreviation"]}
                or squad==opp or stamp(row.get("game_date_time"))!=stamp(g.get("start"))):
            continue
        e=(day,squad,opp,name_key(row["athlete_display_name"]),*x[3:])
        ids=evidence[e]
        if len(ids)==1:proof[next(iter(ids))][player].add(day)
        games[(player,squad)][day].add(x[:3])
    return proof,games

def candidate(player, squad, cutoff, proof, games):
    ids=[espn_id for espn_id,days in proof[player].items() if len({d for d in days if d<cutoff})>=2]
    if len(ids)!=1:return None
    records=[next(iter(values)) for day,values in sorted(games[(ids[0],squad)].items())
             if day<cutoff and len(values)==1][-10:]
    if len(records)<8:return None
    a,b=records[-5:],records[:-5]
    minutes=0.7*mean(x[0] for x in a)+0.3*mean(x[0] for x in b)
    val=0
    for i,(points,prior,strength) in enumerate(CATS):
        m=sum(r[1][i] for r in records); att=sum(r[2][i] for r in records)
        if not att:continue
        conversion=(m+prior*strength)/(att+strength)
        rate=.65*sum(r[2][i] for r in a)/sum(r[0] for r in a)+.35*sum(r[2][i] for r in b)/sum(r[0] for r in b)
        val+=points*minutes*rate*conversion
    return val

def exact_lines(archive, schedule, cache, proof, games):
    finals,players,_=prepare_cache(cache)
    events=defaultdict(list)
    for g in schedule:
        t=stamp(g.get("start"))
        if t:events[(g["game"],t.timestamp())].append(g)
    refs=defaultdict(list)
    for row in archive:
        pre,cap,tip=(stamp(row.get(x)) for x in ("market_updated","captured_at","start"))
        if (row.get("stat")=="PTS" and row.get("pickem_tier")=="standard"
            and row.get("standard_line_two_sided_verified") is True and pre and cap and tip and pre<=cap<tip
            and row.get("estimated_hit_chance",{}).get("modeled_direction") in ("More","Less")):
            refs[identity(row)].append(row)
    skipped=Counter();pairs=defaultdict(list)
    for k,rr in refs.items():
        r=check_earliest(rr); ee=events[(k[2],k[3])]
        if not r or r.get("grade")!="GRADED" or len(ee)!=1:skipped["no_unique_line_event_or_final"]+=1;continue
        event=ee[0];day=event["date_eastern"];pid=k[0];squad=k[1];opp=r["opponent"]
        base=(day,r["final_source"],str(r["source_game_id"]))
        if (set(finals[base])!={event["away_abbreviation"],event["home_abbreviation"]}
          or any(len(p)<7 for p in finals[base].values()) or players[(*base,squad,opp,pid,"PTS")]!={float(r["actual"])}):
            skipped["unverified_final"]+=1;continue
        cutoff=stamp(r["captured_at"]).astimezone(ET).date().isoformat()
        x=candidate(pid,squad,cutoff,proof,games)
        if x is None:skipped["insufficient_pretip_shot_history_or_identity"]+=1;continue
        actual,line,proj=r["actual"],r["line"],r["projection"]
        if actual==line:skipped["push"]+=1;continue
        blend=(2*proj+x)/3
        if blend==line:skipped["challenger_no_lean"]+=1;continue
        pairs[day].append((actual,proj,blend,actual>line,
                           r["estimated_hit_chance"]["modeled_direction"]=="More",blend>line))
    def summary(pl):
        n=len(pl)
        return {"pairs":n,"old_wins":sum(a[3]==a[4] for a in pl),
                "new_wins":sum(a[3]==a[5] for a in pl),
                "old_mae":round(mean(abs(a[0]-a[1]) for a in pl),4) if n else None,
                "new_mae":round(mean(abs(a[0]-a[2]) for a in pl),4) if n else None}
    return {"scope":"RETROSPECTIVE_ARCHIVED_POINTS_STANDARD_QUOTES","is_live":False,"exclusions":dict(skipped),
            "aggregated":summary([a for sub in pairs.values() for a in sub]),
            "by_date":{k:summary(v) for k,v in sorted(pairs.items())},
            "features":"Actual shot attempts and makes for two-pointers, threes and free throws. Prior same-team box scores identified by PTS/REB/AST cross-verified stable player and exact dates."}

def freeze(archive,schedule,proof,games,now):
    if now.tzinfo is None:raise ValueError("Offset required")
    day=now.astimezone(ET).date().isoformat();events=defaultdict(list); out=[]
    for g in schedule:
        t=stamp(g.get("start"))
        if t and g["date_eastern"]==day and t>now:
            events[(g["game"],t.timestamp())].append(g)
    found=defaultdict(list)
    for r in archive:
        k=identity(r);cap=stamp(r.get("captured_at"))
        if (r.get("stat")=="PTS" and r.get("line") is None and r.get("is_pregame_prediction") is True and
            cap and cap<=now and len(events[(k[2],k[3])])==1):
            found[k].append(r)
    for k,rr in found.items():
        if len({(r["captured_at"],r["projection"]) for r in rr})!=1:continue
        r=rr[0];g=events[(k[2],k[3])][0]
        if k[1] not in (g["away_abbreviation"],g["home_abbreviation"]):continue
        cutoff=stamp(r["captured_at"]).astimezone(ET).date().isoformat()
        x=candidate(k[0],k[1],cutoff,proof,games)
        if x is not None:out.append({**r,"event_id":g["id"],"baseline_captured_at":r["captured_at"],
             "forecast":{"frozen":r["projection"],"shot_volume_proxy":round(x,4),
                         "shot_blend":round((2*r["projection"]+x)/3,4)}})
    return {"scope":"FROZEN_POINTS_SHOT_VOLUME_RESEARCH_ONLY","capture_date":day,"captured_at":now.isoformat(),
            "line_backed":False,"rows":sorted(out,key=lambda r:(r["start"],r["team"],str(r["player_id"])))}

def replay_forecasts(archives, schedule, cache, finals, proof, games):
    source_groups,cache_stats,_=prepare_cache(cache)
    events=defaultdict(list); grades=defaultdict(list); candidates=defaultdict(list)
    for e in schedule:
        t=stamp(e.get("start"))
        if t:events[(e["game"],t.timestamp())].append(e)
    for row in finals:
        if row.get("stat")=="PTS" and row.get("status")=="GRADED" and observed_final(row):
            grades[identity(row)].append(row)
    for stamp_on_github,data in archives:
        for row in data:
            k=identity(row);tip=stamp(row.get("start"));cap=stamp(row.get("captured_at"))
            if (row.get("stat")!="PTS" or not tip or not cap or not cap<=stamp_on_github<tip
                or row.get("is_pregame_prediction") is not True or row.get("line") is not None
                or not "2026-12-01"<=tip.astimezone(ET).date().isoformat()<="2026-12-11"):
                continue
            candidates[k].append((cap,row))
    groups=defaultdict(list);skipped=Counter()
    for k,opts in candidates.items():
        first=min(x[0] for x in opts)
        frozen=[x[1] for x in opts if x[0]==first]
        e=events[(k[2],k[3])]
        if len(e)!=1 or len({row["projection"] for row in frozen})!=1:
            skipped["conflicting_freeze_or_event"]+=1;continue
        g=e[0]
        actual=verified_outcome(grades[k],k,g,source_groups,cache_stats)
        if actual is None:skipped["no_verified_played_final_match"]+=1;continue
        x=candidate(k[0],k[1],first.astimezone(ET).date().isoformat(),proof,games)
        if x is None:skipped["insufficient_pretip_shot_history_or_identity"]+=1;continue
        raw=frozen[0]["projection"]
        groups[(g["date_eastern"],g["id"]=="401909456")].append((actual,raw,x,(2*raw+x)/3))
    def summarize(rows):
        return {"paired":len(rows),"frozen_mae":round(mean(abs(r[0]-r[1]) for r in rows),4) if rows else None,
                "shot_volume_mae":round(mean(abs(r[0]-r[2]) for r in rows),4) if rows else None,
                "shot_blend_mae":round(mean(abs(r[0]-r[3]) for r in rows),4) if rows else None}
    return {"scope":"POINTS_ONLY_ARCHIVED_PRETIP_MODEL_ONLY_REPLAY","is_live":False,"hit_rate":None,
            "early_regular":summarize([r for (day,cup),lst in groups.items() if not cup and day<"2026-12-07" for r in lst]),
            "later_regular":summarize([r for (day,cup),lst in groups.items() if not cup and day>="2026-12-07" for r in lst]),
            "cup":summarize([r for (_,cup),lst in groups.items() if cup for r in lst]),
            "by_day":{day:summarize(lst) for (day,_),lst in sorted(groups.items())},"exclusions":dict(skipped)}

def settle_points(snapshot,schedule,cache,actual):
    captured=stamp(snapshot.get("captured_at"))
    if snapshot.get("scope")!="FROZEN_POINTS_SHOT_VOLUME_RESEARCH_ONLY" or not captured:
        raise ValueError("Missing points-only pregame snapshot")
    source_groups,cache_stats,_=prepare_cache(cache)
    events=defaultdict(list); finals=defaultdict(list); seen=set(); errors=[]
    for e in schedule:
        t=stamp(e.get("start"))
        if t:events[(str(e["id"]),e["game"],t.timestamp())].append(e)
    for row in actual:
        if row.get("status")=="GRADED" and observed_final(row):finals[identity(row)].append(row)
    for row in snapshot["rows"]:
        k=identity(row);tip=stamp(row.get("start"));cap=stamp(row.get("baseline_captured_at"))
        if not tip or not cap or not cap<=captured<tip or k in seen or k[-1]!="PTS":
            raise ValueError("Duplicate or invalid frozen points estimate")
        seen.add(k); ee=events[(str(row.get("event_id")),k[2],k[3])]
        if len(ee)!=1:continue
        actual_pts=verified_outcome(finals[k],k,ee[0],source_groups,cache_stats)
        if actual_pts is not None:errors.append({k:abs(actual_pts-v) for k,v in row["forecast"].items()})
    return {"scope":"PROSPECTIVE_POINTS_MODEL_ONLY","frozen":len(seen),"paired":len(errors),
            "unresolved_or_not_played":len(seen)-len(errors),"hit_rate":None,"mae":{
            k:round(mean(row[k] for row in errors),4) if errors else None
            for k in ("frozen","shot_volume_proxy","shot_blend")}}

def main():
    from datetime import datetime
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--freeze",action="store_true")
    p.add_argument("--replay-model-only",action="store_true")
    p.add_argument("--settle",type=Path)
    a=p.parse_args();get=lambda n:json.loads((a.root/(n+".json")).read_text())
    sched=get("full_schedule")["games"];cache=get("full_cache")["rows"]
    if a.settle:
        d=settle_points(json.loads(a.settle.read_text()),sched,cache,get("full_actual")["records"])
    else:
        with (a.root/"espn_player_box_2027.csv").open() as f:proof,games=prepare(csv.DictReader(f),sched,cache)
        if a.replay_model_only:
            archives=[(stamp(t),get(ref)["predictions"]) for ref,t in get("refs_times").items()]
            d=replay_forecasts(archives,sched,cache,get("full_actual")["records"],proof,games)
        else:
            d=(freeze(get("current_pinned")["predictions"],sched,proof,games,datetime.now(ET)) if a.freeze
               else exact_lines(get("standard_archive")["records"],sched,cache,proof,games))
    print(json.dumps(d,indent=2))

if __name__=="__main__":
    main()
