"""Wait for Actions artifact inventory to converge before requesting Pages deploy.

Upload success does not mean the REST metadata endpoint has indexed the ZIP.
Never create a second deployment on an ambiguous response. Fail visibly if
the exact current-run artifact is unavailable after a bounded interval.
"""
import json
import os
import re
import subprocess
import time


def visible(payload,name):
    if not isinstance(payload,dict) or not isinstance(payload.get("artifacts"),list):
        return False
    matching=[a for a in payload["artifacts"] if isinstance(a,dict) and a.get("name")==name]
    return (len(matching)==1 and matching[0].get("expired") is False
            and type(matching[0].get("id")) is int and matching[0]["id"]>0
            and type(matching[0].get("size_in_bytes")) is int and matching[0]["size_in_bytes"]>0)


def wait(fetch,name,*,attempts=12,interval=5,sleep=time.sleep):
    if not re.fullmatch(r"github-pages-attempt-[1-9]\d*",name):
        raise ValueError("Unexpected current-attempt artifact name")
    for attempt in range(1,attempts+1):
        try:
            payload=fetch()
            if visible(payload,name):
                print("Pages artifact visible in deployment inventory; attempt",attempt,flush=True)
                return True
        except (OSError,ValueError,TypeError,subprocess.SubprocessError) as error:
            # Avoid logging credentials, URLs or raw API payloads.
            print("Pages artifact inventory not ready:",type(error).__name__,flush=True)
        if attempt<attempts:sleep(interval)
    return False


def main():
    repository=os.environ["GITHUB_REPOSITORY"]
    run=os.environ["GITHUB_RUN_ID"]
    name=os.environ["PAGES_ARTIFACT_NAME"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repository) or not run.isdigit():
        raise ValueError("Invalid Actions run identity")
    def fetch():
        result=subprocess.run(["gh","api",f"repos/{repository}/actions/runs/{run}/artifacts?per_page=100&name={name}"],
                              capture_output=True,text=True,timeout=12)
        if result.returncode:
            raise OSError("ARTIFACT_INVENTORY_UNAVAILABLE")
        return json.loads(result.stdout)
    if not wait(fetch,name):
        raise SystemExit("Current Pages artifact not visible after bounded retries; deployment was not requested.")


if __name__=="__main__":main()
