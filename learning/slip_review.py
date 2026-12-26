"""Five independent, deterministic reviews of a frozen *paper* comparison.

No network, provider calls, grading, selection, model promotion or wagering.
Missing evidence abstains; reviewers do not vote away each other's findings.
The existing Standard-only baseline remains independent and unchanged.
"""
from __future__ import annotations

from collections import Counter
import datetime as dt
import hashlib
import json
import math
import re

VERSION = "five_independent_reviews_shadow_v1"
NAMES = ("source_contract", "prospective_calibration", "availability_role",
         "dependency_payout", "skeptical_contradictions")
SOURCES = {"prizepicks", "prizepicks_partner"}


def _moment(value):
    try:
        value = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return value.astimezone(dt.timezone.utc) if value.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def _finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def _prob(x):
    return _finite(x) and 0 <= x <= 1


def _hash(x):
    return isinstance(x, str) and re.fullmatch(r"[a-f0-9]{64}", x) is not None


def _digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _dict(x):
    return x if isinstance(x, dict) else {}


def _list(x):
    return x if isinstance(x, list) else []


def _receipt(name, findings, detail=None):
    return dict(reviewer=name, status="pass" if not findings else "abstain",
                findings=sorted(findings, key=lambda x: (x["code"], x.get("leg_id", ""))),
                evidence=detail or {})


def _add(findings, code, leg=None):
    entry = dict(code=code)
    if leg is not None:
        entry["leg_id"] = leg.get("leg_id", "")
    if entry not in findings:
        findings.append(entry)


def _source(legs, cards, now):
    findings = []
    for leg, raw in zip(legs, cards):
        q = _dict(raw)
        if not q:
            _add(findings, "missing_or_ambiguous_exact_source_card", leg)
            continue
        exact = all(q.get(k) == leg.get(k) for k in
                    ("sport", "game", "team", "pid", "stat", "line", "side", "period", "quote_id", "source"))
        exact = exact and (q.get("fixture", q.get("game")) == leg.get("fixture")
                           and _moment(q.get("start")) == _moment(leg.get("start"))
                           and _moment(q.get("observed")) == _moment(leg.get("observed"))
                           and _moment(q.get("capture")) == _moment(leg.get("capture")))
        if not exact or q.get("is_standard") is not True or leg.get("bookmaker") != "prizepicks" or q.get("bookmaker") != "prizepicks" or leg.get("period") != "full_game":
            _add(findings, "not_identical_standard_contract", leg)
        if str(q.get("source", "")).casefold() not in SOURCES:
            _add(findings, "unrecognized_direct_quote_provenance", leg)
        start, observed, capture = (_moment(leg.get(k)) for k in ("start", "observed", "capture"))
        if not start or not observed or not capture or not observed <= capture <= now < start:
            _add(findings, "not_chronological_pregame_contract", leg)
        currentness = _dict(leg.get("line_currentness"))
        current_at = _moment(currentness.get("observed_at"))
        if (currentness.get("status") != "current" or not current_at or not observed
                or not observed <= current_at <= now or not start or current_at >= start
                or now-current_at >= dt.timedelta(minutes=30 if leg.get("sport") == "NBA" else 720)):
            _add(findings, "latest_exact_line_not_verified_fresh", leg)
        forecast_at = _moment(q.get("source_forecast_captured_at"))
        if (not _hash(q.get("source_forecast_reference")) or not forecast_at or not capture
                or not start or not forecast_at <= capture <= now < start):
            _add(findings, "missing_original_pregame_forecast_proof", leg)
    return _receipt(NAMES[0], findings)


def _calibration(legs, cards, calibrations, now):
    findings = []
    checked = set()
    for leg, raw in zip(legs, cards):
        q = _dict(raw)
        cohort = _dict(calibrations.get(leg.get("cohort")))
        checked.add(leg.get("cohort"))
        if not (leg.get("qualified") is True and leg.get("probability_kind") == "calibrated"
                and q.get("cohort") == leg.get("cohort") == q.get("probability_cohort")
                and q.get("probability_line") == leg.get("line")
                and q.get("probability_side") == leg.get("side")
                and q.get("probability_model") == leg.get("model")
                and _prob(leg.get("p")) and leg["p"] == q.get("calibrated")):
            _add(findings, "not_exact_qualified_calibrated_probability", leg)
        dates = [_moment(cohort.get(k)) for k in ("frozen_at", "plan_frozen_at", "evaluated_at")]
        sizes = all(type(cohort.get(k)) is int and cohort[k] >= limit for k, limit in
                    (("train", 200), ("train_games", 20), ("tested", 50), ("tested_games", 8)))
        if not (cohort.get("validated") is True and cohort.get("status") == "passed"
                and cohort.get("assessment_status") == "passed" and cohort.get("protocol") == "frozen_prospective_calibration_v1"
                and cohort.get("stability_guard_passed") is True
                and sizes and all(dates) and dates[0] <= dates[1] <= dates[2] <= now
                and _dict(cohort.get("training_evidence")).get("verified") is True
                and all(_hash(cohort.get(k)) for k in ("training_digest", "outcome_digest", "mapping_digest", "assessment_digest"))):
            _add(findings, "prospective_holdout_not_proven_at_review_time", leg)
    return _receipt(NAMES[1], findings, dict(cohorts_checked=len(checked)))


def _availability(legs, cards, now):
    findings = []
    for leg, raw in zip(legs, cards):
        q = _dict(raw)
        ctx = _dict(q.get("context"))
        # Existing minutes/route/carry projections describe opportunity, not a
        # source-confirmed current roster/injury/participation receipt.
        receipt = _dict(ctx.get("availability_receipt"))
        seen, start = _moment(receipt.get("observed_at")), _moment(leg.get("start"))
        if not (receipt.get("verified") is True and receipt.get("status") == "available"
                and isinstance(receipt.get("source"), str) and receipt["source"].strip()
                and _hash(receipt.get("source_reference"))
                and all(receipt.get(k) == leg.get(k) for k in ("sport", "team", "pid", "game"))
                and _moment(receipt.get("start")) == start and seen and start
                and seen <= now < start and now-seen <= dt.timedelta(hours=12)):
            _add(findings, "current_team_and_availability_receipt_missing", leg)
        flags = _list(ctx.get("flags"))
        reasons = _list(q.get("reasons"))
        if any(flag in flags or flag in reasons for flag in ("availability", "rotation")) or ctx.get("return_after_gap") is True:
            _add(findings, "injury_or_role_uncertainty", leg)
        if leg.get("sport") == "NBA":
            minutes = ctx.get("minutes")
            if not (_finite(minutes) and 0 < minutes <= 48 and ctx.get("lineup") in ("confirmed", "official")):
                _add(findings, "playing_time_or_lineup_not_confirmed", leg)
        elif leg.get("sport") == "NFL":
            opportunity = (ctx.get("expected_carries"), ctx.get("route_participation"), ctx.get("charted_targets"))
            if not any(_finite(x) and x > 0 for x in opportunity):
                _add(findings, "missing_position_opportunity_evidence", leg)
        else:
            _add(findings, "unsupported_league", leg)
    return _receipt(NAMES[2], findings)


def _dependency(slip, legs, now):
    findings = []
    n = len(legs)
    if (n < 2 or len({x.get("game") for x in legs}) != n
            or len({(x.get("sport"), x.get("fixture"), x.get("start")) for x in legs}) != n
            or len({x.get("pid") for x in legs}) != n or len({x.get("team") for x in legs}) != n
            or len({x.get("sport") for x in legs}) != 1):
        _add(findings, "shared_player_team_or_game_dependence")
    quote = _dict(slip.get("payout_quote"))
    ids = [x.get("leg_id") for x in legs]
    quote_ids = _list(quote.get("leg_ids"))
    observed = _moment(quote.get("observed_at"))
    captures = [_moment(x.get("capture")) for x in legs]
    starts = [_moment(x.get("start")) for x in legs]
    vector = slip.get("payout_vector")
    if not (n >= 2 and slip.get("payout_verified") is True and quote.get("verified") is True and quote.get("offered") is True
            and quote.get("format") == slip.get("format") and isinstance(quote.get("source"), str) and quote["source"]
            and isinstance(quote.get("id"), str) and quote["id"]
            and all(isinstance(uid, str) for uid in quote_ids + ids)
            and len(quote_ids) == n and sorted(quote_ids) == sorted(ids)
            and observed and all(captures) and all(starts) and max(captures) <= observed <= now < min(starts)
            and now-observed < dt.timedelta(minutes=30)
            and isinstance(vector, list) and vector == quote.get("payout_vector")
            and len(vector) == n+1 and all(_finite(x) and x >= 0 for x in vector)):
        _add(findings, "exact_current_offered_payout_missing")
        vector = None
    # Distribution-free lower bound for all legs winning (Fréchet/union bound).
    # Treat all other returns as zero. Illustrative marginal stress, conditional
    # on given probabilities being valid; NOT a guaranteed return or wager.
    lower = None
    if vector is not None and n > 0 and all(_prob(x.get("p")) and _prob(x.get("push_probability"))
                                              and x["p"] + x["push_probability"] <= 1 + 1e-9 for x in legs):
        lower = round(max(0.0, math.fsum(max(0.0, x["p"]-.02) for x in legs)-(n-1))*vector[-1]-1, 8)
    if lower is None or lower <= 0:
        _add(findings, "positive_value_not_robust_to_unknown_dependence")
    return _receipt(NAMES[3], findings, dict(stressed_all_win_gross_floor_minus_unit=lower,
        scope="conditional_sensitivity_only; no independence or confidence claim; DNP/reboot not forecast"))


def _skeptic(legs, cards, now):
    findings = []
    for leg, raw in zip(legs, cards):
        q = _dict(raw)
        reasons = _list(q.get("reasons"))
        if reasons or q.get("research_only") is True:
            _add(findings, "upstream_already_held_or_research_only", leg)
        models = _dict(q.get("models"))
        values = [v for v in models.values() if _finite(v)]
        line, side = leg.get("line"), leg.get("side")
        if not _finite(line) or side not in (-1, 1) or len(values) < 2:
            _add(findings, "insufficient_independent_projection_witnesses", leg)
        elif any((v-line)*side <= 0 for v in values):
            _add(findings, "model_direction_contradiction", leg)
        delta = _dict(q.get("movement")).get("delta")
        if _finite(delta) and side in (-1, 1) and delta*side > 0:
            _add(findings, "adverse_line_movement", leg)
        ctx = _dict(q.get("context"))
        low, high = ctx.get("script_low"), ctx.get("script_high")
        if _finite(low) and _finite(high) and _finite(line) and low <= line <= high:
            _add(findings, "game_script_crosses_line", leg)
        ref = _dict(leg.get("market_reference"))
        at = _moment(ref.get("observed_at"))
        if not (ref.get("status") == "matched" and ref.get("exact_line") is True and _prob(ref.get("probability"))
                and at and at <= now and now-at < dt.timedelta(minutes=30 if leg.get("sport") == "NBA" else 720)):
            _add(findings, "no_fresh_exact_line_independent_market_witness", leg)
        elif ref["probability"] < .5:
            _add(findings, "market_disagrees_with_model_direction", leg)
    return _receipt(NAMES[4], findings)


def review(slip, source_cards, model_report, now):
    """Each reviewer sees the same originally selected comparison, never finals."""
    legs = slip["legs"]
    cards = [source_cards.get(leg["leg_id"]) for leg in legs]
    calibrations = _dict(model_report.get("calibration"))
    reviews = [_source(legs, cards, now), _calibration(legs, cards, calibrations, now),
               _availability(legs, cards, now), _dependency(slip, legs, now), _skeptic(legs, cards, now)]
    passed = all(r["status"] == "pass" for r in reviews)
    return dict(version=VERSION, status="all_reviews_passed" if passed else "abstain",
        reviewed_at=now.isoformat(), research_only=True, modifies_baseline=False,
        format=slip["format"], sport=slip["sport"], strategy=slip["strategy"],
        leg_ids=[x["leg_id"] for x in legs], evidence_as_of=model_report.get("generated"),
        reviewers=reviews)


def summarize(current, records, now):
    """Compare only pregame-frozen receipts on identical post-launch records.

    Older records without a receipt are not retroactively marked pass/fail.
    All formats can overlap games: report descriptive paper outcomes only.
    """
    def summarize_rows(rows):
        reviewed = []
        for r in rows:
            receipt = _dict(r.get("five_review"))
            frozen = _moment(r.get("frozen_at"))
            start = [_moment(x.get("start")) for x in _list(r.get("legs")) if isinstance(x, dict)]
            if (receipt.get("version") != VERSION or receipt.get("research_only") is not True
                    or receipt.get("modifies_baseline") is not False or not frozen
                    or _moment(receipt.get("reviewed_at")) != frozen or not start or not all(start)
                    or not frozen <= now or frozen >= min(start)
                    or receipt.get("leg_ids") != [x.get("leg_id") for x in r["legs"]]
                    or receipt.get("status") not in ("all_reviews_passed", "abstain")
                    or [x.get("reviewer") for x in _list(receipt.get("reviewers")) if isinstance(x, dict)] != list(NAMES)):
                continue
            reviewed.append(r)
        def settled(data):
            outcomes = [_dict(x["settlement_history"][-1].get("result")) for x in data if _list(x.get("settlement_history"))]
            outcomes = [x for x in outcomes if x.get("status") == "settled" and _finite(x.get("net_return"))]
            units = math.fsum(x["net_return"] for x in outcomes)
            return dict(entries=len(data), settled=len(outcomes), pending=len(data)-len(outcomes),
                        paper_net_units=units, profit_rate=(sum(x["net_return"] > 0 for x in outcomes)/len(outcomes) if outcomes else None))
        accepted = [r for r in reviewed if r["five_review"]["status"] == "all_reviews_passed"]
        abstained = [r for r in reviewed if r["five_review"]["status"] == "abstain"]
        return dict(preexisting_or_unreviewed=len(rows)-len(reviewed), reviewed=len(reviewed),
                    accepted=len(accepted), abstained=len(abstained),
                    acceptance_fraction=len(accepted)/len(reviewed) if reviewed else None,
                    baseline_same_reviewed_cohort=settled(reviewed), all_pass_shadow_subset=settled(accepted),
                    abstained_shadow_subset=settled(abstained),
                    status="descriptive_only" if settled(reviewed)["settled"] else "awaiting_original_reviewed_settlements")
    return dict(version=VERSION, research_only=True, baseline_unchanged=True,
                current=current, current_count=len(current),
                current_all_pass=sum(x["status"] == "all_reviews_passed" for x in current),
                current_abstentions=sum(x["status"] == "abstain" for x in current),
                finding_counts=dict(Counter(f["code"] for r in current for v in r["reviewers"] for f in v["findings"])),
                prospective_by_sport={s:summarize_rows([r for r in records if r.get("sport")==s]) for s in ("NBA", "NFL")},
                note="Shadow review only; no pick or payout recommendation changes. Existing Goblin and Standard selection rules remain separate. Frozen pre-review comparisons are excluded from the new gate comparison; overlapping slips are not independent bets.")
