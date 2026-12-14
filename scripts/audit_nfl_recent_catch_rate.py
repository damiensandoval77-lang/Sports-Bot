"""Prospective paired point/side results from new immutable REC_YDS captures.

Never recompute a historical forecast or replace the existing research shadow.
Use verified final grading ledger only as actual-stat evidence. Original
pre-kickoff line retained for all three arms, independent of closing line.
"""
from collections import Counter, defaultdict
import csv
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
from recent_catch_rate_receipt import KEY, PIN, METHOD, valid_point_only, instant, finite
from reconcile_nfl_picks import read_csv, ARCHIVE, ROOT, GRADES, VOID_STATUSES

OUTPUT=ROOT/"recent_catch_rate_paired_2026.json"
ARMS=("baseline","long","recent")


def identity(row):
    return tuple(row.get(k) for k in ("game_id","player_id","team","opponent","target"))


def evidence(row):
    try:
        e=json.loads(row.get("matchup_evidence") or "{}")
        return e if isinstance(e,dict) else {}
    except (ValueError,TypeError):
        return {}


def actual_at(rows,g):
    """Do not assign zero to missing rows; conflicting grade evidence stays pending."""
    actuals=set();void=False
    kick=instant(g["kickoff_utc"])
    for r in rows:
        cap=instant(r.get("captured_at"))
        if r.get("odds_type")!="standard" or r.get("target")!="REC_YDS" or not cap or not cap<kick:
            continue
        if r.get("grade_status") in VOID_STATUSES:
            void=True
        elif r.get("grade_status")=="graded":
            act,line=finite(r.get("actual")),finite(r.get("line"))
            if act is None or line is None:
                return None,"pending_conflicting_final"
            result="More" if act>line else "Less" if act<line else "Push"
            expected="" if result=="Push" else "1" if r["pick"]==result else "0"
            if r.get("result")!=result or r.get("won")!=expected:
                return None,"pending_conflicting_final"
            actuals.add(act)
    if len(actuals)>1 or (void and actuals):
        return None,"pending_conflicting_final"
    if void:return None,"void"
    if actuals:return next(iter(actuals)),"graded"
    return None,"pending_verified_actual"


def build(history,graded,schedule,now):
    games={g["game_id"]:g for g in schedule["games"]}
    if len(games)!=len(schedule["games"]):
        raise ValueError("Ambiguous schedule")
    exact={}
    fallbacks=Counter()
    for row in history:
        ev=evidence(row);q=ev.get(KEY)
        if not isinstance(q,dict) or q.get("pin")!=PIN:
            continue
        if q.get("status")=="fallback":
            fallbacks[str(q.get("reason") or "UNKNOWN")]+=1
            continue
        if ev.get("method")!=METHOD or not valid_point_only(row,ev):
            raise ValueError("Invalid frozen recent-catch-rate receipt")
        g=games.get(row["game_id"]);cap=instant(row["captured_at"])
        if (not g or {row["team"],row["opponent"]}!={g["home"],g["away"]}
                or instant(ev["provider_start_time"])!=instant(g["kickoff_utc"]) or cap>now):
            raise ValueError("Frozen rollout schedule identity mismatch")
        # First pregame receipt for each exact standard line. Later captures
        # remain archived but do not change this paired comparison's prediction.
        k=(*identity(row),float(row["line"]))
        prior=exact.get(k)
        if prior is None or cap<instant(prior["captured_at"]):
            exact[k]=row
        elif cap==instant(prior["captured_at"]) and prior!=row:
            raise ValueError("Conflicting frozen rollout comparison")
    finals=defaultdict(list)
    required={k[:-1] for k in exact}
    for row in graded:
        if identity(row) in required:
            finals[identity(row)].append(row)
    records=[];counts=Counter();wins={k:Counter() for k in ARMS}
    for k,row in sorted(exact.items()):
        ev=evidence(row);q=ev[KEY];g=games[row["game_id"]]
        line=float(row["line"])
        actual,status=(actual_at(finals[identity(row)],g) if g.get("status")=="final"
            and g.get("home_score") is not None and g.get("away_score") is not None
            and instant(g["kickoff_utc"])<now else (None,"pending_not_final"))
        result="More" if actual is not None and actual>line else "Less" if actual is not None and actual<line else "Push" if actual is not None else None
        arms={a:{"projection":q[a+"_projection"],"pick":q[a+"_pick"],
                  "result":("push" if result=="Push" else "win" if result==q[a+"_pick"] else "loss") if result else None} for a in ARMS}
        counts[status]+=1
        for a,v in arms.items():
            if v["result"]:wins[a][v["result"]]+=1
        records.append(dict(game_id=row["game_id"],player_id=row["player_id"],team=row["team"],opponent=row["opponent"],target="REC_YDS",
                            captured_at=row["captured_at"],line=line,actual=actual,status=status,arms=arms,
                            frozen_receipt_sha256=hashlib.sha256(row["matchup_evidence"].encode()).hexdigest()))
    return dict(schema="NFL_RECENT_CATCH_RATE_PAIRED_V1",pin=PIN,scope="NEW_SOURCE_CAPTURE_ONLY",
        cohort="new_rollout_not_original_steelers_jaguars_shadow",calibrated=False,checked_at=now.isoformat(),
        counts=dict(counts),fallback_capture_rows=dict(fallbacks),arms={a:dict(wins[a]) for a in ARMS},records=records,
        note="Descriptive paired results on original pregame lines; no calibration, no changes to frozen forecasts or grades. The ten previously frozen Steelers–Jaguars research comparisons are a separate private cohort and are not recreated or included here.")


def main():
    report=build(read_csv(ARCHIVE),read_csv(GRADES),json.loads((ROOT/"schedule_2026.json").read_text()),datetime.now(timezone.utc))
    temporary=OUTPUT.with_suffix(".tmp")
    temporary.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    temporary.replace(OUTPUT)
    print("NFL recent-catch-rate paired:",json.dumps({k:report[k] for k in ("counts","fallback_capture_rows","arms")},sort_keys=True))

if __name__=="__main__":
    main()
