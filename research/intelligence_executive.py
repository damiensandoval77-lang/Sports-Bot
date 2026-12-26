"""Executive work allocation and recurring, read-only departmental audits."""
from collections import Counter
from hashlib import sha256
import json
from datetime import datetime, timedelta
from iphone_bot.odds_credit_policy import base_daily_limit, MONTHLY_LIMIT
from research.intelligence_team import HISTORICAL_PROOF, BROWSER_RECHECK, ODDS_BALANCE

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
                 "model-learning.yml":"CRO", HISTORICAL_PROOF:"CQO", BROWSER_RECHECK:"CQO", ODDS_BALANCE:"CFO"}
def budget_evidence(root, now):
    """Use existing quota receipts, never make a paid request."""
    report={}
    for name,path in (("odds","docs/odds_account_balance.json"),("prizepicks","docs/prizepicks_account_balance.json")):
        try:
            d=json.loads((root/path).read_text())
            t=datetime.fromisoformat(d["checked_at"].replace("Z","+00:00"))
            fresh=timedelta(minutes=-5)<=now-t<=timedelta(hours=24)
            remaining=d.get("remaining_credits")
            verified=(d.get("balance_verified") is True if name=="odds" else
                      d.get("status")=="AUTHENTICATED_RESPONSE" and d.get("http_status")==200)
            report[name]={"checked_at":d["checked_at"],"fresh":fresh,
                "verified":bool(fresh and verified and type(remaining) is int and remaining>=0),
                "remaining":remaining,"used":d.get("used_credits"),"last_cost":d.get("last_request_cost",d.get("credit_cost"))}
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            report[name]={"fresh":False,"verified":False}
    report["odds_usage"]=odds_usage_evidence(root,now)
    return report

def odds_usage_evidence(root, now):
    """Recompute the collector's conservative bounds from persisted quota evidence.

    The provider reports a monthly counter, not an exact daily counter. Never
    label the bound as actual spend or infer coverage of a different provider.
    """
    from datetime import timezone
    from iphone_bot.nba_odds_github_collector import credit_upper_bounds, effective_daily_cap, MAX_MONTH
    invalid = {"verified": False, "reason": "CURRENT_DAILY_LEDGER_UNVERIFIED"}
    try:
        now = now.astimezone(timezone.utc)
        month, day = now.strftime("%Y-%m"), now.date().isoformat()
        board = json.loads((root/"docs/nba_odds_github_board.json").read_text())
        ledger = board["provider_ledger"][month]
        bounds = board["credit_upper_bounds"]
        observed = datetime.fromisoformat(ledger["last_observed_at"].replace("Z","+00:00"))
        generated = datetime.fromisoformat(board["generated_at"].replace("Z","+00:00"))
        used, remaining = ledger["last_used"], ledger["last_remaining"]
        baseline = ledger["daily_baselines"][day]
        cap = effective_daily_cap(now)
        if (not all(type(x) is int and x >= 0 for x in (used, remaining, baseline))
            or baseline > used or observed.date() != now.date()
            or not now-timedelta(hours=24) <= observed <= generated <= now
            or now-generated > timedelta(minutes=60)
            or board.get("budget_halt") or bounds["month_utc"] != month
            or bounds["day_utc"] != day or bounds["monthly_cap"] != MAX_MONTH
            or bounds["daily_cap"] != cap):
            return invalid
        calculated = credit_upper_bounds(board, used, now)
        if (calculated is None or any(type(x) is not int or x < 0 for x in calculated)
            or tuple(calculated) != (bounds["monthly"], bounds["daily"])):
            return invalid
        monthly, daily = calculated
        return {"verified": True, "within_caps": monthly <= MAX_MONTH and daily <= cap,
                "as_of": observed.isoformat(), "board_generated_at": generated.isoformat(),
                "daily_upper_bound": daily, "monthly_upper_bound": monthly,
                "daily_cap": cap, "monthly_cap": MAX_MONTH,
                "scope": "CONSERVATIVE_COLLECTOR_BOUNDS_NOT_EXACT_ACCOUNT_SPEND"}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return invalid

def repair_candidates(plan,data,meta):
    """Act only on specific actionable evidence; preserve the shared free cap."""
    out={**plan,"candidates":list(plan.get("candidates",[]))}
    def add(workflow,reason):
        if not any(c.get("workflow")==workflow for c in out["candidates"]):
            out["candidates"].append({"workflow":workflow,"reason":reason})
    release=data.get("release",{}).get("evidence",{})
    if meta.get("release",{}).get("ok") and type(release.get("nfl_missing_provenance_reported")) is int and release["nfl_missing_provenance_reported"]>0:
        add(HISTORICAL_PROOF,"RECOVER_EXACT_ORIGINAL_NFL_PROOF_IF_LAST_SCAN_FAILED")
    browser=data.get("browser",{})
    if meta.get("browser",{}).get("ok"):
        for sport in ("NBA","NFL"):
            r=browser.get(sport,{}).get("market_render",{})
            if (browser.get("browser_render_verified") is not True or
                (type(r.get("expected")) is int and r.get("expected")!=r.get("rendered")) or
                any(type(r.get(k)) is int and r[k]>0 for k in ("missing","duplicates","hidden","unexpected"))):
                add(BROWSER_RECHECK,"REAL_BROWSER_RENDER_FAILURE")
                break
    if data.get("budget") is not None and not data["budget"].get("odds",{}).get("verified"):
        add(ODDS_BALANCE,"REFRESH_ZERO_COST_ODDS_ACCOUNT_QUOTA")
    return out

def annotate_execution(executive,recovery):
    """Record actual dispatcher decisions; never count a launch as a repair."""
    for e,department in executive["departments"].items():
        department["execution_results"]=[r for r in recovery.get("results",[]) if HANDOFF_OWNER.get(r.get("workflow"))==e]
        if department.get("approved_handoffs") and not department["execution_results"]:
            department["execution_status"]=recovery.get("reason","NOT_SELECTED_THIS_RUN")
        elif department["execution_results"]:
            department["execution_status"]=department["execution_results"][-1].get("state","UNVERIFIED")
        else:
            department["execution_status"]="NO_AUTHORIZED_ACTION"
    executive["verified_repair_from_dispatch"]=False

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
    budget=data.get("budget",{})
    capture=data.get("capture",{}).get("summary",{})
    browser=data.get("browser",{})
    renders=[browser.get(s,{}).get("market_render",{}) for s in ("NBA","NFL")]
    rendered_ok=browser.get("browser_render_verified") is True and all(type(r.get("expected")) is int and r["expected"]==r.get("rendered") and all(r.get(k)==0 for k in ("missing","duplicates","hidden","unexpected")) for r in renders)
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
          "provider_complete":board.get("provider_board_complete"),"slate_quotes":capture.get("total_standard_source_quotes"),"slate_comparisons":capture.get("total_frozen_research_comparisons"),"slate_games":capture.get("schedule_games"),"games_with_quotes":capture.get("games_with_saved_source_quotes")},["production"]+ (["capture"] if "capture" in meta else [])),
      "CTO":("evaluate_model_coverage","calibration_agent",
         {"groups":len(cohorts),"validated":sum(c.get("validated") is True for c in cohorts.values()),
          "uncalibrated_cards":pred.get("uncalibrated_cards"),"reasons":pred.get("reason_counts")},["learning"]),
      "CQO":("audit_release_and_grades","regression_tester",
         {"blocking":release.get("blocking_checks"),"nfl_invalid":evidence.get("nfl_invalid_fixtures"),
          "nfl_missing_provenance":evidence.get("nfl_missing_provenance_reported"),
          "nfl_retryable":evidence.get("nfl_retryable"),"browser_render_verified":rendered_ok},["release","browser"]),
      "CFO":("audit_recovery_budget","budget_analyst",
         {"credit_spending_allowed":plan.get("credit_spending_allowed"),
          "approved_candidates":len(plan.get("candidates",[])),
          "paid_calls_by_this_audit":0,"actual_provider_usage_verified":all(budget.get(k,{}).get("verified") is True for k in ("odds","prizepicks")),"quota_receipts":budget,"monthly_odds_limit":MONTHLY_LIMIT,"daily_odds_limit":base_daily_limit(now),"daily_usage_verified":budget.get("odds_usage",{}).get("verified") is True,
          "daily_budget_within_caps":budget.get("odds_usage",{}).get("within_caps") is True},[]),
      "CRO":("review_holdout_evidence","backtesting_analyst",
         {"markets":len(pred.get("market_memory") or {}),
          "hold_reasons":dict(Counter(c.get("reason","unknown") for c in cohorts.values() if not c.get("validated"))),
          "validated_cohorts":pred.get("validated_cohorts"),"settled":data.get("learning",{}).get("counts",{}).get("settled"),"challenger_passed":sum(c.get("shadow_challenger",{}).get("candidate_passed") is True for c in cohorts.values())},["learning"]),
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
        owned=[t for t in tasks.values() if workers.get(t.get("owner"),"CIO")==e]
        closed=sum(t.get("verified_closed_episodes",0) for t in owned)
        overdue=sum(bool(t.get("overdue")) for t in queue)
        blockers=[]
        if not valid: blockers.append("SOURCE_UNVERIFIED")
        if overdue: blockers.append("OVERDUE_ASSIGNMENTS")
        if queue: blockers.append("UNRESOLVED_ASSIGNMENTS")
        if e=="COO" and metrics.get("provider_complete") is not True: blockers.append("PROVIDER_COMPLETENESS_UNVERIFIED")
        if e=="CTO" and (not cohorts or metrics["validated"]<metrics["groups"]): blockers.append("CALIBRATION_NOT_VALIDATED")
        if e=="CQO" and (metrics.get("blocking") or not rendered_ok): blockers.append("RELEASE_NOT_VERIFIED")
        if e=="CFO" and (not metrics["actual_provider_usage_verified"] or not metrics["daily_usage_verified"]): blockers.append("BUDGET_USAGE_UNVERIFIED")
        if e=="CFO" and metrics["daily_usage_verified"] and not metrics["daily_budget_within_caps"]: blockers.append("BUDGET_CAP_EXCEEDED")
        if e=="CRO" and (not metrics.get("validated_cohorts") or not metrics.get("challenger_passed")): blockers.append("MODEL_IMPROVEMENT_NOT_VALIDATED")
        if e=="CIO" and (metrics["overdue"] or metrics["unverified"] or metrics["stale_sources"] or metrics["recovery_errors"]): blockers.append("UNRESOLVED_RELIABILITY_WORK")
        departments[e]={"performance_state":"BLOCKED" if blockers else "VERIFIED_READY",
            "performance_blockers":blockers,"verified_closed_episodes":closed,
            "open_assignments":len(queue),"overdue_assignments":overdue,"workers":list(DEPARTMENTS[e]),"program":name,"program_owner":owner,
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
        "outcome_ready_departments":sum(v["performance_state"]=="VERIFIED_READY" for v in departments.values()),
        "outcome_blocked_departments":[e for e,v in departments.items() if v["performance_state"]=="BLOCKED"],
        "note":"Six recurring audits execute locally. Handoffs share the existing bounded dispatcher; no new autonomous code editing or model promotion."}
    return report,routed
