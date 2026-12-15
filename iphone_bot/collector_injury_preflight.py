"""Refresh stale official evidence before a potential quote, without publishing it."""
import datetime as dt
import json
from pathlib import Path
import sys

from iphone_bot.official_report_sync import active, verified, DOCS


def needed(schedule, report, now):
    issued = verified(report)
    return active(schedule, now) and (not issued or not dt.timedelta() <= now-issued <= dt.timedelta(minutes=60))


def main():
    now = dt.datetime.now(dt.timezone.utc)
    schedule = json.loads((DOCS/'nba_schedule.json').read_text())
    current = json.loads((DOCS/'injury_context.json').read_text())
    if not needed(schedule, current, now):
        print("skip")
        return
    if len(sys.argv) == 1:
        print("refresh")
        return
    # Request only the public report, before attaching any new lines.
    # The regular monitor remains the sole writer of public injury context.
    from iphone_bot import fetch_official_injuries
    fetch_official_injuries.OUT = Path(sys.argv[1])
    fetch_official_injuries.main()
    if needed(schedule, json.loads(fetch_official_injuries.OUT.read_text()), dt.datetime.now(dt.timezone.utc)):
        raise SystemExit("Fresh official context not available")


if __name__ == '__main__':
    main()
