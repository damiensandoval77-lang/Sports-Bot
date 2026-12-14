"""Recover missing standard NFL final actuals from fully reconciled plays.

No invented participation, no missing-row zero, no forecast rewrites. Player
and team playstats share nflverse lineage; positive PFR snaps are separate
participation evidence. A full official gamebook remains the escalation path
for unreconciled plays, fantasy components, or missing participation.
"""
import csv
import gzip
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from nfl_verified_participation import (REGISTRY_SOURCE, SNAP_SOURCE, download, integer,
                                        build_receipts, verified_offensive_snaps)
from nfl_reviewed_dnp import scope_key, timestamp
from nfl_pbp_fantasy_extras import (PLAYER_SOURCE,FANTASY_EXTRA_FIELDS,PLAYER_COLUMNS,
                                    prove_zero_extras,verified_zero_extra_score)

ROOT=Path("docs/nfl/data")
FILE="verified_pbp_standard_actuals_2026.json"
HEALTH="player_recovery_health_2026.json"
SCHEMA="NFL_RECONCILED_PBP_STANDARD_ACTUALS_V1"
PBP="https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2026.csv.gz"
TEAM="https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2026.csv"
SOURCES=(PBP,TEAM,REGISTRY_SOURCE,SNAP_SOURCE)
GROUPS={"passing":("attempts","completions","passing_yards","passing_tds","passing_interceptions"),
        "rushing":("carries","rushing_yards","rushing_tds"),
        "receiving":("targets","receptions","receiving_yards","receiving_tds")}
TARGET_FIELDS={"PASS_ATT":("attempts",),"PASS_CMP":("completions",),"PASS_YDS":("passing_yards",),
               "PASS_TD":("passing_tds",),"PASS_INT":("passing_interceptions",),
               "RUSH_ATT":("carries",),"RUSH_YDS":("rushing_yards",),"REC":("receptions",),
               "TGT":("targets",),"REC_YDS":("receiving_yards",),
               "RUSH_REC_YDS":("rushing_yards","receiving_yards"),
               "PASS_RUSH_YDS":("passing_yards","rushing_yards"),
               "ANY_TD":("rushing_tds","receiving_tds")}
PBP_COLUMNS={"game_id","play_id","home_team","away_team","season_type","week","posteam",
             "total_home_score","total_away_score","play_type","two_point_attempt",
             "pass_attempt","sack","complete_pass","interception","pass_touchdown",
             "rush_attempt","rush_touchdown","passing_yards","rushing_yards","receiving_yards",
             "passer_player_id","rusher_player_id","receiver_player_id",
             "lateral_reception","lateral_rush","lateral_receiver_player_id","lateral_rusher_player_id"}
TEAM_COLUMNS={"game_id","season","week","season_type","team","opponent_team"}|set(sum(GROUPS.values(),()))


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def rows(blob,columns,compressed=False,game_ids=None,optional=()):
    stream=gzip.GzipFile(fileobj=io.BytesIO(blob)) if compressed else io.BytesIO(blob)
    with io.TextIOWrapper(stream,encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if not columns.issubset(reader.fieldnames or ()):
            raise ValueError("Incomplete PBP recovery source schema: "+",".join(sorted(columns-set(reader.fieldnames or ()))))
        selected=set(columns)|set(optional).intersection(reader.fieldnames or ())
        return [{k:row[k] for k in selected} for row in reader
                if game_ids is None or row.get("game_id") in game_ids]


def id_ok(x):
    return isinstance(x,str) and bool(re.fullmatch(r"00-\d+",x))


def present(x):
    return x not in (None,"","NA","NaN","nan")


def vector(row,fields):
    values=[integer(row.get(k)) for k in fields]
    if any(v is None or (v<0 and not k.endswith("_yards")) for k,v in zip(fields,values)):
        return None
    return values


def event_totals(events,width):
    sums=defaultdict(lambda:[0]*width)
    seen=set()
    for event in events:
        if not isinstance(event,dict) or type(event.get("play_id")) is not int or event["play_id"] in seen or not id_ok(event.get("player_id")):
            raise ValueError("Invalid or duplicate PBP event identity")
        values=event.get("values")
        if not isinstance(values,list) or len(values)!=width or any(type(x) is not int for x in values):
            raise ValueError("Incomplete event vector")
        seen.add(event["play_id"])
        p=sums[event["player_id"]]
        for i,v in enumerate(values):p[i]+=v
    return dict(sums)


def game_plays(pbp,game):
    if len(pbp)<80:
        return None
    for p in pbp:
        if (p.get("game_id")!=game["game_id"] or p.get("home_team")!=game["home"]
                or p.get("away_team")!=game["away"] or p.get("season_type")!="REG"
                or integer(p.get("week"))!=game["week"] or integer(p.get("play_id")) is None):
            return None
    ids=[integer(p["play_id"]) for p in pbp]
    if len(ids)!=len(set(ids)):
        return None
    ordered=sorted(pbp,key=lambda p:integer(p["play_id"]))
    last=next((p for p in reversed(ordered) if integer(p.get("total_home_score")) is not None
               and integer(p.get("total_away_score")) is not None),None)
    if not last or (integer(last["total_home_score"]),integer(last["total_away_score"]))!=(game["home_score"],game["away_score"]):
        return None
    return ordered


def group_events(plays,team,group):
    """Fail a whole group on missing IDs, flags, or ambiguous laterals."""
    events=[]
    for p in plays:
        if p.get("posteam")!=team or p.get("play_type") not in ("pass","run","qb_kneel","qb_spike"):
            continue
        two=integer(p.get("two_point_attempt"))
        if two==1:continue
        if two!=0:return None
        pass_flag,rush_flag,sack=map(lambda k:integer(p.get(k)),("pass_attempt","rush_attempt","sack"))
        if group=="rushing":
            if p["play_type"] not in ("run","qb_kneel"):continue
            if rush_flag!=1:return None
            if integer(p.get("lateral_rush"))==1 or present(p.get("lateral_rusher_player_id")):return None
            pid=p.get("rusher_player_id")
            values=[1,integer(p.get("rushing_yards")),integer(p.get("rush_touchdown"))]
        else:
            if p["play_type"] not in ("pass","qb_spike"):continue
            if sack==1:continue
            if pass_flag!=1 or sack!=0:return None
            cmp,td,inter=map(lambda k:integer(p.get(k)),("complete_pass","pass_touchdown","interception"))
            if any(v not in (0,1) for v in (cmp,td,inter)) or td>cmp or cmp+inter>1:return None
            if group=="passing":
                pid=p.get("passer_player_id")
                y=integer(p.get("passing_yards")) if cmp else 0
                values=[1,cmp,y,td,inter]
            else:
                if integer(p.get("lateral_reception"))==1 or present(p.get("lateral_receiver_player_id")):return None
                pid=p.get("receiver_player_id")
                # A spike/throwaway without an identified target is not a
                # receiving opportunity. Aggregate targets must still match.
                if not present(pid) and not cmp:continue
                y=integer(p.get("receiving_yards")) if cmp else 0
                values=[1,cmp,y,td]
        if not id_ok(pid) or any(v is None for v in values):return None
        events.append({"play_id":integer(p["play_id"]),"player_id":pid,"values":values})
    return events


def verify_group(proof,group,candidate):
    """Reconcile all event identities to the independent player table and team totals."""
    fields=GROUPS[group]
    if proof.get("fields")!=list(fields) or not isinstance(proof.get("events"),list):
        return None
    if not proof["events"]:return None
    try: actuals=event_totals(proof["events"],len(fields))
    except (ValueError,TypeError,KeyError):return None
    zero=[0]*len(fields)
    if (not isinstance(proof.get("team_totals"),list) or len(proof["team_totals"])!=len(fields)
            or any(type(v) is not int for v in proof["team_totals"])
            or any(sum(v[i] for v in actuals.values())!=proof["team_totals"][i] for i in range(len(fields)))):
        return None
    peers=proof.get("verified_peer_vectors")
    if not isinstance(peers,dict) or not peers or candidate in peers:return None
    if any(not id_ok(pid) or vals!=actuals.get(pid,zero) for pid,vals in peers.items()):return None
    if set(actuals)-set(peers)-{candidate}:return None
    value=actuals.get(candidate,zero)
    if proof.get("candidate_values")!=value:return None
    if any(v<0 and not f.endswith("_yards") for f,v in zip(fields,value)):return None
    return dict(zip(fields,value))


def prove_group(plays,team,group,candidate,team_row,box):
    events=group_events(plays,team,group)
    fields=GROUPS[group]
    totals=vector(team_row,fields)
    if events is None or totals is None:return None
    peers={pid:vector(player,fields) for pid,player in box.items() if player.get("team")==team and pid!=candidate}
    if any(vals is None for vals in peers.values()):return None
    actuals=event_totals(events,len(fields))
    proof={"fields":list(fields),"events":events,"team_totals":totals,
           "verified_peer_vectors":peers,"candidate_values":actuals.get(candidate,[0]*len(fields))}
    return proof if verify_group(proof,group,candidate) is not None else None


def verify_record(record,game):
    unsigned={k:v for k,v in record.items() if k!="receipt_sha256"}
    if record.get("receipt_sha256")!=digest(unsigned):raise ValueError("PBP receipt digest mismatch")
    if (not game or game.get("status")!="final" or record.get("game_id")!=game["game_id"]
            or record.get("home_score")!=game["home_score"] or record.get("away_score")!=game["away_score"]
            or record.get("team") not in (game["home"],game["away"])
            or record.get("position") not in ("QB","RB","FB","WR","TE")
            or not id_ok(record.get("player_id")) or not record.get("player")):
        raise ValueError("PBP recovery fixture or player identity invalid")
    at=timestamp(record.get("observed_at")); tip=timestamp(game.get("kickoff_utc"))
    if not at or not tip or not tip<at<=datetime.now(timezone.utc):raise ValueError("PBP recovery time invalid")
    proof=record.get("offensive_participation")
    if not verified_offensive_snaps(record,game["game_id"]):raise ValueError("Missing exact positive-snap evidence")
    hashes=record.get("source_sha256",{})
    if (set(hashes)!=set(SOURCES) or any(not re.fullmatch(r"[a-f0-9]{64}",str(v)) for v in hashes.values())
            or hashes[REGISTRY_SOURCE]!=proof["identity_sha256"] or hashes[SNAP_SOURCE]!=proof["snap_sha256"]):
        raise ValueError("Incomplete PBP recovery source evidence")
    groups=record.get("groups",{})
    values={}
    if not groups or not set(groups).issubset(GROUPS):raise ValueError("Missing PBP group proofs")
    for group,p in groups.items():
        v=verify_group(p,group,record["player_id"])
        if v is None:raise ValueError("PBP player/team reconciliation failed")
        values.update(v)
    fantasy_score=None
    if "fantasy_zero_extras" in record:
        fantasy_score=verified_zero_extra_score(record["fantasy_zero_extras"],values,record["player_id"])
        if fantasy_score is None:raise ValueError("Unreconciled fantasy extras")
    result={}
    for m in record.get("standard_markets",[]):
        fields=TARGET_FIELDS.get(m.get("target"))
        expected=(fantasy_score if m.get("target")=="FPTS" else
                  sum(values[k] for k in fields) if fields and all(k in values for k in fields) else None)
        row={**m,**{k:record[k] for k in ("game_id","player_id","team")}}
        scope=scope_key(row); captured=timestamp(m.get("captured_at"))
        if (expected is None or not scope or scope in result or not captured or captured>=tip
                or m.get("pick") not in ("More","Less")
                or type(m.get("actual")) not in (int,float) or m["actual"]!=expected):
            raise ValueError("Invalid exact standard PBP recovery scope")
        result[scope]=float(m["actual"])
    if not result:raise ValueError("Empty PBP recovery receipt")
    return result


def validate_document(document,schedule):
    if document.get("schema")!=SCHEMA or document.get("season")!=2026 or not isinstance(document.get("records"),list):
        raise ValueError("Invalid PBP recovery document")
    result={}
    for record in document["records"]:
        recovered=verify_record(record,schedule.get(record.get("game_id")))
        if set(result)&set(recovered):raise ValueError("Duplicate PBP recovery scope")
        result.update(recovered)
    return result


def load(root,schedule):
    path=Path(root)/FILE
    return validate_document(json.loads(path.read_text()),schedule) if path.exists() else {}


def build(pending,schedule,boxes,invalid,pbp,teams,participation,hashes,previous,now,
          weekly_players=(),weekly_player_sha256=None):
    original=validate_document(previous,schedule)
    records=list(previous["records"])
    by_game=defaultdict(list)
    by_team=defaultdict(list)
    for p in pbp:by_game[p["game_id"]].append(p)
    for t in teams:by_team[t["game_id"],t["team"]].append(t)
    player_rows=defaultdict(list)
    for row in weekly_players:
        player_rows[row.get("game_id"),row.get("team")].append(row)
    grouped=defaultdict(list)
    for row in pending:
        if row.get("odds_type")=="standard" and row.get("grade_status") in ("player_not_in_verified_boxscore","missing_required_player_stat","unsupported_exact_fantasy_scoring"):
            grouped[row.get("game_id"),row.get("player_id")].append(row)
    diagnostics=[]
    for (gid,pid),markets in sorted(grouped.items()):
        first=markets[0]; game=schedule.get(gid); team=first.get("team")
        player={"player_id":pid,"team":team,"offensive_participation":participation.get((gid,pid))}
        why=None
        if not game or game.get("status")!="final" or gid not in boxes or gid in invalid:
            why="FINAL_GAME_OR_BOXSCORE_UNVERIFIED"
        elif team not in (game["home"],game["away"]) or not id_ok(pid):
            why="FIXTURE_OR_PLAYER_IDENTITY_INVALID"
        elif pid in boxes[gid] and boxes[gid][pid].get("team")!=team:
            why="EXISTING_PLAYER_ROW_IDENTITY_CONFLICT"
        elif not verified_offensive_snaps(player,gid):
            why="NO_VERIFIED_POSITIVE_OFFENSIVE_SNAPS"
        elif any(x.get("team")!=team or x.get("player")!=first.get("player") or x.get("position")!=first.get("position") for x in markets):
            why="FROZEN_PLAYER_IDENTITY_CONFLICT"
        elif first.get("position") not in ("QB","RB","FB","WR","TE"):
            why="POSITION_OUTSIDE_SCOPE"
        if why:
            diagnostics.append({"game_id":gid,"player_id":pid,"player":first.get("player"),"status":why,"pending_markets":[m.get("target") for m in markets]})
            continue
        p=game_plays(by_game[gid],game)
        ts=by_team[gid,team]
        opp=game["away"] if team==game["home"] else game["home"]
        if not p or len(ts)!=1 or integer(ts[0].get("season"))!=2026 or integer(ts[0].get("week"))!=game["week"] or ts[0].get("season_type")!="REG" or ts[0].get("opponent_team")!=opp:
            diagnostics.append({"game_id":gid,"player_id":pid,"player":first["player"],"status":"FINAL_PBP_OR_TEAM_SOURCE_INCOMPLETE","pending_markets":[m["target"] for m in markets]})
            continue
        groups={}
        values={}
        for group in GROUPS:
            proof=prove_group(p,team,group,pid,ts[0],boxes[gid])
            if proof is not None:
                observed=verify_group(proof,group,pid)
                # Existing fields are corroboration, not permission to replace
                # an actual. Reviewed gamebook placeholders for a held market
                # are explicitly not a verified value for that market.
                existing=boxes[gid].get(pid) or {}
                held=set(existing.get("excluded_recovery_targets",[]))
                if not existing.get("standard_recovery_only"):held=set()
                if any(integer(existing.get(k)) is not None and integer(existing[k])!=v
                       for k,v in observed.items()
                       if not (k=="targets" and "TGT" in held)):
                    continue
                groups[group]=proof
                values.update(observed)
        # The ordinary counting groups prove base fantasy components. Extras
        # require the complete independent team and all-player weekly tables
        # to allocate every nonnegative count to other identified players.
        fantasy_proof=None
        if any(row.get("target")=="FPTS" for row in markets) and weekly_player_sha256:
            fantasy_proof=prove_zero_extras(player_rows[gid,team],ts[0],game,team,pid,values,weekly_player_sha256)
        fantasy_score=(verified_zero_extra_score(fantasy_proof,values,pid) if fantasy_proof else None)
        scopes=[]
        unresolved=[]
        for row in markets:
            fields=TARGET_FIELDS.get(row.get("target"))
            scope=scope_key(row)
            if scope in original:continue
            cap=timestamp(row.get("captured_at"))
            actual=(fantasy_score if row.get("target")=="FPTS" else
                    sum(values[k] for k in fields) if fields and all(k in values for k in fields) else None)
            if actual is None or not scope or not cap or cap>=timestamp(game["kickoff_utc"]) or row.get("pick") not in ("More","Less"):
                unresolved.append(row.get("target"))
                continue
            scopes.append({**{k:row[k] for k in ("target","line","pick","captured_at")},"actual":actual})
        if scopes:
            record={**player,"game_id":gid,"player":first["player"],"position":first["position"],
                    "home_score":game["home_score"],"away_score":game["away_score"],"observed_at":now.isoformat(),
                    "source_sha256":hashes,"groups":groups,"standard_markets":scopes}
            if fantasy_proof and any(m["target"]=="FPTS" for m in scopes):
                record["fantasy_zero_extras"]=fantasy_proof
            record["receipt_sha256"]=digest(record)
            verify_record(record,game)
            records.append(record)
        diagnostics.append({"game_id":gid,"player_id":pid,"player":first["player"],
            "status":"RECOVERED_EXACT_PLAY_STATS" if scopes else "UNRECONCILED_OR_PROVIDER_COMPONENTS_PENDING",
            "verified_groups":sorted(groups),"recovered_markets":[m["target"] for m in scopes],"pending_markets":unresolved,
            "fantasy_extra_components":"VERIFIED_ZERO_RESIDUAL" if fantasy_proof else
                "INCOMPLETE_OR_NONZERO_RESIDUAL" if "FPTS" in unresolved else "NOT_REQUIRED"})
    document={"schema":SCHEMA,"season":2026,"records":records}
    validated=validate_document(document,schedule)
    report={"schema":"NFL_PLAYER_RECOVERY_DIAGNOSTICS_V1","season":2026,"observed_at":now.isoformat(),
            "source_sha256":hashes,"candidate_player_games":len(grouped),
            "new_scoped_actuals":len(validated)-len(original),"total_scoped_actuals":len(validated),
            "by_status":dict(sorted(Counter(d["status"] for d in diagnostics).items())),
            "records":diagnostics,"note":"Only reconciled plays and verified positive snaps can supply missing counting/yardage actuals. Fantasy also requires all extra scoring components to reconcile. No inferred DNP or injury/Reboot settlement."}
    return document,report


def run(root=ROOT):
    from reconcile_nfl_picks import read_csv,verified_boxscores,write_json_if_changed
    root=Path(root)
    schedule={g["game_id"]:g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
    if len(schedule)!=272:raise ValueError("Incomplete NFL schedule")
    pending=read_csv(root/"pp_grading_pending_2026.csv")
    pending=[r for r in pending if r.get("odds_type")=="standard" and r.get("grade_status") in ("player_not_in_verified_boxscore","missing_required_player_stat","unsupported_exact_fantasy_scoring")]
    prior=root/FILE
    previous=json.loads(prior.read_text()) if prior.exists() else {"schema":SCHEMA,"season":2026,"records":[]}
    validate_document(previous,schedule)
    if not pending:
        print("NFL PBP recovery: no pending standard player rows")
        return
    boxes,invalid=verified_boxscores(schedule,root/"boxscores")
    ids={r["game_id"] for r in pending}
    raw={url:download(url) for url in SOURCES}
    hashes={url:hashlib.sha256(raw[url]).hexdigest() for url in SOURCES}
    player_rows=[]; player_hash=None; fantasy_source_error=None
    if any(r.get("target")=="FPTS" for r in pending):
        try:
            blob=download(PLAYER_SOURCE)
            player_rows=rows(blob,PLAYER_COLUMNS,False,ids)
            player_hash=hashlib.sha256(blob).hexdigest()
        except (OSError,ValueError,UnicodeError,csv.Error) as exc:
            # A supplemental source failure must not erase valid counting
            # grades. Publish the successful subset and surface the failure.
            fantasy_source_error=type(exc).__name__
    now=datetime.now(timezone.utc)
    doc,report=build(pending,schedule,boxes,invalid,rows(raw[PBP],PBP_COLUMNS,True,ids),
        rows(raw[TEAM],TEAM_COLUMNS,False,ids,optional=FANTASY_EXTRA_FIELDS),
        build_receipts(raw[REGISTRY_SOURCE],raw[SNAP_SOURCE]),hashes,previous,now,player_rows,player_hash)
    report["fantasy_player_stats_source"]=PLAYER_SOURCE if player_hash else None
    report["fantasy_player_stats_sha256"]=player_hash
    report["fantasy_source_error"]=fantasy_source_error
    if doc!=previous:write_json_if_changed(prior,doc)
    # Avoid timestamp-only churn, but record every meaningful reason or source change.
    health=root/HEALTH
    if health.exists():
        old=json.loads(health.read_text())
        if {k:v for k,v in old.items() if k!="observed_at"}=={k:v for k,v in report.items() if k!="observed_at"}:
            report=old
    write_json_if_changed(health,report)
    print("NFL PBP recovery:",json.dumps({k:v for k,v in report.items() if k not in ("records","source_sha256")},sort_keys=True),flush=True)
    if fantasy_source_error:raise RuntimeError("Fantasy extra component source unavailable: "+fantasy_source_error)

if __name__=="__main__":run()
