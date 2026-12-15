"""Single-writer injury publication, plus an independent deployed-data check."""
import datetime as dt
import json
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from iphone_bot.free_official_nba_injury_watch import official_rows, update
from iphone_bot.injury_refresh_integrity import ts

DOCS = Path("docs")
PUBLIC = "https://damiensandoval77-lang.github.io/Sports-Bot/injury_context.json"


def active(schedule, now):
    return any(now-dt.timedelta(hours=4) < start <= now+dt.timedelta(hours=8)
               for game in schedule.get("games", []) if (start := ts(game.get("start")))
               and game.get("game_state") not in {"post", "final", "cancelled", "postponed"})


def verified(report):
    proof = official_rows(report)
    return proof[0] if proof and proof[1] else None


def select(current, previous, fetched, now):
    # Another job may have published while PDF processing was in progress.
    latest = max((r for r in (current, previous.get("report", {}), fetched)
                  if verified(r) and verified(r) <= now), key=verified, default=None)
    if not latest:
        raise ValueError("No verified official report")
    watch, changed, reason = update(previous, latest, now)
    return latest, watch, bool(changed and watch.get("new_changes")), reason


def health(current, deployed, schedule, now):
    issued = verified(current)
    if active(schedule, now) and (not issued or not dt.timedelta() <= now-issued <= dt.timedelta(minutes=90)):
        return "source"
    public = verified(deployed)
    if issued and (not public or public < issued or public > now):
        return "deployment"
    return "current"


def main():
    now = dt.datetime.now(dt.timezone.utc)
    def read(name):
        return json.loads((DOCS/name).read_text())
    report = read("injury_context.json")
    schedule = read("nba_schedule.json")
    if sys.argv[1] == "check":
        try:
            with urlopen(PUBLIC+"?check="+str(time.time_ns()), timeout=18) as r:
                live = json.load(r)
        except (OSError, ValueError):
            live = {}
        print(health(report, live, schedule, now))
        return
    candidate = json.loads(Path(sys.argv[1]).read_text())
    previous = read("free_nba_injury_watch.json") if (DOCS/"free_nba_injury_watch.json").exists() else {}
    latest, watch, changed, reason = select(report, previous, candidate, now)
    if health(latest, latest, schedule, now) == "source":
        raise SystemExit("Official injury data expired during an active slate")
    print("Verified official report", verified(latest), reason)
    if latest != report:
        (DOCS/"injury_context.json").write_text(json.dumps(latest, indent=2)+"\n")
    if watch != previous:
        (DOCS/"free_nba_injury_watch.json").write_text(json.dumps(watch, indent=2)+"\n")
    Path(sys.argv[2]).write_text("yes" if changed and active(schedule, now) else "no")


if __name__ == "__main__":
    main()
