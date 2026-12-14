"""Readiness of the actual shared NBA quote board, independent of old feeds.

Waiting for a scheduled capture is an explicit state, never proof of complete
coverage. Saved source quotes and frozen research model comparisons are counted
separately. This module makes no provider request and creates no predictions.
"""
import datetime as dt
from collections import Counter

from iphone_bot.nba_standard_quote_archive import moment, valid_quote
from iphone_bot.nba_prospective_comparisons import valid_comparison

UTC = dt.timezone.utc
CAPTURE_WINDOW = dt.timedelta(hours=6)
CAPTURE_DUE = dt.timedelta(minutes=30)


def check(board, schedule, coverage, now):
    now = now.astimezone(UTC)
    errors = []
    if (not isinstance(board, dict) or board.get("schema") != 1
            or board.get("source") != "the_odds_api" or not isinstance(board.get("quotes"), list)):
        return {"status": "BLOCKED", "errors": ["SHARED_STANDARD_BOARD_INVALID"], "games": [],
                "observed_at": None, "missing_due_games": 0, "waiting_games": 0,
                "source_quotes": 0, "frozen_research_comparisons": 0,
                "rejected_quotes": {}, "provider_board_complete": False,
                "model_estimates_are_calibrated": False}
    observation = board.get("handoff_observation")
    observation = observation if isinstance(observation, dict) else {}
    observed = moment(observation.get("last_observed_at"))
    if (observation.get("mode") != "github-shared-nba-v1" or observed is None
            or not dt.timedelta() <= now-observed <= dt.timedelta(minutes=45)):
        errors.append("SHARED_COLLECTOR_OBSERVATION_STALE_OR_INVALID")
    caps = board.get("credit_upper_bounds")
    caps = caps if isinstance(caps, dict) else {}
    if caps.get("daily_cap") != 12 or caps.get("monthly_cap") != 450:
        errors.append("SHARED_COLLECTOR_LIMITS_UNVERIFIED")
    coverage_at = moment(coverage.get("generated_at")) if isinstance(coverage, dict) else None
    if (not isinstance(coverage, dict) or coverage.get("schema") != "AUTOMATIC_STANDARD_LINE_COVERAGE_V1"
            or coverage.get("input_errors") or not isinstance(coverage.get("games"), list) or coverage_at is None
            or not dt.timedelta() <= now-coverage_at <= dt.timedelta(minutes=90)):
        errors.append("AUTOMATIC_CAPTURE_RECEIPT_INVALID_OR_STALE")
    receipt_games = coverage.get("games") if isinstance(coverage, dict) else None
    evidence = {str(row.get("game_id")): row for row in receipt_games
                if isinstance(row, dict) and row.get("sport") == "NBA"} if isinstance(receipt_games, list) else {}
    games = {}
    for game in schedule.get("games", []):
        if not isinstance(game, dict):
            errors.append("SCHEDULE_GAME_INVALID")
            continue
        start = moment(game.get("start"))
        if not start or not game.get("id") or not game.get("away") or not game.get("home"):
            errors.append("SCHEDULE_GAME_INVALID")
            continue
        if start <= now:
            continue
        if game.get("game_state") in ("cancelled", "postponed"):
            continue
        gid = str(game["id"])
        if gid in games:
            errors.append("SCHEDULE_GAME_ID_DUPLICATED")
            continue
        receipt = evidence.get(gid, {})
        matching_receipt = (moment(receipt.get("start")) == start
                            and receipt.get("away") == game["away"] and receipt.get("home") == game["home"])
        games[gid] = {"game_id": gid, "game": game.get("game") or game["away"]+" @ "+game["home"],
            "start": start.isoformat(), "capture_window_open": start-now <= CAPTURE_WINDOW,
            "capture_due": start-now <= CAPTURE_DUE,
            "capture_window_opens_at": (start-CAPTURE_WINDOW).isoformat(),
            "source_quotes": 0, "frozen_research_comparisons": 0,
            "original_pretip_archive_proof": bool(matching_receipt and receipt.get("originally_saved_pretip_quotes", 0) > 0),
            "_identities": set()}
    rejected = Counter()
    for quote in board["quotes"]:
        captured = moment(quote.get("captured_at")) if isinstance(quote, dict) else None
        if not captured or captured > now or not valid_quote(quote, captured):
            rejected["INVALID_OR_FUTURE_STANDARD_QUOTE"] += 1
            continue
        game = games.get(str(quote.get("canonical_game_id")))
        if game is None:
            continue  # Retained historical observations remain historical.
        if (moment(quote.get("event_start")) != moment(game["start"])
                or str(quote.get("matchup", "")).replace("LA Clippers", "Los Angeles Clippers")
                != game["game"].replace("LA Clippers", "Los Angeles Clippers")):
            rejected["EXACT_SCHEDULE_QUOTE_MISMATCH"] += 1
            continue
        if now-captured > CAPTURE_WINDOW:
            rejected["UPCOMING_SAVED_QUOTE_TOO_OLD_FOR_CURRENT_COVERAGE"] += 1
            continue
        identity = (quote["event_id"], quote["player"], quote["market_key"], float(quote["line"]))
        if identity in game["_identities"]:
            continue
        game["_identities"].add(identity)
        game["source_quotes"] += 1
        attached = moment((quote.get("model_attachment") or {}).get("attached_at"))
        if attached and attached <= now and valid_comparison(quote, attached):
            game["frozen_research_comparisons"] += 1
    for game in games.values():
        game.pop("_identities")
        if not game["capture_window_open"]:
            game["status"] = "WAITING_FOR_CAPTURE_WINDOW"
        elif not game["source_quotes"]:
            game["status"] = "CAPTURE_MISSING" if game["capture_due"] else "WAITING_FOR_PROVIDER_LINES"
        elif not game["original_pretip_archive_proof"]:
            game["status"] = "ARCHIVE_PROOF_MISSING"
        else:
            game["status"] = "OBSERVED_STANDARD_QUOTES"
    if rejected.get("INVALID_OR_FUTURE_STANDARD_QUOTE") or rejected.get("EXACT_SCHEDULE_QUOTE_MISMATCH"):
        errors.append("SHARED_STANDARD_QUOTE_VALIDATION_FAILED")
    missing = [row for row in games.values() if row["status"] in ("CAPTURE_MISSING", "ARCHIVE_PROOF_MISSING")]
    awaiting = [row for row in games.values() if row["status"].startswith("WAITING")]
    state = ("BLOCKED" if errors else "CAPTURE_GAPS" if missing else "WAITING_FOR_CAPTURE"
             if awaiting else "OBSERVED_STANDARD_QUOTES" if games else "NO_UPCOMING_GAMES")
    return {"status": state, "errors": sorted(set(errors)), "observed_at": observed.isoformat() if observed else None,
        "games": sorted(games.values(), key=lambda g: (g["start"], g["game_id"])),
        "missing_due_games": len(missing), "waiting_games": len(awaiting),
        "source_quotes": sum(g["source_quotes"] for g in games.values()),
        "frozen_research_comparisons": sum(g["frozen_research_comparisons"] for g in games.values()),
        "rejected_quotes": dict(rejected), "provider_board_complete": False,
        "model_estimates_are_calibrated": False,
        "scope": "Published standard source quotes and exact frozen research comparisons; not every roster player or market."}
