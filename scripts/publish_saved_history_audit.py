"""Automatically rebuild the read-only saved-prop archive; no network or grading writes.

Rows from different model archives overlap. Preserve original stored decisions and
source references, distinguish verified evidence from legacy labels, and replay
only earlier exact same-player/game/stat thresholds. This report is not training
data, a calibrated probability, an actual entry, or a complete provider board.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from iphone_bot import nba_prospective_comparisons as exact
from iphone_bot import publish_goblin_candidates as goblin
from scripts.audit_nfl_prospective_calibration import observation
from scripts.nfl_csv_storage import open_csv

ROOT = Path(__file__).resolve().parents[1]
DEST = Path("docs/dames-picks/history-audit")
SCHEMA = "DAMES_ALL_HISTORY_AUDIT_LIVE_V2"
FIELDS = ["start_utc","player","player_id","team","game","stat","tier","side",
          "line","projection","actual","result","alternate_line","alternate_result",
          "replay_status","captured_at","original_row","evidence","alternate_reference","stored_grade"]
CHUNK = 1500
SIDES = {"MORE":"More","LESS":"Less","OVER":"More","UNDER":"Less","PASS":"Pass","NO_LEAN":"Pass"}
FINAL = {"NBA_CDN_FINAL","ESPN_FINAL"}
PLAYED = {"win","loss","push"}
NBA = [
    ("nba-primary","NBA primary frozen picks","docs/lagged_matchup_all_market_ledger.json"),
    ("nba-baseline","NBA baseline research","docs/frozen_baseline_pregame_line_grades.json"),
    ("nba-early","NBA early standard research","docs/standard_quote_ai_research_archive.json"),
    ("nba-legacy","NBA older mixed-tier research","docs/prizepicks_research_ledger.json"),
    ("nba-points","NBA points-only challenger","docs/lagged_matchup_points_ledger.json"),
]
OLD_QUOTES = "docs/prizepicks_pregame_line_archive.json"
NFL_FILES = ["docs/nfl/data/pp_graded_2026.csv","docs/nfl/data/pp_grading_pending_2026.csv"]
NFL_SCHEDULE = "docs/nfl/data/schedule_2026.json"
NFL_HEALTH = "docs/nfl/data/grading_health_2026.json"


def read(root, path):
    return json.loads((root/path).read_text())


def number(v):
    if isinstance(v,bool) or v is None or v=="":
        return None
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (TypeError,ValueError):
        return None


def timestamp(v):
    return exact.moment(v)


def utc(v):
    t=timestamp(v)
    return t.astimezone(dt.timezone.utc).isoformat() if t else None


def side(v):
    return SIDES.get(str(v or "").upper())


def stored_status(v):
    value=str(v or "").upper()
    if value in ("WIN","HIT"):return "win"
    if value in ("LOSS","MISS"):return "loss"
    if value in ("PUSH","VERIFIED_PUSH"):return "push"
    if value in ("PASS","NO_LEAN"):return "pass"
    if "EXCLUDED" in value:return "excluded"
    if "VOID" in value or value in ("DNP","INACTIVE"):return "void"
    if "CONFLICT" in value or "QUARANTIN" in value:return "excluded"
    return "pending"


def result(actual,line,direction):
    if actual is None or line is None or direction not in ("More","Less"):
        return None
    if actual==line:return "push"
    return "win" if (actual>line)==(direction=="More") else "loss"


def new_row(*,start,player,pid,team,game,stat,tier,direction,line,projection,actual,
            grade,captured,reference,stored,evidence="original_evidence_insufficient",final_ids=(),game_id=None):
    return dict(start=utc(start),player=str(player or ""),pid=str(pid or ""),
                team=str(team or ""),game=str(game or ""),stat=str(stat or ""),tier=tier,
                side=side(direction),line=number(line),projection=number(projection),
                actual=number(actual),result=grade,captured=utc(captured),reference=reference,
                stored=str(stored or ""),evidence=evidence,final_ids=tuple(sorted(set(str(x) for x in final_ids if x))),
                game_id=str(game_id or ""),alt=None,alt_result=None,alt_reference=None,replay="not_evaluated")


def pretip(r):
    return bool(r["pid"] and r["team"] and r["game"] and r["stat"] and r["start"] and r["captured"]
                and timestamp(r["captured"])<timestamp(r["start"]) and r["line"] is not None and r["line"]>=0)


def checked_played(r):
    return pretip(r) and r["result"] in PLAYED and result(r["actual"],r["line"],r["side"])==r["result"]


def key(r):
    return (r["pid"],r["team"],r["game"],r["start"],r["stat"])


def easier(candidate, row):
    return candidate < row["line"] if row["side"]=="More" else candidate > row["line"]


def nba_old(dataset, r, ref):
    kind=dataset
    # Preserve each source's own label. Unknown direction stays unknown; do not
    # reconstruct historical choices by taking the sign of today's projection.
    p=r.get("estimated_hit_chance") or {}
    if not isinstance(p,dict):p={}
    tier="unknown"
    direction=r.get("modeled_direction") or p.get("modeled_direction") or r.get("ai_direction") or r.get("direction")
    capture=r.get("captured_at") or r.get("frozen_at") or r.get("locked_at")
    projection=r.get("projection",r.get("model_projection",r.get("combined_projection")))
    actual=r.get("verified_actual",r.get("actual"))
    grade=r.get("grade_status") or r.get("grade") or r.get("result") or r.get("status")
    source=r.get("verified_final_source") or r.get("final_source") or r.get("grade_source")
    gid=r.get("verified_source_game_id") or r.get("source_game_id")
    proof=False
    if kind=="nba-primary":
        tier="standard" if r.get("pickem_tier")=="standard" and r.get("standard_line_two_sided_verified") is True else "unknown"
        observed=timestamp(r.get("market_updated"))
        proof=bool(tier=="standard" and r.get("research_only") is True and observed and timestamp(capture) and observed<=timestamp(capture))
    elif kind=="nba-baseline":
        tier=r.get("quote_tier","unknown")
        clocks=[timestamp(r.get(k)) for k in ("model_captured_at","quote_observed_at","provider_snapshot_at","locked_at")]
        proof=bool(r.get("not_a_wager") is True and tier=="standard" and all(clocks)
                   and clocks[0]<=clocks[1]<=clocks[3] and clocks[2]<=clocks[3])
    elif kind=="nba-early":
        tier="standard" if r.get("more_tier")==r.get("less_tier")=="standard" else "unknown"
        observed,model,freeze=map(timestamp,(r.get("observed_at"),r.get("model_generated_at"),capture))
        proof=bool(tier=="standard" and r.get("research_only") is True and observed and model and freeze
                   and model<=freeze and observed<=freeze and r.get("source_snapshot"))
    elif kind=="nba-legacy":
        tier=r.get("tier") or r.get("odds_type") or r.get("quote_tier") or (
            r.get("more_tier") if r.get("more_tier")==r.get("less_tier") else None) or "unknown"
    if tier not in ("standard","goblin","demon"):tier="unknown"
    status=stored_status(grade)
    if side(direction)=="Pass":status="pass"
    hit=r.get("model_direction_hit",r.get("direction_hit",r.get("direction_correct")))
    computed=result(number(actual),number(r.get("line")),side(direction))
    if status=="pending" and ("GRADED" in str(grade).upper() or str(grade).upper()=="SETTLED"):
        if computed is not None and (computed=="push" or type(hit) is bool and hit==(computed=="win")):
            status=computed
        elif type(hit) is bool:
            status="win" if hit else "loss"
    out=new_row(start=r.get("start"),player=r.get("player"),pid=r.get("player_id"),team=r.get("team"),
                game=r.get("game"),stat=r.get("stat"),tier=tier,direction=direction,line=r.get("line"),
                projection=projection,actual=actual,grade=status,captured=capture,reference=ref,stored=grade,final_ids=[gid])
    if proof and source in FINAL and gid and checked_played(out):
        out["evidence"]="verified_original_final"
    elif status in PLAYED:
        out["evidence"]="stored_outcome_unverified"
    return out


def exact_grade(r, outcome):
    if not isinstance(outcome,dict):
        return "pending",None,()
    status=outcome.get("status")
    if status=="GRADED_RESEARCH":
        final_ids=[e.get("source_game_id") for e in outcome.get("final_evidence",[])
                   if isinstance(e,dict) and e.get("source") in FINAL and e.get("source_row_sha256")]
        label={"HIT":"win","MISS":"loss","PUSH":"push","PASS":"pass"}.get(outcome.get("direction_result"))
        if final_ids and label and outcome.get("side")==r["side"]:
            return label,number(outcome.get("actual")),final_ids
    elif status in ("VOID_VERIFIED_DNP","EXCLUDED_VERIFIED_TRANSFER") and outcome.get("final_evidence"):
        return "void" if status=="VOID_VERIFIED_DNP" else "excluded",None,()
    elif status=="CONFLICTING_FINAL_EVIDENCE":
        return "excluded",None,()
    return "pending",None,()


def unique_index(rows, field):
    result={}
    for row in rows:
        k=row.get(field)
        if not k:continue
        result[k]=row if k not in result else None
    return result


def current_exact(root):
    archive=read(root,exact.ARCHIVE)
    records=exact.validate_archive(archive)
    report=read(root,exact.REPORT)
    outcomes=unique_index(report.get("outcomes",[]),"comparison_id")
    rows=[]
    for uid,r in records.items():
        q=r["quote"];x=q["model_attachment"];o=outcomes.get(uid)
        grade,actual,ids=exact_grade(r,o)
        out=new_row(start=x["forecast_start"],player=x["forecast_player"],pid=x["player_id"],team=x["team"],
            game=x["forecast_game"],game_id=q["canonical_game_id"],stat=x["stat"],tier="standard",
            direction=r["side"],line=q["line"],projection=x["projection"],actual=actual,grade=grade,
            captured=r["frozen_at"],reference=str(exact.ARCHIVE)+"#"+uid,
            stored=(o or {}).get("status"),final_ids=ids)
        if checked_played(out) and ids:
            out["evidence"]="verified_original_final"
        elif grade in PLAYED:
            out["result"]="excluded"
        rows.append(out)
    return rows


def current_goblins(root):
    ledger=read(root,goblin.LEDGER)
    _,records=goblin.validate_ledger(ledger)
    outcomes=unique_index(ledger["settlements"],"id")
    rows=[]
    for uid,r in records.items():
        c=r["candidate"];o=outcomes.get(uid) or {}
        same=(o.get("player_id")==c["player_id"] and o.get("game_id")==c["game_id"]
              and o.get("stat")==c["stat"] and o.get("line")==c["line"] and o.get("side")==c["side"]
              and timestamp(o.get("start"))==timestamp(c["start"])
              and timestamp(o.get("frozen_at"))==timestamp(r["frozen_at"]))
        ids=[e.get("source_game_id") for e in o.get("final_evidence",[])
             if isinstance(e,dict) and e.get("source") in FINAL and e.get("source_row_sha256")] if same else []
        grade=o.get("status") if same else "pending"
        if grade not in PLAYED|{"void","pending","overdue","conflicting"}:grade="pending"
        if grade in ("overdue","conflicting"):grade="pending" if grade=="overdue" else "excluded"
        out=new_row(start=c["start"],player=c["player"],pid=c["player_id"],team=c["team"],game=c["fixture"],
            game_id=c["game_id"],stat=c["stat"],tier="goblin",direction=c["side"],line=c["line"],
            projection=c["projection"],actual=o.get("actual") if same else None,grade=grade,
            captured=r["frozen_at"],reference=str(goblin.LEDGER)+"#"+uid,stored=o.get("status"),final_ids=ids,
            evidence="verified_offered_side")
        if checked_played(out) and ids:
            out["evidence"]="verified_offered_side_and_final"
        elif grade in PLAYED:
            out["result"]="excluded"
        rows.append(out)
    return rows


def nba_replay(rows, old_quotes, current):
    # Older archived tier tags do not prove an available More/Less side.
    by_old=defaultdict(list)
    for q in old_quotes:
        line=number(q.get("line"));obs=timestamp(q.get("observed_at"));saved=timestamp(q.get("source_generated_at"));tip=timestamp(q.get("starts_at"))
        if (q.get("tier")=="goblin" and q.get("source")=="independent_prizepicksapi_com" and q.get("is_demo") is False
                and line is not None and line>=0 and obs and saved and tip and obs<=saved<tip and q.get("id")):
            by_old[(q.get("player"),q.get("team"),q.get("game"),utc(q.get("starts_at")),q.get("stat"))].append((line,saved,q["id"]))
    by_actual=defaultdict(list)
    for row in current:
        if checked_played(row) and row["evidence"]=="verified_offered_side_and_final":
            by_actual[key(row)].append(row)
    for row in rows:
        if row["tier"]=="goblin":row["replay"]="already_goblin";continue
        if row["tier"]!="standard":row["replay"]="original_tier_unverified" if row["tier"]=="unknown" else "not_standard";continue
        if row["result"] not in PLAYED:row["replay"]="no_settled_result";continue
        if not checked_played(row) or row["evidence"]!="verified_original_final":
            row["replay"]="original_evidence_insufficient";continue
        at=timestamp(row["captured"])
        # Choose based on earlier contract and direction, never by which wins.
        offered=[g for g in by_actual[key(row)] if g["side"]==row["side"]
                 and timestamp(g["captured"])<=at and easier(g["line"],row)
                 and (not row["game_id"] or row["game_id"]==g["game_id"])]
        if offered:
            g=min(offered,key=lambda q:(q["line"] if row["side"]=="More" else -q["line"],q["captured"],q["reference"]))
            if row["actual"]==g["actual"] and set(row["final_ids"])&set(g["final_ids"]):
                row.update(alt=g["line"],alt_result=result(row["actual"],g["line"],row["side"]),
                           alt_reference=g["reference"],replay="verified_side")
            else:row["replay"]="conflicting_final_evidence"
            continue
        qs=[q for q in by_old[(row["player"],row["team"],row["game"],row["start"],row["stat"])]
            if q[1]<=at and easier(q[0],row)]
        if not qs:
            row["replay"]="no_earlier_easier_quote";continue
        line,saved,uid=min(qs,key=lambda q:(q[0] if row["side"]=="More" else -q[0],q[1],q[2]))
        row.update(alt=line,alt_result=result(row["actual"],line,row["side"]),
                   alt_reference=OLD_QUOTES+"#"+uid,replay="historical_tier_side_unverified")


def nfl_key(r):
    return (str(r.get("game_id") or ""),str(r.get("player_id") or ""),r.get("team"),r.get("target"),
            number(r.get("line")),utc(r.get("captured_at")),side(r.get("pick")))


def nfl_rows(root):
    games={g["game_id"]:g for g in read(root,NFL_SCHEDULE)["games"]}
    invalid={nfl_key(x) for x in read(root,NFL_HEALTH).get("standard_invalid_fixture_records",[])}
    rows=defaultdict(list)
    for path in NFL_FILES:
        with open_csv(root/path) as stream:
            for i,r in enumerate(csv.DictReader(stream),1):
                game=games.get(r.get("game_id"),{})
                tier=r.get("odds_type") if r.get("odds_type") in ("standard","goblin","demon") else "unknown"
                label=r.get("grade_status")
                grade=stored_status(label)
                direction=side(r.get("pick"));actual=number(r.get("actual"));line=number(r.get("line"))
                computed=result(actual,line,direction)
                if label=="graded":
                    actual_side="Push" if computed=="push" else ("More" if actual is not None and line is not None and actual>line else "Less")
                    agrees=bool(computed and r.get("result")==actual_side and (
                        r.get("won") in ("",None) if computed=="push" else number(r.get("won"))==int(computed=="win")))
                    grade=computed if agrees else "excluded"
                elif r.get("result")=="Void":grade="void"
                if nfl_key(r) in invalid or "quarantin" in str(label).lower():grade="excluded"
                out=new_row(start=game.get("kickoff_utc"),player=r.get("player"),pid=r.get("player_id"),team=r.get("team"),
                    game=r.get("game_id"),game_id=r.get("game_id"),stat=r.get("target"),tier=tier,direction=direction,
                    line=line,projection=r.get("proj"),actual=actual,grade=grade,captured=r.get("captured_at"),
                    reference=path+"#record-"+str(i),stored=label)
                identity_ok=(pretip(out) and game.get("status")=="final" and
                             {r.get("team"),r.get("opponent")}=={game.get("home"),game.get("away")})
                if identity_ok and checked_played(out):
                    out["evidence"]="stored_exact_fixture_outcome"
                    if tier=="standard":
                        try:
                            o,reason=observation(r,games)
                            if o and o["evidence_cohort"].startswith("event_attested/"):
                                out["evidence"]="event_attested_original"
                        except (ValueError,KeyError,TypeError,AttributeError):pass
                elif grade in PLAYED:
                    out["evidence"]="stored_outcome_unverified"
                if grade=="excluded":out["evidence"]="quarantined_or_conflicting"
                rows[tier].append(out)
    alts=defaultdict(list)
    for a in rows["goblin"]:
        if checked_played(a) and a["evidence"]=="stored_exact_fixture_outcome":
            alts[key(a)].append(a)
    for row in rows["standard"]:
        if row["result"] not in PLAYED:row["replay"]="no_settled_result";continue
        if not checked_played(row) or row["evidence"] not in ("stored_exact_fixture_outcome","event_attested_original"):
            row["replay"]="original_evidence_insufficient";continue
        earlier=[a for a in alts[key(row)] if timestamp(a["captured"])<=timestamp(row["captured"])
                 and a["side"]==row["side"] and easier(a["line"],row)]
        if not earlier:row["replay"]="no_earlier_easier_quote";continue
        a=min(earlier,key=lambda q:(q["line"] if row["side"]=="More" else -q["line"],q["captured"],q["reference"]))
        if a["actual"]!=row["actual"]:
            row["replay"]="conflicting_final_evidence";continue
        row.update(alt=a["line"],alt_result=result(row["actual"],a["line"],row["side"]),
                   alt_reference=a["reference"],replay="historical_tier_side_unverified")
    for tier in ("goblin","demon","unknown"):
        for row in rows[tier]:row["replay"]="already_goblin" if tier=="goblin" else "not_standard"
    return rows


def compact(r):
    return [r[k] for k in ("start","player","pid","team","game","stat","tier","side","line","projection","actual",
                          "result","alt","alt_result","replay","captured","reference","evidence","alt_reference","stored")]


def json_bytes(value):
    return (json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n").encode()


def build(root, source_commit, now):
    groups=[]
    nba_rows=[]
    for id,title,path in NBA:
        rows=read(root,path)["records"]
        normalized=[nba_old(id,r,path+"#record-"+str(i)) for i,r in enumerate(rows,1)]
        groups.append((id,title,normalized,[path,OLD_QUOTES],"Stored original rows; evidence and replay eligibility are separate."))
        nba_rows.extend(normalized)
    x=current_exact(root);g=current_goblins(root)
    groups.extend([
        ("nba-exact","NBA recent exact-line research",x,[str(exact.ARCHIVE),str(exact.REPORT)],"Validated original quote receipts; includes passes, exclusions and pending."),
        ("nba-goblin","NBA frozen Goblin forecasts",g,[str(goblin.LEDGER),str(goblin.REPORT)],"Actual offered-side evidence; pending is not a loss.")
    ])
    nba_replay(nba_rows+x+g,read(root,OLD_QUOTES)["quotes"],g)
    nfl=nfl_rows(root)
    for tier in ("standard","goblin","demon","unknown"):
        if tier!="unknown" or nfl[tier]:
            groups.append(("nfl-"+tier,"NFL "+tier+" archive",nfl[tier],NFL_FILES+[NFL_SCHEDULE,NFL_HEALTH],
                "Older alternate tier labels do not prove side availability. Wrong-fixture rows are excluded, not relabelled."))
    files={};datasets=[]
    for id,title,rows,sources,note in groups:
        chunks=[]
        for offset in range(0,len(rows),CHUNK):
            payload=json_bytes([compact(row) for row in rows[offset:offset+CHUNK]])
            digest=hashlib.sha256(payload).hexdigest()
            name=f"{id}-{offset//CHUNK+1}-{digest[:16]}.json"
            files[name]=payload
            chunks.append(dict(path="history-audit/"+name,sha256=digest,rows=min(CHUNK,len(rows)-offset)))
        counts=Counter(row["result"] for row in rows)
        replay=Counter(row["replay"] for row in rows)
        datasets.append(dict(id=id,title=title,rows=len(rows),chunks=chunks,counts=dict(counts),
            replay_counts=dict(replay),sources=sources,note=note))
    manifest=dict(schema=SCHEMA,source_commit=source_commit,as_of=now.isoformat(),fields=FIELDS,datasets=datasets,
        total_rows=sum(d["rows"] for d in datasets),notes=["Overlapping archives; counts are not unique predictions.",
            "Only earlier saved exact thresholds are replayed. Verified offered sides are distinct from tier-only history.",
            "Stored research outcomes are not all independently verified and never enter training from this explorer."],
        additional=[dict(label=label,path=path,rows=None) for label,path in (
            ("Projection-only outcomes","docs/ai_forecast_actual_ledger.json"),
            ("Recent model forecast and quote versions","data/model_lab/frozen_v2"),
            ("Earlier model forecast and quote versions","data/model_lab/frozen"),
            ("Paper sportsbook picks","docs/paper_pick_ledger.json"),
            ("Full-game forecasts","docs/game_predictions.json"),
            ("Additional projection challengers","docs/projection_upgrade_ledger.json"))])
    return manifest,files


def publish(root, source_commit, now):
    if not re.fullmatch(r"[0-9a-f]{40}",source_commit):raise ValueError("Exact source commit required")
    manifest,files=build(root,source_commit,now)
    dest=root/DEST;dest.mkdir(parents=True,exist_ok=True)
    for name,payload in files.items():
        path=dest/name
        if not path.exists() or path.read_bytes()!=payload:
            tmp=path.with_suffix(".tmp");tmp.write_bytes(payload);tmp.replace(path)
    path=dest/"manifest.json";tmp=path.with_suffix(".tmp")
    tmp.write_bytes(json_bytes(manifest));tmp.replace(path)
    # Content-addressed chunks bind every browser read to the manifest.
    for old in dest.glob("*.json"):
        if old.name!="manifest.json" and old.name not in files:old.unlink()
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-commit",required=True)
    args=parser.parse_args()
    m=publish(ROOT,args.source_commit,dt.datetime.now(dt.timezone.utc))
    print("Saved history audit:",m["total_rows"],"source rows in",len(m["datasets"]),"datasets")


if __name__=="__main__":
    main()
