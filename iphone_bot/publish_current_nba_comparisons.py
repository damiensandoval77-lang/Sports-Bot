"""Publish research comparisons from the one saved NBA quote board.

Manual runs, schedules and upstream completions use this same provider-free
entrypoint. It only joins forecasts that already existed before a quote was
captured; source timestamps, paid-credit receipts and frozen records stay intact.
The old sportsbook/challenger models remain separate research artifacts.
"""
import argparse
import copy
import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

from iphone_bot import nba_market_projection_join as join
from iphone_bot import nba_prospective_comparisons as prospective
from iphone_bot.nba_standard_quote_archive import valid_quote, identity as source_identity, validate_archive as validate_source_archive
from iphone_bot.nba_model_eligibility import short_history

ROOT = Path(__file__).resolve().parents[1]
BOARD = Path("docs/nba_odds_github_board.json")
SCHEDULE = Path("docs/nba_schedule.json")
REPORT = Path("docs/nba_current_comparison_status.json")
UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
LOOKAHEAD = dt.timedelta(hours=6)
CAPTURE_DUE = dt.timedelta(minutes=30)
MAX_SCHEDULE_AGE = dt.timedelta(hours=12)


def fixture_state(schedule, now):
    """An empty preview is only expected when a fresh complete slate proves it."""
    stamp = join.when(schedule.get("generated_at")) if isinstance(schedule, dict) else None
    games = schedule.get("games") if isinstance(schedule, dict) else None
    if (not stamp or not stamp <= now <= stamp + MAX_SCHEDULE_AGE
            or schedule.get("coverage_complete") is not True or not isinstance(games, list)
            or now.astimezone(ET).date().isoformat() not in schedule.get("dates_eastern", [])):
        raise ValueError("SCHEDULE_MISSING_STALE_OR_INCOMPLETE")
    seen = set()
    upcoming = []
    for game in games:
        if not isinstance(game, dict):
            raise ValueError("MALFORMED_SCHEDULE_FIXTURE")
        gid, start = str(game.get("id", "")), join.when(game.get("start"))
        teams = [game.get("away_abbreviation"), game.get("home_abbreviation")]
        if (not re.fullmatch(r"(?:401\d{6}|002\d{7})", gid) or gid in seen or not start
                or not all(isinstance(t, str) and re.fullmatch(r"[A-Z]{2,3}", t) for t in teams)
                or len(set(teams)) != 2 or not game.get("away") or not game.get("home")
                or game.get("game_state") not in ("pre", "in", "post", "final", "postponed", "cancelled")
                or join.team(game["away"]) == join.team(game["home"])):
            raise ValueError("MALFORMED_OR_DUPLICATE_SCHEDULE_FIXTURE")
        seen.add(gid)
        if start > now and game.get("game_state") == "pre":
            opens = start - LOOKAHEAD
            upcoming.append({"id": gid, "start": start.isoformat(),
                "capture_window_opens_at": opens.isoformat(), "capture_window_open": now >= opens,
                "capture_due": start-now <= CAPTURE_DUE})
    return sorted(upcoming, key=lambda g: (g["start"], g["id"]))


def current_state(board, schedule, now):
    """Validate source identity without mistaking a report refresh for new odds."""
    upcoming = fixture_state(schedule, now)
    rows = board.get("quotes") if isinstance(board, dict) else None
    generated = join.when(board.get("generated_at")) if isinstance(board, dict) else None
    if (not isinstance(rows, list) or board.get("schema") != 1
            or board.get("source") not in ("the_odds_api", "nba_standard_board") or not generated or generated > now):
        raise ValueError("SHARED_QUOTE_SOURCE_MISSING_OR_MALFORMED")
    fixtures = {str(game["id"]): game for game in schedule["games"]}
    eligible = []
    for quote in rows:
        captured = join.when(quote.get("captured_at")) if isinstance(quote, dict) else None
        if not captured or captured > now or not valid_quote(quote, captured):
            raise ValueError("SHARED_QUOTE_IDENTITY_OR_CAPTURE_INVALID")
        tip = join.when(quote["event_start"])
        if tip <= now:
            continue
        game = fixtures.get(str(quote["canonical_game_id"]))
        start = join.when(game.get("start")) if game else None
        if (not game or game.get("game_state") != "pre" or not start
                or not tip <= start <= tip + dt.timedelta(minutes=15)
                or (join.team(game["away"]), join.team(game["home"])) != join.pair(quote["matchup"])):
            raise ValueError("UPCOMING_QUOTE_FIXTURE_NOT_VERIFIED")
        if quote.get("model_attachment") and not prospective.valid_comparison(quote, now):
            raise ValueError("UPCOMING_FROZEN_COMPARISON_INVALID")
        eligible.append(quote)
    counts = Counter(str(q["canonical_game_id"]) for q in eligible)
    missing = [g["id"] for g in upcoming if g["capture_due"] and not counts[g["id"]]]
    comparisons = [q for q in eligible if q.get("model_attachment")]
    if board.get("budget_halt"):
        status, reason = "BLOCKED", "SOURCE_BUDGET_HALT"
    elif missing:
        status, reason = "BLOCKED", "DUE_GAMES_WITHOUT_VERIFIED_QUOTES"
    elif eligible and not comparisons:
        status, reason = "BLOCKED", "NO_COMPATIBLE_PREQUOTE_FORECAST"
    elif comparisons:
        status, reason = "READY_FOR_RESEARCH", None
    elif upcoming:
        status, reason = "WAITING_FOR_CAPTURE", "NO_ELIGIBLE_QUOTES_BEFORE_CAPTURE_DUE"
    else:
        status, reason = "NO_UPCOMING_GAMES", None
    return {"status": status, "reason": reason, "upcoming_games": upcoming,
        "missing_due_games": missing, "eligible_quotes": len(eligible),
        "current_comparisons": len(comparisons), "quote_only_rows": len(eligible)-len(comparisons),
        "source_generated_at": board["generated_at"], "schedule_generated_at": schedule["generated_at"],
        "next_capture_window_at": next((g["capture_window_opens_at"] for g in upcoming
            if not g["capture_window_open"]), None)}


def collapse_saved_crossfeed_duplicates(rows, previous, history_inputs, now):
    """Current board only: collapse the same verified economic threshold across feeds.

    Require two distinct saved source receipts and an existing immutable first
    model record, so this cannot erase an unarchived offer, competing line or
    unverified player. Preserve all original source and comparison archives.
    """
    if not history_inputs:
        return rows, 0
    frozen = prospective.validate_archive(previous)
    groups = {}
    for i, quote in enumerate(rows):
        if join.when(quote["event_start"]) > now and prospective.valid_comparison(quote, now):
            groups.setdefault(prospective.identity(quote), []).append(i)
    original_cache = {}
    removed = set()
    for key, indices in groups.items():
        if len(indices) != 2 or key not in frozen:
            continue
        entries = [rows[i] for i in indices]
        if len({q["source"] for q in entries}) != 2:
            continue
        earlier, later = sorted(entries, key=lambda q: join.when(q["captured_at"]))
        first = frozen[key]["quote"]
        if (join.when(frozen[key]["frozen_at"]) > now
                or join.when(earlier["captured_at"]) >= join.when(later["captured_at"])
                or any(first != q and (
                    (first["source"] == q["source"] and first["event_id"] != q["event_id"])
                    or join.when(first["captured_at"]) >= join.when(q["captured_at"]))
                    for q in entries)):
            continue
        day = join.when(earlier["event_start"]).astimezone(ET).date().isoformat()
        try:
            if day not in original_cache:
                original_cache[day] = validate_source_archive(history_inputs[f"nba/standard-quotes/{day}.json"], day)
            originals = original_cache[day]
            for q in (first,*entries):
                receipt = originals[source_identity(q)]
                if (join.when(receipt["archived_at"]) > now or (receipt["quote"] != q
                        and not (join.reviewed_match(q) and receipt["quote"] ==
                                 {k:v for k,v in q.items() if k != "model_attachment"}))):
                    raise ValueError("Unverified original quote")
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        removed.add(indices[entries.index(earlier)])
    return [q for i,q in enumerate(rows) if i not in removed], len(removed)


def _archived_raw_only(rows, history_inputs, now):
    """Do not retrofit a model onto an already archived bare observation.

    A subsequent publisher may see different availability information. The
    raw receipt, not the newest report, establishes what this observation
    carried. Preserve explicit prequote reviews and leave conflicts to the
    independent readiness checks. Never edit either archive.
    """
    held, days = set(), {}
    if not history_inputs:
        return held
    for i, q in enumerate(rows):
        if not q.get("model_attachment") or join.when(q["event_start"]) <= now:
            continue
        day = join.when(q["event_start"]).astimezone(ET).date().isoformat()
        if day not in days:
            history = history_inputs.get(f"nba/standard-quotes/{day}.json")
            if not history:
                days[day] = {}
            else:
                days[day] = validate_source_archive(history, day)
        receipt = days[day].get(source_identity(q))
        if not receipt or receipt["quote"] == q:
            continue
        raw = {k: v for k, v in q.items() if k != "model_attachment"}
        if (receipt["quote"] == raw and not join.reviewed_match(q)
                and join.when(receipt["archived_at"]) <= join.when(q["model_attachment"]["attached_at"]) <= now):
            rows[i] = raw
            held.add(source_identity(raw))
    return held


def build(board, schedule, reports, injuries, previous, now, *, history_inputs=None):
    prospective.validate_archive(previous)
    # Check every existing row and attachment before adding optional evidence.
    current_state(board, schedule, now)
    result = copy.deepcopy(board)
    index = join.forecast_index(reports)
    result["quotes"] = [join.attach_rows([quote], schedule, reports, injuries, now, index=index)[0]
        if join.when(quote["event_start"]) > now else copy.deepcopy(quote) for quote in board["quotes"]]
    held = _archived_raw_only(result["quotes"], history_inputs, now)
    new_comparisons = sum(not old.get("model_attachment") and bool(new.get("model_attachment"))
        for old, new in zip(board["quotes"], result["quotes"]))
    archive = prospective.freeze(result["quotes"], previous, now)
    result["quotes"], collapsed = collapse_saved_crossfeed_duplicates(result["quotes"], previous, history_inputs, now)
    state = current_state(result, schedule, now)
    # Every unmodeled upcoming source quote gets an exact exclusion receipt.
    # The receipt is diagnostic only; it cannot create a price, forecast or grade.
    quote_only=[]
    fixtures = {str(game["id"]): game for game in schedule["games"]}
    for quote in result["quotes"]:
        if join.when(quote["event_start"])<=now or quote.get("model_attachment"):continue
        reason={}
        try:
            evidence=join.attachment(quote,schedule,reports,injuries if isinstance(injuries,dict) else {},now,reason,index=index)
            if source_identity(quote) in held:
                reason["reason"]="ARCHIVED_WITHOUT_ATTACHMENT"
            elif evidence:
                reason["reason"]="ELIGIBLE_ATTACHMENT_NOT_PERSISTED"
        except (TypeError,ValueError,KeyError,IndexError,AttributeError,OverflowError) as exc:
            reason={"reason":"LOCAL_MODEL_METADATA_INVALID","error_type":type(exc).__name__}
        # Historical forecasts for a different fixture do not disprove an
        # independently verified current model abstention. The proof itself
        # rejects any matching current fixture forecast or contradictory input.
        if history_inputs and reason.get("reason") in (
                "NO_EXACT_PLAYER_STAT_FORECAST", "FORECAST_FIXTURE_OR_TEAM_MISMATCH"):
            proof = short_history(quote, fixtures[quote["canonical_game_id"]], history_inputs, now)
            if proof:
                reason.update(reason=proof["reason"], verified_model_pass=proof)
        quote_only.append({"canonical_game_id":quote["canonical_game_id"],"player":quote["player"],
                           "market_key":quote["market_key"],"line":quote["line"],
                           "quote_captured_at":quote["captured_at"],**reason})
    state["quote_only_diagnostics"]=quote_only
    state["quote_only_by_reason"]=dict(sorted(Counter(row.get("reason","UNKNOWN") for row in quote_only).items()))
    passes = sum("verified_model_pass" in row for row in quote_only)
    state["verified_history_exclusions"] = passes
    state["unresolved_quote_only_rows"] = len(quote_only)-passes
    report = {"schema": "CURRENT_NBA_EXACT_LINE_COMPARISONS_V1", "checked_at": now.isoformat(),
        "source_file": str(BOARD), "model_source": "EXISTING_PREQUOTE_PRIMARY_FORECAST",
        "research_only": True, "calibrated": False, "eligible_for_top_picks": False,
        "provider_requests": 0, "american_odds": None, "expected_value": None,
        "new_comparisons": new_comparisons, "collapsed_verified_crossfeed_duplicates": collapsed,
        "new_prospective_records": len(archive["records"])-len(previous["records"]),
        "prospective_records": len(archive["records"]), **state}
    return result, archive, report


def read(path, default=None):
    if not path.exists() and default is not None:
        return copy.deepcopy(default)
    return json.loads(path.read_text())


def write_if_changed(path, value):
    if path.exists() and read(path) == value:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    temporary.replace(path)


def publish(root=ROOT, now=None):
    now = now or dt.datetime.now(UTC)
    try:
        source, schedule = read(root/BOARD), read(root/SCHEDULE)
        reports = {name: read(root/"docs"/name, {}) for name in ("ai_projection_fallback.json",
                "ai_no_line_pregame_archive.json", "verified_nba_roster_departures.json")}
        history_inputs = dict(reports)
        rows = source.get("quotes") if isinstance(source, dict) else None
        days = {tip.astimezone(ET).date().isoformat() for q in (rows if isinstance(rows, list) else [])
                if isinstance(q, dict) and (tip := join.when(q.get("event_start"))) and tip > now}
        if days:
            for name in ("current_form.json", "ai_projection_form_evidence.json",
                    "verified_final_player_cache.json", "nba_season_schedule_2026_27.json",
                    "official_nba_game_ids.json", "nba/verified_historical_start_revisions.json",
                    *(f"nba/standard-quotes/{day}.json" for day in sorted(days))):
                try:
                    history_inputs[name] = read(root/"docs"/name, {})
                except (ValueError, OSError):
                    # Missing diagnostic proof must not block authentic comparisons.
                    history_inputs[name] = {}
        board, archive, report = build(source, schedule, list(reports.values()),
            read(root/"docs/injury_context.json", {}),
            read(root/prospective.ARCHIVE, {"schema": prospective.SCHEMA, "records": []}), now,
            history_inputs=history_inputs)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        report = {"schema": "CURRENT_NBA_EXACT_LINE_COMPARISONS_V1", "checked_at": now.isoformat(),
            "status": "BLOCKED", "reason": str(exc), "provider_requests": 0,
            "research_only": True, "calibrated": False}
    else:
        # Callers stage all three paths in one git commit. A retry recomputes
        # against latest main; it must never restore a stale copied quote board.
        write_if_changed(root/BOARD, board)
        write_if_changed(root/prospective.ARCHIVE, archive)
    write_if_changed(root/REPORT, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", required=True)
    parser.parse_args()
    result = publish()
    print(json.dumps(result, sort_keys=True))
    if result["status"] == "BLOCKED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
