#!/usr/bin/env python3
"""Fail-closed, zero-provider-cost cross-check of published pregame and grade snapshots."""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
UTC = dt.timezone.utc

def parse_time(value):
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except (TypeError, AttributeError, ValueError):
        return None

def age_ok(value, now, minutes):
    parsed = parse_time(value)
    return parsed is not None and 0 <= (now - parsed).total_seconds() <= minutes * 60

def shared_evidence(schedule, board, coverage, inputs, now):
    """Audit upcoming board observations and durable pretip evidence separately."""
    from iphone_bot.current_standard_source_health import check
    from iphone_bot.nba_standard_quote_archive import validate_archive, STANDARD_MARKETS
    from iphone_bot.nba_prospective_comparisons import valid_comparison
    from iphone_bot.nba_market_projection_join import pair, name

    day = now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    games = [g for g in schedule.get("games", []) if g.get("date_eastern") == day]
    active = check(board, {"games": games}, coverage, now, inputs=inputs)
    errors = list(active["errors"])
    matched = {}
    audit = {}
    if active["missing_due_games"]:
        errors.append("DUE_SHARED_STANDARD_CAPTURES_MISSING")
    for row in active["games"]:
        label = row["game"]
        matched[label] = row["frozen_research_comparisons"]
        audit[label] = {k: row[k] for k in ("status", "source_quotes", "unresolved_quotes", "capture_due")}
        if row["source_quotes"] and not row["original_pretip_archive_proof"]:
            errors.append("BOARD_LINE_MISSING_ORIGINAL_RECEIPT")
        if row["capture_due"] and (not matched[label] or row["unresolved_quotes"]):
            errors.append("DUE_COMPARISONS_INCOMPLETE")
    started = [g for g in games if parse_time(g.get("start")) and parse_time(g["start"]) <= now]
    records = {}
    if started:
        try:
            records = validate_archive(inputs.get(f"nba/standard-quotes/{day}.json"), day)
        except (ValueError, TypeError, KeyError, AttributeError):
            errors.append("INVALID_STANDARD_LINE_ARCHIVE")
    for g in started:
        label, tip = g["game"], parse_time(g["start"])
        markets, thresholds, comparisons = set(), set(), set()
        for record in records.values():
            q = record["quote"]
            if str(q["canonical_game_id"]) != str(g.get("id")):
                continue
            stamp = parse_time(record["archived_at"])
            if (parse_time(q["event_start"]) != tip or not pair(label)
                    or pair(q["matchup"]) != pair(label) or not stamp < tip <= now):
                errors.append("ARCHIVE_FIXTURE_MISMATCH")
                continue
            key = (name(q["player"]), q["market_key"], float(q["line"]))
            thresholds.add(key)
            markets.add(q["market_key"])
            if valid_comparison(q, stamp):
                comparisons.add(key)
        matched[label] = len(comparisons)
        audit[label] = {"status": "PRETIP_ARCHIVE", "source_thresholds": len(thresholds),
                        "unresolved_thresholds": len(thresholds-comparisons),
                        "markets_missing": sorted(set(STANDARD_MARKETS)-markets)}
        if not comparisons:
            errors.append("STARTED_GAMES_WITHOUT_FROZEN_MODELS")
        if thresholds-comparisons:
            errors.append("ARCHIVED_STANDARD_THRESHOLDS_WITHOUT_PRIMARY_MODEL")
        if audit[label]["markets_missing"]:
            errors.append("ARCHIVED_STANDARD_MARKETS_MISSING")
    return {"source": "nba_odds_github_board.json", "matched_by_game": matched,
            "provider_observed_at": active["observed_at"], "games": audit,
            "waiting_games": active["waiting_games"], "errors": sorted(set(errors)),
            "provider_board_complete": False, "research_only": True}


def evaluate(schedule, health, production, grades, now=None, season=None, capture=None, shared=None):
    now = now or dt.datetime.now(UTC)
    day = now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    games = [g for g in schedule.get("games", []) if g.get("date_eastern") == day]
    names = {g.get("game") for g in games if g.get("game")}
    official = schedule.get("official_fixture_reconciliation", {}).get("verified_daily_counts", {}).get(day, {})
    reference = "MANUALLY_VERIFIED_DAILY_COUNT"
    # The old manual Nov 9 fixture supplement is not the season calendar.
    # Validate actual matchup identities against the independently published
    # full-season archive when a manually verified daily count is absent.
    if not official and season:
        try:
            from iphone_bot.season_schedule_baseline import validate
            validate(season)
            expected = [g for g in season["games"] if g["date_eastern"] == day]
            identity = lambda g: (g.get("away_abbreviation"),g.get("home_abbreviation"),g.get("start"))
            official = {"official_expected":len(expected),
                        "complete":{identity(g) for g in expected}=={identity(g) for g in games}}
            reference = "VALIDATED_PUBLISHED_SEASON_BASELINE"
        except (ValueError,KeyError,TypeError):
            reference = "INVALID_SEASON_BASELINE"
    upcoming = {g.get("game") for g in games if g.get("game") and
                (parse_time(g.get("start")) is None or parse_time(g.get("start")) > now)}
    if shared is not None:
        health = shared
    matched = health.get("matched_by_game", {})
    observed = {game: int(matched.get(game, 0)) for game in names}
    failures = []
    def require(test, reason):
        if not test:
            failures.append(reason)
    require(bool(official.get("complete")) and official.get("official_expected") == len(names)
            and len(games) == len(names), "INCOMPLETE_VERIFIED_SLATE")
    require(age_ok(schedule.get("generated_at"), now, 180), "STALE_SCHEDULE")
    if shared is not None:
        failures.extend(shared["errors"])
        failures.extend(production.get("components", {}).get("player_market_capture", {}).get("issues", []))
        require(production.get("operationally_ready") is True, "PRODUCTION_OPERATIONS_DEGRADED")
    elif upcoming:
        require(age_ok(health.get("generated_at"), now, 90), "STALE_COMPARISON_REPORT")
        require(age_ok(health.get("provider_generated_at"), now, 90), "STALE_PRIZEPICKS_SOURCE")
        require(age_ok(health.get("model_generated_at"), now, 180), "STALE_AI_MODEL")
        require(health.get("status") == "FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS",
                "NO_FRESH_VERIFIED_COMPARISONS")
        require(all(observed[name] > 0 for name in upcoming), "GAMES_WITHOUT_VERIFIED_COMPARISONS")
        require(not health.get("partial_provider_board") and health.get("source_coverage_complete") is True,
                "PARTIAL_PRIZEPICKS_BOARD")
    started = names - upcoming
    if started and shared is None:
        capture = capture or {}
        require(capture.get("game_date_eastern") == day and age_ok(capture.get("checked_at"),now,60),
                "STALE_OR_MISSING_CAPTURE_AUDIT")
        archived = {g.get("game"):g for g in capture.get("games",[])}
        require(all(name in archived and archived[name].get("frozen_line_backed",0)>0
                    for name in started), "STARTED_GAMES_WITHOUT_FROZEN_MODELS")
        require(all(name in archived and archived[name].get("standard_markets_without_frozen_model") == 0
                    for name in started), "ARCHIVED_STANDARD_THRESHOLDS_WITHOUT_PRIMARY_MODEL")
    require(production.get("game_date_eastern") == day and age_ok(production.get("checked_at"), now, 60),
            "STALE_PRODUCTION_GATE")
    require(production.get("ready_for_trustworthy_picks") is True, "PUBLISHED_PICK_BOARD_NOT_READY")
    previous_day = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
    require(grades.get("game_date_eastern") == previous_day, "PREVIOUS_DAY_GRADE_STATUS_MISSING")
    require(age_ok(grades.get("generated_at"), now, 180), "STALE_GRADE_STATUS")
    require(grades.get("ungraded") == 0 and grades.get("recorded_pregame_forecasts", 0) > 0,
            "PREVIOUS_DAY_FORECASTS_UNGRADED")
    # A scheduled wait is not a missing capture. Only reclassify these two
    # holds when both independent receipts agree and every other check passed.
    waiting_holds = {"PRODUCTION_OPERATIONS_DEGRADED", "PUBLISHED_PICK_BOARD_NOT_READY"}
    shared_games = shared.get("games", {}) if shared is not None else {}
    waiting_components = set(production.get("waiting_components") or ())
    base_waiting = {"prizepicks_lines", "pregame_capture"}
    comparisons = production.get("components", {}).get("current_standard_model_comparisons", {})
    early_counts = [row.get("unresolved_quotes") for row in shared_games.values()]
    counts_valid = all(type(n) is int and n >= 0 for n in early_counts)
    unresolved = sum(early_counts) if counts_valid else None
    # Production can defer comparisons only until capture. Require both
    # snapshots to account for the same withheld count, without hiding it.
    comparison_wait = bool(
        waiting_components == base_waiting | {"current_standard_model_comparisons"}
        and comparisons.get("state") == "WAITING"
        and comparisons.get("reasons") == ["WAITING_FOR_COMPARISON_CAPTURE_WINDOW"]
        and type(comparisons.get("unresolved_quotes")) is int
        and type(comparisons.get("deferred_unresolved_quotes")) is int
        and unresolved is not None and unresolved > 0
        and comparisons.get("unresolved_quotes") == comparisons.get("deferred_unresolved_quotes") == unresolved
    )
    scheduled_wait = bool(
        names and upcoming == names
        and all(parse_time(g.get("start")) and parse_time(g["start"]) > now for g in games)
        and set(failures) == waiting_holds
        and production.get("status") == "WAITING_FOR_CAPTURE"
        and production.get("blocking_components") == []
        and production.get("degraded_components") == []
        and ((waiting_components == base_waiting and unresolved == 0) or comparison_wait)
        and set(shared_games) == names and shared.get("waiting_games") == len(names)
        and all(row.get("status") == "WAITING_FOR_CAPTURE_WINDOW"
                and row.get("capture_due") is False
                for row in shared_games.values())
    )
    return {
        "checked_at": now.isoformat(), "date_eastern": day,
        "status": "WAITING_FOR_CAPTURE" if scheduled_wait else "DEGRADED" if failures else "READY",
        "verified_slate_games": len(names), "official_expected_games": official.get("official_expected"),
        "slate_reference":reference,"upcoming_games":len(upcoming),"started_games":len(started),
        "games_with_matching_offers": sum(v > 0 for v in observed.values()),
        "matched_offers_today": sum(observed.values()),
        "matches_by_today_game": dict(sorted(observed.items())),
        "other_day_game_labels": sorted(set(matched) - names),
        "research_only_not_actionable": health.get("research_only", True),
        "shared_evidence": shared,
        "pick_certified": production.get("ready_for_trustworthy_picks") is True,
        "failures": [] if scheduled_wait else sorted(set(failures)),
        "readiness_holds": ["SCHEDULED_CAPTURE_NOT_YET_DUE", "PUBLISHED_PICK_BOARD_NOT_READY"]
                           if scheduled_wait else [],
        "note": "Snapshot readiness only. No live API calls, no credit use, and no claim about betting accuracy."
    }

def load(path):
    try:
        return json.loads((ROOT / path).read_text())
    except (OSError, ValueError):
        return {}

def main(argv=()):
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-expected-wait", action="store_true",
                        help="Monitor mode only; do not treat the expected pre-capture wait as a failure.")
    args = parser.parse_args(argv)
    now = dt.datetime.now(UTC)
    day = now.astimezone(ZoneInfo("America/New_York")).date()
    schedule = load("docs/nba_schedule.json")
    inputs = {path: load("docs/"+path) for path in (
        "current_form.json", "ai_projection_form_evidence.json",
        "ai_no_line_pregame_archive.json", "ai_projection_fallback.json",
        "verified_final_player_cache.json", "verified_nba_roster_departures.json",
        "nba_season_schedule_2026_27.json", "official_nba_game_ids.json",
        "nba/verified_historical_start_revisions.json",
        f"nba/standard-quotes/{day}.json")}
    evidence = shared_evidence(schedule, load("docs/nba_odds_github_board.json"),
                               load("docs/automatic_line_coverage.json"), inputs, now)
    report = evaluate(schedule, {}, load("docs/production_readiness.json"),
                      load("docs/ai_forecast_grade_status.json"), now=now, shared=evidence,
                      season=inputs["nba_season_schedule_2026_27.json"])
    out=ROOT/"out/end-to-end-readiness.json"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report, indent=2))
    if report["status"] == "WAITING_FOR_CAPTURE" and args.allow_expected_wait:
        print("::notice::Scheduled NBA capture has not opened. The pick board is not certified.")
        return
    if report["status"] != "READY":
        sys.exit(1)

if __name__ == "__main__":
    main(sys.argv[1:])
