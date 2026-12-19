"""Publish independent game research and advance its immutable prospective ledger.

Only genuinely pregame forecasts can enter evidence. All score and market
performance uses the original capture, never a replay of the current model.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import datetime as dt
import json
from pathlib import Path

from . import evidence, feeds, markets, nba, nfl
from .common import SCHEMA, UTC, digest, read, save, simulate, stamp

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = "data/game_predictions/evidence.json"
REPORT_PATH = "docs/game_predictions.json"
ENGINES = {"NBA": nba, "NFL": nfl}
CAPTURE_HOURS = {"NBA": 24, "NFL": 72}
SCHEDULE_MAX_HOURS = {"NBA": 48, "NFL": 72}
HORIZON_DAYS = 7


def fixture_key(row):
    return markets.identity(row)


def latest_comparisons(forecast, quotes, now):
    """One unambiguous latest quote per market/book, with both prices preserved."""
    groups = defaultdict(list)
    for quote in quotes:
        if fixture_key(quote) != fixture_key(forecast):
            continue
        try:
            markets.validate_quote(quote, forecast, now)
        except (ValueError, KeyError, TypeError):
            continue
        groups[quote["market"], quote["book"]].append(quote)
    found = []
    for key, values in sorted(groups.items()):
        last = max(stamp(q["observed_at"]) for q in values)
        latest = [q for q in values if stamp(q["observed_at"]) == last]
        if len({digest([q.get("line"), q.get("sides"), q.get("draw_rule")]) for q in latest}) != 1:
            continue
        comparison = markets.compare(forecast, sorted(latest, key=digest)[0], now)
        comparison.pop("quote", None)
        found.append(comparison)
    return found


def _fresh_fixtures(root, observations, now):
    rows = []
    observed = observations.get("games", {})
    for scheduled in feeds.schedules(root, now):
        row = dict(scheduled)
        cached = observed.get(row["sport"] + ":" + row["game_id"], {})
        receipt = stamp(cached.get("observed_at"))
        if cached and receipt and receipt <= now and fixture_key(cached) == fixture_key(row):
            if receipt >= stamp(row["observed_at"]):
                row.update(cached)
        rows.append(row)
    return rows


def _finals(fixtures, observations, histories, now):
    finals = []
    # Keep different authoritative sources so a disagreement blocks settlement.
    for row in list(fixtures) + list(observations.get("games", {}).values()) + [x for values in histories.values() for x in values]:
        observed = stamp(row.get("observed_at"))
        if row.get("status") == "final" and observed and observed <= now:
            finals.append(deepcopy(row))
    return finals


def _public_forecast(forecast, comparisons, cohorts, kind="current"):
    result = {k: deepcopy(v) for k, v in forecast.items() if k != "distribution"}
    if isinstance(result.get("source"), dict):
        # The immutable ledger keeps every input receipt. The public card only
        # needs the combined history digest and latest observation.
        result["source"].pop("digests", None)
    result.update(forecast_kind=kind, comparisons=comparisons, calibrated=False, research_only=True)
    result["validation"] = {m: deepcopy(cohorts.get("|".join((forecast["sport"], m, forecast["model"])),
        {"status": "collecting_training", "validated": False, "promotion_authorized": False})) for m in markets.MARKETS}
    for comparison in comparisons:
        cohort = result["validation"][comparison["market"]]
        allowed = bool(cohort.get("promotion_authorized") and not result.get("availability_hold") and kind == "current")
        comparison.update(promotion_authorized=allowed, validation_status=cohort["status"],
                          status="validated_model" if allowed else "research_only", recommended=False)
    return result


def build(root=ROOT, now=None, *, refresh_feeds=False, draws=20_000):
    root = Path(root)
    fixed_clock = now is not None
    now = stamp(now) or dt.datetime.now(UTC)
    observations = feeds.refresh(root, now if fixed_clock else None) if refresh_feeds else read(root / feeds.PATH, {})
    if not fixed_clock:
        now = dt.datetime.now(UTC)
    if observations and observations.get("schema") != "DAMES_GAME_OBSERVATIONS_V1":
        raise ValueError("Unrecognized full-game observation schema")
    previous = read(root / STATE_PATH)
    histories = {sport: engine.history_from_sources(root, now) for sport, engine in ENGINES.items()}
    fixtures = _fresh_fixtures(root, observations, now)
    quotes = observations.get("quotes", [])
    forecasts, candidates, unavailable, errors = [], [], [], list(observations.get("errors", []))
    for game in fixtures:
        start = stamp(game["start"])
        if not now < start <= now + dt.timedelta(days=HORIZON_DAYS):
            continue
        base = {k: deepcopy(game.get(k)) for k in ("sport", "game_id", "start", "home", "away", "home_name", "away_name", "game_type")}
        base.update(captured_at=now.isoformat(), fixture_source=game.get("source"), fixture_observed_at=game.get("observed_at"),
                    calibrated=False, research_only=True)
        engine = ENGINES[game["sport"]]
        try:
            if game["sport"] == "NFL":
                game["season_type"] = game.get("game_type")
            context = engine.context_from_sources(root, game, now)
            forecast = engine.forecast(game, histories[game["sport"]], context, now=now)
            if forecast.get("status") != "ready":
                unavailable.append({**base, **forecast})
                continue
            simulation = simulate(game, forecast, draws)
            forecast = {**base, **forecast, **simulation}
            observed = stamp(game.get("observed_at"))
            fresh_fixture = observed and dt.timedelta(0) <= now - observed <= dt.timedelta(hours=SCHEDULE_MAX_HOURS[game["sport"]])
            if not fresh_fixture:
                forecast["availability_hold"] = True
                forecast.setdefault("hold_reasons", []).append("fixture_schedule_stale")
            forecast["input_digest"] = digest({"history": histories[game["sport"]], "context": context, "fixture": game})
            forecast["capture_window_hours"] = CAPTURE_HOURS[game["sport"]]
            forecasts.append(forecast)
            if not forecast.get("availability_hold") and start - now <= dt.timedelta(hours=CAPTURE_HOURS[game["sport"]]):
                candidates.append(forecast)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            message = type(error).__name__ + ": " + str(error)[:180]
            errors.append({"sport": game["sport"], "game_id": game["game_id"], "error": message})
            unavailable.append(dict(base, status="unavailable", reason=message))
    # In production the capture clock is completion, not the time before a
    # network request or an expensive model fit. A game that began during the
    # calculation cannot acquire a backdated first forecast.
    if not fixed_clock:
        now = dt.datetime.now(UTC)
        forecasts = [f for f in forecasts if stamp(f["start"]) > now]
        candidates = [f for f in candidates if stamp(f["start"]) > now]
        unavailable = [f for f in unavailable if stamp(f["start"]) > now]
        for forecast in forecasts:
            forecast["captured_at"] = now.isoformat()
    state, study = evidence.advance(previous, candidates, quotes, _finals(fixtures, observations, histories, now), now,
                                   active_models={sport: engine.MODEL for sport, engine in ENGINES.items()})
    cohorts = study["validation"]["cohorts"]
    study_rows = {row["id"]: row for row in study["current"] + study["results"]}
    originals = defaultdict(list)
    for uid, entry in state["entries"].items():
        if not entry.get("invalidated"):
            originals[fixture_key(entry["forecast"])].append((uid, entry["forecast"]))
    public = []
    for forecast in forecasts:
        comparisons = latest_comparisons(forecast, quotes, now)
        row = _public_forecast(forecast, comparisons, cohorts)
        row["evidence_eligible"] = not forecast.get("availability_hold") and stamp(forecast["start"]) - now <= dt.timedelta(hours=CAPTURE_HOURS[forecast["sport"]])
        matching = originals.get(fixture_key(forecast), [])
        if matching:
            uid, original = max(matching, key=lambda pair: (pair[1]["model"] == forecast["model"], stamp(pair[1]["captured_at"])))
            original_comparisons = list(deepcopy(study_rows.get(uid, {}).get("markets", {})).values())
            row["original_forecast"] = _public_forecast(original, original_comparisons, cohorts, "saved_pregame")
        public.append(row)
    # Started games only expose a forecast that actually existed before tipoff.
    saved = {}
    for uid, entry in state["entries"].items():
        original = entry["forecast"]
        start = stamp(original["start"])
        if now - dt.timedelta(days=7) <= start <= now:
            key = fixture_key(original)
            rank = (original["model"] == ENGINES[original["sport"]].MODEL, stamp(original["captured_at"]))
            if key in saved and rank <= saved[key][0]:
                continue
            result = study_rows.get(uid, {})
            row = _public_forecast(original, list(deepcopy(result.get("markets", {})).values()), cohorts, "saved_pregame")
            row.update(settlement_status=result.get("status", "pending_final"), actual=result.get("actual"), grades=result.get("grades", {}))
            saved[key] = rank, row
    public.extend(row for _, row in saved.values())
    for row in unavailable:
        row.update(forecast_kind="current", comparisons=[], evidence_eligible=False)
        public.append(row)
    public.sort(key=lambda g: (g["start"], g["sport"], g["game_id"]))
    coverage = {}
    for sport in ENGINES:
        rows = [r for r in public if r["sport"] == sport and r["forecast_kind"] == "current"]
        coverage[sport] = {"upcoming_games": len(rows), "ready": sum(r.get("status") == "ready" for r in rows),
            "held": sum(bool(r.get("availability_hold")) for r in rows),
            "priced_games": sum(any(c.get("paired_prices") for c in r["comparisons"]) for r in rows),
            "prior_final_games": len(histories[sport]),
            "market_comparisons": dict(Counter(c["market"] for r in rows for c in r["comparisons"]))}
    report = {"schema": SCHEMA, "generated_at": now.isoformat(), "games": public, "coverage": coverage,
              "evidence": study, "errors": errors, "research_only": True, "automatic_wagers": False,
              "collection": {"paid_requests": 0, "source": observations.get("source"),
                "generated_at": observations.get("generated"),
                "observed_at": max((r.get("at", "") for r in observations.get("requests", {}).values() if r.get("status") == "observed"), default=None),
                "request_count": observations.get("request_count", 0),
                "rejected": observations.get("rejected", [])},
              "policy": {"capture_window_hours": CAPTURE_HOURS, "forecast_horizon_days": HORIZON_DAYS,
                "original_forecasts_immutable": True, "markets_promoted_separately": True,
                "comparison": "Model scores are independent of sportsbook prices. Quotes must match the exact fixture and full-game settlement."}}
    # The publisher commits state and public report together.
    save(root / STATE_PATH, state)
    save(root / REPORT_PATH, report)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--refresh", action="store_true", help="Observe bounded free ESPN scoreboards before building")
    args = parser.parse_args()
    report = build(args.root, refresh_feeds=args.refresh)
    print(json.dumps({"generated_at": report["generated_at"], "coverage": report["coverage"],
        "evidence": report["evidence"]["counts"], "validated": report["evidence"]["validation"]["validated"], "errors": report["errors"]}))


if __name__ == "__main__":
    main()
