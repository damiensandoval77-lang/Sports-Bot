"""Separate NFL prospective Goblin evaluation using the existing public relay.

No additional provider calls, backdated selections, calibrated claims or changes
to the standard model/grade ledger. Original frozen NFL predictions only.
"""
import datetime as dt
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import fmean

from iphone_bot import nfl_goblin_source as source
from iphone_bot.nba_prospective_comparisons import moment

SCHEMA = "NFL_GOBLIN_PROSPECTIVE_EVALUATION_V1"
LEDGER_KEY = "nfl_goblin_forecasts"
ROOT = Path(__file__).resolve().parents[1]
PLAYED = {"win", "loss", "push"}
FLOOR = .65
FIELDS = ("captured_at","season","week","game_id","player_id","player","position",
          "team","opponent","stat","target","line","odds_type","proj","pick","model_pct",
          "p_more","p_less","p_push","matchup_evidence","injury","projection_id",
          "provider_game_id","provider_start_time","provider_team")


def qualify(row, game, now):
    offer, reason = source.validate(row, game, now)
    if not offer:
        return None, reason
    try:
        ev = json.loads(row["matchup_evidence"])
        side = row["pick"]
        if side not in offer["sides"] or side not in ("More", "Less"):
            return None, "original_direction_not_offered"
        tip, cap, observed = map(moment, (game["kickoff_utc"], row["captured_at"], ev.get("observed_at")))
        if not all((tip, cap, observed)) or not observed <= cap <= now < tip or tip-now < dt.timedelta(minutes=2):
            return None, "not_current_pregame"
        if now-moment(offer["observed_at"]) > source.FRESH:
            return None, "stale_offer"
        if (ev.get("schema") != "NFL_OPPONENT_FEATURES_V2" or ev.get("calibrated") is not False
            or ev.get("research_only") is not True or ev.get("direction") != side.upper()
            or ev.get("method") not in ("NFL_MATCHUP_RESIDUAL_V2","NFL_MATCHUP_POISSON_V2","NFL_MATCHUP_DISTRIBUTION_V3")
            or not re.fullmatch(r"[0-9a-f]{64}", str(ev.get("artifact_sha256","")))
            or not isinstance(ev.get("model_id"),str) or not ev["model_id"]):
            return None, "unsupported_original_model"
        p = [source.num(ev.get("modeled_"+k+"_probability")) for k in ("more","less","push")]
        original = [source.num(row.get("p_"+k)) for k in ("more","less","push")]
        if (any(x is None or not 0<=x<=1 for x in p+original) or abs(sum(p)-1)>1e-8
            or any(abs(x-y)>1e-8 for x,y in zip(p,original))):
            return None, "invalid_original_distribution"
        raw = p[0 if side=="More" else 1]
        pct, selected = source.num(row.get("model_pct")), source.num(ev.get("selected_probability"))
        if pct is None or selected is None or abs(raw-pct/100)>1e-8 or abs(raw-selected)>1e-8:
            return None, "selected_probability_mismatch"
        if raw < FLOOR:
            return None, "below_raw_research_floor"
        proj = source.num(row.get("proj"))
        if proj is None or not row.get("player"):
            return None, "invalid_original_projection"
        roster = ev.get("pregame_roster_guard") or {}
        at = moment(roster.get("observed_at"))
        if (roster.get("schema")!="NFL_PREGAME_ROSTER_GUARD_V1" or roster.get("allowed") is not True
            or roster.get("game_id")!=row["game_id"] or roster.get("player_id")!=row["player_id"]
            or roster.get("team")!=row["team"] or roster.get("roster_team")!=row["team"]
            or roster.get("roster_status")!="ACT" or not at or not at<=cap
            or cap-at>dt.timedelta(hours=12) or roster.get("target_week")!=int(row["week"])
            or roster.get("season")!=int(row["season"])
            or not re.fullmatch(r"[0-9a-f]{64}",str(roster.get("source_sha256","")))
            or roster.get("source_url")!="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"
            or (ev.get("eligibility_context") or {}).get("playing_time_uncertain") is True
            or str(row.get("injury") or "").strip().lower() not in ("","none","nan","healthy","available")):
            return None, "availability_or_role_unverified"
        uid = source.digest([row["game_id"],row["player_id"],row["team"],row["target"],offer["line"]])
        return dict(id=uid, game_id=row["game_id"], player_id=row["player_id"], player=row["player"],
            team=row["team"], stat=row["target"], line=offer["line"], side=side, start=tip.isoformat(),
            captured_at=cap.isoformat(), observed_at=offer["observed_at"], projection=proj,
            raw_estimate=raw, push_probability=p[2], model=ev["model_id"], artifact=ev["artifact_sha256"],
            method=ev["method"], provider_projection_id=offer["provider_projection_id"],
            receipt_sha256=offer["receipt_sha256"], validated=False), None
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return None, "malformed_frozen_evidence"


def model_checks(records):
    """Reuse the public dashboard's actual NFL distribution/training validators."""
    if not records:
        return []
    code = """
require('./docs/dames-picks/feeds.js');
const {nflFutureEvidenceVerified,nflMatchupPreview}=globalThis.DamesPicksModel;
const rows=JSON.parse(require('fs').readFileSync(0,'utf8'));
console.log(JSON.stringify(rows.map(({row,start})=>{
 const p=nflMatchupPreview(row,start);
 return nflFutureEvidenceVerified(row,start)&&p!==null&&p.calibrated===false&&!p.playingTimeUncertain;
})));
"""
    values=json.loads(subprocess.check_output(["node","-e",code],cwd=ROOT,text=True,
        input=json.dumps([dict(row=r["row"],start=r["prediction"]["start"]) for r in records]),timeout=120))
    if not isinstance(values,list) or len(values)!=len(records) or any(type(v) is not bool for v in values):
        raise ValueError("NFL model validation did not reconcile")
    return values


def seal(r):
    return {**r,"sha256":source.digest(r)}


def validate_frozen(r, now):
    if not isinstance(r,dict) or r.get("sha256")!=source.digest({k:v for k,v in r.items() if k!="sha256"}):
        raise ValueError("Modified NFL Goblin frozen record")
    frozen=moment(r["frozen_at"])
    if not frozen or frozen>now:
        raise ValueError("Invalid NFL Goblin freeze clock")
    p,reason=qualify(r["row"],r["game"],frozen)
    if reason or p!=r["prediction"]:
        raise ValueError("Invalid frozen NFL offer/model receipt")


def enroll(ledger, matched, now, check=model_checks):
    saved={}
    for r in ledger.get(LEDGER_KEY,[]):
        validate_frozen(r,now)
        uid=r["prediction"]["id"]
        if uid in saved:raise ValueError("Duplicate NFL Goblin frozen contract")
        saved[uid]=r
    new,conflicts,holds={ },set(),Counter()
    for _,row,game in matched:
        p,reason=qualify(row,game,now)
        if reason:
            holds[reason]+=1
            continue
        r=seal(dict(frozen_at=now.isoformat(),prediction=p,
            row={k:row.get(k,"") for k in FIELDS},
            game={k:game.get(k) for k in ("game_id","home","away","kickoff_utc","status","week")}))
        uid=p["id"]
        if uid in new and new[uid]!=r:conflicts.add(uid)
        new[uid]=r
    holds["conflicting_contracts"]+=len(conflicts)
    candidates=[r for uid,r in sorted(new.items()) if uid not in conflicts]
    values=list(saved.values())+candidates
    verdicts=check(values)
    if len(verdicts)!=len(values) or not all(type(x) is bool for x in verdicts):
        raise ValueError("NFL Goblin model validator count mismatch")
    if not all(verdicts[:len(saved)]):
        raise ValueError("Original NFL model evidence no longer verifies")
    current=[]
    for r,ok in zip(candidates,verdicts[len(saved):]):
        if not ok:
            holds["production_model_validator_rejected"]+=1
            continue
        validate_frozen(r,now)
        p=r["prediction"]
        current.append(p)
        saved.setdefault(p["id"],r)
    if saved:ledger[LEDGER_KEY]=[saved[k] for k in sorted(saved)]
    return sorted(current,key=lambda p:(-p["raw_estimate"],p["id"])),dict(holds),saved


def final_inputs(root, games):
    # The public grading module imports sibling scripts when run as a script.
    # Use the same existing verifier with its existing local data, not a feed.
    path=str(ROOT/"scripts")
    sys.path.insert(0,path)
    try:
        from scripts import reconcile_nfl_picks as grade
        dest=Path(root)/"docs/nfl/data"
        boxes,problems=grade.verified_boxscores(games,dest/"boxscores")
        return grade,boxes,problems,grade.verified_inactives(dest),grade.verified_full_game_scoring(dest)
    finally:
        sys.path.remove(path)


def final_lineup_receipts(root):
    """Read existing game-level nonparticipation evidence; never fetch it."""
    path=Path(root)/"docs/nfl/data/verified_final_lineup_dnps_2026.json"
    try:
        doc=json.loads(path.read_text())
    except (OSError,ValueError):
        return {}
    if (not isinstance(doc,dict) or doc.get("schema")!="NFL_OFFICIAL_COMPLETE_FINAL_LINEUP_DNP_V1"
            or doc.get("season")!=2026 or not isinstance(doc.get("records"),list)):
        return {}
    indexed={}
    for record in doc["records"]:
        if isinstance(record,dict) and isinstance(record.get("game_id"),str) and isinstance(record.get("player_id"),str):
            indexed.setdefault((record["game_id"],record["player_id"]),[]).append(record)
    return indexed


def lineup_void_proof(r,game,now,candidates):
    """Independently bind proved final nonparticipation to an original Goblin.

    The standard receipt remains standard-only. Revalidate its gamebook,
    player identity and roster facts; derive a separate offered-side research
    receipt for the exact frozen Goblin. No yardage zero or FPTS inference.
    """
    p=r["prediction"]
    if not candidates or p["stat"] not in {"RUSH_ATT","RUSH_YDS","REC_YDS"}:
        return None
    path=str(ROOT/"scripts")
    sys.path.insert(0,path)
    try:
        from recover_nfl_final_lineup_dnps import validate_record
        # Do not rely on the source receipt's Standard scope to grade a
        # different line: bind the independently validated participation
        # facts to this exact original Goblin, restricted to the same stat.
        validate_frozen(r,now)
        verified=[]
        for evidence in candidates:
            try:
                at=moment(evidence["observed_at"])
                if (not at or at>now or any(evidence[k]!=p[k] for k in
                        ("game_id","player_id","player","team"))
                        or not any(m.get("target")==p["stat"] for m in evidence["standard_markets"])):
                    continue
                validate_record(evidence,game)
                verified.append(evidence)
            except (KeyError,TypeError,ValueError,AttributeError,IndexError,OverflowError):
                continue
        if len(verified)!=1:
            return None
        evidence=verified[0]
        return dict(schema="NFL_GOBLIN_FINAL_LINEUP_VOID_V1",
            source_receipt_sha256=evidence["receipt_sha256"],
            source_url=evidence["gamebook"]["source_url"],
            original_frozen_sha256=r["sha256"],
            original_offer={k:p[k] for k in ("id","game_id","player_id","player","team",
                "stat","line","side","start","captured_at","provider_projection_id","receipt_sha256")},
            result="void",actual=None)
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,OverflowError):
        return None
    finally:
        sys.path.remove(path)


def settle(r,games,now,inputs=None,lineup_receipts=None):
    p=r["prediction"]
    g=games.get(p["game_id"])
    tip=moment(p["start"])
    pending="overdue" if now-tip>dt.timedelta(hours=12) else "pending"
    def out(status,reason,actual=None,proof=None):
        return {**p,"frozen_at":r["frozen_at"],"status":status,"reason":reason,
                "actual":actual,"final_evidence_sha256":proof}
    if not g or moment(g.get("kickoff_utc"))!=tip or any(g.get(k)!=r["game"][k] for k in ("home","away","week")):
        return out("conflicting","final_fixture_identity_mismatch")
    if now<=tip or g.get("status")!="final" or g.get("home_score") is None or g.get("away_score") is None:
        return out(pending,"awaiting_verified_final")
    if inputs is None:
        return out(pending,"awaiting_verified_boxscore")
    grade,boxes,problems,inactive,scoring=inputs
    gid,pid=p["game_id"],p["player_id"]
    if gid in problems or gid not in boxes:
        return out(pending,"final_boxscore_unverified")
    raw_player=boxes[gid].get(pid)
    player=raw_player
    if player and player.get("standard_recovery_only"):
        player=player.get("prior_verified_boxscore")
    if (gid,pid) in inactive:
        if player:return out("conflicting","inactive_conflicts_with_boxscore")
        return out("void","verified_inactive",proof=source.digest([gid,pid,"verified_inactive"]))
    if not player:
        # Do not override a later authentic or separately scoped boxscore.
        proof=lineup_void_proof(r,g,now,(lineup_receipts or {}).get((gid,pid),[])) if raw_player is None else None
        if proof:
            return {**out("void","verified_final_lineup_nonparticipation",proof=source.digest(proof)),
                    "final_evidence":proof}
        return out(pending,"player_absent_not_a_zero")
    if player.get("team")!=p["team"] or str(player.get("player_id"))!=pid:
        return out("conflicting","final_player_team_mismatch")
    path=str(ROOT/"scripts")
    sys.path.insert(0,path)
    try:
        actual=grade.exact_fantasy_score(player,scoring.get(gid),gid) if p["stat"]=="FPTS" else grade.actual_for(p["stat"],player)
    finally:
        sys.path.remove(path)
    actual=source.num(actual)
    if actual is None:return out(pending,"missing_verified_market_actual")
    status="push" if actual==p["line"] else "win" if (actual>p["line"])==(p["side"]=="More") else "loss"
    return out(status,"verified_exact_final_player_stat",actual,source.digest([g,player,scoring.get(gid) if p["stat"]=="FPTS" else None]))


def summarize(rows):
    c=Counter(r["status"] for r in rows)
    played=[r for r in rows if r["status"] in PLAYED]
    n=c["win"]+c["loss"]
    return dict(records=len(rows),games=len({r["game_id"] for r in rows}),wins=c["win"],losses=c["loss"],
        pushes=c["push"],voids=c["void"],pending=c["pending"],overdue=c["overdue"],conflicting=c["conflicting"],
        hit_rate=c["win"]/n if n else None,
        brier=fmean((r["raw_estimate"]-(r["status"]=="win"))**2 for r in played) if played else None,validated=False)


def build(root,now,ledger,check=model_checks):
    matched=[]
    coverage=source.coverage(root,now,matched_rows=matched)
    path=Path(root)/"docs/nfl/data/schedule_2026.json"
    games={g["game_id"]:g for g in json.loads(path.read_text())["games"]} if path.exists() else {}
    current,holds,saved=enroll(ledger,matched,now,check)
    has_final=any(games.get(r["prediction"]["game_id"],{}).get("status")=="final" for r in saved.values())
    inputs=final_inputs(root,games) if has_final else None
    lineup_receipts=final_lineup_receipts(root) if has_final else {}
    outcomes=[settle(r,games,now,inputs,lineup_receipts) for r in saved.values()]
    unique={}
    for row in sorted(outcomes,key=lambda r:(r["frozen_at"],-r["raw_estimate"],r["id"])):
        unique.setdefault((row["game_id"],row["player_id"],row["stat"]),row)
    coverage["eligible"]=len(current)
    coverage["model_rejections"]=holds
    if coverage["status"]=="verified_source_awaiting_nfl_model_evaluation":
        coverage["status"]="observed" if current else "no_qualified_model_offers"
        coverage["reason"]="Original NFL model direction and actual offered side evaluated; unvalidated."
    return coverage,dict(schema=SCHEMA,generated_at=now.isoformat(),validated=False,automatic_wagers=False,
        predictions=current,results=summarize(outcomes),deduplicated_results=summarize(list(unique.values())),
        outcomes=outcomes,additional_provider_requests=0,
        note="Separate NFL prospective evaluation, not the NBA council. Original raw estimates; no calibrated or payout claim.")
