"""Preserve observed standard NFL quotes even when no model supports them.

The private scanner's same-capture receipt is the source. Its supported-model
diagnostics are created only after exact provider team/kickoff identity and
pregame checks. No projection, probability, inferred player ID, or grade is
created here. Previous pregame observations remain available as saved lines.
"""
import csv
import io
import math
import re
from datetime import datetime, timezone

SCHEMA = "NFL_STANDARD_QUOTE_ONLY_V1"
FILENAME = "standard_quote_only_2026.json"
COVERAGE_FILENAME = "nfl_capture_coverage.json"
SOURCE = "PrizePicks"
VERIFICATION = "PINNED_PROVIDER_RECEIPT_AND_EXACT_SCHEDULE"
ELIGIBLE_REASONS = {"outside_trained_target_support", "no_trained_target_model"}
PROVIDER_REASONS = ELIGIBLE_REASONS | {"provider_stat_not_modeled", "no_verified_model_match"}
STAT_MAP = {
    "Pass Yards": "PASS_YDS", "Pass Attempts": "PASS_ATT",
    "Pass Completions": "PASS_CMP", "Pass TDs": "PASS_TD", "INT": "PASS_INT",
    "Pass+Rush Yds": "PASS_RUSH_YDS", "Rush Yards": "RUSH_YDS",
    "Rush Attempts": "RUSH_ATT", "Receiving Yards": "REC_YDS",
    "Receptions": "REC", "Rec Targets": "TGT", "Rush+Rec Yds": "RUSH_REC_YDS",
    "Anytime TDs": "ANY_TD", "Fantasy Score": "FPTS",
}


def utc(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError()
        return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Invalid quote-only NFL timestamp") from None


def text(value, label, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid quote-only NFL " + label)
    return value.strip()


def source_commit(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Quote-only NFL source must be pinned to a commit")
    return value


def valid_record(record, now):
    """Validate retained source observations without assigning new identities."""
    if not isinstance(record, dict):
        raise ValueError("Invalid saved NFL quote")
    stat = text(record.get("stat"), "stat")
    if (record.get("quote_only") is not True or record.get("odds_type") != "standard"
            or record.get("source") != SOURCE or record.get("verification") != VERIFICATION
            or record.get("reason") not in PROVIDER_REASONS
            or record.get("projection") is not None or record.get("model_estimate") is not None
            or record.get("target") != STAT_MAP.get(stat)):
        raise ValueError("Saved NFL quote cannot contain a model or unsupported source")
    provider_proof = record.get("provider_is_pregame") is True and isinstance(record.get("provider_player_id"), str) and bool(record["provider_player_id"].strip())
    if (record.get("stat") not in STAT_MAP or record.get("reason") not in ELIGIBLE_REASONS) and not provider_proof:
        raise ValueError("Saved NFL quote lacks explicit provider pregame player identity")
    if "provider_player_id" in record:
        text(record["provider_player_id"], "provider player ID")
    for field in ("provider_projection_id", "provider_game_id", "game_id", "player", "team", "opponent"):
        text(record.get(field), field)
    if record["team"] == record["opponent"]:
        raise ValueError("Saved NFL quote has duplicate teams")
    source_commit(record.get("source_commit"))
    line = record.get("line")
    if type(line) not in (float, int) or not math.isfinite(line) or not -1e9 < line < 1e9:
        raise ValueError("Invalid saved NFL quote line")
    if not utc(record.get("captured_at")) <= now or not utc(record.get("captured_at")) < utc(record.get("provider_start_time")):
        raise ValueError("NFL quote was not observed before kickoff")
    return dict(record)


def build_quote_only(manifest, chunks, coverage, schedule, commit, previous=None, now=None):
    now = now or datetime.now(timezone.utc)
    commit = source_commit(commit)
    captured = manifest.get("captured_at")
    if manifest.get("season") != 2026 or not utc(captured) <= now:
        raise ValueError("Invalid NFL quote snapshot season or capture time")
    if (not isinstance(coverage, dict) or coverage.get("schema") not in ("NFL_CAPTURE_COVERAGE_V1", "NFL_CAPTURE_COVERAGE_V2")
            or coverage.get("captured_at") != captured):
        raise ValueError("NFL quote coverage must match the pinned snapshot capture")
    full_board = coverage.get("schema") == "NFL_CAPTURE_COVERAGE_V2"
    pagination = coverage.get("pagination") or {}
    if full_board:
        if (coverage.get("provider_board_complete") is not True
                or coverage.get("source_scope") != "all_observed_nfl_provider_standard_offers"
                or not isinstance(pagination, dict) or pagination.get("schema") != "NFL_PROVIDER_PAGINATION_V1"
                or pagination.get("complete") is not True or pagination.get("includes_unsupported_stats") is not True
                or any(type(pagination.get(k)) is not int or pagination[k] < 0 for k in
                       ("pages_fetched", "raw_projection_count", "unique_projection_ids", "nfl_projection_count", "excluded_non_nfl_projection_count"))
                or not 1 <= pagination["pages_fetched"] <= 20
                or pagination["raw_projection_count"] != pagination["unique_projection_ids"]
                or pagination["raw_projection_count"] != pagination["nfl_projection_count"] + pagination["excluded_non_nfl_projection_count"]
                or pagination.get("completion_method") not in ("explicit_final_page", "declared_total_pages", "declared_total_count", "verified_empty_terminal_page")):
            raise ValueError("NFL full-provider quote receipt lacks complete pagination proof")
        declared_count, declared_pages = pagination.get("declared_total_count"), pagination.get("declared_total_pages")
        if ((declared_count is not None and (type(declared_count) is not int or declared_count != pagination["raw_projection_count"]))
                or (declared_pages is not None and (type(declared_pages) is not int or declared_pages != pagination["pages_fetched"]))
                or (pagination["completion_method"] == "declared_total_pages" and declared_pages is None)
                or (pagination["completion_method"] == "declared_total_count" and declared_count is None)):
            raise ValueError("NFL full-provider pagination proof contradicts declared totals")
    counts = ("provider_standard_offers", "matched_provider_standard_offers",
              "model_supported_provider_standard_offers", "verified_model_standard_rows",
              "unmatched_provider_standard_offers", "identity_matched_provider_standard_offers")
    if any(type(coverage.get(k)) is not int or coverage[k] < 0 for k in counts):
        raise ValueError("Invalid NFL provider coverage counts")
    if full_board and pagination["nfl_projection_count"] < coverage["provider_standard_offers"]:
        raise ValueError("NFL full-provider quote receipt contradicts its offer count")
    offers = coverage.get("unmatched")
    if not isinstance(offers, list) or len(offers) != coverage["unmatched_provider_standard_offers"]:
        raise ValueError("Incomplete NFL unmodeled quote receipt")
    modeled = [r for name in manifest["files"]
               for r in csv.DictReader(io.StringIO(chunks[name].decode("utf-8-sig")))
               if r.get("odds_type") in ("standard", "")]
    modeled_ids = {r.get("projection_id") for r in modeled}
    if (len(modeled_ids) != len(modeled) or None in modeled_ids or "" in modeled_ids
            or coverage["matched_provider_standard_offers"] != len(modeled)
            or coverage["model_supported_provider_standard_offers"] != len(modeled)
            or coverage["verified_model_standard_rows"] != len(modeled)
            or coverage["provider_standard_offers"] != len(modeled) + len(offers)
            or not len(modeled) <= coverage["identity_matched_provider_standard_offers"] <= coverage["provider_standard_offers"]):
        raise ValueError("NFL quote coverage disagrees with modeled chunks")

    games = schedule.get("games", []) if isinstance(schedule, dict) else []
    if games and (schedule.get("season") != 2026 or len({g.get("game_id") for g in games}) != len(games)):
        raise ValueError("Ambiguous NFL quote schedule")
    records, excluded, seen, event_games = [], {}, set(modeled_ids), {}
    for row in modeled:
        event = row.get("provider_game_id")
        if event:
            if event in event_games and event_games[event] != row["game_id"]:
                raise ValueError("Modeled NFL provider event identity is ambiguous")
            event_games[event] = row["game_id"]
    for offer in offers:
        if not isinstance(offer, dict):
            raise ValueError("Invalid NFL unmodeled quote")
        provider_id = text(offer.get("projection_id"), "provider projection ID")
        if provider_id in seen:
            raise ValueError("Duplicate NFL provider quote identity")
        seen.add(provider_id)
        reason = offer.get("reason")
        # V1 diagnostics prove a prior exact model-identity join. V2 preserves
        # provider player identity even for stats outside the model universe.
        if full_board and (offer.get("provider_is_pregame") is not True or not offer.get("provider_player_id")):
            excluded["pregame_identity_unverified"] = excluded.get("pregame_identity_unverified", 0) + 1
            continue
        if reason not in (PROVIDER_REASONS if full_board else ELIGIBLE_REASONS):
            excluded["pregame_identity_unverified"] = excluded.get("pregame_identity_unverified", 0) + 1
            continue
        if full_board and isinstance(offer.get("stat"), str) and offer["stat"].endswith(" (Combo)"):
            # A provider combo ID represents several players. Do not invent an
            # individual-player identity or select one of its competing teams.
            excluded["multi_player_combo_offer"] = excluded.get("multi_player_combo_offer", 0) + 1
            continue
        team = text(offer.get("provider_team"), "provider team")
        start = offer.get("provider_start_time")
        kickoff = utc(start)
        if full_board and not utc(captured) < kickoff:
            excluded["not_pregame"] = excluded.get("not_pregame", 0) + 1
            continue
        matches = [g for g in games if team in (g.get("away"), g.get("home"))
                   and utc(g.get("kickoff_utc")) == kickoff]
        if len(matches) != 1:
            if full_board and not matches:
                excluded["schedule_identity_unverified"] = excluded.get("schedule_identity_unverified", 0) + 1
                continue
            raise ValueError("NFL quote has no unique exact team and kickoff match")
        game = matches[0]
        event = text(offer.get("provider_game_id"), "provider game ID")
        if event in event_games and event_games[event] != game["game_id"]:
            raise ValueError("NFL provider event refers to multiple scheduled games")
        event_games[event] = game["game_id"]
        stat = text(offer.get("stat"), "stat")
        if stat not in STAT_MAP and not full_board:
            raise ValueError("Unsupported NFL standard quote stat")
        record = dict(provider_projection_id=provider_id, provider_game_id=event,
                      provider_start_time=start, game_id=game["game_id"],
                      player=text(offer.get("player"), "player"), team=team,
                      opponent=game["home"] if team == game["away"] else game["away"],
                      stat=stat, target=STAT_MAP.get(stat), line=offer.get("line"),
                      odds_type="standard", source=SOURCE, quote_only=True,
                      projection=None, model_estimate=None, captured_at=captured,
                      source_commit=commit, verification=VERIFICATION, reason=reason)
        if full_board:
            record.update(provider_player_id=text(offer["provider_player_id"], "provider player ID"), provider_is_pregame=True)
        records.append(valid_record(record, now))
    if not full_board and coverage["identity_matched_provider_standard_offers"] < len(modeled) + len(records):
        raise ValueError("NFL quote receipt lacks verified pregame identity coverage")

    retained = {}
    if previous is not None:
        if previous.get("schema") != SCHEMA or previous.get("season") != 2026 or not isinstance(previous.get("frozen_records"), list):
            raise ValueError("Invalid retained NFL quote-only snapshot")
        source_commit(previous.get("source_commit"))
        for record in previous["frozen_records"]:
            record = valid_record(record, now)
            key = (record["game_id"], record["provider_projection_id"])
            if key in retained:
                raise ValueError("Duplicate retained NFL quote identity")
            retained[key] = record
    identity_fields = ("game_id", "provider_game_id", "provider_start_time", "player", "team", "opponent", "stat", "target")
    for record in records:
        key = (record["game_id"], record["provider_projection_id"])
        old = retained.get(key)
        if old and any(old[k] != record[k] for k in identity_fields):
            raise ValueError("NFL provider quote identity changed")
        if old and old.get("provider_player_id") and record.get("provider_player_id") != old["provider_player_id"]:
            raise ValueError("NFL provider player identity changed")
        if old and old["captured_at"] == record["captured_at"] and old["line"] != record["line"]:
            raise ValueError("NFL quote conflicts at the same capture time")
        if not old or utc(old["captured_at"]) < utc(record["captured_at"]):
            retained[key] = record
    # Preserve the original proof when another private commit republishes the
    # same immutable observation. Publication time never refreshes quote age.
    records = [retained[(r["game_id"], r["provider_projection_id"])] for r in records]
    sort_key = lambda r: (r["provider_start_time"], r["game_id"], r["player"], r["stat"], r["provider_projection_id"])
    result = dict(schema=SCHEMA, season=2026, source=SOURCE,
                source_repository="damiensandoval77-lang/Nfl-Bot",
                source_path="docs/data/" + COVERAGE_FILENAME,
                source_commit=commit, captured_at=captured,
                coverage=dict(provider_standard_offers=coverage["provider_standard_offers"],
                              source_scope="all_observed_nfl_provider_standard_offers" if full_board else "supported_model_stat_names_only",
                              provider_board_complete=full_board,
                              modeled_standard_offers=len(modeled),
                              unmatched_provider_standard_offers=len(offers),
                              verified_quote_only_offers=len(records),
                              excluded_unmatched_offers=sum(excluded.values()),
                              excluded_reasons=excluded,
                              observed_standard_offers_accounted_for=len(modeled) + len(records)),
                records=sorted(records, key=sort_key),
                frozen_records=sorted(retained.values(), key=sort_key))
    if previous is not None and {k:v for k,v in result.items() if k != "source_commit"} == {k:v for k,v in previous.items() if k != "source_commit"}:
        return previous
    return result
