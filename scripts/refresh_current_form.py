"""Recompute current form in an isolated CI checkout after guarded input races."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

def validate(value):
    if (value.get("season") != "2026-27"
            or value.get("log_fields") != ["date","opponent","PTS","REB","AST","PRA","MIN"]
            or value.get("log_games") != 20
            or value.get("is_ai") is not False or value.get("is_prizepicks") is not False
            or value.get("observed_player_games",0) < 1000
            or not isinstance(value.get("players"),list) or len(value["players"]) < 80
            or any(not isinstance(p.get("log"),list) or len(p["log"]) > 20
                   or any(not isinstance(row,list) or len(row) != 7 for row in p["log"])
                   for p in value["players"])):
        raise ValueError("Invalid current-form source or player coverage")


def refresh(repo, cache):
    env=dict(os.environ,NBA_FORM_RETRY_RECEIPTS=str(cache))
    subprocess.run([sys.executable,"-u","iphone_bot/fetch_current_form.py"],
                   cwd=repo,env=env,check=True)


def guarded_publish(kind, repo):
    # A retry may have fetched updated source. Run that checkout's guard.
    return subprocess.run([sys.executable,"scripts/publish_sports_snapshot.py",kind],cwd=repo).returncode


def run(repo=Path("."), attempts=3, producer=refresh, publisher=guarded_publish):
    """The checkout is disposable; never force-push or replay stale output."""
    if type(attempts) is not int or not 1 <= attempts <= 3:
        raise ValueError("Current-form recomputations are bounded to three attempts")
    repo=Path(repo).resolve()
    def git(*args,check=True):
        return subprocess.run(["git",*args],cwd=repo,text=True,capture_output=True,check=check)
    with tempfile.TemporaryDirectory(prefix="nba-form-retry-") as folder:
        cache=Path(folder)/"receipts.json"
        for attempt in range(1,attempts+1):
            git("fetch","--no-tags","origin","main")
            git("reset","--hard","FETCH_HEAD")
            producer(repo,cache)
            value=json.loads((repo/"docs/current_form.json").read_text())
            validate(value)
            print("Verified player form feed",len(value["players"]),"players",
                  value["observed_player_games"],"player-game records",flush=True)
            # Observations keep their capture times. The next producer replays
            # exact fixture/box validation against its newly fetched inputs.
            proof=value.get("official_form_supplement") or {}
            cache.write_text(json.dumps({"official_form_supplement":{
                "receipts":proof.get("receipts",[])}}))
            git("add","--","docs/current_form.json")
            changed=git("diff","--cached","--quiet",check=False).returncode
            if changed == 0:
                print("No current-form changes",flush=True)
                return 0
            if changed != 1:
                raise RuntimeError("Cannot inspect generated current-form changes")
            git("commit","-m","Refresh verified 2026-27 NBA player current form")
            result=publisher("form",repo=repo)
            if result != 75:
                return result
            print("Current-form publication requires recomputation; attempt",
                  attempt,"of",attempts,flush=True)
        print("::error::Current-form inputs kept changing; no stale form published",flush=True)
        return 75


if __name__ == "__main__":
    sys.exit(run())
