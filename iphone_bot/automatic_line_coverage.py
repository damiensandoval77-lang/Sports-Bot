"""Read-only receipts for actual automatic NBA and NFL standard-line coverage.

Uses the shared NBA source board and original pretip archives plus the validated
NFL public snapshot and quote-only relay. A game with one quote is not a complete
provider board, and a source line is not a model prediction. No network requests.
"""
import argparse
import csv
import datetime as dt
import gzip
import json
import math
import re
from collections import Counter
from pathlib import Path

from iphone_bot.nba_standard_quote_archive import (
    ET, SCHEMA as NBA_ARCHIVE_SCHEMA, digest, identity, moment, valid_quote,
    validate_archive)
from iphone_bot.nba_prospective_comparisons import valid_comparison
from iphone_bot.nba_partner_scope import audit as audit_partner_scope
from iphone_bot.historical_start_revision import historical_revision
from iphone_bot.season_schedule_baseline import validate as validate_season, reconcile_window
from scripts.nfl_quote_only import SCHEMA as NFL_QUOTE_SCHEMA, valid_record
from scripts.reconcile_nfl_picks import read_published_snapshot

ROOT = Path(__file__).resolve().parents[1]
UTC = dt.timezone.utc
FRESH = dt.timedelta(hours=6)
REQUIRED_LEAD = dt.timedelta(minutes=30)
RECOVERY_SCHEMA = "NBA_ORIGINAL_PRETIP_QUOTE_RECOVERY_V1"


def coverage_schedule(rolling, season, official, now):
    """Keep the independent calendar denominator when the daily feed rolls.

    Quotes never create fixtures. The validated season calendar supplies the
    complete reporting window; fresh daily/official fixtures can correct it.
    Its original timestamps remain separate from the rolling feed timestamp.
    """
    validate_season(season)
    generated = moment(season.get("generated_at"))
    if not generated or generated > now:
        raise ValueError("Season calendar timestamp invalid")
    today = now.astimezone(ET).date()
    days = [today+dt.timedelta(days=i) for i in (-1, 0, 1, 2)]
    observed = list(rolling.get("games") or [])
    if official.get("status") == "NBA_OFFICIAL_GAME_DETAILS_MANUALLY_VERIFIED":
        for fixture in official.get("fixtures", []):
            if (isinstance(fixture, dict) and fixture.get("source") == "NBA_OFFICIAL_GAME_PAGE"
                    and str(fixture.get("official_url", "")).startswith("https://www.nba.com/game/")):
                observed.append(fixture)
    merged = reconcile_window(season, days, observed)
    # Keep the original observed-feed timestamp: merging a calendar is not a
    # new source refresh and must not make stale/missing daily inputs healthy.
    return {**rolling, **merged, "rolling_dates_eastern": rolling.get("dates_eastern", []),
        "season_calendar_generated_at": generated.isoformat(),
        "coverage_schedule_source": "validated_season_calendar_with_daily_fixture_corrections"}


def number(value):
    try:
        return None if isinstance(value, bool) else float(value) if math.isfinite(float(value)) else None
    except (TypeError, ValueError):
        return None


def build(nba_schedule, board, nba_archives, nfl_schedule, nfl_current,
          nfl_frozen, nfl_quotes, now=None, input_errors=None, revisions=None, official=None):
    now = now or dt.datetime.now(UTC)
    today = now.astimezone(ET).date()
    first, last = today-dt.timedelta(days=1), today+dt.timedelta(days=2)
    errors = list(input_errors or [])
    excluded = Counter()
    games = {}
    known_ids = {"NBA": set(), "NFL": set()}

    for sport, document, id_key, start_key in (
            ("NBA", nba_schedule, "id", "start"),
            ("NFL", nfl_schedule, "game_id", "kickoff_utc")):
        rows = document.get("games") if isinstance(document, dict) else None
        generated = moment(document.get("generated_at")) if isinstance(document, dict) else None
        if not isinstance(rows, list) or not rows:
            errors.append(sport+"_SCHEDULE_MISSING_OR_INVALID")
            continue
        if not generated or not dt.timedelta() <= now-generated <= dt.timedelta(hours=48):
            errors.append(sport+"_SCHEDULE_TIMESTAMP_STALE_OR_FUTURE")
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                errors.append(sport+"_SCHEDULE_ROW_INVALID")
                continue
            gid, start = str(row.get(id_key) or ""), moment(row.get(start_key))
            if not gid or not start or gid in seen:
                errors.append(sport+"_SCHEDULE_ID_OR_START_INVALID")
                continue
            seen.add(gid)
            known_ids[sport].add(gid)
            if not first <= start.astimezone(ET).date() <= last:
                continue
            if not row.get("away") or not row.get("home") or row["away"] == row["home"]:
                errors.append(sport+"_SCHEDULE_TEAMS_INVALID")
                continue
            games[(sport, gid)] = {
                "sport": sport, "game_id": gid, "game": row.get("game") or row["away"]+" @ "+row["home"],
                "away": row["away"], "home": row["home"], "start": start.isoformat(),
                "date_eastern": start.astimezone(ET).date().isoformat(),
                "started": start <= now, "capture_due": start <= now+REQUIRED_LEAD,
                "observations": {}, "exclusions": Counter(), "collector_attempts": []}

    def reject(reason, game=None):
        excluded[reason] += 1
        if game is not None:
            game["exclusions"][reason] += 1

    def add(game, key, player, market, line, captured, saved, current, model, proof):
        observation = game["observations"].setdefault(key, {
            "player": player, "market": market, "line": line,
            "first_captured_at": captured, "last_captured_at": captured,
            "saved_before_start": False, "current_fresh": False,
            "has_model_projection": False, "proofs": set()})
        observation["first_captured_at"] = min(observation["first_captured_at"], captured)
        observation["last_captured_at"] = max(observation["last_captured_at"], captured)
        observation["saved_before_start"] |= saved
        observation["current_fresh"] |= current and not game["started"] and now-captured <= FRESH
        observation["has_model_projection"] |= model
        observation["proofs"].add(proof)

    def nba(quote, saved=False, proof="shared_board"):
        if not isinstance(quote, dict):
            reject("NBA_MALFORMED_QUOTE")
            return
        game = games.get(("NBA", str(quote.get("canonical_game_id") or "")))
        if game is None:
            if str(quote.get("canonical_game_id") or "") not in known_ids["NBA"]:
                reject("NBA_GAME_NOT_IN_INDEPENDENT_SCHEDULE")
            return  # Dates outside the declared reporting horizon are not gaps.
        captured = moment(quote.get("captured_at"))
        if not captured or captured > now or not valid_quote(quote, captured):
            reject("NBA_INVALID_FUTURE_OR_POSTTIP_QUOTE", game)
            return
        matchup = quote.get("matchup", "").replace("LA Clippers", "Los Angeles Clippers")
        scheduled_matchup = (game["away"]+" @ "+game["home"]).replace("LA Clippers", "Los Angeles Clippers")
        if matchup != scheduled_matchup:
            reject("NBA_EXACT_FIXTURE_MISMATCH", game)
            return
        if moment(quote.get("event_start")) != moment(game["start"]):
            revision = historical_revision(quote, game, revisions or {}, official or {}, now)
            if revision is None:
                reject("NBA_EXACT_FIXTURE_MISMATCH", game)
                return
            game["verified_historical_start_revision"] = revision
        attached = moment((quote.get("model_attachment") or {}).get("attached_at"))
        has_model = bool(attached and attached <= now and valid_comparison(quote, attached))
        # Repeated observations are one displayed offer; quote changes remain distinct.
        from iphone_bot.nba_market_projection_join import player_key
        key = (quote["canonical_game_id"], player_key(quote), quote["market_key"], float(quote["line"]))
        add(game, key, quote["player"], quote["market_key"], quote["line"], captured,
            saved, proof == "shared_board", has_model, proof)

    if not isinstance(board, dict) or board.get("schema") != 1 or board.get("source") not in ("the_odds_api", "nba_standard_board") or not isinstance(board.get("quotes"), list):
        errors.append("NBA_SHARED_BOARD_MISSING_OR_INVALID")
        board = {}
    for quote in board.get("quotes", []):
        nba(quote)
    for attempt in board.get("attempts", []):
        if not isinstance(attempt, dict):
            continue
        game = games.get(("NBA", str(attempt.get("canonical_id") or "")))
        if game is not None:
            game["collector_attempts"].append({k: attempt.get(k) for k in
                ("claimed_at", "outcome", "rows", "requested_markets", "unrequested_markets",
                 "market_outcomes", "verified_rows_by_market") if k in attempt})
    for archive in nba_archives:
        try:
            if archive.get("schema") == NBA_ARCHIVE_SCHEMA:
                records = validate_archive(archive, archive.get("date_eastern"))
                if any(moment(r["archived_at"]) > now for r in records.values()):
                    raise ValueError("Future archive")
                for record in records.values():
                    nba(record["quote"], True, "original_pretip_archive")
            elif archive.get("schema") == RECOVERY_SCHEMA:
                recovered = moment(archive.get("recovered_at"))
                if not recovered or recovered > now:
                    raise ValueError("Invalid recovery time")
                sources = {s["commit_sha"]: s for s in archive.get("original_snapshots", [])}
                verified = []
                for record in archive.get("records", []):
                    source = sources.get(record.get("original_commit_sha"), {})
                    committed = moment(source.get("committed_at"))
                    quote = record.get("quote")
                    if (not committed or committed > recovered or not valid_quote(quote, committed)
                            or record.get("quote_id") != identity(quote)
                            or record.get("source_sha256") != digest(quote)
                            or source.get("event_id") != quote.get("event_id")
                            or source.get("path") != "docs/nba_odds_github_board.json"
                            or not re.fullmatch(r"[a-f0-9]{40}", str(source.get("commit_sha", "")))
                            or not re.fullmatch(r"[a-f0-9]{40}", str(source.get("blob_sha", "")))):
                        raise ValueError("Invalid original recovery receipt")
                    verified.append(quote)
                for quote in verified:
                    nba(quote, True, "verified_original_pretip_git_receipt")
            else:
                raise ValueError("Unknown archive schema")
        except (ValueError, TypeError, KeyError):
            errors.append("NBA_PRETIP_ARCHIVE_INVALID")

    def nfl(row, saved=False, quote_only=False, current=False):
        if not isinstance(row, dict):
            reject("NFL_MALFORMED_QUOTE")
            return
        game = games.get(("NFL", str(row.get("game_id") or "")))
        if game is None:
            if str(row.get("game_id") or "") not in known_ids["NFL"]:
                reject("NFL_GAME_NOT_IN_INDEPENDENT_SCHEDULE")
            return
        if row.get("odds_type") not in ("standard", ""):
            return
        captured, line = moment(row.get("captured_at")), number(row.get("line"))
        if not captured or captured > now or captured >= moment(game["start"]) or line is None:
            reject("NFL_INVALID_FUTURE_OR_POSTKICKOFF_QUOTE", game)
            return
        if {row.get("team"), row.get("opponent")} != {game["away"], game["home"]}:
            reject("NFL_EXACT_FIXTURE_MISMATCH", game)
            return
        if not row.get("player") or not row.get("stat"):
            reject("NFL_PLAYER_OR_RAW_MARKET_MISSING", game)
            return
        if quote_only:
            try:
                valid_record(row, now)
                if moment(row.get("provider_start_time")) != moment(game["start"]):
                    raise ValueError("Kickoff mismatch")
            except (ValueError, TypeError):
                reject("NFL_QUOTE_ONLY_PROOF_INVALID", game)
                return
        elif not row.get("player_id") or not row.get("target"):
            reject("NFL_MODELED_SOURCE_IDENTITY_MISSING", game)
            return
        key = (row["player"], row["team"], row["stat"], line)
        add(game, key, row["player"], row["stat"], line, captured, saved, current,
            not quote_only and number(row.get("proj")) is not None,
            "pinned_quote_only_receipt" if quote_only else "frozen_modeled_csv" if saved else "validated_modeled_snapshot")

    for row in nfl_current:
        nfl(row, current=True)
    for row in nfl_frozen:
        nfl(row, saved=True)
    if not isinstance(nfl_quotes, dict) or nfl_quotes.get("schema") != NFL_QUOTE_SCHEMA:
        errors.append("NFL_QUOTE_ONLY_RECEIPT_MISSING_OR_INVALID")
        nfl_quotes = {}
    else:
        for row in nfl_quotes.get("records", []):
            nfl(row, quote_only=True, current=True)
        for row in nfl_quotes.get("frozen_records", []):
            nfl(row, saved=True, quote_only=True)

    output = []
    for game in sorted(games.values(), key=lambda g: (g["start"], g["sport"], g["game_id"])):
        observations = list(game.pop("observations").values())
        archived = sum(r["saved_before_start"] for r in observations)
        current = sum(r["current_fresh"] for r in observations)
        models = sum(r["has_model_projection"] for r in observations)
        reasons = []
        if not observations:
            reasons.append("NO_VERIFIED_STANDARD_QUOTES_OBSERVED")
        if not archived:
            reasons.append("NO_ORIGINAL_PRETIP_ARCHIVE_PROOF")
        if not game["started"] and not current:
            reasons.append("NO_FRESH_CURRENT_QUOTES")
        if observations and models < len(observations):
            reasons.append("MODEL_MISSING_FOR_SOME_SOURCE_QUOTES")
        capture_ok = archived > 0 if game["started"] else current > 0 and archived > 0
        game.update(provider_quotes_observed=len(observations),
            source_player_labels=len({r["player"] for r in observations}),
            markets=dict(sorted(Counter(r["market"] for r in observations).items())),
            current_fresh_quotes=current, originally_saved_pretip_quotes=archived,
            quotes_with_model_projection=models, quotes_without_model_projection=len(observations)-models,
            game_has_capture_proof=capture_ok, missing_reasons=reasons,
            evidence_kinds=sorted({p for r in observations for p in r["proofs"]}),
            first_source_capture=min((r["first_captured_at"] for r in observations), default=None),
            last_source_capture=max((r["last_captured_at"] for r in observations), default=None),
            all_players_or_provider_offers_verified=False)
        game["exclusions"] = dict(game["exclusions"])
        for key in ("first_source_capture", "last_source_capture"):
            if game[key] is not None:
                game[key] = game[key].isoformat()
        output.append(game)

    due = [g for g in output if g["capture_due"]]
    missing_due = [g for g in due if not g["game_has_capture_proof"]]
    coverage = nfl_quotes.get("coverage") or {}
    quote_time = moment(nfl_quotes.get("captured_at"))
    nfl_response_complete = bool(coverage.get("provider_board_complete") is True and quote_time
                                 and dt.timedelta() <= now-quote_time <= FRESH)
    # Preserve the strict retention contract: excluded combo offers prevent
    # this flag even when the raw provider response was completely retrieved.
    nfl_complete = bool(nfl_response_complete
                        and coverage.get("excluded_unmatched_offers") == 0
                        and coverage.get("observed_standard_offers_accounted_for") == coverage.get("provider_standard_offers"))
    return {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1", "generated_at": now.isoformat(),
        "status": "INPUT_INVALID" if errors else "CAPTURE_GAPS" if missing_due else "OBSERVED_CAPTURE_RECEIPT",
        "scope": {"from_date_eastern": first.isoformat(), "through_date_eastern": last.isoformat(),
                  "current_quote_max_age_hours": 6, "capture_due_minutes_before_start": 30,
                  "denominator": "Games present in the independent published schedules within this window.",
                  "offer_count_definition": "Distinct source player label, game, raw market and line across observed captures; repeated identical offers count once.",
                  "nba_published_dates_eastern": nba_schedule.get("dates_eastern", []),
                  "nba_rolling_dates_eastern": nba_schedule.get("rolling_dates_eastern", nba_schedule.get("dates_eastern", [])),
                  "nba_calendar_source": nba_schedule.get("coverage_schedule_source", "rolling_daily_schedule"),
                  "nba_calendar_generated_at": nba_schedule.get("season_calendar_generated_at"),
                  "nba_published_schedule_complete": nba_schedule.get("coverage_complete") is True,
                  "nfl_published_season_games": len(known_ids["NFL"])},
        "scheduled_games": len(output), "games_with_capture_proof": sum(g["game_has_capture_proof"] for g in output),
        "capture_due_games": len(due), "capture_due_games_missing": len(missing_due),
        "all_scheduled_games_captured": bool(output) and all(g["game_has_capture_proof"] for g in output),
        "all_players_and_lines_verified": False,
        "provider_coverage": {
            "NBA": {"provider_board_complete": False, "collector_status": board.get("status"),
                     "partner_returned_scope": audit_partner_scope((board.get("partner_coverage") or {}).get("raw_scope_receipt",{}),now),
                    "limitation": "Bounded per-event requests do not enumerate every provider player or market.",
                    "credit_upper_bounds": board.get("credit_upper_bounds")},
            "NFL": {"fresh_current_provider_receipt_complete": nfl_complete,
                    "fresh_current_raw_provider_response_complete": nfl_response_complete,
                    "strict_receipt_completeness_meaning": "Every observed standard offer retained without exclusions; complete raw retrieval is reported separately.",
                    "source_scope": coverage.get("source_scope"), "capture_counts": coverage,
                    "limitation": "A complete current provider response does not prove every scheduled game has an offer."}},
        "input_errors": sorted(set(errors)), "excluded_quote_reasons": dict(excluded), "games": output,
        "no_new_provider_requests_made": True, "model_predictions_created": False,
        "note": "Counts describe observed standard source offers, not the full roster or every possible market. "
                "Old or started-game observations remain historical; no recovered timestamp is a new pretip capture. "
                "Model coverage is separate and does not certify probability calibration."}


def load_inputs(root, now=None):
    now = now or dt.datetime.now(UTC)
    errors = []
    def read(relative):
        try:
            value = json.loads((root/relative).read_text())
            if not isinstance(value, dict):
                raise ValueError("Expected object")
            return value
        except (OSError, ValueError):
            errors.append("MISSING_OR_INVALID:"+relative)
            return {}
    board = read("docs/nba_odds_github_board.json")
    nba_archives = [read(str(p.relative_to(root))) for p in sorted((root/"docs/nba/standard-quotes").glob("*.json"))]
    nfl_root = root/"docs/nfl/data"
    try:
        current, error = read_published_snapshot(nfl_root)
        if error:
            errors.append("NFL_"+error.upper())
    except (OSError, ValueError):
        current = []
        errors.append("NFL_MODELED_SNAPSHOT_INVALID")
    archive, compressed = nfl_root/"frozen_pick_history_2026.csv", nfl_root/"frozen_pick_history_2026.csv.gz"
    def history():
        if archive.exists() == compressed.exists():
            errors.append("NFL_FROZEN_ARCHIVE_MISSING_OR_AMBIGUOUS")
            return
        opener, path = (gzip.open, compressed) if compressed.exists() else (open, archive)
        try:
            with opener(path, "rt", encoding="utf-8", newline="") as stream:
                yield from csv.DictReader(stream)
        except (OSError, ValueError):
            errors.append("NFL_FROZEN_ARCHIVE_UNREADABLE")
    rolling = read("docs/nba_schedule.json")
    try:
        nba_schedule = coverage_schedule(rolling, read("docs/nba_season_schedule_2026_27.json"),
            read("docs/verified_official_nba_fixtures.json"), now)
    except (ValueError, TypeError, KeyError):
        errors.append("NBA_INDEPENDENT_CALENDAR_INVALID")
        nba_schedule = rolling
    # Materialize only source inputs that are already small. The archive streams.
    result = build(nba_schedule, board, nba_archives,
        read("docs/nfl/data/schedule_2026.json"), current, history(),
        read("docs/nfl/data/standard_quote_only_2026.json"), now, errors,
        revisions=read("docs/nba/verified_historical_start_revisions.json"),
        official=read("docs/official_nba_game_ids.json"))
    # Streaming errors arise during build, after its initial copy.
    result["input_errors"] = sorted(set(result["input_errors"]+errors))
    if result["input_errors"]:
        result["status"] = "INPUT_INVALID"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = load_inputs(args.root)
    output = args.output or args.root/"docs/automatic_line_coverage.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    print(json.dumps({k: result[k] for k in ("status", "scheduled_games", "games_with_capture_proof",
        "capture_due_games_missing", "all_players_and_lines_verified", "input_errors")}, sort_keys=True))
    return 1 if result["status"] in ("INPUT_INVALID", "CAPTURE_GAPS") else 0


if __name__ == "__main__":
    raise SystemExit(main())
