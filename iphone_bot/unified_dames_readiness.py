"""Read-only unified Dame's Picks artifact integrity gate.

Checks merged NBA+NFL frontend and all essential input artifacts. Does not spend
provider credits, generate picks, rewrite frozen lines, or claim browser proof.
"""
import csv
import datetime as dt
import io
import json
from pathlib import Path
from scripts.nfl_csv_storage import open_csv, stored_csv

ROOT=Path(__file__).resolve().parents[1]
DOCS=ROOT/"docs"

CORE_NBA={
    "frozen_models":"lagged_matchup_all_market_ledger.json",
    "schedule":"nba_schedule.json",
    "quote_archive":"prizepicks_pregame_line_archive.json",
    "capture_audit":"tonight_capture_gradeability.json",
}
CURRENT_NBA={
    "frozen_models":"ai_no_line_pregame_archive.json",
    "schedule":"nba_schedule.json",
    "quote_board":"nba_odds_github_board.json",
    "coverage_receipt":"automatic_line_coverage.json",
    "capture_audit":"tonight_capture_gradeability.json",
}
CORE_NFL={
    "prop_manifest":"nfl/data/latest_2026.json",
    "schedule":"nfl/data/schedule_2026.json",
    "grading_health":"nfl/data/grading_health_2026.json",
    "graded_standard":"nfl/data/pp_graded_2026.csv",
    "pending_standard":"nfl/data/pp_grading_pending_2026.csv",
}
FRONTEND=("dames-picks/index.html","dames-picks/feeds.js","dames-picks/dames_take.js")

def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

def capture_issue_codes(report):
    """Separate missing game capture from model/archived quote coverage.

    Unknown or legacy incomplete reports remain fail-closed. Coverage reasons
    never convert an incomplete capture report into a healthy one.
    """
    if report.get("schema") == "SHARED_NBA_CAPTURE_GRADEABILITY_V1":
        codes=[]
        games=report.get("games")
        summary=report.get("summary")
        if (not isinstance(games,list) or not isinstance(summary,dict)
                or type(summary.get("schedule_games")) is not int
                or summary["schedule_games"] != len(games)
                or not isinstance(report.get("issues"),list)
                or not isinstance(report.get("historical_capture_gaps"),list)
                or report.get("historical_capture_status") not in ("VERIFIED","FAILED")
                or any(not isinstance(g,dict) or not isinstance(g.get("issues"),list)
                       or g["issues"] or g.get("status") not in (
                           "WAITING_FOR_CAPTURE","OBSERVED_SOURCE_CAPTURE") for g in games)):
            codes.append("CURRENT_CAPTURE_REPORT_INVALID_OR_INCOMPLETE")
        if report.get("historical_capture_gaps") or report.get("historical_capture_status")=="FAILED":
            codes.append("HISTORICAL_PRETIP_CAPTURE_GAPS")
        if report.get("current_operational_status") not in (
                "WAITING_FOR_CAPTURE","OBSERVED_SOURCE_CAPTURE","NO_UPCOMING_GAMES"):
            codes.append("CURRENT_SHARED_CAPTURE_NOT_VERIFIED")
        if (report.get("ready_for_trustworthy_picks") is not False
                or report.get("primary_pick_certification") != "NOT_CERTIFIED_SHARED_RESEARCH"):
            codes.append("RESEARCH_COMPARISON_MISLABELED_AS_CERTIFIED")
        if report.get("status") not in ("WAITING_FOR_CAPTURE","OBSERVED_SOURCE_CAPTURE",
                "NO_UPCOMING_GAMES") and not codes:
            codes.append("PRETIP_CAPTURE_NOT_VERIFIED")
        if any(issue != "HISTORICAL_PRETIP_CAPTURE_GAPS" for issue in
                (report["issues"] if isinstance(report.get("issues"),list) else [])):
            if "CURRENT_SHARED_CAPTURE_NOT_VERIFIED" not in codes:
                codes.append("CURRENT_SHARED_CAPTURE_NOT_VERIFIED")
        return codes
    if report.get("status") == "CAPTURE_VERIFIED":
        return []
    summary = report.get("summary", {})
    if not isinstance(summary, dict):
        summary = {}
    games = report.get("games", [])
    total = summary.get("schedule_games")
    game_capture_verified = (
        isinstance(total, int) and total > 0
        and isinstance(games, list) and len(games) == total
        and all(summary.get(key) == total for key in (
            "games_with_saved_source_quotes", "games_with_frozen_ai",
            "games_with_line_backed_models"))
        and all(isinstance(game, dict)
                and all(isinstance(game.get(key), (int, float)) and game[key] > 0
                        for key in ("source_quotes", "frozen_ai_only", "frozen_line_backed"))
                and isinstance(game.get("issues"), list)
                and set(game["issues"]) <= {"STANDARD_MARKETS_WITHOUT_FROZEN_MODEL"}
                for game in games)
    )
    codes = []
    if not game_capture_verified:
        codes.append("PRETIP_CAPTURE_NOT_VERIFIED")
    historical = summary.get("total_standard_markets_without_frozen_model")
    if isinstance(historical, (int, float)) and historical > 0:
        codes.append("ARCHIVED_STANDARD_THRESHOLDS_WITHOUT_PRIMARY_MODEL")
    current = report.get("current_upcoming_coverage", {})
    if isinstance(current, dict) and current.get("status") == "INCOMPLETE":
        codes.append("CURRENT_STANDARD_OFFERS_WITHOUT_PRIMARY_MODEL")
    # An unexplained incomplete status must never silently pass.
    return codes or ["PRETIP_CAPTURE_NOT_VERIFIED"]

def evaluate(root=DOCS, now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    sections={"app":[],"NBA":[],"NFL":[]}
    shared_mode=(root/"nba_odds_github_board.json").exists()
    current_health=None
    def fail(area,code):
        if code not in sections[area]:
            sections[area].append(code)
    for entry in FRONTEND:
        if not (root/entry).is_file():
            fail("app","UNIFIED_FRONTEND_MISSING:"+entry)
    home=root/"dames-picks/index.html"
    if home.exists():
        html=home.read_text(encoding="utf-8")
        # DS5 is the only public homepage. The real connected NBA/NFL
        # renderer is mounted inside its unified same-origin workspace. Check
        # both files and the mount, rather than expecting the old all-in-one
        # HTML program in the new branded homepage.
        classic=root/"dames-picks/classic.html"
        shell=root/"dames-picks/unified-shell.js"
        original=classic.read_text(encoding="utf-8") if classic.is_file() else ""
        shell_js=shell.read_text(encoding="utf-8") if shell.is_file() else ""
        if not ('feeds.js' in html and 'dames_take.js' in original
                and 'feeds.js' in original and 'unified-shell.js' in html
                and 'new URL("classic.html"' in shell_js):
            fail("app","FRONTEND_ADAPTER_MISSING")
        if not ('getJSON("nfl/data/latest_2026.json")' in original and
                'getJSON("lagged_matchup_all_market_ledger.json")' in original):
            fail("app","NBA_OR_NFL_HANDOFF_MISSING")
        if '../index.html' in html or '../nfl/index.html' in html:
            fail("app","RETIRED_DASHBOARD_LINK_REINTRODUCED")
    for path in ("index.html","nfl/index.html"):
        file=root/path
        if not file.is_file() or "location.replace(" not in file.read_text(encoding="utf-8"):
            fail("app","LEGACY_URL_NOT_REDIRECTING:"+path)
    for key,path in (CURRENT_NBA if shared_mode else CORE_NBA).items():
        file=root/path
        if not file.is_file():
            fail("NBA","MISSING_"+key.upper())
            continue
        try:
            obj=_read_json(file)
            if not isinstance(obj,dict):raise ValueError("not object")
            if key=="frozen_models" and (not isinstance(obj.get("predictions" if shared_mode else "records"),list)
                    or (shared_mode and obj.get("status")!="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE")):
                fail("NBA","FROZEN_MODEL_RECORDS_INVALID")
            if key=="schedule" and not isinstance(obj.get("games"),list):
                fail("NBA","NBA_GAME_SCHEDULE_INVALID")
            if key=="capture_audit":
                if shared_mode:
                    from iphone_bot.nba_market_projection_join import when
                    stamp=when(obj.get("checked_at"))
                    if (obj.get("schema")!="SHARED_NBA_CAPTURE_GRADEABILITY_V1" or not stamp
                            or not dt.timedelta() <= now-stamp <= dt.timedelta(minutes=90)):
                        fail("NBA","CURRENT_CAPTURE_AUDIT_MISSING_OR_STALE")
                for code in capture_issue_codes(obj):
                    fail("NBA",code)
        except (ValueError,TypeError,KeyError,UnicodeError,OSError):
            fail("NBA","CORRUPT_"+key.upper())
    if shared_mode:
        from iphone_bot.current_standard_source_health import check as check_source
        from iphone_bot.publish_current_nba_comparisons import fixture_state
        try:
            board=_read_json(root/"nba_odds_github_board.json")
            schedule=_read_json(root/"nba_schedule.json")
            coverage=_read_json(root/"automatic_line_coverage.json")
            fixture_state(schedule,now)
            current_health=check_source(board,schedule,coverage,now)
            for code in current_health["errors"]:
                fail("NBA",code)
            if current_health["missing_due_games"]:
                fail("NBA","CURRENT_SHARED_CAPTURE_NOT_VERIFIED")
        except (ValueError,TypeError,KeyError,OSError):
            fail("NBA","CURRENT_SHARED_SOURCE_INPUTS_INVALID")
    for key,path in CORE_NFL.items():
        file=root/path
        try:
            if not stored_csv(file).is_file():
                fail("NFL","MISSING_"+key.upper())
                continue
            if path.endswith(".csv"):
                with open_csv(file) as stream:
                    if not csv.DictReader(stream).fieldnames:
                        fail("NFL","CSV_HEADER_INVALID:"+key)
            else:
                obj=_read_json(file)
                if not isinstance(obj,dict):raise ValueError("not object")
                if key=="prop_manifest":
                    files=obj.get("files")
                    if not isinstance(files,list) or not files:
                        fail("NFL","MANIFEST_EMPTY")
                    else:
                        for shard in files:
                            if not isinstance(shard,str) or Path(shard).name!=shard or not (root/"nfl/data"/shard).is_file():
                                fail("NFL","MISSING_PROP_SHARD")
                if key=="schedule" and (not isinstance(obj.get("games"),list) or not obj["games"]):
                    fail("NFL","NFL_SCHEDULE_INVALID")
        except (ValueError,UnicodeError,OSError,EOFError):
            fail("NFL","CORRUPT_"+key.upper())
    app_ready=not sections["app"]
    sports={sport:{"state":"READY" if not issues else "DEGRADED","issues":issues}
            for sport,issues in (("NBA",sections["NBA"]),("NFL",sections["NFL"]))}
    if shared_mode:
        sports["NBA"].update(current_operational_status=(current_health or {}).get("status","BLOCKED"),
            ready_for_trustworthy_picks=False,primary_pick_certification="NOT_CERTIFIED_SHARED_RESEARCH")
        if not sections["NBA"] and (current_health or {}).get("status")=="WAITING_FOR_CAPTURE":
            sports["NBA"]["state"]="WAITING_FOR_CAPTURE"
    failed=not app_ready or any(x["state"]=="DEGRADED" for x in sports.values())
    return {"checked_at":now.isoformat(),
            "status":"DEGRADED" if failed else "WAITING_FOR_CAPTURE" if any(
                x["state"]=="WAITING_FOR_CAPTURE" for x in sports.values()) else "READY",
            "app":{"state":"READY" if app_ready else "DEGRADED","issues":sections["app"]},
            "sports":sports,
            "scope":"UNIFIED_ARTIFACT_INTEGRITY_ONLY",
            "live_browser_verified":False,
            "provider_refresh_verified":False,
            "ready_for_trustworthy_picks":False,
            "note":"Artifact integrity is not proof of live browser rendering, current provider line availability, calibrated pick accuracy, or successful final grading."}

def main():
    report=evaluate()
    target=DOCS/"dames-picks/unified_readiness.json"
    target.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"app":report["app"],"sports":report["sports"]}))
    if report["status"] not in ("READY","WAITING_FOR_CAPTURE"):
        raise SystemExit(2)

if __name__=="__main__":
    main()
