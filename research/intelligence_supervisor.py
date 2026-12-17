"""Read-only memory supervisor for existing prediction and operational evidence."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import math
from research.intelligence_team import handoff_plan, bounded_recovery, management_report
from research.intelligence_accountability import accountability
from research.intelligence_executive import audit, budget_evidence, repair_candidates, annotate_execution
from research.intelligence_comparison_history import recover_legacy, receipt_closes

SOURCES = {
    "learning": "docs/model_learning.json",
    "production": "docs/production_readiness.json",
    "release": "docs/dames-picks/app_release_gate.json",
    "capture": "docs/tonight_capture_gradeability.json",
    "browser": "docs/dames-picks/browser_readiness.json",
    "injury": "docs/free_nba_injury_watch.json",
    "comparison": "docs/nba_current_comparison_status.json",
}
REMEDIES = {
    "calibration pending": "Collect independent frozen outcomes; retain calibration gate.",
    "research only": "Keep research separate from certified forecasts.",
    "old line": "Investigate freshness via existing quota-aware collector.",
    "thin edge": "Evaluate abstention on chronological holdout; do not force picks.",
    "model disagreement": "Compare paired forecast errors on later games.",
    "availability": "Verify injury and participation evidence.",
    "rotation": "Test role and minutes sensitivity.",
    "game script changes lean": "Test game-script sensitivity on frozen outcomes.",
    "line moved against projection": "Preserve original quote and distinct line versions.",
    "experimental market": "Hold promotion pending independent validation.",
}
def numeric(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
def read_sources(root, now):
    data, meta = {}, {}
    for key, path in SOURCES.items():
        try:
            raw = (root / path).read_bytes()
            obj = json.loads(raw)
            stamp = obj[{"learning":"generated","injury":"last_checked_at"}.get(key,"checked_at")]
            time = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            age = (now - time).total_seconds() / 60
            if not -5 <= age <= {"learning":90,"production":50,"release":50,"capture":90,"browser":60,"injury":90,"comparison":90}[key]:
                raise ValueError("source stale or future-dated")
            fields = {"learning": {"cards": list, "calibration": dict, "markets": dict}, "production": {"components": dict}, "release": {"checks": dict}, "capture": {"games": list}, "browser":{"NBA":dict,"NFL":dict}, "injury":{"official_confirmed":bool}, "comparison":{"status":str}}[key]
            if not all(isinstance(obj.get(k), t) for k,t in fields.items()):
                raise ValueError("invalid source schema")
            data[key] = obj
            meta[key] = {"ok": True, "sha256": sha256(raw).hexdigest(), "timestamp": stamp, "age_minutes": round(age,1)}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            meta[key] = {"ok": False, "error": type(e).__name__ + ": " + str(e)}
    return data, meta

def predictions(data):
    groups = defaultdict(lambda: {"line_cards":0,"no_line_cards":0,"research_only":0,"uncalibrated":0,"unexplained_uncalibrated":0,"missing_projection":0,"reasons":Counter()})
    reasons = Counter()
    malformed = 0
    for card in data["cards"]:
        if not isinstance(card,dict) or not card.get("sport") or not card.get("stat"):
            malformed += 1
            continue
        g = groups[str(card["sport"])+" "+str(card["stat"])]
        if not numeric(card.get("line")):
            g["no_line_cards"] += 1
            continue
        g["line_cards"] += 1
        g["research_only"] += bool(card.get("research_only"))
        unknown = not numeric(card.get("calibrated"))
        g["uncalibrated"] += unknown
        why = {r for r in card.get("reasons",[]) if isinstance(r,str)} if isinstance(card.get("reasons"),list) else set()
        g["unexplained_uncalibrated"] += unknown and not why
        g["missing_projection"] += not numeric((card.get("models") or {}).get(card.get("chosen"))) if isinstance(card.get("models"),dict) else 1
        g["reasons"].update(why)
        reasons.update(why)
    cohorts = {k:{f:v[f] for f in ("validated","reason","samples","train_games","holdout_games","raw_brier","adjusted_brier","incumbent_brier","shadow_challenger") if f in v} for k,v in data["calibration"].items() if isinstance(v,dict)}
    markets = {k:{f:v[f] for f in ("bias","mae","samples","games","holdout","selected","comparison","memory","breakdown","disagreement_review") if f in v} for k,v in data["markets"].items() if isinstance(v,dict)}
    return {"groups":dict(groups),"malformed_cards":malformed,"line_cards":sum(g["line_cards"] for g in groups.values()),"no_line_cards":sum(g["no_line_cards"] for g in groups.values()),"uncalibrated_cards":sum(g["uncalibrated"] for g in groups.values()),"reason_counts":dict(reasons),"reason_actions":{r:REMEDIES.get(r,"Investigate unknown flag; do not promote.") for r in reasons},"calibration_cohorts":cohorts,"validated_cohorts":sum(c.get("validated") is True for c in cohorts.values()),"market_memory":markets,"note":"Reasons overlap. No-line projections are not proof of missing provider offers. Flags are not independently verified PASS decisions."}

def detect(data,meta):
    active = {}
    for source,m in meta.items():
        if not m["ok"]:
            active["source:"+source]={"source":source,"evidence":m,"action":"Check upstream artifact; retry source read at next run."}
    for source,field in (("production","components"),("release","checks")):
        for key,c in data.get(source,{}).get(field,{}).items():
            if not isinstance(c,dict):
                continue
            state = str(c.get("state","UNKNOWN")).upper()
            if state not in {"READY","PASS","WAITING","WAITING_FOR_CAPTURE","WAITING_FOR_CAPTURE_WINDOW","NOT_REQUIRED","SKIPPED"}:
                active[source+":"+key]={"source":source,"evidence":{"state":state,"reasons":c.get("reasons",c.get("issues",[]))},"action":"Inspect existing collector/reconciliation workflow; preserve quota and evidence gates."}
    for g in data.get("capture",{}).get("games",[]):
        if isinstance(g,dict) and g.get("game_id") and g.get("capture_due") is True and g.get("standard_source_quotes")==0:
            active["capture:"+str(g["game_id"])]={"source":"capture","evidence":{"game":g.get("game"),"status":g.get("status"),"issues":g.get("issues",[]),"capture_due":True},"action":"Check deadline and archived source; never fabricate pre-tip lines."}
    board = data.get("production",{}).get("active_standard_source",{})
    if isinstance(board,dict):
        for g in board.get("games",[]):
            if isinstance(g,dict) and g.get("game_id") and type(g.get("unresolved_quotes")) is int and g["unresolved_quotes"]>0:
                active["comparison:"+str(g["game_id"])]={"source":"production","evidence":{"game":g.get("game"),"unresolved_quotes":g["unresolved_quotes"],"capture_due":g.get("capture_due"),"source_quotes":g.get("source_quotes"),"start":g.get("start"),"unresolved_quote_ids":g.get("unresolved_quote_ids")},"action":"Use the existing free exact-line publisher; verify genuine history exclusions without fabricating forecasts."}
    return active

def remember(previous, active, data, meta, now, legacy_proofs=None):
    stamp = now.isoformat()
    old = previous.get("incidents",{})
    memory = {}
    legacy_proofs=legacy_proofs or {}
    for key,v in old.items():
        if key in active:
            continue
        source = v["source"]
        cleared = False
        if key.startswith("source:"):
            cleared = meta.get(source,{}).get("ok",False)
        elif key.startswith("comparison:"):
            if key in legacy_proofs:
                cleared=True
            elif meta.get("production",{}).get("ok"):
                cleared=receipt_closes(key,v,data["production"],now)
        elif source in ("production","release") and meta.get(source,{}).get("ok"):
            field = "components" if source=="production" else "checks"
            component = data[source][field].get(key.split(":",1)[1],{})
            cleared = component.get("state") in ("READY","PASS")
        memory[key]={**v,"state":"CLEARED_FROM_REPORT" if cleared else ("UNVERIFIED" if v.get("state")=="OPEN" else v.get("state","UNVERIFIED"))}
        if cleared and v.get("state")!="CLEARED_FROM_REPORT":
            memory[key]["cleared_at"]=stamp
            if key in legacy_proofs:
                memory[key]["closure_evidence"]=legacy_proofs[key]
    for key,v in active.items():
        prior=old.get(key,{})
        fp=meta.get(v["source"],{}).get("sha256") or sha256(json.dumps(v["evidence"],sort_keys=True).encode()).hexdigest()
        memory[key]={**v,"state":"OPEN","first_seen":prior.get("first_seen",stamp),"last_seen":stamp,"last_fingerprint":fp,"distinct_observations":prior.get("distinct_observations",0)+int(prior.get("last_fingerprint")!=fp),"episodes":prior.get("episodes",0)+int(prior.get("state") not in ("OPEN","UNVERIFIED"))}
    return {"schema":1,"updated_at":stamp,"incidents":memory}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--recover",action="store_true",help="Enable bounded existing workflow handoffs on trusted main only")
    args=p.parse_args()
    now=datetime.now(timezone.utc)
    args.output.mkdir(parents=True,exist_ok=True)
    path=args.output/"memory.json"
    previous=json.loads(path.read_text()) if path.exists() else {}
    data,meta=read_sources(args.root,now)
    active=detect(data,meta)
    legacy_proofs=recover_legacy(args.root,previous,now) if args.recover else {}
    memory=remember(previous,active,data,meta,now,legacy_proofs)
    data["budget"]=budget_evidence(args.root,now)
    plan=repair_candidates(handoff_plan(args.root,data,meta,now),data,meta)
    prediction=predictions(data["learning"]) if "learning" in data else None
    team=management_report(data,meta,prediction,memory,plan)
    reviews,review_memory=accountability(team,memory,previous.get("accountability",{}),now)
    memory["accountability"]=review_memory
    executive,plan=audit(data,meta,prediction,team,reviews,plan,previous.get("executive_departments",{}),now)
    recovery,history=bounded_recovery(plan,previous.get("recovery_history",[]),now,enabled=args.recover)
    annotate_execution(executive,recovery)
    memory["recovery_history"]=history
    memory["executive_departments"]=executive["departments"]
    report={"schema":1,"executive":executive,"accountability":reviews,"checked_at":now.isoformat(),"status":team["chief"]["state"],"source_evidence":meta,"prediction_intelligence":prediction,"management":team,"recovery_plan":plan,"recovery_dispatch":recovery,"open_incidents":active,"recurring_incidents":[k for k,v in memory["incidents"].items() if v["state"]=="OPEN" and v["distinct_observations"]>1],"provider_requests":0,"production_predictions_changed":False,"automatic_recovery_performed":False,"note":"Management supervisor; bounded existing free workflow handoffs only. A dispatch is not verified recovery. No automatic model promotion. Source readiness is not predictive accuracy."}
    for p,obj in ((path,memory),(args.output/"latest.json",report)):
        temp=p.with_suffix(".tmp")
        temp.write_text(json.dumps(obj,indent=2,sort_keys=True,allow_nan=False)+"\n")
        temp.replace(p)
    print(json.dumps({"status":report["status"],"open_incidents":len(active),"provider_requests":0}))
if __name__=="__main__":
    main()
