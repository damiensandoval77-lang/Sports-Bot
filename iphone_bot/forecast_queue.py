"""Carry unresolved original observations through archive rollover and runner outages."""
import datetime as dt
import json
import subprocess
from collections import Counter
from pathlib import Path

from iphone_bot.grade_frozen_ai_forecasts import ROOT, ARCHIVE, LEDGER, eligible_predictions, key, utc, eastern_day

QUEUE = ROOT / 'docs/nba_forecast_accountability.json'
SEED = Path(__file__).with_name('recovered_pretip_originals.json')
BASE = '4b3e30a84aaa3a3dde2220fa2fd2a28e3c9dc0ea'


def collect(archive, previous, resolved, now):
    # Only the immutable prediction fields determine identity and settlement.
    existing = {key(p): p for p in resolved if p['status'] != 'PENDING'}
    rows = {}
    for p in [*previous, *archive]:
        ident = key(p)
        if ident in existing:
            continue
        old = rows.setdefault(ident, p)
        if any(old.get(k) != p.get(k) for k in ('captured_at','player','projection','line','is_pregame_prediction')):
            raise ValueError('Conflicting frozen observations for '+ident)
    return eligible_predictions(rows.values(), now, days_back=36500)


def pending(archive, resolved, now):
    state = json.loads(QUEUE.read_text()) if QUEUE.exists() else {}
    previous = state.get('pending', []) + [r['original'] for r in json.loads(SEED.read_text())]
    path = ARCHIVE.relative_to(ROOT).as_posix()
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT).decode().strip()
    # Replay intermediate snapshots, even if the runner missed the entire slate.
    last = state.get('checkpoint', BASE)
    refs = git('rev-list','--reverse',last+'..HEAD','--',path).splitlines()
    for ref in refs[:-1]:
        previous.extend(json.loads(git('show',ref+':'+path))['predictions'])
    return collect(archive, previous, resolved, now), refs[-1] if refs else last


def publish():
    now = dt.datetime.now(dt.timezone.utc)
    records = json.loads(LEDGER.read_text())['records']
    rows, checkpoint = pending(json.loads(ARCHIVE.read_text())['predictions'], records, now)
    overdue = Counter(eastern_day(p['start']) for p in rows if now-utc(p['start']) >= dt.timedelta(hours=4))
    result = dict(checked_at=now.isoformat(), checkpoint=checkpoint,
                  status='OVERDUE' if overdue else 'NO_OVERDUE_PENDING',
                  totals=dict(Counter(r['status'] for r in records), open_started=len(rows), overdue=sum(overdue.values())),
                  overdue_by_date=overdue, pending=rows)
    QUEUE.write_text(json.dumps(result, ensure_ascii=False)+'\n')
    print(result['totals'], overdue)


if __name__ == '__main__':
    publish()
