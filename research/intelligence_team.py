"""Coordinated Sports-Bot specialists. Evidence-based, bounded and credit-free.

The roles are deterministic Python specialists, not separate paid LLM calls.
Only existing audited workflow handoffs may be dispatched. No betting actions,
paid quote pulls, synthetic results or model promotion are authorized here.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess

REPOSITORY = "damiensandoval77-lang/Sports-Bot"
DEPARTMENTS = {
    "data_supervisor": ("line_collector", "statistics_agent", "injury_agent", "data_recovery"),
    "model_supervisor": ("nba_analyst", "nfl_analyst", "learning_agent", "calibration_agent"),
    "quality_supervisor": ("grading_agent", "audit_agent", "reliability_agent", "website_agent"),
}
FREE_COORDINATOR = "phase1-free-recovery.yml"
COMPARISONS = "nba-current-exact-line-comparisons.yml"
LEARNING = "model-learning.yml"
HISTORICAL_PROOF = "nfl-historical-proof.yml"
BROWSER_RECHECK = "verify_unified_dames_browser.yml"
ODDS_BALANCE = "nba-odds-current-balance.yml"
ALLOWED_HANDOFFS = (FREE_COORDINATOR, COMPARISONS, LEARNING, HISTORICAL_PROOF, BROWSER_RECHECK, ODDS_BALANCE)
FREE_PLAN_TARGETS = {
    "nba-schedule.yml", "nba-no-line-daily-projections.yml",
    "nba-prizepicks-site-publish.yml", "nba-prizepicks-ai-board.yml",
    "grade_frozen_ai_forecasts.yml", "publish_live_pp_ai_join.yml", COMPARISONS,
}
ACTIVE_RUN_STATES = {"queued", "in_progress", "requested", "waiting", "pending"}
SEVERITY = {"READY":0, "OBSERVED":1, "WAITING":2, "UNVERIFIED":3, "DEGRADED":4}
MAX_DAILY_ATTEMPTS = 2
MIN_GLOBAL_INTERVAL = timedelta(hours=2)
MIN_WORKFLOW_INTERVAL = timedelta(minutes=90)

def as_dict(value):
    return value if isinstance(value, dict) else {}

def stamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timezone required")
    return parsed.astimezone(timezone.utc)

def state(value):
    value = str(value or "").upper()
    if value in ("READY", "PASS"):
        return "READY"
    if value in ("WAITING", "WAITING_FOR_CAPTURE", "WAITING_FOR_CAPTURE_WINDOW", "NOT_REQUIRED", "SKIPPED"):
        return "WAITING"
    if value in ("DEGRADED", "BLOCKED", "FAILED", "FAILURE"):
        return "DEGRADED"
    return "UNVERIFIED"

def worst(values):
    return max(values, key=lambda x: SEVERITY[x], default="UNVERIFIED")

def role(status, evidence, responsibility):
    return {"state": status, "evidence": evidence, "responsibility": responsibility}

def handoff_plan(root, data, meta, now):
    """Reuse the existing free-source planner; never invoke a collector."""
    result = {"credit_spending_allowed": False, "candidates": [], "errors": [],
              "existing_free_plan": None, "existing_readiness_targets": []}
    try:
        from iphone_bot.phase1_free_recovery import plan
        existing = plan(root=root, now=now)
        tasks = existing.get("dispatch_candidates")
        if existing.get("credit_spending_allowed") is not False or not isinstance(tasks, list):
            raise ValueError("missing free-source authorization")
        if any(not isinstance(t, dict) or t.get("workflow") not in FREE_PLAN_TARGETS for t in tasks):
            raise ValueError("unexpected recovery target")
        result["existing_free_plan"] = existing
        if tasks:
            result["candidates"].append({"workflow": FREE_COORDINATOR,
                "reason": "EXISTING_FREE_PLANNER_HAS_PENDING_TASKS",
                "targets": [t["workflow"] for t in tasks]})
    except Exception as exc:
        result["errors"].append("FREE_PLAN_UNAVAILABLE:" + type(exc).__name__)
    if meta.get("production", {}).get("ok"):
        try:
            from iphone_bot.readiness_recovery import recovery_targets
            targets = recovery_targets(data["production"])
            result["existing_readiness_targets"] = targets
            # Do not duplicate other coordinator routes, especially collectors.
            # This specific publisher is a replay of saved quotes and forecasts.
            if (COMPARISONS in targets
                    and isinstance(data["production"].get("active_standard_source"), dict)):
                result["candidates"].append({"workflow": COMPARISONS,
                    "reason": "EXACT_LINE_COMPARISON_REPLAY_REQUIRED"})
        except Exception as exc:
            result["errors"].append("READINESS_PLAN_UNAVAILABLE:" + type(exc).__name__)
    if not meta.get("learning", {}).get("ok"):
        result["candidates"].append({"workflow": LEARNING,
            "reason": "LEARNING_ARTIFACT_MISSING_OR_STALE"})
    # If the original coordinator will route this join, don't schedule it twice.
    if any(COMPARISONS in c.get("targets", []) for c in result["candidates"]):
        result["candidates"] = [c for c in result["candidates"] if c["workflow"] != COMPARISONS]
    return result

def owner_for(key):
    k = key.lower()
    if "browser" in k or "unified_artifacts" in k:
        return "website_agent"
    if "grading" in k or "grades" in k or "settlement" in k:
        return "grading_agent"
    if "calibrat" in k:
        return "calibration_agent"
    if "learning" in k:
        return "learning_agent"
    if "injur" in k or "availability" in k:
        return "injury_agent"
    if "comparison" in k or "forecast" in k or "primary_model" in k:
        return "nba_analyst"
    if "capture" in k or "prizepicks" in k or "market" in k:
        return "line_collector"
    if any(x in k for x in ("schedule", "scoreboard", "calendar", "player_stats")):
        return "statistics_agent"
    if k.startswith("source:"):
        return "reliability_agent"
    return "audit_agent"

def management_report(data, meta, prediction, memory, recovery):
    agents = {}
    prod = as_dict(data.get("production"))
    release = as_dict(data.get("release"))
    learning = as_dict(data.get("learning"))
    capture = as_dict(data.get("capture"))
    comparison = as_dict(data.get("comparison"))
    board = as_dict(prod.get("active_standard_source"))
    components = as_dict(prod.get("components"))
    checks = as_dict(release.get("checks"))
    source_ok = bool(board) and meta.get("production", {}).get("ok")
    unresolved = board.get("unresolved_quotes")
    missing_due = board.get("missing_due_games")
    board_complete = board.get("provider_board_complete")
    if source_ok:
        line_state = "DEGRADED" if (isinstance(missing_due,int) and missing_due>0) or (isinstance(unresolved,int) and unresolved>0) else "READY" if board_complete is True and missing_due==0 and unresolved==0 else "OBSERVED"
    else:
        line_state = "UNVERIFIED"
    agents["line_collector"] = role(line_state, {
        "source_quotes": board.get("source_quotes"), "unresolved_quotes": unresolved,
        "verified_history_exclusions": board.get("verified_history_exclusions"),
        "missing_due_games": missing_due, "waiting_games": board.get("waiting_games"),
        "provider_board_complete": board_complete, "capture_summary": capture.get("summary"),
        "quote_only_by_reason": comparison.get("quote_only_by_reason"),
    }, "Reconcile fixtures and saved standard markets; never infer provider completeness.")
    agents["statistics_agent"] = role(
        worst([state(as_dict(components.get(k)).get("state")) for k in ("schedule","ai_forecasts","season_calendar")]) if components else "UNVERIFIED",
        {"source_times": learning.get("sources"), "schedule": as_dict(components.get("schedule")),
         "ai_forecasts": as_dict(components.get("ai_forecasts"))},
        "Verify source freshness and independent fixture/forecast inputs.")
    injury = as_dict(data.get("injury"))
    agents["injury_agent"] = role(
        "OBSERVED" if injury.get("official_confirmed") is True else "DEGRADED" if injury else "UNVERIFIED",
        {"nba_official_confirmed": injury.get("official_confirmed"), "report_issued_at": injury.get("report_issued_at"),
         "nba_listed_players": len(injury["players"]) if isinstance(injury.get("players"),(list,dict)) else None,
         "availability_flags": (prediction or {}).get("reason_counts",{}).get("availability"),
         "nfl_independent_injury_verification": "NOT_IMPLEMENTED"},
        "Use authentic NBA injury evidence; no inferred unlisted or NFL availability.")
    agents["data_recovery"] = role("DEGRADED" if recovery.get("errors") else "WAITING" if recovery.get("candidates") else "OBSERVED",
        recovery, "Coordinate existing credit-free recovery paths; do not buy lines.")
    for sport in ("NBA","NFL"):
        rows = [g for k,g in (prediction or {}).get("groups",{}).items() if k.startswith(sport+" ")]
        total = {k:sum(g.get(k,0) for g in rows) for k in ("line_cards","no_line_cards","research_only","uncalibrated","missing_projection","unexplained_uncalibrated")}
        total["market_count"] = len(rows)
        total["reason_counts"] = dict(sum((Counter(g.get("reasons",{})) for g in rows), Counter()))
        s = "UNVERIFIED" if not rows else "DEGRADED" if total["missing_projection"] or total["unexplained_uncalibrated"] else "WAITING" if total["uncalibrated"] or total["research_only"] else "OBSERVED"
        agents[sport.lower()+"_analyst"] = role(s,total,"Review sport-specific coverage and errors; do not force predictions.")
    agents["learning_agent"] = role("OBSERVED" if learning else "UNVERIFIED",
        {"counts":learning.get("counts"),"market_count":len(as_dict(learning.get("markets"))),
         "revision":learning.get("revision"),"issues":learning.get("issues"),
         "market_memory":(prediction or {}).get("market_memory",{})},
        "Read existing verified-final learning, biases, candidate comparisons and market memory.")
    cohorts = as_dict((prediction or {}).get("calibration_cohorts"))
    validated = sum(c.get("validated") is True for c in cohorts.values())
    agents["calibration_agent"] = role("UNVERIFIED" if not cohorts else "WAITING" if validated<len(cohorts) else "OBSERVED",
        {"cohorts":len(cohorts),"validated":validated,"unvalidated":len(cohorts)-validated,
         "held_reasons":dict(Counter(str(c.get("reason","unknown")) for c in cohorts.values() if c.get("validated") is not True)),
         "automatic_promotion":False},
        "Hold unvalidated confidence estimates; chronological out-of-sample evidence required.")
    grade_checks = {k:checks.get(k) for k in ("nba_grading","nfl_grading","published_pick_settlement")}
    agents["grading_agent"] = role(worst([state(as_dict(v).get("state")) for v in grade_checks.values()]),
        {"checks":grade_checks,"release_evidence":release.get("evidence")},
        "Reconcile eligible results; quarantine unproven historical records.")
    agents["audit_agent"] = role(state(release.get("status")),{
        "release_certified":release.get("release_certified"),
        "blocking_checks":release.get("blocking_checks"),
        "healthy_streak_hours":release.get("healthy_streak_hours"),
        "required_consecutive_hours":release.get("required_consecutive_hours")},
        "Independently assess release evidence, not workflow color or prediction accuracy.")
    incidents = as_dict(memory.get("incidents"))
    incident_states = Counter(v.get("state","UNVERIFIED") for v in incidents.values())
    agents["reliability_agent"] = role("DEGRADED" if incident_states["OPEN"] else "UNVERIFIED" if incident_states["UNVERIFIED"] else "OBSERVED",
        {"states":dict(incident_states),"recurring_incidents":sum(v.get("episodes",0)>1 for v in incidents.values())},
        "Persist incident recurrence and demand fresh proof before clearing a failure.")
    browser = as_dict(data.get("browser"))
    renders = {s:as_dict(as_dict(browser.get(s)).get("market_render")) for s in ("NBA","NFL")}
    errors = {s:as_dict(browser.get(s)).get("errors",[]) for s in ("NBA","NFL")}
    render_ok = browser.get("browser_render_verified") is True and all(
        isinstance(x.get("expected"),int) and x.get("expected")==x.get("rendered")
        and x.get("missing")==0 and x.get("duplicates")==0 and x.get("hidden")==0
        and x.get("unexpected")==0 for x in renders.values())
    agents["website_agent"] = role("UNVERIFIED" if not browser else "DEGRADED" if not render_ok or any(errors.values()) or browser.get("browser_errors") else "READY",
        {"render_verified":render_ok,"market_render":renders,"reported_errors":errors,"browser_errors":browser.get("browser_errors")},
        "Distinguish rendered data from underlying upstream coverage and grading problems.")

    supervisors = {k:{"state":worst([agents[r]["state"] for r in children]),"workers":list(children)}
                   for k,children in DEPARTMENTS.items()}
    assignments = []
    for key, incident in incidents.items():
        if incident.get("state") not in ("OPEN","UNVERIFIED"):
            continue
        owner = owner_for(key)
        supervisor = next(k for k,workers in DEPARTMENTS.items() if owner in workers)
        urgent = key.startswith("capture:") and incident.get("evidence",{}).get("capture_due") is True
        assignments.append({"task_id":key,"owner":owner,"supervisor":supervisor,
             "priority":"P0" if urgent else "P1","state":incident["state"],
             "first_seen":incident.get("first_seen"),"episodes":incident.get("episodes"),
             "distinct_observations":incident.get("distinct_observations"),
             "evidence":incident.get("evidence"),"next_action":incident.get("action"),
             "closure_rule":"Fresh independent source evidence; never a successful dispatch alone."})
    if cohorts and validated<len(cohorts):
        assignments.append({"task_id":"model:calibration_hold","owner":"calibration_agent","supervisor":"model_supervisor",
            "priority":"P2","state":"WAITING_FOR_EVIDENCE","unvalidated_cohorts":len(cohorts)-validated,
            "next_action":"Accumulate verified frozen finals and independent holdout games; no threshold weakening."})
    assignments.sort(key=lambda x:(x["priority"],x["task_id"]))
    chief_state = worst([v["state"] for v in supervisors.values()]+[state(release.get("status"))])
    if chief_state=="READY" and release.get("release_certified") is not True:
        chief_state="WAITING"
    return {"architecture":"chief+3 supervisors+12 deterministic specialists",
        "chief":{"state":chief_state,"release_certified":release.get("release_certified") is True,
                 "primary_predictions_certified":prod.get("ready_for_trustworthy_picks") is True,
                 "assignments":len(assignments),"paid_llm_calls":0},
        "supervisors":supervisors,"agents":agents,"assignments":assignments,
        "note":"Roles coordinate existing worker evidence. No new predictive accuracy, paid requests, or model promotion is claimed."}

def dispatch_permission(history, runs, now):
    """Check a rolling budget and the target's recent actual GitHub runs."""
    if not isinstance(history,list) or not isinstance(runs,list):
        return False,"INVALID_HISTORY_OR_RUNS"
    try:
        attempts = [stamp(x["attempted_at"]) for x in history]
        if any(t>now+timedelta(minutes=5) for t in attempts):
            return False,"FUTURE_ATTEMPT"
        if len([t for t in attempts if now-t<timedelta(hours=24)]) >= MAX_DAILY_ATTEMPTS:
            return False,"DAILY_SUPERVISOR_ATTEMPT_CAP"
        if any(now-t<MIN_GLOBAL_INTERVAL for t in attempts):
            return False,"GLOBAL_COOLDOWN"
        for run in runs:
            if run.get("head_branch")!="main":
                return False,"UNEXPECTED_BRANCH"
            status = run.get("status")
            if status in ACTIVE_RUN_STATES:
                return False,"EXISTING_RUN_ACTIVE"
            if status!="completed":
                return False,"UNKNOWN_RUN_STATE"
            t = stamp(run["created_at"])
            if now-t<MIN_WORKFLOW_INTERVAL:
                return False,"WORKFLOW_COOLDOWN"
    except (KeyError,TypeError,ValueError,AttributeError):
        return False,"INVALID_RUN_TIMESTAMP_OR_HISTORY"
    return True,"AUTHORIZED_BOUNDED_HANDOFF"

def gh_json(args):
    r = subprocess.run(["gh","api",*args],check=True,capture_output=True,text=True,timeout=30)
    return json.loads(r.stdout)

def bounded_recovery(plan, history, now, enabled=False, api=gh_json, dispatch=None):
    """At most one allowed handoff per run. A dispatch is not a recovery."""
    result = {"enabled":enabled,"provider_credits_requested":0,"attempted":False,
              "results":[],"successful_recovery_verified":False}
    history = list(history)
    candidates = plan.get("candidates",[])
    if not enabled:
        result["reason"]="READ_ONLY_VALIDATION"
        return result,history
    if os.environ.get("GITHUB_REPOSITORY")!=REPOSITORY or os.environ.get("GITHUB_REF")!="refs/heads/main":
        result["reason"]="UNTRUSTED_EXECUTION_CONTEXT"
        return result,history
    if plan.get("credit_spending_allowed") is not False or plan.get("errors"):
        result["reason"]="PLAN_NOT_VERIFIED"
        return result,history
    if not candidates:
        result["reason"]="NO_RECOVERY_CANDIDATE"
        return result,history
    if any(c.get("workflow") not in ALLOWED_HANDOFFS for c in candidates):
        result["reason"]="UNAPPROVED_WORKFLOW"
        return result,history
    for c in candidates:
        workflow=c["workflow"]
        try:
            base="repos/"+REPOSITORY+"/actions/workflows/"+workflow
            info=api([base])
            if info.get("state")!="active":
                result["results"].append({"workflow":workflow,"state":"DEFERRED","reason":"WORKFLOW_NOT_ACTIVE"})
                continue
            run_data=api([base+"/runs?branch=main&per_page=50"])
            runs=run_data.get("workflow_runs")
            # An immutable historical scan cannot improve merely by repeating
            # the same successful run. Retry only failure/absence; a new code
            # revision already triggers its own push run.
            if workflow==HISTORICAL_PROOF and isinstance(runs,list) and runs and runs[0].get("conclusion")=="success":
                result["results"].append({"workflow":workflow,"state":"DEFERRED","reason":"LAST_SCAN_SUCCEEDED_REQUIRE_NEW_EVIDENCE"})
                continue
            allowed,why=dispatch_permission(history,runs,now)
            if not allowed:
                result["results"].append({"workflow":workflow,"state":"DEFERRED","reason":why})
                continue
            event={"workflow":workflow,"attempted_at":now.isoformat(),"reason":c["reason"],"state":"ATTEMPTED"}
            history.append(event)
            result["attempted"]=True
            if dispatch is None:
                subprocess.run(["gh","workflow","run",workflow,"--repo",REPOSITORY,"--ref","main"],
                               check=True,capture_output=True,text=True,timeout=30)
            else:
                dispatch(workflow)
            event["state"]="DISPATCH_ACCEPTED"
            result["results"].append(dict(event))
            break
        except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError) as exc:
            result["results"].append({"workflow":workflow,"state":"FAILED_OR_UNVERIFIED","reason":type(exc).__name__})
            if result["attempted"]:
                history[-1]["state"]="FAILED_OR_UNVERIFIED"
                break
    return result,history
