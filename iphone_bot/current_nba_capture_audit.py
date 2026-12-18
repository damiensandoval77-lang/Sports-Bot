"""Read-only current NBA capture evidence shared by the remaining audit gates."""
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from iphone_bot.current_standard_source_health import check as source_health
from iphone_bot.nba_market_projection_join import when, finite, pair, team
from iphone_bot.nba_prospective_comparisons import validate_archive
from iphone_bot.nba_standard_quote_archive import moment
from iphone_bot.publish_current_nba_comparisons import fixture_state

UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
SCHEMA = "SHARED_NBA_CAPTURE_GRADEABILITY_V1"
ACCEPTED = {"WAITING_FOR_CAPTURE", "OBSERVED_SOURCE_CAPTURE", "NO_UPCOMING_GAMES"}


def eastern_day(value):
    stamp = when(value)
    return stamp.astimezone(ET).date().isoformat() if stamp else None


def read(root, relative):
    try:
        value = json.loads((root/relative).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def evaluate(schedule, board, coverage, forecasts, comparisons, grades=None,
             now=None, day=None, upcoming_only=False, *, eligibility=None):
    now = now or dt.datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware audit time required")
    now = now.astimezone(UTC)
    issues = []
    if not all(isinstance(value, dict) for value in (schedule, board, coverage, forecasts)):
        raise ValueError("CAPTURE_INPUT_NOT_OBJECT")
    schedule_games = schedule.get("games")
    if not isinstance(schedule_games, list):
        raise ValueError("SCHEDULE_GAMES_INVALID")
    try:
        fixture_state(schedule, now)
    except (ValueError, TypeError, KeyError) as exc:
        issues.append(str(exc))
    health = source_health(board, schedule, coverage, now, inputs=eligibility)
    issues.extend(health["errors"])
    try:
        frozen = list(validate_archive(comparisons).values())
        if any(when(r["frozen_at"]) > now for r in frozen):
            raise ValueError("Future frozen comparison")
    except (ValueError, KeyError, TypeError):
        frozen = []
        issues.append("PROSPECTIVE_RESEARCH_ARCHIVE_INVALID")
    forecast_rows = []
    if (forecasts.get("status") != "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"
            or not isinstance(forecasts.get("predictions"), list)):
        issues.append("AI_ARCHIVE_INVALID")
    else:
        # Only the original immutable predictions are settlement targets.
        # Later prediction_versions and publication times cannot renew them.
        for p in forecasts["predictions"]:
            if not isinstance(p, dict):
                issues.append("AI_ARCHIVE_ROW_INVALID")
                continue
            captured = moment(p.get("captured_at"))
            start = moment(p.get("start"))
            if (p.get("is_pregame_prediction") is True and captured and start and captured <= now and captured < start
                    and p.get("line") is None and p.get("direction") is None
                    and p.get("calibrated_probability") is None and finite(p.get("projection"))
                    and 0 <= p["projection"] < 200 and p.get("stat") in ("PTS", "REB", "AST", "PRA")
                    and re.fullmatch(r"\d+", str(p.get("player_id", "")))
                    and isinstance(p.get("player"), str) and p["player"].strip()
                    and isinstance(p.get("team"), str) and pair(p.get("game"))):
                forecast_rows.append(p)
            else:
                issues.append("AI_ARCHIVE_ROW_INVALID")
    valid_coverage = (coverage.get("schema") == "AUTOMATIC_STANDARD_LINE_COVERAGE_V1"
        and not coverage.get("input_errors") and isinstance(coverage.get("games"), list))
    receipts = []
    seen_receipts = set()
    for row in coverage.get("games", []) if valid_coverage else []:
        if not isinstance(row, dict):
            issues.append("AUTOMATIC_CAPTURE_GAME_INVALID")
            continue
        if row.get("sport") != "NBA":
            continue
        count = row.get("originally_saved_pretip_quotes")
        gid = str(row.get("game_id", ""))
        if (not re.fullmatch(r"(?:401\d{6}|002\d{7})", gid) or gid in seen_receipts
                or not when(row.get("start")) or not isinstance(row.get("away"), str)
                or not isinstance(row.get("home"), str) or not row["away"] or not row["home"]
                or team(row["away"]) == team(row["home"])
                or type(count) is not int or count < 0
                or type(row.get("game_has_capture_proof")) is not bool):
            issues.append("AUTOMATIC_CAPTURE_GAME_INVALID_OR_DUPLICATED")
            continue
        seen_receipts.add(gid)
        receipts.append(row)
    # Keep genuine older omissions separate from today's precollection wait.
    historical_gaps = [{"game_id": str(r.get("game_id", "")), "game": r.get("game"),
        "start": r.get("start"), "status": "MISSED_PRETIP_CAPTURE"} for r in receipts
        if when(r.get("start")) and when(r["start"]) <= now
        and (r.get("game_has_capture_proof") is not True or r.get("originally_saved_pretip_quotes", 0) <= 0)]
    games = [g for g in schedule_games if isinstance(g, dict) and when(g.get("start"))
        and g.get("game_state") not in ("cancelled", "postponed")]
    future_dates = sorted({eastern_day(g["start"]) for g in games if when(g["start"]) > now})
    today = now.astimezone(ET).date().isoformat()
    if day is None:
        day = (future_dates[0] if future_dates else None) if upcoming_only else today
    selected = [g for g in games if eastern_day(g["start"]) == day
        and (not upcoming_only or when(g["start"]) > now)]
    current = {row["game_id"]: row for row in health["games"]}
    by_receipt = {str(row.get("game_id")): row for row in receipts}
    output = []
    graded = (grades or {}).get("records", []) if isinstance(grades, dict) and grades.get("version") == 1 else []
    if not isinstance(graded, list):
        issues.append("AI_GRADE_LEDGER_INVALID")
        graded = []
    for game in selected:
        gid, start = str(game["id"]), when(game["start"])
        receipt = by_receipt.get(gid, {})
        game_name = game.get("game") or game.get("away", "")+" @ "+game.get("home", "")
        exact_receipt = (when(receipt.get("start")) == start and team(receipt.get("away")) == team(game.get("away"))
            and team(receipt.get("home")) == team(game.get("home"))
            and receipt.get("game_has_capture_proof") is True)
        source = current.get(gid, {})
        saved = receipt.get("originally_saved_pretip_quotes", 0) if exact_receipt else 0
        quotes = source.get("source_quotes", 0) if start > now else saved
        game_forecasts = [p for p in forecast_rows
            if when(p.get("start")) == start and pair(p.get("game")) == pair(game_name)
            and p.get("team") in (game.get("away_abbreviation"), game.get("home_abbreviation"))]
        predictions = {tuple(p.get(k) for k in ("player_id", "team", "stat")) for p in game_forecasts}
        def original(p):
            return (str(p.get("player_id")), p.get("team"), p.get("stat"), pair(p.get("game")), when(p.get("start")),
                when(p.get("captured_at")), p.get("projection"))
        originals = {original(p) for p in game_forecasts}
        grade_count = len({original(g) for g in graded if start <= now
            and isinstance(g, dict) and original(g) in originals
            and g.get("status") == "GRADED" and g.get("final_source") in ("NBA_CDN_FINAL", "ESPN_FINAL")
            and finite(g.get("actual")) and g["actual"] >= 0 and g.get("line") is None
            and g.get("betting_grade") is None and g.get("source_game_id")})
        research = [r for r in frozen if str(r["quote"]["canonical_game_id"]) == gid
            and when(r["quote"]["model_attachment"]["forecast_start"]) == start]
        due = start <= now + dt.timedelta(minutes=30)
        row_issues = []
        if due and not quotes:
            row_issues.append("NO_CAPTURED_PROVIDER_LINES")
        if (due or quotes) and not saved:
            row_issues.append("ORIGINAL_PRETIP_ARCHIVE_PROOF_MISSING")
        if (due or quotes) and not predictions:
            row_issues.append("NO_SAVED_PREGAME_AI")
        state = ("CAPTURE_MISSING" if row_issues else "OBSERVED_SOURCE_CAPTURE" if quotes
            else "WAITING_FOR_CAPTURE")
        output.append({"game_id": gid, "game": game_name, "start": game["start"],
            "status": state, "capture_due": due, "capture_window_open": start-now <= dt.timedelta(hours=6),
            "capture_window_opens_at": (start-dt.timedelta(hours=6)).isoformat(),
            "source_quotes": quotes, "standard_source_quotes": quotes,
            "originally_saved_pretip_quotes": saved, "frozen_ai_only": len(predictions),
            "frozen_research_comparisons": len(research), "frozen_line_backed": 0,
            "line_backed_graded": 0, "ai_only_graded": grade_count, "research_estimates_calibrated": False,
            "issues": row_issues})
    current_issues = sorted(set(issues + [g["game"]+": "+issue for g in output for issue in g["issues"]]))
    operational = ("CAPTURE_INCOMPLETE" if current_issues else "WAITING_FOR_CAPTURE"
        if any(g["status"] == "WAITING_FOR_CAPTURE" for g in output) else "OBSERVED_SOURCE_CAPTURE"
        if output else "NO_UPCOMING_GAMES")
    summary = {"schedule_games": len(output),
        "games_with_saved_source_quotes": sum(g["source_quotes"] > 0 for g in output),
        "games_with_frozen_ai": sum(g["frozen_ai_only"] > 0 for g in output),
        "games_with_line_backed_models": 0,
        "games_with_frozen_research_comparisons": sum(g["frozen_research_comparisons"] > 0 for g in output),
        "total_quotes": sum(g["source_quotes"] for g in output),
        "total_standard_source_quotes": sum(g["source_quotes"] for g in output),
        "total_ai_only": sum(g["frozen_ai_only"] for g in output),
        "total_frozen_research_comparisons": sum(g["frozen_research_comparisons"] for g in output),
        "total_line_backed": 0, "total_line_backed_graded": 0,
        "total_ai_only_graded": sum(g["ai_only_graded"] for g in output),
        "waiting_games": sum(g["status"] == "WAITING_FOR_CAPTURE" for g in output)}
    return {"schema": SCHEMA, "checked_at": now.isoformat(), "generated_at": now.isoformat(),
        "game_date_eastern": day, "target_date_eastern": day,
        "status": "CAPTURE_INCOMPLETE" if historical_gaps else operational,
        "current_operational_status": operational, "historical_capture_status": "FAILED" if historical_gaps else "VERIFIED",
        "historical_capture_gaps": historical_gaps, "games": output, "summary": summary,
        "counts": {"scheduled": len(output), "games_with_saved_quotes": summary["games_with_saved_source_quotes"],
            "games_with_saved_ai": summary["games_with_frozen_ai"], "saved_line_markets": summary["total_quotes"],
            "saved_ai_forecasts": summary["total_ai_only"]},
        "issues": current_issues + (["HISTORICAL_PRETIP_CAPTURE_GAPS"] if historical_gaps else []),
        "current_upcoming_coverage": health, "primary_pick_certification": "NOT_CERTIFIED_SHARED_RESEARCH",
        "ready_for_trustworthy_picks": False, "is_a_simulated_outcome": False,
        "all_players_and_lines_verified": False, "provider_requests": 0,
        "scope": "NEAREST_UPCOMING_NBA_SLATE" if upcoming_only else "CURRENT_EASTERN_NBA_SLATE",
        "note": "Source quotes, original pretip archive proof, frozen AI forecasts and research comparisons are separate. "
                "Research comparisons are uncalibrated and are not certified primary picks or final grades. "
                "Past capture gaps remain failures; future games wait until the documented capture deadline."}


def from_root(root, now=None, upcoming_only=False):
    from iphone_bot.automatic_line_coverage import load_inputs
    now = now or dt.datetime.now(UTC)
    # Derive receipts from the latest saved sources and independent calendar.
    # This does not refresh original observations or request provider data.
    archive = read(root, "docs/ai_no_line_pregame_archive.json")
    day = now.astimezone(ET).date()
    evidence = {k:read(root, "docs/"+k) for k in ("current_form.json","ai_projection_form_evidence.json",
        "verified_nba_roster_departures.json", "verified_final_player_cache.json",
        "nba_season_schedule_2026_27.json", "official_nba_game_ids.json",
        "nba/verified_historical_start_revisions.json",
        "ai_projection_fallback.json", f"nba/standard-quotes/{day}.json",
        f"nba/standard-quotes/{day+dt.timedelta(days=1)}.json")}
    evidence["ai_no_line_pregame_archive.json"] = archive
    return evaluate(read(root, "docs/nba_schedule.json"), read(root, "docs/nba_odds_github_board.json"),
        load_inputs(root, now), archive,
        read(root, "data/nba/research/exact_line_model_comparisons.json"),
        read(root, "docs/ai_forecast_actual_ledger.json"), now=now,
        upcoming_only=upcoming_only, eligibility=evidence)
