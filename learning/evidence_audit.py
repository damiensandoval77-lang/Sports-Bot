"""Reconcile frozen prediction evidence without changing forecasts or final labels.

Forecast records, first quoted decisions and calibration examples are different
populations.  This report explains those differences and identifies overdue
finals.  It has no grading, calibration or promotion authority.
"""

from collections import Counter, defaultdict
import csv
import math

from .feeds import DOCS, dt, read, stamp
from scripts.nfl_csv_storage import open_csv


SCHEMA = "DAMES_PREDICTION_EVIDENCE_AUDIT_V1"
OVERDUE_HOURS = 12
NBA_MARKETS = {"PTS": "Points", "REB": "Rebounds", "AST": "Assists", "PRA": "Pts+Rebs+Asts"}
STATE_FIELDS = ("upcoming", "settled", "excluded", "pending")
COUNT_FIELDS = ("records", *STATE_FIELDS, "overdue", "quoted_records", "quote_observations",
                "settled_with_quote", "settled_without_quote", "settled_with_probability",
                "settled_without_probability", "local_calibration_candidates",
                "source_probability_decisions")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _key(row):
    return (row["sport"], row.get("fixture", row["game"]), stamp(row["start"]),
            row["team"], str(row["pid"]), row["stat"])


def _example(uid, row, reason):
    return dict(record_id=uid, sport=row["sport"], game=row["game"],
                fixture=row.get("fixture"), start=row["start"], team=row["team"],
                player_id=str(row["pid"]), player=row.get("player"), market=row["stat"],
                reason=reason)


def source_statuses(nba_records=(), nfl_rows=(), nfl_games=None):
    """Index original source reasons; this index never supplies a final value.

    Exclusion reasons are admitted only with the same basic pregame, identity,
    final-source and verified-void evidence used by the label reader.  A repeated
    source observation does not multiply the reason count.  The caller's already
    verified final map remains authoritative.
    """
    sources = defaultdict(lambda: dict(statuses=set(), exclusion_reasons=set()))
    for row in nba_records:
        start, capture = stamp(row.get("start")), stamp(row.get("captured_at"))
        if not start or not capture or capture >= start or row.get("stat") not in NBA_MARKETS:
            continue
        key = ("NBA", row.get("game"), start, row.get("team"),
               str(row.get("player_id")), row["stat"])
        status = row.get("status")
        if status:
            sources[key]["statuses"].add(status)
        if row.get("final_source") and status in (
                "EXCLUDED_VERIFIED_DNP", "EXCLUDED_VERIFIED_NONPARTICIPANT"):
            sources[key]["exclusion_reasons"].add(status)

    nfl_games = nfl_games or {}
    for row in nfl_rows:
        game = nfl_games.get(row.get("game_id"), {})
        start, capture = stamp(game.get("kickoff_utc")), stamp(row.get("captured_at"))
        if (not start or not capture or capture >= start
                or {row.get("team"), row.get("opponent")} != {game.get("home"), game.get("away")}):
            continue
        key = ("NFL", row.get("game_id"), start, row.get("team"),
               str(row.get("player_id")), row.get("target"))
        status = row.get("grade_status")
        if status:
            sources[key]["statuses"].add(status)
        if (row.get("odds_type") == "standard" and game.get("status") == "final"
                and status in ("void_verified_inactive", "void_verified_no_offensive_snap")
                and row.get("result") == "Void" and not row.get("actual") and not row.get("won")):
            reason = {"void_verified_inactive": "NFL_VERIFIED_INACTIVE",
                      "void_verified_no_offensive_snap": "NFL_VERIFIED_NO_OFFENSIVE_SNAP"}[status]
            sources[key]["exclusion_reasons"].add(reason)
            # The label reader extends independently verified inactive scopes to
            # these three longest-play markets only.  Never extend to other stats.
            for market in ("Longest Rush", "Longest Reception", "Longest Completion"):
                sources[(*key[:-1], market)]["exclusion_reasons"].add(reason)

    return {key: {name: sorted(values) for name, values in value.items()}
            for key, value in sources.items()}


def capture_summary(report, now):
    """Keep retained lines and the partial latest returned provider scope separate."""
    checked = stamp(report.get("checked_at"))
    if not checked or checked > now:
        return dict(status="unavailable_for_learning_snapshot",
                    checked_at=report.get("checked_at"), markets={})
    active = report.get("active_standard_source", {})
    returned = active.get("partner_returned_scope", {})
    by_stat = returned.get("quote_only_or_supported_by_stat", {})
    collected = report.get("components", {}).get("player_market_capture", {})
    markets = {}
    for stat, provider_stat in NBA_MARKETS.items():
        entries = [game["markets"][stat] for game in collected.get("games", [])
                   if stat in game.get("markets", {})]
        markets["NBA " + stat] = dict(
            games_reported=len(entries),
            states=dict(Counter(row.get("state", "unknown") for row in entries)),
            retained_saved_lines=sum(row.get("lines", 0) for row in entries),
            latest_returned_provider_contracts=by_stat.get(provider_stat),
        )
    return dict(status="reported_snapshot", checked_at=checked.isoformat(),
                age_minutes=round((now - checked).total_seconds() / 60, 2),
                source_observed_at=active.get("observed_at"),
                provider_scope_checked_at=returned.get("checked_at"),
                provider_board_complete=returned.get("provider_board_complete") is True,
                returned_scope_complete=returned.get("returned_scope_complete") is True,
                scope="Retained saved lines and the latest returned provider contracts are separate populations",
                markets=markets)


def build(now, store, finals, *, sources=None, report_counts=None, coverage=None,
          validation_report=None, capture_report=None, sample_limit=12):
    """Build a bounded diagnostic report from original frozen rows and verified finals."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Evidence audit requires an aware clock")
    if not isinstance(sample_limit, int) or isinstance(sample_limit, bool) or sample_limit < 0:
        raise ValueError("Invalid audit example limit")
    sources, coverage = sources or {}, coverage or {}
    totals = Counter({name: 0 for name in COUNT_FIELDS})
    markets = defaultdict(lambda: Counter({name: 0 for name in COUNT_FIELDS}))
    games = defaultdict(lambda: defaultdict(set))
    cohorts = defaultdict(Counter)
    excluded_reasons, pending_reasons = Counter(), Counter()
    excluded_examples, pending_examples, overdue_examples, alerts = [], [], [], []
    exclusion_by_market = defaultdict(Counter)
    pending_by_market = defaultdict(Counter)
    canonical = set()
    duplicate_identities = 0
    oldest_pending = None
    for uid, entry in sorted(store.items()):
        first, quotes = entry["first"], entry.get("quotes", [])
        key = _key(first)
        if key[2] is None:
            raise ValueError("Frozen record has no valid start")
        market = first["sport"] + " " + first["stat"]
        group = markets[market]
        game = (first["game"], key[2])
        duplicate_identities += key in canonical
        canonical.add(key)
        group["records"] += 1
        group["quoted_records"] += bool(quotes)
        group["quote_observations"] += len(quotes)
        games[market]["all"].add(game)
        if key[2] > now:
            state = "upcoming"
        elif key not in finals or (finals[key] != "excluded" and not _number(finals[key])):
            state = "pending"
            invalid = key in finals
            source = sources.get(key, {})
            reason = ("invalid_verified_final_value" if invalid else
                      "source_final_not_accepted" if any(str(status).upper() == "GRADED"
                                                       for status in source.get("statuses", [])) else
                      "awaiting_verified_final")
            pending_reasons[reason] += 1
            pending_by_market[market][reason] += 1
            overdue = now - key[2] > dt.timedelta(hours=OVERDUE_HOURS)
            group["overdue"] += overdue
            oldest_pending = min(oldest_pending, key[2]) if oldest_pending else key[2]
            include_pending = len(pending_examples) < sample_limit
            include_overdue = overdue and len(overdue_examples) < sample_limit
            if include_pending or include_overdue:
                example = dict(_example(uid, first, reason), overdue=overdue,
                               hours_since_start=round((now - key[2]).total_seconds()/3600, 2),
                               source_statuses=source.get("statuses", []))
                if include_pending:
                    pending_examples.append(example)
                if include_overdue:
                    overdue_examples.append(example)
        elif finals[key] == "excluded":
            state = "excluded"
            reasons = sources.get(key, {}).get("exclusion_reasons", [])
            reason = (reasons[0] if len(reasons) == 1 else
                      "conflicting_source_exclusion_reasons" if reasons else "source_reason_unavailable")
            excluded_reasons[reason] += 1
            exclusion_by_market[market][reason] += 1
            if len(excluded_examples) < sample_limit:
                excluded_examples.append(_example(uid, first, reason))
        else:
            state = "settled"
            group["settled_with_quote"] += bool(quotes)
            group["settled_without_quote"] += not quotes
            if quotes:
                first_quote = quotes[0]
                has_probability = _number(first_quote.get("p")) and 0 <= first_quote["p"] <= 1
                group["settled_with_probability"] += has_probability
                group["settled_without_probability"] += not has_probability
                if has_probability:
                    cohort = str(first_quote.get("cohort", ""))
                    local = cohort.startswith("v1|")
                    group["local_calibration_candidates"] += local
                    group["source_probability_decisions"] += not local
                    cohorts[market][cohort] += 1
        group[state] += 1
        games[market][state].add(game)

    for market, group in markets.items():
        totals.update(group)
    reported = report_counts or {}
    differences = {}
    for report_name, audit_name in (("upcoming", "upcoming"), ("settled", "settled"),
                                    ("excluded", "excluded"), ("unresolved", "pending"),
                                    ("overdue", "overdue")):
        if report_counts is not None and reported.get(report_name, 0) != totals[audit_name]:
            differences[report_name] = dict(reported=reported.get(report_name, 0), audited=totals[audit_name])
    if differences:
        alerts.append(dict(code="report_count_mismatch", severity="error", details=differences,
                           action="Rebuild the report from the same frozen ledger and final snapshot"))
    if totals["overdue"]:
        alerts.append(dict(code="overdue_verified_finals", severity="error", count=totals["overdue"],
                           examples=overdue_examples,
                           action="Inspect exact player/game/market identity and the authoritative final publisher"))
    if pending_reasons["invalid_verified_final_value"]:
        alerts.append(dict(code="invalid_verified_final_value", severity="error",
                           count=pending_reasons["invalid_verified_final_value"],
                           action="Inspect the final evidence; never substitute a zero outcome"))
    if duplicate_identities:
        alerts.append(dict(code="duplicate_canonical_identity", severity="error", count=duplicate_identities,
                           action="Inspect duplicate frozen identities without rewriting original evidence"))
    unexplained = sum(excluded_reasons[reason] for reason in (
        "source_reason_unavailable", "conflicting_source_exclusion_reasons"))
    if unexplained:
        alerts.append(dict(code="exclusion_reason_needs_review", severity="warning", count=unexplained,
                           action="Resolve the matching source reason while preserving the verified exclusion"))
    reconciled = totals["records"] == sum(totals[name] for name in STATE_FIELDS)
    current_capture = capture_summary(capture_report or {}, now)
    cohort_reports = (validation_report or {}).get("cohorts", {})
    output_markets = {}
    for market, group in sorted(markets.items()):
        active = {key: dict(train=value.get("train", 0), train_games=value.get("train_games", 0),
                            holdout=value.get("holdout", 0), holdout_games=value.get("holdout_games", 0),
                            status=value.get("status"), requirements=value.get("requirements", {}))
                  for key, value in cohort_reports.items()
                  if value.get("active") is True and (key.startswith(market + "|")
                                                     or key.startswith("v1|" + market + "|"))}
        output_markets[market] = dict(
            group, distinct_games={name: len(values) for name, values in sorted(games[market].items())},
            first_probability_cohorts=dict(cohorts[market]), exclusion_reasons=dict(exclusion_by_market[market]),
            pending_reasons=dict(pending_by_market[market]),
            current_forecast_coverage=dict(coverage.get(market, {})),
            capture=current_capture["markets"].get(market), active_calibration=active)
    return dict(schema=SCHEMA, generated=now.isoformat(), status=(
        "action_required" if any(a["severity"] == "error" for a in alerts) else
        "review_required" if alerts else "reconciled"),
        counts=dict(totals), reconciliation=dict(state_counts_match_ledger=reconciled,
                                               published_counts_match=not differences,
                                               reported_counts=dict(reported), differences=differences),
        exclusions=dict(count=totals["excluded"], by_reason=dict(excluded_reasons),
                        unexplained=unexplained, examples=excluded_examples),
        pending=dict(count=totals["pending"], overdue=totals["overdue"],
                     overdue_after_hours=OVERDUE_HOURS, by_reason=dict(pending_reasons),
                     oldest_start=oldest_pending.isoformat() if oldest_pending else None,
                     examples=pending_examples), markets=output_markets, capture=current_capture,
        alerts=alerts, safeguards=dict(original_records_unchanged=True, finals_unchanged=True,
                                      calibration_authority=False, promotion_authority=False),
        interpretation="Settled forecasts, first quoted decisions and calibration examples are separate evidence pools")


def from_repository(now, store, finals, *, final_market_state=None, **kwargs):
    """Read existing local source receipts only; never call a provider or alter data."""
    from .nfl import NFLDIR
    games = {row["game_id"]: row for row in read(NFLDIR / "schedule_2026.json")["games"]}
    with open_csv(NFLDIR / "pp_graded_2026.csv") as stream:
        sources = source_statuses(read(DOCS / "ai_forecast_actual_ledger.json")["records"],
                                  csv.DictReader(stream), games)
    from .nfl_final_markets import final_no_play
    for key in final_no_play(final_market_state or {}, games, now):
        if finals.get(key) == "excluded":
            entry = sources.setdefault(key, {"statuses": [], "exclusion_reasons": []})
            if not entry["exclusion_reasons"]:
                entry["exclusion_reasons"] = ["VERIFIED_NO_QUALIFYING_PLAY"]
    from .nfl_reviewed_research_exclusions import reviewed_exclusions
    for key, reason in reviewed_exclusions(games, now).items():
        if finals.get(key) == "excluded":
            entry = sources.setdefault(key, {"statuses": [], "exclusion_reasons": []})
            if not entry["exclusion_reasons"]:
                entry["exclusion_reasons"] = [reason]
    return build(now, store, finals, sources=sources,
                 capture_report=read(DOCS / "production_readiness.json", {}), **kwargs)


def main():
    import argparse
    import json
    from . import nfl, pipeline
    from .feeds import CACHE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the complete bounded audit")
    parser.add_argument("--strict", action="store_true", help="Fail for reconciliation errors or overdue finals")
    args = parser.parse_args()
    report = read(DOCS / "model_learning.json")
    now = stamp(report["generated"])
    state = read(CACHE / "feeds.json")
    games = {row["game_id"]: row for row in read(nfl.NFLDIR / "schedule_2026.json")["games"]}
    history = nfl.history(state, games, now)
    finals, _, _, _ = pipeline.labels(games, (history or ({}, {}, {}))[0], now, final_market_state=state)
    audit = from_repository(now, pipeline.restore(now, CACHE / "frozen_v2"), finals,
                            report_counts=report["counts"], coverage=report["coverage"],
                            validation_report=report["prediction_validation"], final_market_state=state)
    shown = audit if args.json else {key: audit[key] for key in
                                    ("generated", "status", "counts", "reconciliation", "exclusions", "pending", "alerts")}
    print(json.dumps(shown, indent=2, sort_keys=True))
    if args.strict and any(alert["severity"] == "error" for alert in audit["alerts"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
