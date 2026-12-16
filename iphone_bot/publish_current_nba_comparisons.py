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
from iphone_bot.nba_standard_quote_archive import valid_quote
from iphone_bot import nba_standard_quote_archive as source_archive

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


def coalesce_verified_aliases(rows, now, load_originals=None):
    """One current market per proven player; never delete the original archive.

    A newly verified alias can expose duplicate current observations that were
    saved under distinct labels by two providers. Only combine rows with valid
    frozen identities and different verified labels. Preserve the first frozen
    research record separately, and require every original capture before
    removing anything from the current view.
    """
    groups = {}
    for i, quote in enumerate(rows):
        attachment = quote.get("model_attachment") or {}
        attached = join.when(attachment.get("attached_at"))
        if not attached or attached > now or not prospective.valid_comparison(quote, attached):
            continue
        key = (quote["canonical_game_id"], join.when(quote["event_start"]),
               attachment["player_id"], attachment["team"], attachment["stat"])
        groups.setdefault(key, []).append(i)
    removed, receipts, archives = set(), [], {}
    for indexes in groups.values():
        if len(indexes) < 2:
            continue
        items = [rows[i] for i in indexes]
        labels = {join.name(q["player"]) for q in items}
        canonical = {join.name(q["model_attachment"]["forecast_player"]) for q in items}
        methods = {q["model_attachment"]["identity_method"] for q in items}
        if (len(labels) < 2 or len(canonical) != 1
                or methods != {"EXPLICIT_OFFICIAL_PLAYER_ALIAS", "UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT"}):
            continue
        latest = max(join.when(q["observed_at"]) for q in items)
        keep = [i for i in indexes if join.when(rows[i]["observed_at"]) == latest]
        if len(keep) != 1:
            continue  # Conflicting or tied observations require review.
        if load_originals is None:
            raise ValueError("ALIAS_DUPLICATE_ORIGINAL_ARCHIVE_REQUIRED")
        day = join.when(items[0]["event_start"]).astimezone(ET).date().isoformat()
        if day not in archives:
            archives[day] = source_archive.validate_archive(load_originals(day), day)
        for q in items:
            original = archives[day].get(source_archive.identity(q))
            if (not original or join.when(original["archived_at"]) > now
                    or (original["quote"] != q and not (
                        join.reviewed_match(q) and original["quote"] ==
                        {k: v for k, v in q.items() if k != "model_attachment"}))):
                raise ValueError("ALIAS_DUPLICATE_ORIGINAL_CAPTURE_UNVERIFIED")
        for i in indexes:
            if i == keep[0]:
                continue
            removed.add(i)
            receipts.append({"retained_quote_id": source_archive.identity(rows[keep[0]]),
                             "archived_quote_id": source_archive.identity(rows[i]),
                             "reason": "VERIFIED_CROSS_LABEL_CURRENT_MARKET"})
    return [q for i, q in enumerate(rows) if i not in removed], receipts


def build(board, schedule, reports, injuries, previous, now, load_originals=None):
    prospective.validate_archive(previous)
    # Check every existing row and attachment before adding optional evidence.
    current_state(board, schedule, now)
    result = copy.deepcopy(board)
    index = join.forecast_index(reports)
    attached_rows = [join.attach_rows([quote], schedule, reports, injuries, now, index=index)[0]
        if join.when(quote["event_start"]) > now else copy.deepcopy(quote) for quote in board["quotes"]]
    result["quotes"], coalesced = coalesce_verified_aliases(attached_rows, now, load_originals)
    archive = prospective.freeze(result["quotes"], previous, now)
    state = current_state(result, schedule, now)
    # Every unmodeled upcoming source quote gets an exact exclusion receipt.
    # The receipt is diagnostic only; it cannot create a price, forecast or grade.
    quote_only=[]
    for quote in result["quotes"]:
        if join.when(quote["event_start"])<=now or quote.get("model_attachment"):continue
        reason={}
        try:
            evidence=join.attachment(quote,schedule,reports,injuries if isinstance(injuries,dict) else {},now,reason,index=index)
            if evidence:
                reason["reason"]="ELIGIBLE_ATTACHMENT_NOT_PERSISTED"
        except (TypeError,ValueError,KeyError,IndexError,AttributeError,OverflowError) as exc:
            reason={"reason":"LOCAL_MODEL_METADATA_INVALID","error_type":type(exc).__name__}
        quote_only.append({"canonical_game_id":quote["canonical_game_id"],"player":quote["player"],
                           "market_key":quote["market_key"],"line":quote["line"],
                           "quote_captured_at":quote["captured_at"],**reason})
    state["quote_only_diagnostics"]=quote_only
    state["quote_only_by_reason"]=dict(sorted(Counter(row.get("reason","UNKNOWN") for row in quote_only).items()))
    report = {"schema": "CURRENT_NBA_EXACT_LINE_COMPARISONS_V1", "checked_at": now.isoformat(),
        "source_file": str(BOARD), "model_source": "EXISTING_PREQUOTE_PRIMARY_FORECAST",
        "research_only": True, "calibrated": False, "eligible_for_top_picks": False,
        "provider_requests": 0, "american_odds": None, "expected_value": None,
        "new_comparisons": sum(not old.get("model_attachment") and bool(new.get("model_attachment"))
            for old, new in zip(board["quotes"], attached_rows)),
        "coalesced_current_observations": coalesced,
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
        board, archive, report = build(read(root/BOARD), read(root/SCHEDULE),
            [read(root/"docs"/name, {}) for name in ("ai_projection_fallback.json",
                "ai_no_line_pregame_archive.json", "verified_nba_roster_departures.json")],
            read(root/"docs/injury_context.json", {}),
            read(root/prospective.ARCHIVE, {"schema": prospective.SCHEMA, "records": []}), now,
            load_originals=lambda day: read(root/"docs/nba/standard-quotes"/(day+".json")))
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
