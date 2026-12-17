"""Wake the independent NBA grader for verified finals with pending originals.

A fresh official scoreboard is a scheduling hint, never a settlement receipt.
Only exact, unique fixture/date matches can wake the existing free grader.
"""
import datetime as dt
import json
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

UTC=dt.timezone.utc
ACTIVE={"queued","in_progress","requested","waiting","pending"}
REPO="damiensandoval77-lang/Sports-Bot"
WORKFLOW="grade_frozen_ai_forecasts.yml"


def stamp(value):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.astimezone(UTC) if t.tzinfo else None
    except (ValueError,TypeError,OverflowError):
        return None


def due_finals(scoreboard,audit,now):
    if not isinstance(scoreboard,dict) or not isinstance(audit,dict):
        return []
    observed=stamp(scoreboard.get("generated_at"))
    checked=stamp(audit.get("checked_at"))
    if (scoreboard.get("status")!="OBSERVED_NBA_LIVE_SCOREBOARD" or
        scoreboard.get("is_live_score_source") is not True or not observed or
        not checked or not 0<=(now-observed).total_seconds()<=1200 or
        not 0<=(now-checked).total_seconds()<=5400 or
        audit.get("status")!="VERIFIED_FINAL_ROWS_OUTSTANDING"):
        return []
    games=scoreboard.get("games")
    days=audit.get("days")
    if not isinstance(games,list) or not isinstance(days,dict):
        return []
    due=[]
    for day,row in days.items():
        if not isinstance(row,dict):
            continue
        pending=row.get("pending")
        groups=row.get("pending_by_game")
        captured,accounted=row.get("captured"),row.get("accounted_for")
        if (type(pending) is not int or pending<=0 or
            type(captured) is not int or type(accounted) is not int or
            accounted<0 or captured!=accounted+pending or
            not isinstance(groups,dict) or not groups or
            any(type(v) is not int or v<=0 for v in groups.values()) or
            sum(groups.values())!=pending):
            continue
        for name,count in groups.items():
            matches=[g for g in games if isinstance(g,dict) and
                     g.get("game")==name and g.get("date_eastern")==day]
            if len(matches)!=1:
                continue
            g=matches[0]
            start=stamp(g.get("start"))
            gid=g.get("id")
            if (g.get("game_state")!="post" or not isinstance(gid,str) or
                not gid.isdigit() or not start or start>observed or
                start.astimezone(ZoneInfo("America/New_York")).date().isoformat()!=day):
                continue
            due.append({"game_id":gid,"game":name,"pending":count})
    return sorted(due,key=lambda g:g["game_id"])


def allowed(runs,now):
    if not isinstance(runs,list):
        return False
    for run in runs:
        if not isinstance(run,dict) or run.get("head_branch")!="main":
            return False
        if run.get("status") in ACTIVE or run.get("status")!="completed":
            return False
        started=stamp(run.get("created_at"))
        finished=stamp(run.get("updated_at"))
        if not started or not finished or not started<=finished<=now:
            return False
        # Delay retries after completion, including failure. A scheduled
        # grader or existing trigger is allowed to finish first.
        if (now-finished).total_seconds()<600:
            return False
    return True


def main():
    now=dt.datetime.now(UTC)
    def load(path):
        return json.loads(Path(path).read_text())
    due=due_finals(load("docs/nba_scoreboard_independent.json"),
                   load("docs/ai_forecast_coverage_audit.json"),now)
    if not due:
        print("No fresh exact confirmed-final pending groups")
        return
    print("Verified final pending groups:",json.dumps(due))
    response=subprocess.check_output(["gh","api",f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=20"],text=True,timeout=30)
    if not allowed(json.loads(response).get("workflow_runs"),now):
        print("Existing grader or cooldown; defer without changing evidence")
        return
    subprocess.run(["gh","workflow","run",WORKFLOW,"--repo",REPO,"--ref","main"],check=True,timeout=30)
    print("Grader dispatch accepted; settlement remains independently unverified")


if __name__=="__main__":
    main()
