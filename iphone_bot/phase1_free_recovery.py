"""Plan credit-free recovery of stale Sports-Bot production inputs.

Only dispatch existing free-source workflows. Never trigger a paid odds or
PrizePicks collector, fabricate lines, or mark unresolved grades as settled.
"""
try:
    from .prizepicks_provenance import SOURCES as PP_SOURCES, STATUSES as PP_STATUSES, board_source
except ImportError:
    from prizepicks_provenance import SOURCES as PP_SOURCES, STATUSES as PP_STATUSES, board_source
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
UTC=dt.timezone.utc
ET=ZoneInfo("America/New_York")

def read(root,path):
    try:return json.loads((Path(root)/path).read_text(encoding="utf-8"))
    except (OSError,ValueError,TypeError):return {}

def fresh(value,now,minutes):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return bool(t.tzinfo) and 0<=(now-t.astimezone(UTC)).total_seconds()<=minutes*60
    except (ValueError,TypeError):return False

def plan(root=ROOT,now=None):
    now=now or dt.datetime.now(UTC)
    day=now.astimezone(ET).date().isoformat()
    yesterday=(now.astimezone(ET).date()-dt.timedelta(days=1)).isoformat()
    schedule=read(root,"docs/nba_schedule.json")
    health=read(root,"docs/ai_prizepicks_quick_join_health.json")
    pp=read(root,"docs/prizepicks_model_input.json")
    ai=read(root,"docs/ai_projection_fallback.json")
    horizon=read(root,"docs/nba_schedule_horizon_audit.json")
    # Both filenames are rolling as-of reports. After Eastern midnight, the
    # former "today" report can be the only receipt for yesterday's originals.
    # Select the newest receipt per date within the grader's three-day window;
    # an older unresolved copy must not override a newer settled receipt.
    grade_reports={}
    grade_floor=now.astimezone(ET).date()-dt.timedelta(days=3)
    for path in ("docs/ai_forecast_grade_status.json",
                 "docs/ai_forecast_today_grade_status.json"):
        report=read(root,path)
        if not isinstance(report,dict):continue
        try:
            target=dt.date.fromisoformat(str(report.get("game_date_eastern")))
            observed=dt.datetime.fromisoformat(str(report.get("generated_at")).replace("Z","+00:00"))
        except (ValueError,TypeError):continue
        remaining=report.get("ungraded")
        if (not grade_floor<=target<now.astimezone(ET).date()
            or not observed.tzinfo or observed>now
            or type(remaining) is not int or remaining<0):continue
        previous=grade_reports.get(target.isoformat())
        if previous is None or observed>previous[0]:
            grade_reports[target.isoformat()]=(observed,remaining)
        elif observed==previous[0]:
            # A tied contradictory receipt cannot erase unresolved originals.
            grade_reports[target.isoformat()]=(observed,max(previous[1],remaining))
    shared_selected=(Path(root)/"docs/nba_odds_github_board.json").exists()
    shared=read(root,"docs/nba_odds_github_board.json") if shared_selected else {}
    current=read(root,"docs/nba_current_comparison_status.json") if shared_selected else {}
    shared=shared if isinstance(shared,dict) else {}
    current=current if isinstance(current,dict) else {}
    tasks=[]
    def add(file,reason):
        if file not in [x["workflow"] for x in tasks]:
            tasks.append({"workflow":file,"reason":reason})
    official_complete=(schedule.get("official_fixture_reconciliation",{})
        .get("verified_daily_counts",{}).get(day,{}).get("complete") is True)
    # The season master is verified independently; the current daily provider
    # need not repeat an additional manual official-count reference.
    day_horizon=(horizon.get("next_two_days_reconciliation") or {}).get(day) or {}
    today_rows=[g for g in schedule.get("games",[]) if isinstance(g,dict)
                and g.get("date_eastern")==day]
    season_complete=(
        horizon.get("status")=="READY"
        and fresh(horizon.get("checked_at"),now,480)
        and isinstance(day_horizon.get("season_fixed_games"),int)
        and day_horizon["season_fixed_games"]>0
        and day_horizon.get("daily_games")==day_horizon["season_fixed_games"]
        and len(today_rows)==day_horizon["daily_games"]
        and not day_horizon.get("missing"))
    schedule_complete=official_complete or season_complete
    if not fresh(schedule.get("generated_at"),now,180) or not schedule_complete:
        add("nba-schedule.yml","MISSING_OR_STALE_VERIFIED_SCHEDULE")
    # Full no-line forecast generation is independent of the PrizePicks
    # feed. Repair stale model estimates from real games without inventing
    # a market price, direction or hit probability.
    def upcoming_game(game):
        try:
            t=dt.datetime.fromisoformat(str(game.get("start","")).replace("Z","+00:00"))
            return bool(t.tzinfo) and now<t.astimezone(UTC)<=now+dt.timedelta(hours=36)
        except (ValueError,TypeError,OverflowError):
            return False
    upcoming=any(upcoming_game(g) for g in schedule.get("games",[]) if isinstance(g,dict))
    if upcoming and (not fresh(ai.get("generated_at"),now,120)
                     or ai.get("status")!="PREGAME_PROJECTIONS_NO_LINES"
                     or not ai.get("predictions")):
        add("nba-no-line-daily-projections.yml","UPCOMING_NBA_GAME_WITH_STALE_FREE_AI_PROJECTIONS")
    # Presence selects the deployed shared source even when its saved input is
    # malformed. Its own publisher then fails closed; never fall back to waking
    # retired feeds because the current source is unavailable.
    if shared_selected and upcoming:
        try:
            checked=dt.datetime.fromisoformat(str(current.get("checked_at")).replace("Z","+00:00"))
            model_at=dt.datetime.fromisoformat(str(ai.get("generated_at")).replace("Z","+00:00"))
            newer_model=bool(checked.tzinfo and model_at.tzinfo and checked<model_at<=now)
        except (ValueError,TypeError):
            newer_model=False
        if (current.get("schema")!="CURRENT_NBA_EXACT_LINE_COMPARISONS_V1"
            or not fresh(current.get("checked_at"),now,90)
            or current.get("source_generated_at")!=shared.get("generated_at")
            or current.get("schedule_generated_at")!=schedule.get("generated_at")
            or newer_model):
            add("nba-current-exact-line-comparisons.yml","CURRENT_SAVED_SOURCE_REQUIRES_FREE_COMPARISON_REPLAY")
    # Retain the historical source path only in installations without the
    # current shared board. Neither path spends a provider credit.
    if not shared_selected and (not fresh(health.get("generated_at"),now,90) or health.get("status")!="FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS"):
        add("nba-prizepicks-site-publish.yml","STALE_OR_MISSING_FREE_COMPARISON_REPLAY")
    # Do not launch expensive model training for stale or nonexistent lines.
    genuine_lines=(pp.get("status")=="FRESH_AUTHENTIC_PRIZEPICKS_LINES"
        and pp.get("is_live") is True and bool(pp.get("picks"))
        and fresh(pp.get("generated_at") or pp.get("updated_at"),now,120))
    if not shared_selected and genuine_lines and not fresh(health.get("model_generated_at"),now,180):
        add("nba-prizepicks-ai-board.yml","FRESH_LINES_WITH_STALE_AI")
    # The join is a cheap replay of already observed standard lines and
    # verified current AI. GitHub Actions bot commits do not trigger normal
    # push workflows, so explicitly hand off newly refreshed model snapshots.
    provider=read(root,"docs/prizepicks_site.json")
    if (not shared_selected and fresh(ai.get("generated_at"),now,180)
        and fresh(provider.get("generated_at"),now,90)
        and provider.get("status") in PP_STATUSES
        and (health.get("status")!="FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS"
             or not fresh(health.get("generated_at"),now,90)
             or health.get("model_generated_at")!=ai.get("generated_at"))):
        add("publish_live_pp_ai_join.yml","FRESH_AI_AND_VERIFIED_LINES_REQUIRE_JOIN_REPLAY")
    # Grading is also free: request independent final verification again.
    unresolved_days={date:remaining for date,(observed,remaining) in grade_reports.items()
                     if remaining>0 and not fresh(observed.isoformat(),now,45)}
    if unresolved_days:
        add("grade_frozen_ai_forecasts.yml","PREVIOUS_DAY_GRADES_UNRESOLVED"
            if yesterday in unresolved_days else "RECENT_ARCHIVED_GRADES_UNRESOLVED")
    return {"checked_at":now.isoformat(),"date_eastern":day,
        "active_standard_source":"nba_odds_github_board.json" if shared_selected else "prizepicks_site.json",
        "credit_spending_allowed":False,"dispatch_candidates":tasks,
        "stale_source_count":len(tasks),
        "grades_unresolved":sum(row[1] for row in grade_reports.values()) if grade_reports else None,
        "grades_unresolved_by_date":dict(sorted((date,row[1]) for date,row in grade_reports.items())),
        "note":"Coordinator dispatches existing free-source workflows only; rate limiting and duplicate checks occur in GitHub Actions."}

if __name__=="__main__":
    print(json.dumps(plan(),indent=2))
