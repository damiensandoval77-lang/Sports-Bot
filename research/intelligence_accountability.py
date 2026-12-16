"""Company accountability ledger. No additional provider or model calls.

An owner is responsible for investigating an incident, not necessarily causing
it. Count independently verified closures, not successful workflow launches.
"""
from collections import Counter
from datetime import timedelta
from research.intelligence_team import DEPARTMENTS, owner_for, stamp

SLA_MINUTES = {"P0":30, "P1":120}
ACTIVE = {"OPEN", "UNVERIFIED"}

def elapsed_minutes(value, now):
    try:
        delta=(now-stamp(value)).total_seconds()/60
        return round(delta,1) if delta>=0 else None
    except (ValueError,TypeError,AttributeError,OverflowError):
        return None

def boss_for(worker):
    return next(k for k,v in DEPARTMENTS.items() if worker in v)

def accountability(team, memory, prior, now):
    """Persist distinct incident episodes; scorecards are descriptive, not grades."""
    tasks = {}
    old = prior.get("tasks",{})
    for key, incident in memory.get("incidents",{}).items():
        if not isinstance(incident,dict):
            continue
        owner=owner_for(key)
        boss=boss_for(owner)
        episode=incident.get("episodes",1)
        previous=old.get(key,{})
        same=previous.get("episode")==episode
        status=incident.get("state","UNVERIFIED")
        if same:
            started=previous.get("episode_observed_from")
        elif previous:
            started=now.isoformat()
        else:
            # On migration, an incident with multiple episodes has no reliable
            # timestamp for the newest episode. Do not reuse first-ever time.
            started=incident.get("first_seen") if episode==1 else now.isoformat()
        prior_closed=previous.get("verified_closed_episodes",0)
        counted=previous.get("last_counted_closed_episode")
        closed_now=status=="CLEARED_FROM_REPORT" and bool(incident.get("cleared_at"))
        if closed_now and counted!=episode:
            # Count only the closure actually observed in this accountability
            # ledger, never assume all prior episodes were resolved.
            prior_closed+=1
            counted=episode
        age=elapsed_minutes(started,now)
        evidence=incident.get("evidence") or {}
        urgent=key.startswith(("capture:","comparison:")) and evidence.get("capture_due") is True
        priority="P0" if urgent or (same and previous.get("priority")=="P0") else "P1"
        overdue=status in ACTIVE and age is not None and age>=SLA_MINUTES[priority]
        reopened=isinstance(episode,int) and episode>1
        escalation="CEO" if overdue and (priority=="P0" or reopened or age>=2*SLA_MINUTES[priority]) else boss if overdue or (status in ACTIVE and reopened) else None
        tasks[key]={
            "owner":owner,"reports_to":boss,"episode":episode,"state":status,
            "priority":priority,"episode_observed_from":started,
            "age_minutes_at_review":age,"review_target_minutes":SLA_MINUTES[priority],
            "overdue":overdue,"escalated_to":escalation,
            "verified_closed_episodes":prior_closed,"last_counted_closed_episode":counted,
            "last_verified_closure_at":incident.get("cleared_at") if closed_now else previous.get("last_verified_closure_at"),
            "next_action":incident.get("action"),
        }
    # Keep unknown/disappeared incident history, but never fabricate closure.
    for key, previous in old.items():
        if key not in tasks:
            tasks[key]={**previous,"state":"UNVERIFIED","overdue":False,
                         "age_minutes_at_review":elapsed_minutes(previous.get("episode_observed_from"),now),
                         "escalated_to":previous.get("reports_to"),
                         "next_action":"Incident absent from current ledger; require independent reconciliation."}
    workers={}
    for boss, children in DEPARTMENTS.items():
        for owner in children:
            assigned=[v for v in tasks.values() if v["owner"]==owner]
            active=[v for v in assigned if v["state"] in ACTIVE]
            role=team.get("agents",{}).get(owner,{})
            workers[owner]={
                "reports_to":boss,"state":role.get("state","UNVERIFIED"),
                "open":sum(t["state"]=="OPEN" for t in active),
                "unverified":sum(t["state"]=="UNVERIFIED" for t in active),
                "overdue":sum(t["overdue"] for t in active),
                "reopened":sum(t.get("episode",0)>1 for t in active),
                "verified_closed_episodes":sum(t["verified_closed_episodes"] for t in assigned),
                "oldest_active_minutes":max((t["age_minutes_at_review"] for t in active if t["age_minutes_at_review"] is not None),default=None),
                "evidence":role.get("evidence",{}),
                "waiting_for_evidence":sum(a.get("owner")==owner and a.get("state")=="WAITING_FOR_EVIDENCE" for a in team.get("assignments",[])),
            }
    supervisors={}
    for boss,children in DEPARTMENTS.items():
        rows=[workers[w] for w in children]
        supervisors[boss]={"reports_to":"CEO","state":team.get("supervisors",{}).get(boss,{}).get("state","UNVERIFIED"),
            "workers":list(children),**{k:sum(r[k] for r in rows) for k in ("open","unverified","overdue","reopened","verified_closed_episodes","waiting_for_evidence")},
            "escalations":[k for k,v in tasks.items() if v["reports_to"]==boss and v["escalated_to"]]}
    summary={"schema":1,"reviewed_at":now.isoformat(),"workers":workers,"supervisors":supervisors,
            "ceo_escalations":[k for k,v in tasks.items() if v["escalated_to"]=="CEO"],
            "supervisor_escalations":[k for k,v in tasks.items() if v["escalated_to"] not in (None,"CEO")],
            "tasks":tasks,"review_target_minutes":SLA_MINUTES,
            "note":"Accountability tracks investigation ownership, not blame. Closures count only observed evidence-based transitions. Review targets are evaluated when the scheduled supervisor runs, not guaranteed response times. No accuracy grade is inferred from incident counts."}
    return summary,{"schema":1,"tasks":tasks,"updated_at":now.isoformat()}
