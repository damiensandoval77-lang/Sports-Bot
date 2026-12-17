"""Executive work allocation and recurring, read-only departmental audits."""
from collections import Counter
from hashlib import sha256
import json

DEPARTMENTS = {
    "COO": ("line_collector","statistics_agent","injury_agent","data_recovery","data_integrity_analyst"),
    "CTO": ("nba_analyst","nfl_analyst","calibration_agent"),
    "CQO": ("grading_agent","audit_agent","website_agent","regression_tester"),
    "CFO": ("budget_analyst",),
    "CRO": ("learning_agent","model_research_scientist","backtesting_analyst"),
    "CIO": ("reliability_agent","root_cause_investigator","repair_engineer","automation_engineer","incident_commander"),
}
HANDOFF_OWNER = {"phase1-free-recovery.yml":"COO",
                 "nba-current-exact-line-comparisons.yml":"CTO",
                 "model-learning.yml":"CRO"}
def audit(data, meta, prediction, team, reviews, plan, previous, now):
    """Execute six evidence audits, allocate work, preserve previous observations.
    No network, writes, model promotion, or independent recovery dispatch here.
    """
    pred=prediction or {}
    prod=data.get("production",{})
    board=prod.get("active_standard_source") or {}
    release=data.get("release",{})
    evidence=release.get("evidence") or {}
    cohorts=pred.get("calibration_cohorts") or {}
    tasks=reviews.get("tasks",{})
    workers={w:e for e,ws in DEPARTMENTS.items() for w in ws}
    org={"CEO":{"reports_to":None},"Deputy CEO":{"reports_to":"CEO"},
         "Chief of Staff":{"reports_to":"CEO"}}
    for e,ws in DEPARTMENTS.items():
        org[e]={"reports_to":"CEO"}
        org.update({w:{"reports_to":e} for w in ws})
    incident_queue={e:[] for e in DEPARTMENTS}
    for key,t in tasks.items():
        if t.get("state") not in ("OPEN","UNVERIFIED"):
            continue
        executive=workers.get(t.get("owner"),"CIO")
        incident_queue[executive].append({"id":key,"owner":t.get("owner"),
          "state":t["state"],"priority":t.get("priority"),"overdue":t.get("overdue"),
          "next_action":t.get("next_action"),"closure":"Fresh independent evidence required"})
    programs={
      "COO":("reconcile_captured_quotes","data_integrity_analyst",
         {"quotes":board.get("source_quotes"),"unresolved":board.get("unresolved_quotes"),
          "missing_due_games":board.get("missing_due_games"),
          "provider_complete":board.get("provider_board_complete")},["production"]),
      "CTO":("evaluate_model_coverage","calibration_agent",
         {"groups":len(cohorts),"validated":sum(c.get("validated") is True for c in cohorts.values()),
          "uncalibrated_cards":pred.get("uncalibrated_cards"),"reasons":pred.get("reason_counts")},["learning"]),
      "CQO":("audit_release_and_grades","regression_tester",
         {"blocking":release.get("blocking_checks"),"nfl_invalid":evidence.get("nfl_invalid_fixtures"),
          "nfl_missing_provenance":evidence.get("nfl_missing_provenance_reported"),
          "nfl_retryable":evidence.get("nfl_retryable")},["release"]),
      "CFO":("audit_recovery_budget","budget_analyst",
         {"credit_spending_allowed":plan.get("credit_spending_allowed"),
          "approved_candidates":len(plan.get("candidates",[])),
          "paid_calls_by_this_audit":0,"actual_provider_usage_verified":False},[]),
      "CRO":("review_holdout_evidence","backtesting_analyst",
         {"markets":len(pred.get("market_memory") or {}),
          "hold_reasons":dict(Counter(c.get("reason","unknown") for c in cohorts.values() if not c.get("validated"))),
          "validated_cohorts":pred.get("validated_cohorts")},["learning"]),
      "CIO":("audit_automation_and_incidents","automation_engineer",
         {"stale_sources":[k for k,v in meta.items() if not v.get("ok")],
          "unverified":sum(t.get("state")=="UNVERIFIED" for t in tasks.values()),
          "overdue":sum(bool(t.get("overdue")) for t in tasks.values()),
          "recovery_errors":plan.get("errors",[])},list(meta)),
    }
    departments={}
    for e,(name,owner,metrics,sources) in programs.items():
        valid=all(meta.get(s,{}).get("ok") is True for s in sources)
        fingerprint=sha256(json.dumps({"metrics":metrics,"sources":{s:meta.get(s,{}).get("sha256") for s in sources}},sort_keys=True).encode()).hexdigest()
        old=previous.get(e,{})
        fresh=old.get("fingerprint")!=fingerprint
        queue=incident_queue[e]
        candidates=[c for c in plan.get("candidates",[]) if HANDOFF_OWNER.get(c.get("workflow"))==e]
        departments[e]={"workers":list(DEPARTMENTS[e]),"program":name,"program_owner":owner,
            "audit_state":"EXECUTED" if valid else "BLOCKED_ON_SOURCE",
            "metrics":metrics,"fingerprint":fingerprint,"distinct_evidence_reviews":old.get("distinct_evidence_reviews",0)+int(fresh and valid),
            "queue":queue,"approved_handoffs":candidates,
            "escalate_to_deputy":any(t.get("overdue") for t in queue),
            "reviewed_at":now.isoformat()}
    authorized=[c for c in plan.get("candidates",[]) if c.get("workflow") in HANDOFF_OWNER]
    authorized.sort(key=lambda c:(not departments[HANDOFF_OWNER[c["workflow"]]]["escalate_to_deputy"], not bool(departments[HANDOFF_OWNER[c["workflow"]]]["queue"])))
    # Retain all original plan errors and budget gates. Unknown routes fail closed.
    routed={**plan,"candidates":authorized}
    if len(authorized)!=len(plan.get("candidates",[])):
        routed["errors"]=[*plan.get("errors",[]),"UNASSIGNED_EXECUTIVE_ROUTE"]
    report={"schema":4,"organization":org,"departments":departments,
        "deputy_queue":[e for e,v in departments.items() if v["escalate_to_deputy"]],
        "chief_of_staff_queue":sum(len(v["queue"]) for v in departments.values()),
        "note":"Six recurring audits execute locally. Handoffs share the existing bounded dispatcher; no new autonomous code editing or model promotion."}
    return report,routed
