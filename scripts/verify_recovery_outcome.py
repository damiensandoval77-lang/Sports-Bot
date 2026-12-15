"""Bounded same-run verification of credit-free recovery and public data.

A dispatched workflow is not a repair. Never writes source data or invents
missing forecasts. This verifies published data, not browser interaction.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

# The Actions workflow and local operators may call this file by path.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import time
import urllib.request
from zoneinfo import ZoneInfo

FILES = ('production_readiness.json', 'ai_forecast_grade_status.json',
         'grading_overdue_health.json', 'tonight_capture_gradeability.json')
BASE = 'https://damiensandoval77-lang.github.io/Sports-Bot/'
REPO = 'damiensandoval77-lang/Sports-Bot'
UTC = dt.timezone.utc

# The current shared collector replaced the old primary capture schema. Keep
# legacy archived reports readable, but audit current NBA and NFL evidence.
SHARED_SCHEMA = "SHARED_NBA_CAPTURE_GRADEABILITY_V1"
SHARED_FILES = ("nba_odds_github_board.json", "nba_schedule.json",
                "automatic_line_coverage.json", "dames-picks/published_pick_settlement.json",
                "nfl/data/grading_health_2026.json", "nfl/data/schedule_2026.json",
                "nfl/data/boxscores/health.json", "nfl/data/standard_quote_only_2026.json",
                "nfl/data/prospective_calibration_2026.json")
ALL_FILES = FILES + SHARED_FILES

def shared_mode(documents):
    capture=documents.get(FILES[3])
    return isinstance(capture,dict) and capture.get("schema")==SHARED_SCHEMA

def nonnegative(value):
    return type(value) is int and value>=0

def shared_capture_checks(documents,capture,now):
    from iphone_bot.current_standard_source_health import check as source_health
    from iphone_bot.nfl_grading_heartbeat import evaluate as nfl_health
    reasons=[]
    evidence={}
    for path in SHARED_FILES:
        if not isinstance(documents.get(path),dict) or not documents[path]:
            reasons.append("MISSING_OR_INVALID:"+path)
    summary=capture.get("summary")
    fields=("schedule_games","games_with_saved_source_quotes","total_standard_source_quotes",
            "total_frozen_research_comparisons","total_ai_only","total_line_backed")
    valid=isinstance(summary,dict) and all(nonnegative(summary.get(k)) for k in fields)
    if valid:
        valid=(summary["games_with_saved_source_quotes"]<=summary["schedule_games"]
               and summary["total_frozen_research_comparisons"]<=summary["total_standard_source_quotes"])
    missing=None
    if not valid:
        reasons.append("SHARED_CAPTURE_COUNTS_INVALID")
    else:
        missing=summary["total_standard_source_quotes"]-summary["total_frozen_research_comparisons"]
        evidence["nba_source_quotes"]=summary["total_standard_source_quotes"]
        evidence["nba_research_comparisons"]=summary["total_frozen_research_comparisons"]
        evidence["nba_quote_only"]=missing
        evidence["nba_certified_primary_picks"]=summary["total_line_backed"]
        if missing:reasons.append("SHARED_QUOTES_WITHOUT_FROZEN_RESEARCH_COMPARISON")
    if capture.get("historical_capture_gaps"):
        reasons.append("HISTORICAL_PRETIP_CAPTURE_GAPS")
        evidence["historical_capture_gaps"]=capture["historical_capture_gaps"]
    elif capture.get("historical_capture_status")=="FAILED":
        reasons.append("HISTORICAL_CAPTURE_EVIDENCE_INCONSISTENT")
    current=capture.get("current_operational_status")
    if current not in ("OBSERVED_SOURCE_CAPTURE","WAITING_FOR_CAPTURE","NO_UPCOMING_GAMES"):
        reasons.append("CURRENT_SHARED_CAPTURE_NOT_VERIFIED")
    if not reasons or all(isinstance(documents.get(x),dict) and documents[x] for x in SHARED_FILES[:3]):
        try:
            actual=source_health(documents[SHARED_FILES[0]],documents[SHARED_FILES[1]],documents[SHARED_FILES[2]],now)
            evidence["current_source_health"]=actual["status"]
            evidence["current_missing_due_games"]=actual["missing_due_games"]
            if actual["errors"] or actual["missing_due_games"]:
                reasons.append("CURRENT_SHARED_SOURCE_COVERAGE_DEGRADED")
        except (KeyError,ValueError,TypeError,AttributeError):
            reasons.append("CURRENT_SHARED_SOURCE_COVERAGE_INVALID")
    try:
        nfl=nfl_health(now,documents)
        evidence["nfl_stages"]=nfl
        for stage in nfl:
            if stage["status"]=="FAIL":reasons.append("NFL:"+stage["stage"])
    except (KeyError,ValueError,TypeError,AttributeError):
        reasons.append("NFL_GRADE_EVIDENCE_INVALID")
    settlement=documents.get(SHARED_FILES[3]) or {}
    if settlement.get("status")!="READY" or settlement.get("overdue_missing_verified_finals")!=0:
        reasons.append("NBA_PUBLISHED_PICK_SETTLEMENT_NOT_VERIFIED")
    quote=documents.get(SHARED_FILES[7]) or {}
    coverage=quote.get("coverage") or {}
    if coverage:
        keys=("provider_standard_offers","modeled_standard_offers","verified_quote_only_offers","excluded_unmatched_offers")
        if not all(nonnegative(coverage.get(k)) for k in keys) or coverage[keys[0]]!=sum(coverage[k] for k in keys[1:]):
            reasons.append("NFL_PROVIDER_OFFER_ACCOUNTING_INVALID")
        else:
            evidence["nfl_source_offer_coverage"]={k:coverage[k] for k in keys}
    else:reasons.append("NFL_PROVIDER_OFFER_COVERAGE_MISSING")
    cal=documents.get(SHARED_FILES[8]) or {}
    evidence["nfl_probability_calibrated"]=cal.get("calibrated") is True
    evidence["nfl_calibration_summary"]=cal.get("summary")
    # This is an operational audit; it cannot certify model accuracy.
    evidence["primary_pick_certification"]=capture.get("primary_pick_certification")
    return reasons,evidence,missing


def moment(value):
    try:
        value = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return value if value.tzinfo else None
    except (ValueError, TypeError):
        return None


def evaluate(documents, now=None, not_before=None):
    now = now or dt.datetime.now(UTC)
    reasons = []
    for name in FILES:
        if not isinstance(documents.get(name), dict) or not documents[name]:
            reasons.append('MISSING_OR_INVALID:' + name)
    documents = {name: value if isinstance(value, dict) else {} for name, value in documents.items()}
    ready = documents.get(FILES[0]) or {}
    grades = documents.get(FILES[1]) or {}
    overdue = documents.get(FILES[2]) or {}
    capture = documents.get(FILES[3]) or {}
    stamp = moment(ready.get('checked_at'))
    if ready.get('status') != 'READY' or not stamp or not 0 <= (now-stamp).total_seconds() <= 3600:
        reasons.append('READINESS_NOT_FRESH_AND_READY')
    if not_before and (not stamp or stamp < not_before):
        reasons.append('NO_POST_RECOVERY_READINESS_EVIDENCE')
    # Missing counts must never become zero and unknown health must not pass.
    if type(grades.get('ungraded')) is not int or grades['ungraded'] != 0:
        reasons.append('FROZEN_FORECASTS_NOT_FULLY_ACCOUNTED')
    # A stale or internally inconsistent zero backlog cannot prove recovery.
    for name, document, field in ((FILES[1], grades, 'generated_at'),
                                  (FILES[2], overdue, 'checked_at')):
        observed = moment(document.get(field))
        if not observed or not 0 <= (now-observed).total_seconds() <= 26*3600:
            reasons.append('GRADING_EVIDENCE_STALE_OR_UNDATED:' + name)
    counts = [grades.get(key) for key in ('recorded_pregame_forecasts', 'graded',
              'verified_dnp_exclusions', 'verified_pretip_transfer_exclusions', 'ungraded')]
    counts.append(grades.get("verified_gamebook_nonparticipants",0))
    if (any(type(value) is not int or value < 0 for value in counts)
            or counts[0] != sum(counts[1:])):
        reasons.append('FROZEN_FORECAST_COUNTS_DO_NOT_RECONCILE')
    if overdue.get('status') != 'NO_OVERDUE_PENDING':
        reasons.append('OVERDUE_GRADE_HEALTH_NOT_VERIFIED')
    summary = capture.get('summary')
    summary = summary if isinstance(summary, dict) else {}
    evidence={}
    if shared_mode(documents):
        extra,evidence,missing=shared_capture_checks(documents,capture,now)
        reasons.extend(extra)
    else:
        missing = summary.get('total_standard_markets_without_frozen_model')
        if type(missing) is not int or missing != 0 or capture.get('status') != 'CAPTURE_VERIFIED':
            reasons.append('PRIMARY_FROZEN_MODEL_COVERAGE_INCOMPLETE')
    capture_time = moment(capture.get('checked_at'))
    if (capture.get('game_date_eastern') != now.astimezone(ZoneInfo('America/New_York')).date().isoformat()
            or not capture_time or not 0 <= (now-capture_time).total_seconds() <= 10800):
        reasons.append('CAPTURE_EVIDENCE_NOT_CURRENT')
    return {'healthy': not reasons, 'reasons': reasons,
            'readiness_status': ready.get('status'),
            'readiness_checked_at': ready.get('checked_at'),
            'ungraded_frozen_forecasts': grades.get('ungraded'),
            'missing_primary_frozen_models': missing if not shared_mode(documents) else None,
            'shared_quote_only_models': missing if shared_mode(documents) else None,
            'domain_evidence': evidence}


def fetch_json(url):
    req = urllib.request.Request(url, headers={'Cache-Control': 'no-cache',
                                'User-Agent': 'SportsBot-RecoveryVerifier'})
    with urllib.request.urlopen(req, timeout=15) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise ValueError('Expected JSON object at ' + url)
    return value


def observe(not_before=None):
    sha = subprocess.check_output(['gh', 'api', f'repos/{REPO}/commits/main',
                                   '--jq', '.sha'], text=True, timeout=20).strip()
    if len(sha) != 40 or any(c not in '0123456789abcdef' for c in sha):
        raise ValueError('Invalid pinned main SHA')
    stamp = str(time.time_ns())
    source = {name: fetch_json(f'https://raw.githubusercontent.com/{REPO}/{sha}/docs/{name}')
              for name in FILES}
    names=ALL_FILES if shared_mode(source) else FILES
    for name in names:
        if name not in source:
            source[name]=fetch_json(f'https://raw.githubusercontent.com/{REPO}/{sha}/docs/{name}')
    served = {name: fetch_json(BASE + name + '?recovery_audit=' + stamp) for name in names}
    result = evaluate(source, not_before=not_before)
    result['main_sha'] = sha
    result['public_base'] = BASE
    result['public_data_matches_main'] = all(source[name] == served[name] for name in names)
    if not result['public_data_matches_main']:
        result['healthy'] = False
        result['reasons'].append('PUBLIC_DATA_NOT_YET_MATCHING_PINNED_MAIN')
    result['verification_scope'] = 'PUBLIC_DATA_ONLY_NOT_BROWSER_UI'
    return result


def verify(wait_seconds=0, interval=30, not_before=None, observer=observe,
           clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + wait_seconds
    attempts = []
    while True:
        try:
            result = observer(not_before=not_before)
        except Exception as error:
            result = {'healthy': False, 'reasons': ['VERIFICATION_FETCH_FAILED'],
                      'error': type(error).__name__ + ': ' + str(error)[:300]}
        result['checked_at'] = dt.datetime.now(UTC).isoformat()
        attempts.append(result)
        if result['healthy'] or clock() >= deadline:
            break
        sleep(min(interval, max(0, deadline-clock())))
    return {'status': 'PUBLIC_DATA_VERIFIED' if result['healthy'] else 'BLOCKED',
            'attempts': attempts, 'final': result,
            'note': 'Dispatch/green CI alone is not a repair; browser UI remains a separate gate.'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--local', action='store_true')
    parser.add_argument('--wait-seconds', type=int, default=0)
    parser.add_argument('--not-before')
    parser.add_argument('--output', default='out/repo-audit/recovery-verification.json')
    args = parser.parse_args()
    if args.not_before and not moment(args.not_before):
        parser.error('--not-before requires timezone-aware ISO timestamp')
    if not 0 <= args.wait_seconds <= 480:
        parser.error('--wait-seconds must be between 0 and 480')
    if args.local:
        documents = {}
        for name in ALL_FILES:
            try:
                documents[name] = json.loads((Path('docs') / name).read_text())
            except (OSError, ValueError):
                documents[name] = {}
        final = evaluate(documents)
        report = {'status': 'LOCAL_DATA_HEALTHY' if final['healthy'] else 'BLOCKED', 'final': final}
    else:
        report = verify(args.wait_seconds, not_before=moment(args.not_before))
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write('\n## Recovery outcome: ' + report['status'] + '\n\n')
            stream.write('Public data is not a browser UI verification. See the recovery receipt artifact.\n')
            stream.write('\nReasons: ' + ', '.join(report['final']['reasons']) + '\n')
    return 0 if report['final']['healthy'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
