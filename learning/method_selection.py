"""Frozen per-cohort method selection; original probabilities stay immutable."""

from __future__ import annotations

import copy
import datetime as dt
import math
import random
from collections import Counter, defaultdict
from statistics import median

from . import slip_learning
from .feeds import ET, stamp

VERSION = "frozen_market_method_selection_v1"
STATE_SCHEMA = "DAMES_METHOD_SELECTION_STATE_V1"
REPORT_SCHEMA = "DAMES_METHOD_SELECTION_V1"
REGISTRATION_SCHEMA = "DAMES_METHOD_SELECTION_REGISTRATION_V1"
METHODS = ("model", "market", "blend")
MINIMUM_TRAINING = dict(samples=100, games=20, days=7)
MINIMUM_FUTURE = dict(samples=200, games=30, days=14)
BOOTSTRAPS = 2000


def _digest(value):
    return slip_learning.digest(value)


def _signed(value):
    value["digest"] = _digest({k: v for k, v in value.items() if k != "digest"})
    return value


def _valid_digest(value):
    return isinstance(value, dict) and value.get("digest") == _digest({k: v for k, v in value.items() if k != "digest"})


def _counts(rows):
    return dict(samples=len(rows),
                games=len({(r["leg"]["sport"], r["leg"].get("fixture") or r["leg"]["game"], r["leg"]["start"]) for r in rows}),
                days=len({stamp(r["leg"]["start"]).astimezone(ET).date() for r in rows}))


def _enough(counts, minimum):
    return all(type(counts.get(k)) is int and counts[k] >= v for k, v in minimum.items())


def _loss(p, y):
    p = max(1e-12, min(1-1e-12, p))
    return -math.log(p if y else 1-p)


def _scores(rows):
    result = {}
    for method in METHODS:
        values = [(r[method+"_probability"], r["y"]) for r in rows]
        result[method] = dict(samples=len(values),
            brier=math.fsum((p-y)**2 for p, y in values)/len(values) if values else None,
            log_loss=math.fsum(_loss(p, y) for p, y in values)/len(values) if values else None,
            calibration_gap=math.fsum(y-p for p, y in values)/len(values) if values else None)
    return result


def register(model, rows):
    """Register a training-selected challenger before the model is hashed.

    A legacy frozen model lacking this declaration cannot acquire selection
    authority retrospectively. Ties prefer the existing model.
    """
    weight = model["model_weight"]
    if not slip_learning.probability(weight) or not _enough(_counts(rows), MINIMUM_TRAINING):
        raise ValueError("Insufficient method-selection training evidence")
    training = [dict(row, blend_probability=(1-weight)*row["market_probability"]+weight*row["model_probability"])
                for row in rows]
    if any(r.get("cohort") != model["cohort"] or r.get("y") not in (0, 1)
           or any(not slip_learning.probability(r.get(m+"_probability")) for m in METHODS) for r in training):
        raise ValueError("Invalid method-selection training identity or probability")
    scores = _scores(training)
    selected = min(METHODS, key=lambda method: (scores[method]["log_loss"], METHODS.index(method)))
    if weight == 0 and selected == "blend":
        selected = "market"
    if weight == 1 and selected == "blend":
        selected = "model"
    comparators = [m for m in METHODS if m != selected]
    if weight in (0, 1):
        comparators = [m for m in comparators if m != "blend"]
    proofs = [r["leg"].get("calibration_proof") for r in training]
    proof = proofs[0] if proofs and proofs[0] and all(p == proofs[0] for p in proofs) else None
    return dict(schema=REGISTRATION_SCHEMA, version=VERSION, cohort=model["cohort"],
        registered_at=model["trained_at"], training_digest=model["training_digest"],
        selection_rule="minimum_training_log_loss_ties_model_market_blend", selected_method=selected,
        comparison_methods=comparators, calibration_proof=copy.deepcopy(proof), training_scores=scores,
        minimum_training=dict(MINIMUM_TRAINING), minimum_future=dict(MINIMUM_FUTURE),
        bootstrap_replicates=BOOTSTRAPS, family_upper_tail_probability=0.025,
        minimum_brier_improvement=0.001, maximum_absolute_calibration_gap=0.05,
        final_grace_hours=24, outcome_independent=True, reassess_failed_sample=False)


def calibration_proof(report, cohort):
    """A bare validated flag never authorizes a selected probability."""
    prospective = report.get("prediction_validation", {})
    trial = prospective.get("cohorts", {}).get(cohort, {})
    exposed = report.get("calibration", {}).get(cohort, {})
    required = ("trial_id", "mapping_digest", "assessment_digest", "training_digest", "plan_digest")
    if (report.get("schema") != "DAMES_LEARNING_V1"
            or prospective.get("schema") != "DAMES_PREDICTION_VALIDATION_V1"
            or prospective.get("generated") != report.get("generated")
            or prospective.get("protocol") != "frozen_prospective_calibration_v1"
            or trial.get("protocol") != prospective.get("protocol")
            or trial.get("active") is not True or trial.get("validated") is not True
            or trial.get("status") != "passed" or trial.get("assessment_status") != "passed"
            or trial.get("training_evidence", {}).get("verified") is not True
            or trial.get("pending") != 0
            or any(type(trial.get(k)) is not int or trial[k] < minimum for k, minimum in
                   (("tested", 50), ("tested_games", 8), ("train", 200), ("train_games", 20)))
            or exposed.get("validated") is not True or exposed.get("status") != "passed"
            or any(not isinstance(trial.get(k), str) or len(trial[k]) != 64
                   or any(c not in "0123456789abcdef" for c in trial[k]) or exposed.get(k) != trial[k] for k in required)):
        return None
    return dict(cohort=cohort, **{k: trial[k] for k in required})


def _restore(ledger, now):
    if ledger is None:
        return dict(schema=STATE_SCHEMA, version=VERSION, created_at=now.isoformat(),
                    updated_at=now.isoformat(), assessments={}, invalidations={}, authority={}, events=[])
    if (not _valid_digest(ledger) or ledger.get("schema") != STATE_SCHEMA or ledger.get("version") != VERSION
            or not stamp(ledger.get("created_at")) or not stamp(ledger.get("updated_at"))
            or not stamp(ledger["created_at"]) <= stamp(ledger["updated_at"]) <= now
            or any(not isinstance(ledger.get(k), dict) for k in ("assessments", "invalidations", "authority"))
            or not isinstance(ledger.get("events"), list)):
        raise ValueError("Invalid or future method-selection state")
    for key, value in ledger["assessments"].items():
        if (not _valid_digest(value) or value.get("model_version") != key
                or not stamp(value.get("evaluated_at")) or stamp(value["evaluated_at"]) > now):
            raise ValueError("Invalid saved method assessment")
    for event in ledger["events"]:
        if not _valid_digest(event) or not stamp(event.get("at")) or stamp(event["at"]) > now:
            raise ValueError("Invalid method-selection transition")
    return copy.deepcopy(ledger)


def _current_evidence(ids, by_id, finals, now):
    rows, missing, changed, receipts = [], [], [], []
    for uid in ids:
        record = by_id.get(uid)
        if record is None:
            missing.append(uid)
            continue
        outcome, evidence = slip_learning._final(record["leg"], finals, now)
        if outcome == "pending":
            missing.append(uid)
            continue
        digest = _digest(dict(outcome=outcome, evidence=evidence))
        history = record["settlement_history"]
        if not history or history[-1]["digest"] != digest:
            changed.append(uid)
            continue
        receipts.append((uid, record["selection_digest"], digest))
        if outcome in ("win", "loss", "tie"):
            rows.append(dict(record, y=int(outcome == "win")))
    return dict(rows=rows, missing=missing, changed=changed, digest=_digest(sorted(receipts)))


def _upper_difference(rows, candidate, baseline, declaration, seed):
    """One terminal date-block bootstrap with predeclared comparison correction."""
    blocks = defaultdict(list)
    for row in rows:
        day = str(stamp(row["leg"]["start"]).astimezone(ET).date())
        blocks[day].append((row[candidate+"_probability"]-row["y"])**2
                           -(row[baseline+"_probability"]-row["y"])**2)
    values = [blocks[day] for day in sorted(blocks)]
    rng = random.Random(_digest([VERSION, seed, candidate, baseline]))
    boot = []
    for _ in range(declaration["bootstrap_replicates"]):
        draw = [values[rng.randrange(len(values))] for _ in values]
        boot.append(math.fsum(math.fsum(v) for v in draw)/sum(len(v) for v in draw))
    boot.sort()
    tail = declaration["family_upper_tail_probability"]/max(1, len(declaration["comparison_methods"]))
    return boot[min(len(boot)-1, math.ceil((1-tail)*len(boot))-1)]


def _assessment(model, plan, proof, now):
    declaration = model["method_selection"]
    rows, selected = proof["rows"], declaration["selected_method"]
    counts, scores = _counts(rows), _scores(rows)
    sufficient = _enough(counts, declaration["minimum_future"])
    bounds, checks = {}, {}
    if sufficient and selected != "model":
        for baseline in declaration["comparison_methods"]:
            bounds[baseline] = _upper_difference(rows, selected, baseline, declaration, plan["digest"])
            checks[baseline] = (bounds[baseline] < -declaration["minimum_brier_improvement"]
                                and scores[selected]["log_loss"] < scores[baseline]["log_loss"])
    calibrated = sufficient and abs(scores[selected]["calibration_gap"]) <= declaration["maximum_absolute_calibration_gap"]
    passed = sufficient and selected != "model" and calibrated and bool(checks) and all(checks.values())
    status = ("passed" if passed else "insufficient_final_sample" if not sufficient
              else "incumbent_selected_in_training" if selected == "model" else "failed")
    return _signed(dict(version=VERSION, cohort=model["cohort"], model_version=model["digest"],
        declaration_digest=_digest(declaration), plan_digest=plan["digest"], outcome_digest=proof["digest"],
        evaluated_at=now.isoformat(), selected_method=selected, status=status, validated=passed,
        support=counts, scores=scores, difference_upper_bounds=bounds, comparison_passed=checks,
        calibration_passed=calibrated, selected_case_ids=list(plan["selected_case_ids"]),
        reason="Registered challenger passed its completed fixed future sample" if passed else
               "The fixed future sample cannot authorize a challenger; it will not expand or retry"))


def _authority(model, plan, records, finals, now, state):
    version, cohort = model["digest"], model["cohort"]
    declaration = model.get("method_selection")
    result = dict(cohort=cohort, model_version=version, selected_method="model", validated=False,
                  status="awaiting_registration", reason="Frozen model has no prospective method-selection registration",
                  assessment_digest=None, plan_digest=plan.get("digest") if plan else None,
                  research_only=not cohort.endswith("|calibrated"))
    if not declaration or declaration.get("version") != VERSION:
        return result
    result["registered_method"] = declaration.get("selected_method")
    by_id = {r["id"]: r for r in records}
    training = _current_evidence(model["training_ids"], by_id, finals, now)
    if training["changed"]:
        state["invalidations"].setdefault(version, dict(at=now.isoformat(), reason="Original training evidence changed"))
    if version in state["invalidations"]:
        result.update(status="invalidated", reason=state["invalidations"][version]["reason"])
        return result
    if training["missing"]:
        result.update(status="evidence_unavailable", reason="Original training outcomes are not currently authoritative",
                      missing_training=len(training["missing"]), changed_training=len(training["changed"]))
        return result
    if (training["digest"] != model["training_digest"] or _counts(training["rows"]) != model["counts"]
            or register(model, training["rows"]) != declaration):
        state["invalidations"].setdefault(version, dict(at=now.isoformat(), reason="Original training evidence changed"))
    if version in state["invalidations"]:
        result.update(status="invalidated", reason=state["invalidations"][version]["reason"])
        return result
    if not plan:
        result.update(status="collecting_future_sample", reason="Registered method is waiting for its frozen future sample")
        return result
    future = _current_evidence(plan["selected_case_ids"], by_id, finals, now)
    if future["changed"] and version in state["assessments"]:
        state["invalidations"].setdefault(version, dict(at=now.isoformat(), reason="Completed future assessment evidence changed"))
        result.update(status="invalidated", reason=state["invalidations"][version]["reason"])
        return result
    if future["missing"] or future["changed"]:
        result.update(status="evidence_unavailable", reason="Selected future outcomes are not currently authoritative",
                      missing_future=len(future["missing"]), changed_future=len(future["changed"]))
        return result
    prior = state["assessments"].get(version)
    if prior and (prior["plan_digest"] != plan["digest"] or prior["outcome_digest"] != future["digest"]
                  or prior["declaration_digest"] != _digest(declaration)):
        state["invalidations"].setdefault(version, dict(at=now.isoformat(), reason="Completed future assessment evidence changed"))
        result.update(status="invalidated", reason=state["invalidations"][version]["reason"])
        return result
    if now < stamp(plan["final_deadline"]):
        result.update(status="awaiting_final_grace", reason="All selected outcomes are required after the fixed final grace")
        return result
    if prior is None:
        prior = _assessment(model, plan, future, now)
        state["assessments"][version] = prior
    elif prior != _assessment(model, plan, future, stamp(prior["evaluated_at"])):
        # Digests detect accidental changes; replay verifies the actual result.
        # Recomputing the same fixed sample is not a new trial or new selection.
        raise ValueError("Saved method assessment does not reproduce its frozen evidence")
    result.update(status=prior["status"], validated=prior["validated"],
                  selected_method=prior["selected_method"] if prior["validated"] else "model",
                  assessment_digest=prior["digest"], reason=prior["reason"], support=prior["support"],
                  scores=prior["scores"], difference_upper_bounds=prior["difference_upper_bounds"],
                  calibration_proof=declaration.get("calibration_proof"))
    return result


def _binding_value(card, report):
    """Bind current advice to the exact original probability and input context."""
    keys = ("sport", "game", "fixture", "team", "pid", "stat", "line", "side", "start", "observed", "capture", "saved",
            "quote_id", "source", "source_model", "bookmaker", "period", "is_standard", "provider_start",
            "research_only", "scoring_rules", "cohort", "probability_cohort", "probability_side", "probability_line",
            "probability_model", "probability_revision", "revision", "chosen", "models", "p", "calibrated", "push_probability", "reasons", "context")
    return dict(card={k: card.get(k) for k in keys}, calibration=calibration_proof(report, card.get("cohort")))


def _binding(card, report):
    return _digest(_binding_value(card, report))


def _fresh_original(card, now):
    observed, captured, saved, start = (stamp(card.get(k)) for k in ("observed", "capture", "saved", "start"))
    return (all(x is not None for x in (observed, captured, saved, start))
            and observed <= captured <= saved <= now < start
            and now-saved < dt.timedelta(minutes=90)
            and now-observed < dt.timedelta(minutes=30 if card.get("sport") == "NBA" else 720))


def build(now, model_report, market_state, *, finals, market_quotes=None, ledger=None, enabled=True):
    """Return (persistable state, report), without changing any source card.

    Persist state under market_state['method_selection']; publish the report
    with market intelligence and attach it to model_report for consumers.
    `finals` must be the current authoritative final map, not stored grades.
    Disabling current selections preserves evidence progression and history.
    """
    from . import market_learning as market

    now = stamp(now)
    if now is None or not isinstance(finals, dict):
        raise ValueError("Aware evaluation time and current authoritative finals are required")
    if not isinstance(enabled, bool):
        raise ValueError("Method selection enabled must be boolean")
    market_state = market._restore(market_state, now)
    state = _restore(market_state.get("method_selection") if ledger is None else ledger, now)
    authorities = {}
    for cohort, model in sorted(market_state["models"].items()):
        authorities[cohort] = _authority(model, market_state["evaluations"].get(cohort),
                                        market_state["records"], finals, now, state)
    for cohort, current in authorities.items():
        before = state["authority"].get(cohort)
        signature = {k: current.get(k) for k in ("model_version", "selected_method", "status", "assessment_digest", "reason")}
        if before != signature:
            state["events"].append(_signed(dict(at=now.isoformat(), cohort=cohort,
                previous=copy.deepcopy(before), current=copy.deepcopy(signature))))
            state["authority"][cohort] = signature
    saved = market_quotes or {}
    if not market._valid_quotes(saved, now):
        saved = {}
    legs, _, _, rejected, _, _ = market._candidates(now, model_report, saved)
    cards = {}
    for q in model_report.get("cards", []):
        try:
            cards[_digest(slip_learning._identity(q))] = q
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    decisions = {}
    for leg in legs:
        card = cards.get(leg["leg_id"])
        if card is None:
            continue
        proof = calibration_proof(model_report, leg["cohort"])
        current = dict(leg, probability_kind="calibrated", p=leg["calibrated_probability"])
        cohort = market._cohort(current)
        authority = authorities.get(cohort, {})
        fresh_original = _fresh_original(card, now)
        qualified = leg["qualified"] and proof is not None and fresh_original
        method = "model" if qualified else "pass"
        probability = leg["calibrated_probability"] if qualified else None
        reasons = [] if qualified else list(leg["qualification_reasons"])
        if not proof:
            reasons.append("verified_prospective_calibration_required")
        if not fresh_original:
            reasons.append("original_model_evidence_missing_or_stale")
        promoted, fallback = False, False
        reference = leg["market_reference"]
        pushes = [book.get("push_probability") for book in reference.get("books", [])]
        market_push = median(pushes) if pushes and all(slip_learning.probability(p) for p in pushes) else None
        selected_push = leg["push_probability"] if qualified else None
        if not enabled:
            reasons.append("operator_baseline_only")
            fallback = qualified
        elif qualified and authority.get("validated") is True:
            model = market_state["models"][cohort]
            if authority.get("calibration_proof") != proof:
                reasons.append("comparison_calibration_mapping_mismatch")
                fallback = True
            elif reference.get("status") != "matched":
                reasons.append("current_exact_market_reference_unavailable")
                fallback = True
            else:
                chosen = authority["selected_method"]
                candidate = (reference["probability"] if chosen == "market" else
                             model["model_weight"]*probability+(1-model["model_weight"])*reference["probability"])
                candidate_push = (market_push if chosen == "market" else
                                  model["model_weight"]*leg["push_probability"]+(1-model["model_weight"])*market_push
                                  if market_push is not None else None)
                if (slip_learning.probability(candidate) and candidate >= .56
                        and slip_learning.probability(candidate_push) and candidate+candidate_push <= 1+1e-9):
                    method, probability, promoted = chosen, candidate, True
                    selected_push = candidate_push
                else:
                    reasons.append("selected_probability_below_existing_eligibility_gate")
                    fallback = True
        elif qualified:
            fallback = True
            reasons.append(authority.get("status", "awaiting_exact_cohort_future_evidence"))
        decision = dict(schema="DAMES_METHOD_DECISION_V1", version=VERSION, generated=now.isoformat(),
            leg_id=leg["leg_id"], contract=slip_learning._identity(card), binding_digest=_binding(card, model_report),
            input=_binding_value(card, model_report),
            cohort=cohort, model_version=authority.get("model_version"), assessment_digest=authority.get("assessment_digest"),
            plan_digest=authority.get("plan_digest"), selected_method=method, selected_probability=probability,
            incumbent_probability=leg["calibrated_probability"], promoted=promoted, fallback=fallback,
            market_probability=reference.get("probability"),
            market_push_probability=market_push, selected_push_probability=selected_push,
            blend_weight=market_state["models"].get(cohort, {}).get("model_weight"),
            eligible=qualified, calibration_proof=proof, reference_observed_at=reference.get("observed_at"),
            reference_quote_ids=sorted(book["quote_id"] for book in reference.get("books", [])),
            reasons=sorted(set(reasons)))
        if method == "pass" and not qualified:
            # PASS is an audit receipt, never a probability-selection proof.
            # Keep identity and reasons without duplicating the source card.
            for key in ("input", "calibration_proof", "selected_probability", "incumbent_probability",
                        "market_probability", "market_push_probability", "selected_push_probability",
                        "blend_weight", "reference_observed_at", "reference_quote_ids"):
                decision.pop(key)
        decisions[leg["leg_id"]] = _signed(decision)
    state["updated_at"] = now.isoformat()
    _signed(state)
    rejection_counts = Counter()
    for (_, reason), count in rejected.items():
        rejection_counts[reason] += count
    return state, dict(schema=REPORT_SCHEMA, version=VERSION, generated=now.isoformat(),
        enabled=enabled, override_reason=None if enabled else "operator_baseline_only",
        cohorts=authorities, decisions=decisions,
        summary=dict(registered_cohorts=sum("method_selection" in x for x in market_state["models"].values()),
                     validated_cohorts=sum(x.get("validated") is True for x in authorities.values()),
                     production_authorized_cohorts=sum(enabled and x.get("validated") is True and x.get("research_only") is False
                         and x.get("calibration_proof") is not None
                         and x["calibration_proof"] == calibration_proof(model_report, x["calibration_proof"]["cohort"])
                         for x in authorities.values()),
                     promoted_decisions=sum(x["promoted"] for x in decisions.values()),
                     selected_methods=dict(Counter(x["selected_method"] for x in decisions.values())),
                     blocked_inputs=dict(rejection_counts)),
        safeguards=dict(original_probabilities_unchanged=True, current_authoritative_finals_required=True,
                        calibrated_cohort_only=True, training_selected_challenger=True,
                        frozen_future_sample_required=True, failed_trials_not_retried=True,
                        execution_enabled=False))


def decision_for_card(card, model_report, now, selection_report=None):
    """Return an exact current eligible selection for an existing card consumer.

    Does not call _candidate, so Slip can call it after its own eligibility
    checks without recursion. None means preserve the original probability
    and all original pass gates.
    """
    now = stamp(now)
    report = selection_report if selection_report is not None else model_report.get("method_selection", {})
    generated = stamp(report.get("generated")) if isinstance(report, dict) else None
    if (now is None or generated is None or not generated <= now < generated+dt.timedelta(minutes=90)
            or report.get("generated") != model_report.get("generated")
            or report.get("schema") != REPORT_SCHEMA or report.get("version") != VERSION):
        return None
    try:
        contract = slip_learning._identity(card)
        decision = report.get("decisions", {}).get(_digest(contract))
        proof = calibration_proof(model_report, card.get("cohort"))
        if (not _valid_digest(decision) or decision.get("generated") != report["generated"]
                or not _fresh_original(card, now)
                or decision.get("contract") != contract or decision.get("binding_digest") != _binding(card, model_report)
                or decision.get("input") != _binding_value(card, model_report)
                or decision.get("eligible") is not True or proof is None or decision.get("calibration_proof") != proof
                or decision.get("selected_method") not in METHODS
                or not slip_learning.probability(decision.get("selected_probability"))
                or not slip_learning.probability(decision.get("selected_push_probability"))
                or decision["selected_probability"]+decision["selected_push_probability"] > 1+1e-9
                or decision["selected_probability"] < .56 or now >= stamp(card["start"])):
            return None
        quotes = slip_learning.quote_currentness.index(model_report.get("quote_currentness"), now)
        current = slip_learning.quote_currentness.observation(card, now, quotes)
        observed = slip_learning.quote_currentness.observed_at(card, now, quotes)
        if (current["status"] == "saved_only" or not observed
                or now-observed >= dt.timedelta(minutes=30 if card["sport"] == "NBA" else 720)):
            return None
        if decision["selected_method"] != "model":
            authority = report.get("cohorts", {}).get(decision["cohort"], {})
            seen = stamp(decision.get("reference_observed_at"))
            if (report.get("enabled") is not True
                    or authority.get("validated") is not True or authority.get("status") != "passed"
                    or authority.get("research_only") is not False or authority.get("calibration_proof") != proof
                    or decision.get("promoted") is not True
                    or authority.get("selected_method") != decision["selected_method"]
                    or any(authority.get(k) != decision.get(k) for k in ("model_version", "assessment_digest", "plan_digest"))
                    or not seen or not seen <= now < seen+dt.timedelta(minutes=30 if card["sport"] == "NBA" else 720)):
                return None
            if (not slip_learning.probability(decision.get("market_probability"))
                    or not slip_learning.probability(decision.get("market_push_probability"))):
                return None
            if decision["selected_method"] == "market":
                expected = decision["market_probability"]
                expected_push = decision["market_push_probability"]
            else:
                weight = decision.get("blend_weight")
                if not slip_learning.probability(weight):
                    return None
                expected = weight*card["calibrated"]+(1-weight)*decision["market_probability"]
                original_push = card.get("push_probability")
                if original_push is None and card.get("stat") in slip_learning.INTEGER_STATS and not float(card["line"]).is_integer():
                    original_push = 0.0
                if not slip_learning.probability(original_push):
                    return None
                expected_push = weight*original_push+(1-weight)*decision["market_push_probability"]
            if decision["selected_probability"] != expected or decision["selected_push_probability"] != expected_push:
                return None
        else:
            original_push = card.get("push_probability")
            if original_push is None and card.get("stat") in slip_learning.INTEGER_STATS and not float(card["line"]).is_integer():
                original_push = 0.0
            if (decision["selected_probability"] != card.get("calibrated") or decision.get("promoted") is not False
                    or decision["selected_push_probability"] != original_push):
                return None
        return copy.deepcopy(decision)
    except (KeyError, TypeError, ValueError):
        return None
