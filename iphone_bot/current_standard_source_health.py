"""Readiness of the actual shared NBA quote board, independent of old feeds.

Waiting for a scheduled capture is an explicit state, never proof of complete
coverage. Saved source quotes and frozen research model comparisons are counted
separately. This module makes no provider request and creates no predictions.
"""
import datetime as dt
from zoneinfo import ZoneInfo
from collections import Counter

from iphone_bot.nba_standard_quote_archive import moment, valid_quote, identity as quote_identity, validate_archive
from iphone_bot.nba_prospective_comparisons import valid_comparison
from iphone_bot.nba_model_eligibility import short_history
from iphone_bot.nba_market_projection_join import reviewed_match
from iphone_bot.nba_partner_scope import audit_board as audit_partner_scope
from iphone_bot.nba_partner_scope import returned_standard_evidence, retained_only
from iphone_bot.odds_credit_policy import POLICY_START, DAILY_LIMIT
from iphone_bot.nba_odds_github_collector import (MAX_DAY, MAX_MONTH, APPROVED_EXTRA_DAY,
    APPROVED_EXTRA_CREDITS, APPROVED_EXTRA_GAMES, RECOVERY_DAY, RECOVERY_CAP,
    RECOVERY_LIABILITY_BOUND, recovery_extension, credit_upper_bounds)

UTC = dt.timezone.utc
CAPTURE_WINDOW = dt.timedelta(hours=6)
CAPTURE_DUE = dt.timedelta(minutes=30)



def approved_credit_bounds(board, caps, now):
    """Verify a dated owner's extension, including its narrow durable claims.

    The disabled-worker contract and historical baseline remain 12/day.
    The owner approved 14/day from Dec 26, with 450/month unchanged. A persisted receipt from the approved date can still be read
    after midnight; it never authorizes a request on a different date.
    """
    if caps.get("monthly_cap") != MAX_MONTH:
        return False
    if caps.get("daily_cap")==RECOVERY_CAP:
        # This is an explicitly dated owner exception, not a claim that the
        # incident was reconciled. Verify the original liability, exact
        # allowed recovery attempts and recomputed metered upper bounds.
        scope=recovery_extension(board,now)
        if (scope is None or caps.get("day_utc")!=RECOVERY_DAY.isoformat()
                or caps.get("month_utc")!="2026-12"
                or not all(type(caps.get(k)) is int and 0<=caps[k]<=v
                           for k,v in (("daily",RECOVERY_CAP),("monthly",MAX_MONTH)))):
            return False
        try:
            ledger=board["provider_ledger"]["2026-12"]
            expected=credit_upper_bounds(board,ledger["last_used"],now)
            return ((caps["monthly"],caps["daily"])==expected
                    and caps["daily"]<=RECOVERY_LIABILITY_BOUND+len(scope))
        except (KeyError,ValueError,TypeError,AttributeError):
            return False
    # The new persistent policy is date-bound; do not treat Dec 14's
    # narrower 14-credit exception as general authorization.
    if caps.get("daily_cap") == DAILY_LIMIT:
        try:
            day = dt.date.fromisoformat(caps.get("day_utc", ""))
        except (TypeError, ValueError):
            day = None
        if day is not None and POLICY_START <= day <= now.date():
            return (caps.get("month_utc") == day.strftime("%Y-%m")
                    and all(type(caps.get(k)) is int and 0 <= caps[k] <= limit
                            for k, limit in (("daily", DAILY_LIMIT), ("monthly", MAX_MONTH))))
    if caps.get("daily_cap") == MAX_DAY:
        # Keep the baseline contract and reject reported overspend.
        return all(k not in caps or type(caps[k]) is int and 0 <= caps[k] <= limit
                   for k, limit in (("daily", MAX_DAY), ("monthly", MAX_MONTH)))
    if (caps.get("daily_cap") != MAX_DAY + APPROVED_EXTRA_CREDITS
            or caps.get("day_utc") != APPROVED_EXTRA_DAY.isoformat()
            or caps.get("month_utc") != APPROVED_EXTRA_DAY.strftime("%Y-%m")
            or now.date() < APPROVED_EXTRA_DAY):
        return False
    if not all(type(caps.get(k)) is int and 0 <= caps[k] <= limit
               for k, limit in (("daily", MAX_DAY+APPROVED_EXTRA_CREDITS),
                                ("monthly", MAX_MONTH))):
        return False
    attempts = board.get("attempts")
    if not isinstance(attempts, list):
        return False
    extension_cost = 0
    consumed_games = set()
    for a in attempts:
        if not isinstance(a, dict):
            return False
        if a.get("budget_authorization") != "owner-approved-2026-12-14-two-game-extension":
            continue
        claimed = moment(a.get("claimed_at"))
        if (not claimed or claimed.date() != APPROVED_EXTRA_DAY or claimed > now
                or a.get("canonical_id") not in APPROVED_EXTRA_GAMES
                or a.get("requested_markets") != ["player_points"]
                or type(a.get("maximum_reserved")) is not int or a["maximum_reserved"] != 1):
            return False
        # An unresolved charge is counted as reserved, never assumed free.
        used = a.get("credits", 1)
        if type(used) is not int or used not in (0, 1):
            return False
        if used:
            if a["canonical_id"] in consumed_games:
                return False
            consumed_games.add(a["canonical_id"])
        extension_cost += used
    return max(0, caps["daily"]-MAX_DAY) <= extension_cost <= APPROVED_EXTRA_CREDITS


def check(board, schedule, coverage, now, *, inputs=None):
    now = now.astimezone(UTC)
    errors = []
    if (not isinstance(board, dict) or board.get("schema") != 1
            or board.get("source") not in ("the_odds_api", "nba_standard_board") or not isinstance(board.get("quotes"), list)):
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
    if not approved_credit_bounds(board, caps, now):
        errors.append("SHARED_COLLECTOR_LIMITS_UNVERIFIED")
    coverage_at = moment(coverage.get("generated_at")) if isinstance(coverage, dict) else None
    if (not isinstance(coverage, dict) or coverage.get("schema") != "AUTOMATIC_STANDARD_LINE_COVERAGE_V1"
            or coverage.get("input_errors") or not isinstance(coverage.get("games"), list) or coverage_at is None
            or not dt.timedelta() <= now-coverage_at <= dt.timedelta(minutes=90)):
        errors.append("AUTOMATIC_CAPTURE_RECEIPT_INVALID_OR_STALE")
    receipt_games = coverage.get("games") if isinstance(coverage, dict) else None
    evidence = {str(row.get("game_id")): row for row in receipt_games
                if isinstance(row, dict) and row.get("sport") == "NBA"} if isinstance(receipt_games, list) else {}
    games, fixtures = {}, {}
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
        fixtures[gid] = game
        matching_receipt = (moment(receipt.get("start")) == start
                            and receipt.get("away") == game["away"] and receipt.get("home") == game["home"])
        games[gid] = {"game_id": gid, "game": game.get("game") or game["away"]+" @ "+game["home"],
            "start": start.isoformat(), "capture_window_open": start-now <= CAPTURE_WINDOW,
            "capture_due": start-now <= CAPTURE_DUE,
            "capture_window_opens_at": (start-CAPTURE_WINDOW).isoformat(),
            "source_quotes": 0, "frozen_research_comparisons": 0,
            "original_pretip_archive_proof": bool(matching_receipt and receipt.get("originally_saved_pretip_quotes", 0) > 0),
            "verified_abstentions": [], "reviewed_after_capture": 0,
            "retained_saved_only_quotes": 0, "saved_only_quote_ids": [],
            "unresolved_quote_ids": [], "resolved_quote_ids": [], "_identities": set()}
    rejected = Counter()
    returned = returned_standard_evidence(board, now)
    archives = {}
    def exact_archive_quote(quote):
        day=moment(quote["event_start"]).astimezone(ZoneInfo("America/New_York")).date().isoformat()
        if day not in archives:
            try:
                archives[day]=validate_archive((inputs or {})[f"nba/standard-quotes/{day}.json"],day)
            except (KeyError,ValueError,TypeError,AttributeError):
                archives[day]={}
        record=archives[day].get(quote_identity(quote),{})
        original=record.get("quote")
        archived=moment(record.get("archived_at"))
        return bool(archived and archived<=now and (original==quote or (reviewed_match(quote) and original=={k:v for k,v in quote.items() if k!="model_attachment"})))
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
        if retained_only(quote, returned):
            # Keep the original source/forecast in its archives and board,
            # but do not call an offer absent from a verified newer response
            # current model coverage. A saved_only_ids flag alone is no proof.
            game["retained_saved_only_quotes"] += 1
            game["saved_only_quote_ids"].append(quote_identity(quote))
            continue
        identity = (quote["event_id"], quote["player"], quote["market_key"], float(quote["line"]))
        if identity in game["_identities"]:
            continue
        game["_identities"].add(identity)
        game["source_quotes"] += 1
        uid=quote_identity(quote)
        resolved=False
        model = quote.get("model_attachment")
        attached = moment(model.get("attached_at")) if isinstance(model, dict) else None
        if attached and attached <= now and valid_comparison(quote, attached):
            game["frozen_research_comparisons"] += 1
            resolved=True
            if exact_archive_quote(quote):
                game["resolved_quote_ids"].append(uid)
            if model.get("prequote_review"):
                game["reviewed_after_capture"] += 1
        elif inputs and "model_attachment" not in quote:
            proof = short_history(quote, fixtures[game["game_id"]], inputs, now)
            if proof:
                game["verified_abstentions"].append(proof)
                resolved=True
                game["resolved_quote_ids"].append(uid)
        if not resolved:
            game["unresolved_quote_ids"].append(uid)
    for game in games.values():
        game.pop("_identities")
        game["unresolved_quotes"] = (game["source_quotes"] - game["frozen_research_comparisons"]
                                     - len(game["verified_abstentions"]))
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
        "verified_history_exclusions": sum(len(g["verified_abstentions"]) for g in games.values()),
        "retained_saved_only_quotes": sum(g["retained_saved_only_quotes"] for g in games.values()),
        "reviewed_after_capture": sum(g["reviewed_after_capture"] for g in games.values()),
        "unresolved_quotes": sum(g["unresolved_quotes"] for g in games.values()),
        "frozen_research_comparisons": sum(g["frozen_research_comparisons"] for g in games.values()),
        "rejected_quotes": dict(rejected), "provider_board_complete": False,
        "partner_returned_scope": audit_partner_scope(board,now),
        "currentness_evidence": {"status": "VERIFIED_RETURNED_SCOPE" if returned else "UNVERIFIED",
            "observed_at": returned["checked_at"].isoformat() if returned else None,
            "basis": returned["basis"] if returned else None,
            "scope": "Latest verified endpoint response; saved records remain in their original archives."},
        "model_estimates_are_calibrated": False,
        "scope": "Published standard source quotes and exact frozen research comparisons; not every roster player or market."}
