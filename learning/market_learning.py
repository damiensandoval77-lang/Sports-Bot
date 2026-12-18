"""Prospective market/model experiments; no requests, entries or hindsight fits.

The first exact matched observation is immutable. A cohort's blend is trained
once on already verified finals, then evaluated only on later frozen decisions.
Closing references are evaluation data and can never enter that decision.
"""

from __future__ import annotations

import copy
import datetime as dt
import math
import random
from collections import Counter, defaultdict
from statistics import median

from . import market_reference, market_structures, method_selection, slip_learning, slip_math
from .feeds import ET, stamp

SCHEMA = "DAMES_MARKET_INTELLIGENCE_V1"
LEDGER_SCHEMA = "DAMES_MARKET_LEARNING_V1"
VERSION = "prospective_market_blend_v1"
TRAIN_MIN = dict(samples=100, games=20, days=7)
HOLDOUT_MIN = dict(samples=200, games=30, days=14)
UNCERTAINTY_MIN = dict(samples=40, games=10, days=7)
BOOTSTRAPS = 500
REGULARIZATION = 0.01
CLOSE_WINDOW_SECONDS = 900
EVALUATION_TARGET = dict(samples=250, games=30, days=14)
EVALUATION_POLICY_VERSION = "chronological_game_sample_v1"
EVALUATION_PLAN_SCHEMA = "DAMES_MARKET_EVALUATION_PLAN_V1"
SPORTS = ("NBA", "NFL")


def _digest(value):
    return slip_learning.digest(value)


def _prob(value):
    return slip_learning.probability(value)


def _cohort(leg):
    parts = [str(leg.get(k) or "-") for k in (
        "sport", "stat", "cohort", "model_revision", "probability_revision", "probability_kind")]
    if leg.get("probability_kind") == "calibrated" and "calibration_proof" in leg:
        # Different calibration mappings are different predictors. A raw or
        # earlier mapping's comparison cannot authorize the current mapping.
        proof = leg.get("calibration_proof") or {}
        parts.insert(-1, "calibration:" + str(proof.get("mapping_digest") or "unverified"))
    return "|".join(parts)


def _event(leg):
    return (leg["sport"], leg.get("fixture") or leg["game"], leg["start"])


def _id(leg):
    # A later threshold/quote is not a new independent trial of this predictor.
    return _digest([_event(leg), leg["pid"], leg["stat"], _cohort(leg)])


def _selection(record):
    return {k: v for k, v in record.items()
            if k not in ("selection_digest", "settlement_history", "closing")}


def _evaluation_policy():
    """Registered when training finishes, before any eligible future forecast."""
    return dict(version=EVALUATION_POLICY_VERSION, selection_method="chronological_whole_games",
                targets=dict(EVALUATION_TARGET), minimum_settled=dict(HOLDOUT_MIN), final_grace_hours=24,
                case_scope="all_eligible_frozen_cases_in_selected_games_at_plan_freeze",
                outcome_independent=True, replace_excluded_cases=False, expand_after_selection=False)


def _future_records(model, records, asof):
    """Metadata-only eligibility: a result or score cannot affect sample entry."""
    trained = stamp(model["trained_at"])
    training = set(model["training_ids"])
    return [row for row in records if row.get("cohort") == model["cohort"]
            and row["id"] not in training and row.get("blend_version") == model["digest"]
            and stamp(row.get("frozen_at")) and stamp(row["leg"].get("start"))
            and trained <= stamp(row["frozen_at"]) <= asof
            and trained < stamp(row["leg"]["start"])
            and stamp(row["frozen_at"]) < stamp(row["leg"]["start"])]


def _sample_prefix(model, records, asof):
    """Take chronological whole games, never a favorable outcome-based subset.

    All forecast cases available in each game at the selection timestamp enter
    together. A later forecast, including another player in a selected game,
    cannot expand an already frozen evaluation sample.
    """
    games = defaultdict(list)
    for row in _future_records(model, records, asof):
        games[_event(row["leg"])].append(row)
    selected, clusters = [], []
    counts = dict(samples=0, games=0, days=0)
    targets = model["evaluation_policy"]["targets"]
    for event in sorted(games, key=lambda key: (stamp(key[2]), key[0], key[1])):
        rows = sorted(games[event], key=lambda row: row["id"])
        selected.extend(rows)
        clusters.append(dict(event=list(event), case_ids=[row["id"] for row in rows]))
        counts = _counts(selected)
        if all(counts[key] >= value for key, value in targets.items()):
            break
    reached = all(counts[key] >= value for key, value in targets.items())
    latest = max((stamp(row["leg"]["start"]) for row in selected), default=None)
    return dict(rows=selected, counts=counts, game_clusters=clusters, targets_reached=reached,
                latest_selected_start=latest)


def _draft_evaluation(model, records, now):
    """Create a plan only while its final selected game is still in the future."""
    now = stamp(now)
    sample = _sample_prefix(model, records, now)
    latest = sample["latest_selected_start"]
    if not sample["targets_reached"] or latest is None or now >= latest:
        return None
    policy = copy.deepcopy(model["evaluation_policy"])
    item = dict(schema=EVALUATION_PLAN_SCHEMA, cohort=model["cohort"], model_version=model["digest"],
                policy=policy, frozen_at=now.isoformat(), selected_counts=sample["counts"],
                selected_case_ids=[row["id"] for row in sample["rows"]],
                case_selection_digests={row["id"]: row["selection_digest"] for row in sample["rows"]},
                game_clusters=sample["game_clusters"], latest_selected_start=latest.isoformat(),
                final_deadline=(latest+dt.timedelta(hours=policy["final_grace_hours"])).isoformat(),
                outcome_independent=True, prospectively_frozen=True)
    item["digest"] = _digest(item)
    return item


def _freeze_evaluations(state, now):
    for cohort, model in sorted(state["models"].items()):
        if cohort not in state["evaluations"]:
            plan = _draft_evaluation(model, state["records"], now)
            if plan is not None:
                state["evaluations"][cohort] = plan


def _restore(ledger, now):
    if not ledger:
        return dict(schema=LEDGER_SCHEMA, version=VERSION, created_at=now.isoformat(),
                    records=[], models={}, evaluations={}, portfolios=[])
    result = copy.deepcopy(ledger)
    if (not isinstance(result, dict) or result.get("schema") != LEDGER_SCHEMA
            or result.get("version") != VERSION or not isinstance(result.get("records"), list)
            or not isinstance(result.get("models"), dict) or not isinstance(result.get("portfolios"), list)):
        raise ValueError("Incompatible market experiment ledger")
    # An empty/record-only pre-policy ledger can retain its evidence. A trained
    # calendar-era model must not acquire a sample policy after seeing outcomes.
    if "evaluations" not in result and not result["models"]:
        result["evaluations"] = {}
    if not isinstance(result.get("evaluations"), dict):
        raise ValueError("Missing preregistered market evaluation state")
    ids = set()
    for row in result["records"]:
        if (not isinstance(row, dict) or not isinstance(row.get("leg"), dict)
                or row.get("id") in ids or row.get("id") != _id(row["leg"])
                or row.get("selection_digest") != _digest(_selection(row))
                or not stamp(row.get("frozen_at")) or not stamp(row["leg"].get("start"))
                or not stamp(row["frozen_at"]) <= now
                or not stamp(row["frozen_at"]) < stamp(row["leg"]["start"])
                or not isinstance(row.get("settlement_history"), list)):
            raise ValueError("Invalid or mutated prospective market decision")
        ids.add(row["id"])
        prior_time = None
        for settlement in row["settlement_history"]:
            observed = stamp(settlement.get("observed_at"))
            evidence = {k: settlement.get(k) for k in ("outcome", "evidence")}
            if (not observed or not stamp(row["leg"]["start"]) <= observed <= now
                    or (prior_time is not None and observed < prior_time)
                    or settlement.get("digest") != _digest(evidence)):
                raise ValueError("Invalid prospective settlement evidence")
            prior_time = observed
        closing = row.get("closing")
        if closing and closing.get("evidence_digest") != _digest({k: v for k, v in closing.items() if k != "evidence_digest"}):
            raise ValueError("Mutated closing reference")
        if closing:
            processed = stamp(closing.get("first_processed_at"))
            start = stamp(row["leg"]["start"])
            books = closing.get("reference", {}).get("books", [])
            if (not processed or not start <= processed <= now or not books
                    or closing.get("exact_original_contract") is not True):
                raise ValueError("Closing reference is unavailable at this evaluation time")
            for book in books:
                seen, captured = stamp(book.get("observed_at")), stamp(book.get("captured_at"))
                if (not seen or not captured or not seen <= captured < start
                        or not 0 < (start-seen).total_seconds() <= CLOSE_WINDOW_SECONDS):
                    raise ValueError("Closing source was not captured in the pregame closing window")
    for cohort, model in result["models"].items():
        if (not isinstance(model, dict) or model.get("cohort") != cohort
                or model.get("digest") != _digest({k: v for k, v in model.items() if k != "digest"})
                or not stamp(model.get("trained_at")) or stamp(model["trained_at"]) > now
                or not _prob(model.get("model_weight"))
                or model.get("evaluation_policy") != _evaluation_policy()):
            raise ValueError("Invalid or mutated frozen market blend")
    for cohort, plan in result["evaluations"].items():
        frozen = stamp(plan.get("frozen_at")) if isinstance(plan, dict) else None
        model = result["models"].get(cohort)
        if (model is None or not frozen or not stamp(model["trained_at"]) <= frozen <= now
                or plan != _draft_evaluation(model, result["records"], frozen)):
            raise ValueError("Invalid, mutated or future preregistered evaluation plan")
    days, position_ids, portfolio_games = set(), set(), set()
    for entry in result["portfolios"]:
        if entry.get("digest") != _digest({k: v for k, v in entry.items() if k not in ("digest", "settlement_history")}):
            raise ValueError("Mutated paper allocation")
        frozen = stamp(entry.get("frozen_at"))
        positions, histories = entry.get("positions"), entry.get("settlement_history")
        if (not frozen or frozen > now or entry.get("day") != str(frozen.astimezone(ET).date())
                or entry["day"] in days or not isinstance(positions, list) or not positions
                or not isinstance(histories, list) or entry.get("execution_enabled") is not False
                or entry.get("paper_only") is not True or entry.get("budget_units") != 1):
            raise ValueError("Invalid paper portfolio identity or chronology")
        days.add(entry["day"])
        own_ids, games, players = set(), set(), set()
        for position in positions:
            legs = position.get("legs")
            if (not isinstance(position.get("id"), str) or not position["id"] or position["id"] in position_ids
                    or not isinstance(legs, list) or len(legs) < 2
                    or not slip_learning.number(position.get("units")) or not 0 < position["units"] <= .25
                    or not slip_learning.number(position.get("fixed_units_comparator")) or position["fixed_units_comparator"] <= 0
                    or any(not stamp(l.get("start")) or stamp(l["start"]) <= frozen for l in legs)):
                raise ValueError("Invalid or repeated paper portfolio position")
            next_games = {_event(leg) for leg in legs}
            next_players = {(leg["sport"], leg["pid"]) for leg in legs}
            if (len(next_games) != len(legs) or len(next_players) != len(legs)
                    or next_games & (games | portfolio_games) or next_players & players):
                raise ValueError("Paper portfolio has overlapping games or players")
            own_ids.add(position["id"])
            position_ids.add(position["id"])
            games |= next_games
            players |= next_players
        portfolio_games |= games
        total = math.fsum(p["units"] for p in positions)
        fixed = math.fsum(p["fixed_units_comparator"] for p in positions)
        if (total > 1 + 1e-9 or not math.isclose(total, fixed, abs_tol=1e-9)
                or not math.isclose(total, entry.get("allocated_units", -1), abs_tol=1e-9)
                or not math.isclose(1-total, entry.get("unallocated_units", -1), abs_tol=1e-9)):
            raise ValueError("Inconsistent shared paper budget")
        prior_time = frozen
        position_map = {p["id"]: p for p in positions}
        for history in histories:
            observed = stamp(history.get("observed_at"))
            outcomes = history.get("positions")
            if (not observed or not prior_time <= observed <= now or not isinstance(outcomes, list)
                    or len(outcomes) != len(own_ids) or {p.get("id") for p in outcomes} != own_ids
                    or history.get("digest") != _digest(outcomes)):
                raise ValueError("Invalid paper portfolio settlement evidence")
            for outcome in outcomes:
                if outcome.get("status") == "settled":
                    latest_start = max(stamp(l["start"]) for l in position_map[outcome["id"]]["legs"])
                    if (observed < latest_start or not slip_learning.number(outcome.get("net_return"))
                            or not slip_learning.number(outcome.get("gross_return"))
                            or not math.isclose(outcome["gross_return"]-1, outcome["net_return"], abs_tol=1e-9)):
                        raise ValueError("Invalid settled paper payoff")
            prior_time = observed
    return result


def _counts(rows):
    return dict(samples=len(rows), games=len({_event(x["leg"]) for x in rows}),
                days=len({stamp(x["leg"]["start"]).astimezone(ET).date() for x in rows}))


def _enough(rows, minimum):
    counts = _counts(rows)
    return all(counts[k] >= v for k, v in minimum.items())


def _outcome(record, now):
    valid = [x for x in record["settlement_history"]
             if stamp(x.get("observed_at")) and stamp(x["observed_at"]) <= now]
    if not valid or valid[-1].get("outcome") not in ("win", "loss", "tie"):
        return None
    return int(valid[-1]["outcome"] == "win")


def _settle(records, finals, now):
    for row in records:
        outcome, evidence = slip_learning._final(row["leg"], finals, now)
        if outcome == "pending":
            continue
        item = dict(outcome=outcome, evidence=evidence)
        digest = _digest(item)
        history = row["settlement_history"]
        if not history or history[-1]["digest"] != digest:
            history.append(dict(item, digest=digest, observed_at=now.isoformat(), revision=len(history) + 1))


def _rows(records, now):
    rows = []
    for record in records:
        y = _outcome(record, now)
        if y is not None:
            rows.append(dict(record, y=y))
    return rows


def _loss(p, y):
    p = max(1e-12, min(1 - 1e-12, p))
    return -(y * math.log(p) + (1 - y) * math.log1p(-p))


def _score(rows, field):
    values = [r for r in rows if _prob(r.get(field))]
    if not values:
        return dict(brier=None, log_loss=None, mean_probability=None, win_rate=None,
                    calibration_gap=None, samples=0)
    count = len(values)
    mean = math.fsum(r[field] for r in values) / count
    rate = math.fsum(r["y"] for r in values) / count
    return dict(brier=math.fsum((r[field] - r["y"]) ** 2 for r in values) / count,
                log_loss=math.fsum(_loss(r[field], r["y"]) for r in values) / count,
                mean_probability=mean, win_rate=rate, calibration_gap=rate - mean, samples=count)


def _reference_quality(rows):
    methods = ("proportional", "power", "shin")
    common = []
    books = defaultdict(list)
    for row in rows:
        values = {method: [] for method in methods}
        sources = row["entry_reference"].get("books", [])
        for book in sources:
            books[book["bookmaker"]].append(dict(row, book_probability=book["probability"]))
            for method in methods:
                value = book.get("methods", {}).get(method, {}).get("probability")
                if _prob(value):
                    values[method].append(value)
        # Score method choices on the same cases and the same book set. A
        # method that cannot normalize a receipt cannot silently get an easier pool.
        if sources and all(len(values[m]) == len(sources) for m in methods):
            common.append(dict(row, **{m+"_probability": median(values[m]) for m in methods}))
    return dict(methods={name: dict(_score(common, name+"_probability"), games=_counts(common)["games"])
                         for name in methods},
                methods_same_case_pool=True, method_samples=len(common),
                books={name: dict(_score(pool, "book_probability"), games=_counts(pool)["games"],
                                  market_on_same_cases=_score(pool, "market_probability"))
                       for name, pool in sorted(books.items())},
                automatic_method_or_book_selection=False,
                note="Methods share identical cases. Book histories may cover different cases and are not an overall book ranking; correlated books are not independent samples.")


def _block_interval(rows, value, salt="bias"):
    """Resample whole event dates, preserving within-game/within-date dependence.

    This describes uncertainty in an average historical statistic. It is not
    an individual player's probability interval or a guarantee about drift.
    """
    blocks = defaultdict(list)
    for row in rows:
        blocks[str(stamp(row["leg"]["start"]).astimezone(ET).date())].append(value(row))
    if len(blocks) < 2:
        return None
    keys = sorted(blocks)
    aggregates = [(math.fsum(blocks[k]), len(blocks[k])) for k in keys]
    seed = int(_digest([salt, [(r["id"], r["y"]) for r in sorted(rows, key=lambda r: r["id"]) ]])[:16], 16)
    rng = random.Random(seed)
    estimates = []
    for _ in range(BOOTSTRAPS):
        total, count = 0.0, 0
        for _ in keys:
            a, n = aggregates[rng.randrange(len(keys))]
            total += a
            count += n
        estimates.append(total / count)
    estimates.sort()
    return [estimates[int(0.025 * BOOTSTRAPS)], estimates[min(BOOTSTRAPS - 1, int(0.975 * BOOTSTRAPS))]]


def _train(state, rows, now):
    groups = defaultdict(list)
    for row in rows:
        groups[row["cohort"]].append(row)
    for cohort, pool in sorted(groups.items()):
        if cohort in state["models"] or not _enough(pool, TRAIN_MIN):
            continue
        # Fixed objective/grid/regularization: never select methods for today's
        # attractive edge or repeatedly refit against the held-out outcomes.
        def objective(weight):
            return (math.fsum(_loss((1 - weight) * r["market_probability"] + weight * r["model_probability"], r["y"])
                              for r in pool) / len(pool) + REGULARIZATION * weight ** 2)
        weight = min((k / 100 for k in range(101)), key=lambda w: (objective(w), w))
        model = dict(version=VERSION, cohort=cohort, trained_at=now.isoformat(),
                     evaluation_policy=_evaluation_policy(),
                     model_weight=weight, market_weight=1 - weight,
                     regularization=REGULARIZATION, objective="mean_log_loss_plus_0.01_weight_squared",
                     training_ids=sorted(r["id"] for r in pool), counts=_counts(pool),
                     latest_training_settlement=max(r["settlement_history"][-1]["observed_at"] for r in pool),
                     training_digest=_digest([(r["id"], r["selection_digest"], r["settlement_history"][-1]["digest"])
                                             for r in sorted(pool, key=lambda r: r["id"]) ]))
        model["method_selection"] = method_selection.register(model, pool)
        model["digest"] = _digest(model)
        state["models"][cohort] = model


def _experiment(model, rows, now, evaluation=None, records=None):
    matched = dict(model=_score(rows, "model_probability"), market=_score(rows, "market_probability"))
    policy = model["evaluation_policy"] if model else _evaluation_policy()
    sample_plan = dict(status="collecting_prospective_sample" if model else "awaiting_training",
                       selection_ready=False, plan_digest=None, selection_method=policy["selection_method"],
                       policy_version=policy["version"], targets=dict(policy["targets"]),
                       minimum_settled=dict(policy["minimum_settled"]),
                       progress=dict(samples=0, games=0, days=0), selected_counts=dict(samples=0, games=0, days=0),
                       selected_case_ids=[], frozen_at=None, latest_selected_start=None, final_deadline=None,
                       final_grace_complete=False, all_outcomes_verified=False, resolved_count=0,
                       pending_count=0, excluded_count=0, prospectively_frozen=False, outcome_independent=True,
                       reason="Future cases enter by chronological whole game, without using results or scores")
    if not model:
        return dict(status="collecting_training", metrics=dict(matched, blend=_score([], "blend_probability")),
                    train_samples=len(rows), train_games=_counts(rows)["games"], train_days=_counts(rows)["days"],
                    holdout_samples=0, holdout_games=0, holdout_days=0, blend_weight=None,
                    validated=False, automatically_promoted=False, improvement_intervals=None,
                    metrics_descriptive_only=True, sample_plan=sample_plan, evaluated_case_ids=[],
                    reason="Waiting for earlier exact-line pairs with verified finals before learning a blend",
                    minimum_training=TRAIN_MIN, minimum_holdout=HOLDOUT_MIN)
    records = rows if records is None else records
    future = _future_records(model, records, now)
    if evaluation is None:
        prefix = _sample_prefix(model, records, now)
        sample_plan["progress"] = prefix["counts"]
        if prefix["targets_reached"] and prefix["latest_selected_start"] <= now:
            sample_plan.update(status="selection_window_missed",
                reason="The target prefix was not frozen before its final game; it cannot be selected retrospectively or repaired by adding later games")
        sample_ids = {row["id"] for row in future}
    else:
        sample_ids = set(evaluation["selected_case_ids"])
        selected = [row for row in records if row["id"] in sample_ids]
        resolved, excluded = 0, 0
        for row in selected:
            history = [receipt for receipt in row["settlement_history"]
                       if stamp(receipt.get("observed_at")) and stamp(receipt["observed_at"]) <= now]
            outcome = history[-1].get("outcome") if history else None
            resolved += outcome in ("win", "loss", "tie", "dnp", "reboot")
            excluded += outcome in ("dnp", "reboot")
        sample_plan.update(status="frozen", selection_ready=True, plan_digest=evaluation["digest"],
            progress=dict(evaluation["selected_counts"]), selected_counts=dict(evaluation["selected_counts"]),
            selected_case_ids=list(evaluation["selected_case_ids"]), frozen_at=evaluation["frozen_at"],
            latest_selected_start=evaluation["latest_selected_start"], final_deadline=evaluation["final_deadline"],
            final_grace_complete=now >= stamp(evaluation["final_deadline"]),
            all_outcomes_verified=resolved == len(sample_ids) and len(selected) == len(sample_ids),
            resolved_count=resolved, pending_count=len(sample_ids)-resolved, excluded_count=excluded,
            prospectively_frozen=True,
            reason="Selected case IDs and whole-game clusters are immutable; DNP/reboot cases are excluded without replacement")
    holdout = [row for row in rows if row["id"] in sample_ids and _prob(row.get("blend_probability"))]
    scores = {name: _score(holdout, name + "_probability") for name in ("model", "market", "blend")}
    intervals = None
    complete = (sample_plan["selection_ready"] and sample_plan["all_outcomes_verified"]
                and sample_plan["final_grace_complete"])
    sufficient = complete and _enough(holdout, policy["minimum_settled"])
    passed = False
    if sufficient:
        intervals = {name: _block_interval(holdout, lambda r, n=name: (r["blend_probability"] - r["y"]) ** 2
                                           - (r[n + "_probability"] - r["y"]) ** 2, "blend_minus_" + name)
                     for name in ("model", "market")}
        passed = (all(v is not None and v[1] < 0 for v in intervals.values())
                  and all(scores["blend"]["log_loss"] < scores[name]["log_loss"] for name in ("model", "market"))
                  and abs(scores["blend"]["calibration_gap"]) <= 0.05)
    counts = _counts(holdout)
    status = ("prospective_improvement_observed" if passed else "no_proven_improvement" if sufficient
              else "insufficient_frozen_sample" if complete
              else sample_plan["status"] if not sample_plan["selection_ready"]
              else "awaiting_verified_outcomes" if not sample_plan["all_outcomes_verified"]
              else "awaiting_final_grace")
    return dict(status=status,
                metrics=scores, all_paired_metrics=matched, train_samples=model["counts"]["samples"],
                train_games=model["counts"]["games"], train_days=model["counts"]["days"],
                holdout_samples=counts["samples"], holdout_games=counts["games"], holdout_days=counts["days"],
                blend_weight=model["model_weight"], trained_at=model["trained_at"], model_version=model["digest"],
                sample_plan=sample_plan, metrics_descriptive_only=not sufficient,
                evaluated_case_ids=sorted(r["id"] for r in holdout),
                validated=passed, automatically_promoted=False, improvement_intervals=intervals,
                interval_method="95% date-block bootstrap of mean Brier difference; exploratory across cohorts",
                reason=("Frozen blend improved both baselines on its preregistered sample; production calibration remains a separate gate" if passed
                        else "No blend advantage demonstrated on the fixed sample; later games cannot replace or expand it" if sufficient
                        else "All selected outcomes are known but too few scored cases, games or dates remain; excluded cases will not be replaced" if complete
                        else sample_plan["reason"] if not sample_plan["selection_ready"]
                        else "The sample is frozen; all selected outcomes and the final 24-hour grace are required. Ongoing scores are descriptive"),
                minimum_training=TRAIN_MIN, minimum_holdout=HOLDOUT_MIN)


def _reference_floor(reference):
    values = [reference["probability"]]
    for book in reference.get("books", []):
        if _prob(book.get("probability")):
            values.append(book["probability"])
        for value in book.get("methods", {}).values():
            if _prob(value):
                values.append(value)
            elif isinstance(value, dict) and _prob(value.get("probability")):
                values.append(value["probability"])
    sensitivity = reference.get("sensitivity_range")
    if isinstance(sensitivity, list) and len(sensitivity) == 2 and all(_prob(x) for x in sensitivity):
        values.extend(sensitivity)
    return min(values), max(values)


def _valid_quotes(saved, now):
    if (not isinstance(saved, dict) or saved.get("schema") != market_reference.SCHEMA
            or not isinstance(saved.get("quotes"), list)):
        return False
    for name in ("generated", "generated_at"):
        if name in saved and (not stamp(saved[name]) or stamp(saved[name]) > now):
            return False
    return True


def _uncertainty(leg, reference, history, p, field, cache=None):
    band = min(9, int(p * 10))
    key = (_cohort(leg), field, band)
    cache = cache if cache is not None else {}
    if key not in cache:
        rows = [r for r in history if r["cohort"] == key[0] and _prob(r.get(field))
                and min(9, int(r[field] * 10)) == band]
        interval = (_block_interval(rows, lambda r: r["y"] - r[field], "bias_" + _cohort(leg) + field)
                    if _enough(rows, UNCERTAINTY_MIN) else None)
        cache[key] = (_counts(rows), interval)
    counts, interval = cache[key]
    base = dict(method="date_block_bootstrap_bias_plus_market_sensitivity", status="insufficient_history",
                probability_band=[band / 10, (band + 1) / 10], counts=counts,
                is_individual_confidence_interval=False, floor=None,
                reason="Not enough earlier settled games and dates in this probability band")
    if interval is None:
        return base
    reference_low, reference_high = _reference_floor(reference)
    market_sensitivity = reference["probability"] - reference_low
    floor = max(0.0, min(p, p + min(0.0, interval[0]) - market_sensitivity))
    return dict(base, status="historical_sensitivity", floor=floor, bias_interval=interval,
                market_sensitivity=market_sensitivity, market_range=[reference_low, reference_high],
                reason="Historical mean calibration error plus book/method sensitivity; not a confidence bound for this player")


def _closing(record, saved, now):
    start = stamp(record["leg"]["start"])
    if record.get("closing") or now < start or not _valid_quotes(saved, now):
        return
    # Re-use the same exact-contract matcher at a strict pre-start timestamp.
    # Only already-captured receipts qualify; late/in-play collection is rejected.
    cutoff = start - dt.timedelta(microseconds=1)
    card = dict(record["leg"], observed=cutoff.isoformat(), capture=cutoff.isoformat())
    quotes = saved.get("quotes", []) if isinstance(saved, dict) else []
    eligible = [q for q in quotes if isinstance(q, dict) and stamp(q.get("observed_at"))
                and stamp(q.get("captured_at")) and stamp(q["captured_at"]) < start
                and 0 < (start - stamp(q["observed_at"])).total_seconds() <= CLOSE_WINDOW_SECONDS]
    reference = market_reference.match(card, dict(schema=market_reference.SCHEMA, quotes=eligible), cutoff)
    if reference.get("status") != "matched":
        return
    if any(stamp(book["captured_at"]) >= start for book in reference["books"]):
        raise ValueError("In-play receipt cannot establish a closing price")
    # This price-based EV is for the saved sportsbook quote, not a PP slip.
    prices = [b.get("decimal_odds") for b in record["entry_reference"].get("books", [])
              if slip_learning.number(b.get("decimal_odds")) and b["decimal_odds"] > 1]
    push = median(b["push_probability"] for b in reference["books"])
    item = dict(status="captured_pregame_close", exact_original_contract=True, reference=reference,
                first_processed_at=now.isoformat(),
                max_seconds_before_start=max((start - stamp(b["observed_at"])).total_seconds() for b in reference["books"]),
                probability_shift=reference["probability"] - record["market_probability"],
                closing_reference_ev=reference["probability"] * max(prices) + push - 1 if prices else None,
                entry_decimal_odds=max(prices) if prices else None,
                ev_scope="best_saved_sportsbook_price_not_prizepicks_payout", is_profit_proof=False)
    item["evidence_digest"] = _digest(item)
    record["closing"] = item


def _candidates(now, model_report, saved):
    legs, rejects, count, matched = [], Counter(), Counter(), Counter()
    model_report = model_report if isinstance(model_report, dict) else {}
    generated = stamp(model_report.get("generated"))
    report_valid = (model_report.get("schema") == "DAMES_LEARNING_V1" and generated is not None
                    and generated <= now and now - generated < dt.timedelta(minutes=90))
    cards = model_report.get("cards", [])
    current_quotes = slip_learning.quote_currentness.index(model_report.get("quote_currentness"), now)
    for card in cards if isinstance(cards, list) else []:
        if not isinstance(card, dict) or card.get("sport") not in SPORTS:
            continue
        sport = card["sport"]
        count[sport] += 1
        if not report_valid:
            rejects[(sport, "stale_or_invalid_model_report")] += 1
            continue
        leg, audit = slip_learning._candidate(card, model_report, now, current_quotes)
        if leg is None:
            for reason in audit["reasons"]:
                rejects[(sport, reason)] += 1
            continue
        reference = market_reference.match(card, saved, now, current_quotes)
        leg["calibration_proof"] = method_selection.calibration_proof(model_report, leg["cohort"])
        leg["scoring_rules"] = card.get("scoring_rules")
        leg["model_context"] = {k: card.get("context", {}).get(k) for k in ("flags", "minutes", "lineup", "script_low", "script_high")}
        projections = [v for v in card["models"].values() if slip_learning.number(v)]
        leg["model_projection_range"] = [min(projections), max(projections)]
        leg["market_reference"] = reference
        if reference.get("status") == "matched":
            matched[sport] += 1
        else:
            rejects[(sport, reference.get("reason", "Reference unavailable"))] += 1
        legs.append(leg)
    # Select latest only before freezing, never let a duplicated card add trials.
    eligible, duplicates, conflicts = slip_learning._deduplicate(legs)
    matched = Counter(leg["sport"] for leg in eligible if leg["market_reference"].get("status") == "matched")
    return eligible, count, matched, rejects, duplicates, conflicts


def _versions(raw):
    yield dict(copy.deepcopy(raw), probability_kind="raw", p=raw["raw_probability"])
    p = raw.get("calibrated_probability")
    if _prob(p) and p + raw["push_probability"] <= 1 + 1e-9:
        yield dict(copy.deepcopy(raw), probability_kind="calibrated", p=p)


def _portfolio_plan(candidates, slip_report, now):
    """One shared daily paper budget. Reject overlap instead of pretending independence."""
    from .market_math import payout_growth
    lookup = {(r["leg_id"], r["probability_kind"]): r for r in candidates}
    eligible, reasons = [], Counter()
    generated = stamp(slip_report.get("generated")) if isinstance(slip_report, dict) else None
    current = (isinstance(slip_report, dict) and slip_report.get("schema") == "DAMES_SLIP_VALUE_V1"
               and generated is not None and generated <= now and now-generated < dt.timedelta(minutes=90))
    comparisons = slip_report.get("comparisons", []) if current else []
    for slip in comparisons if isinstance(comparisons, list) else []:
        if not isinstance(slip, dict):
            continue
        if not slip.get("payout_verified") or not slip.get("calibration_verified"):
            reasons["Verified payout and validated probabilities required"] += 1
            continue
        legs = slip.get("legs", [])
        if (not isinstance(legs, list) or not 2 <= len(legs) <= 6
                or not isinstance(slip.get("format"), str) or slip["format"] not in slip_math.BASE_PAYOUTS
                or any(not isinstance(l, dict) or l.get("probability_kind") != "calibrated" for l in legs)):
            reasons["Unsupported or uncalibrated comparison"] += 1
            continue
        try:
            exact = all(leg.get("leg_id") == _digest(slip_learning._identity(leg)) for leg in legs)
        except (KeyError, TypeError, ValueError, AttributeError):
            exact = False
        if not exact:
            reasons["Leg identity changed after the offered receipt"] += 1
            continue
        if (any(any(not isinstance(leg.get(key), str) or not leg[key] for key in ("sport", "game", "pid", "team"))
                or (leg.get("fixture") is not None and not isinstance(leg["fixture"], str)) for leg in legs)
                or len({(leg["sport"], leg["game"]) for leg in legs}) != len(legs)
                or len({_event(leg) for leg in legs}) != len(legs)
                or len({(leg["sport"], leg["pid"]) for leg in legs}) != len(legs)
                or len({leg["team"].strip().upper() for leg in legs}) < 2):
            reasons["Shared game/player or invalid team eligibility within entry"] += 1
            continue
        verified_offer = slip_learning._quote(slip.get("payout_quote"), legs, slip["format"], now)
        if verified_offer is None or any(stamp(leg.get("start")) is None or stamp(leg["start"]) <= now for leg in legs):
            reasons["Payout receipt or leg is no longer current"] += 1
            continue
        verified_quote, _, legs = verified_offer
        vector = verified_quote["payout_vector"]
        if any(leg["sport"] != slip.get("sport") for leg in legs):
            reasons["Sport identity mismatch"] += 1
            continue
        current = [lookup.get((leg["leg_id"], leg["probability_kind"])) for leg in legs]
        if not current or any(r is None or not _prob(r.get("robust_probability_floor")) for r in current):
            reasons["Measured uncertainty unavailable"] += 1
            continue
        if any(not r.get("qualified") for r in current):
            reasons["Upstream eligibility hold"] += 1
            continue
        adjusted = [dict(leg, p=r["robust_probability_floor"]) for leg, r in zip(legs, current)]
        result = slip_learning._evaluate(adjusted, slip["format"], vector, verified_quote.get("reverted_payouts"))
        if result.get("status") != "evaluated" or result["expected_net_return"] <= 0:
            reasons["No positive return after uncertainty"] += 1
            continue
        distribution = result["return_distribution"]
        # API contract: full payout distribution, not a binary all-hit shortcut.
        growth = payout_growth([x["probability"] for x in distribution], [x["gross_return"] for x in distribution],
                               fraction=0.25, cap=0.0025)
        fraction = growth.get("allocated_fraction", growth.get("proposed_paper_fraction", 0.0))
        units = 100 * fraction
        if units <= 0:
            continue
        eligible.append(dict(id=_digest([slip["format"], [r["id"] for r in current]]), sport=slip["sport"],
                             format=slip["format"], units=min(0.25, units),
                             conservative_expected_return=result["expected_net_return"],
                             payout_verified=True, validation_verified=True, candidate_ids=[r["id"] for r in current],
                             legs=copy.deepcopy(legs), start=min(leg["start"] for leg in legs),
                             quote_observed_at=verified_quote["observed_at"],
                             payout_vector=copy.deepcopy(vector),
                             reverted_payouts=copy.deepcopy(verified_quote.get("reverted_payouts")),
                             growth=growth, cross_game_independence_assumed=True))
    chosen, games, players, allocated = [], set(), set(), 0.0
    for row in sorted(eligible, key=lambda r: (-r["conservative_expected_return"], r["id"])):
        event_set = {_event(leg) for leg in row["legs"]}
        player_set = {(leg["sport"], leg["pid"]) for leg in row["legs"]}
        if event_set & games or player_set & players or allocated + row["units"] > 1 + 1e-9:
            reasons["Shared player/game or daily paper budget cap"] += 1
            continue
        chosen.append(row)
        games |= event_set
        players |= player_set
        allocated += row["units"]
    if chosen:
        # Equal allocation uses the identical selected cases and total exposure.
        for row in chosen:
            row["fixed_units_comparator"] = allocated / len(chosen)
    return dict(status="paper_allocated" if chosen else "pass", paper_only=True, execution_enabled=False,
                budget_units=1, budget_scope="shared_across_NBA_and_NFL_per_ET_day", paper_bankroll_units=100,
                allocated_units=allocated, unallocated_units=1 - allocated, positions=chosen,
                reason="Bounded quarter-Kelly versus equal allocation on the same cases and total paper exposure" if chosen
                       else "; ".join(sorted(reasons)) or "No qualified positive conservative-return entries",
                rejection_counts=dict(reasons), max_position_units=0.25, max_positions_per_player_or_game=1,
                refreshed_at=now.isoformat())


def _portfolio(state, proposed, finals, now):
    day = str(now.astimezone(ET).date())
    today = next((p for p in state["portfolios"] if p["day"] == day), None)
    used = {p["id"] for entry in state["portfolios"] for p in entry["positions"]}
    used_games = {_event(leg) for entry in state["portfolios"] for p in entry["positions"] for leg in p["legs"]}
    if today is None and proposed["positions"]:
        # Repeated future contracts cannot become another new-day stake.
        positions = [p for p in proposed["positions"] if p["id"] not in used
                     and not {_event(leg) for leg in p["legs"]} & used_games]
        if positions:
            allocated = math.fsum(p["units"] for p in positions)
            today = dict(proposed, day=day, positions=positions, allocated_units=allocated,
                         unallocated_units=1 - allocated, frozen_at=now.isoformat(), settlement_history=[])
            for p in today["positions"]:
                p["fixed_units_comparator"] = allocated / len(positions)
            today["digest"] = _digest({k: v for k, v in today.items() if k != "settlement_history"})
            state["portfolios"].append(today)
    for entry in state["portfolios"]:
        outcomes = []
        for position in entry["positions"]:
            states = [slip_learning._final(leg, finals, now)[0] for leg in position["legs"]]
            if "pending" in states:
                outcomes.append(dict(id=position["id"], status="pending"))
                continue
            # Preserve the offered payout in each frozen allocation, including reversions.
            result = slip_math.settle(states, position["format"], teams=[l["team"] for l in position["legs"]],
                                     payout_vector=position.get("payout_vector"), reverted_payouts=position.get("reverted_payouts"))
            outcomes.append(dict(id=position["id"], **result))
        digest = _digest(outcomes)
        if not entry["settlement_history"] or entry["settlement_history"][-1]["digest"] != digest:
            entry["settlement_history"].append(dict(observed_at=now.isoformat(), digest=digest, positions=outcomes))
    report = copy.deepcopy(today or dict(proposed, positions=[], allocated_units=0, unallocated_units=1,
                                        status="pass", reason="No new eligible allocation within the shared paper exposure limits"))
    if not proposed["positions"] and today is None:
        report["reason"] = proposed["reason"]
    report["history_days"] = len(state["portfolios"])
    fixed, growth, settled = 0.0, 0.0, 0
    for entry in state["portfolios"]:
        latest = {r["id"]: r for r in entry["settlement_history"][-1]["positions"]} if entry["settlement_history"] else {}
        for position in entry["positions"]:
            result = latest.get(position["id"], {})
            if result.get("status") == "settled":
                settled += 1
                fixed += position["fixed_units_comparator"] * result["net_return"]
                growth += position["units"] * result["net_return"]
    report["performance"] = dict(settled_positions=settled, fixed_net_units=fixed, growth_net_units=growth,
                                 comparable_total_exposure=True, is_bankroll_forecast=False)
    return report


def build(now, model_report, ledger=None, finals=None, market_quotes=None, slip_report=None):
    """Return immutable experiment state and a compact public report."""
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("An aware evaluation time is required")
    state, finals, saved = _restore(ledger, now), finals or {}, market_quotes or {}
    saved_valid = _valid_quotes(saved, now)
    saved = saved if saved_valid else {}
    _settle(state["records"], finals, now)
    past = _rows(state["records"], now)
    _train(state, past, now)
    grouped = defaultdict(list)
    for row in past:
        grouped[row["cohort"]].append(row)
    eligible, counts, matched, rejects, duplicates, conflicts = _candidates(now, model_report, saved)
    existing = {r["id"] for r in state["records"]}
    original = {r["id"]: r for r in state["records"]}
    current, uncertainty_cache = [], {}
    for raw in eligible:
        reference = raw["market_reference"]
        for leg in _versions(raw):
            cohort, uid = _cohort(leg), _id(leg)
            model = state["models"].get(cohort)
            p_market = reference.get("probability") if reference.get("status") == "matched" else None
            p_blend = ((1 - model["model_weight"]) * p_market + model["model_weight"] * leg["p"]
                       if model and _prob(p_market) else None)
            uncertainty = (_uncertainty(leg, reference, past, leg["p"], "model_probability", uncertainty_cache)
                           if _prob(p_market) else dict(status="reference_unavailable", floor=None,
                                                      reason="No exact fresh paired prices; uncertainty cannot be assessed"))
            low, high = _reference_floor(reference) if _prob(p_market) else (None, None)
            disagreement = leg["p"] - p_market if _prob(p_market) else None
            reason = (reference.get("reason") if not _prob(p_market) else
                      "Large model/market gap: review minutes, role, injuries and probability calibration" if abs(disagreement) >= 0.10 else
                      "Exact-line comparison recorded; forecasts remain under prospective evaluation")
            item = dict(id=uid, leg_id=leg["leg_id"], sport=leg["sport"], game=leg["game"], fixture=leg.get("fixture"),
                        start=leg["start"], observed=leg["observed"], reference_observed_at=reference.get("observed_at"),
                        line_currentness=leg.get("line_currentness"), quote_identity=leg.get("quote_identity"),
                        capture=leg["capture"], team=leg["team"],
                        pid=leg["pid"], player=leg["player"], stat=leg["stat"], line=leg["line"], side=leg["side"],
                        probability_kind=leg["probability_kind"], model_probability=leg["p"], market_probability=p_market,
                        blend_probability=p_blend, blend_validated=False, qualified=leg["qualified"],
                        disagreement=disagreement, robust_probability_floor=uncertainty["floor"], uncertainty=uncertainty,
                        status="reference_unavailable" if p_market is None else "review_disagreement" if abs(disagreement) >= .10 else "research",
                        reason=reason, reference_books=[r["bookmaker"] for r in reference.get("books", [])],
                        method_spread=high-low if low is not None else None, cohort=cohort,
                        model_context=leg["model_context"], model_projection_range=leg["model_projection_range"])
            first = original.get(uid)
            item["movement"] = dict(status="first_observation", probability_shift=None, line_change=None)
            if first and _prob(p_market):
                same_line = first["leg"]["line"] == leg["line"] and first["leg"]["side"] == leg["side"]
                item["movement"] = dict(status="same_contract" if same_line else "different_contract",
                                        probability_shift=p_market-first["market_probability"] if same_line else None,
                                        original_line=first["leg"]["line"], current_line=leg["line"],
                                        line_change=leg["line"]-first["leg"]["line"], original_side=first["leg"]["side"],
                                        first_observed_at=first["frozen_at"], cause_of_move="unknown")
            current.append(item)
            if not _prob(p_market) or uid in existing:
                continue
            record = dict(id=uid, cohort=cohort, sport=leg["sport"], frozen_at=now.isoformat(), leg=copy.deepcopy(leg),
                          entry_reference=copy.deepcopy(reference), model_probability=leg["p"], market_probability=p_market,
                          blend_probability=p_blend, blend_version=model["digest"] if model else None,
                          training_cutoff=model["trained_at"] if model else None,
                          settlement_history=[], closing=None)
            record["selection_digest"] = _digest(_selection(record))
            state["records"].append(record)
            existing.add(uid)
    for record in state["records"]:
        _closing(record, saved, now)
    state["records"].sort(key=lambda r: (r["frozen_at"], r["id"]))
    # Freeze the sample in the same pregame run that adds its last needed cases.
    # There is no fixed calendar deadline and no result-dependent sample growth.
    _freeze_evaluations(state, now)
    record_groups = defaultdict(list)
    for row in state["records"]:
        record_groups[row["cohort"]].append(row)
    cohort_keys = set(state["models"]) | set(record_groups) | {item["cohort"] for item in current}
    experiments = {cohort: _experiment(state["models"].get(cohort), grouped.get(cohort, []), now,
                                       state["evaluations"].get(cohort), record_groups.get(cohort, []))
                   for cohort in sorted(cohort_keys)}
    for item in current:
        item["blend_validated"] = experiments[item["cohort"]]["validated"]
    portfolio = _portfolio(state, _portfolio_plan(current, slip_report or {}, now), finals, now)
    structural = market_structures.diagnose(saved, eligible, now)
    sports = {}
    for sport in SPORTS:
        rows = [r for r in past if r["sport"] == sport and r["leg"]["probability_kind"] == "raw"]
        records = [r for r in state["records"] if r["sport"] == sport and r["leg"]["probability_kind"] == "raw"]
        cohorts = [dict(cohort=k, **v) for k, v in sorted(experiments.items()) if k.startswith(sport + "|")]
        raw_cohorts = [c for c in cohorts if c["cohort"].endswith("|raw")]
        train_ids = {uid for c in raw_cohorts for uid in
                     state["models"].get(c["cohort"], {}).get("training_ids", [r["id"] for r in grouped.get(c["cohort"], [])])}
        holdout_ids = {uid for c in raw_cohorts for uid in c.get("evaluated_case_ids", [])}
        holdout = [r for r in rows if r["id"] in holdout_ids]
        metrics_pool = holdout if holdout else rows
        metrics = {name: _score(metrics_pool, name + "_probability") for name in ("model", "market", "blend")}
        closes = [r["closing"] for r in records if r.get("closing")]
        evs = [c["closing_reference_ev"] for c in closes if c["closing_reference_ev"] is not None]
        positions = [p for p in portfolio["positions"] if p["sport"] == sport]
        sport_current = [c for c in current if c["sport"] == sport]
        sports[sport] = dict(
            coverage=dict(candidate_count=counts[sport], eligible=len([l for l in eligible if l["sport"] == sport]),
                          reference_matched=matched[sport], reference_unavailable=max(0, counts[sport]-matched[sport]),
                          paired_frozen=len(records), paired_settled=len(rows), games=_counts(rows)["games"], closing_available=len(closes)),
            experiment=dict(status="collecting_training" if not any(c["blend_weight"] is not None for c in raw_cohorts) else "prospective_evaluation",
                            metrics=metrics, metric_scope="identical_prospective_blend_cases" if holdout else "identical_model_market_cases",
                            metrics_descriptive_only=not raw_cohorts or any(c["metrics_descriptive_only"] for c in raw_cohorts),
                            train_samples=sum(c["train_samples"] for c in raw_cohorts),
                            train_games=len({_event(r["leg"]) for r in rows if r["id"] in train_ids}),
                            holdout_samples=len(holdout), holdout_games=_counts(holdout)["games"], holdout_days=_counts(holdout)["days"],
                            blend_weight=raw_cohorts[0]["blend_weight"] if len(raw_cohorts) == 1 else None,
                            validated=bool(raw_cohorts) and all(c["validated"] for c in raw_cohorts),
                            automatically_promoted=False, cohorts=cohorts,
                            reason="Scores use identical frozen decisions. Ongoing scores are descriptive; validation requires a preregistered whole-game sample, all selected outcomes and the final grace"),
            closing=dict(status="available" if closes else "awaiting_verified_closes", samples=len(closes),
                         games=len({_event(r["leg"]) for r in records if r.get("closing")}),
                         mean_probability_shift=math.fsum(c["probability_shift"] for c in closes)/len(closes) if closes else None,
                         mean_closing_reference_ev=math.fsum(evs)/len(evs) if evs else None,
                         comparable_contracts_only=True, maximum_seconds_before_start=CLOSE_WINDOW_SECONDS,
                         reason="Only receipts captured before start within 15 minutes, priced at the original threshold; sportsbook quote EV is not PP profit"),
            portfolio=dict(portfolio, positions=positions, allocated_units=math.fsum(p["units"] for p in positions),
                           shared_allocated_units=portfolio["allocated_units"],
                           allocated_elsewhere_units=portfolio["allocated_units"]-math.fsum(p["units"] for p in positions),
                           unallocated_units=portfolio["unallocated_units"]),
            diagnostics=dict(rejection_counts={r: n for (s, r), n in rejects.items() if s == sport},
                             large_disagreements=sum(c["disagreement"] is not None and abs(c["disagreement"]) >= .10 for c in sport_current),
                             reference_quality=_reference_quality(rows)),
            structures=structural["sports"][sport],
            candidates=sorted(sport_current, key=lambda c: (c["market_probability"] is None, -abs(c["disagreement"] or 0), c["id"])))
    quotes = saved.get("quotes", []) if isinstance(saved, dict) else []
    return state, dict(schema=SCHEMA, version=VERSION, generated=now.isoformat(), research_only=True, sports=sports,
                       source=dict(status="invalid_receipt_envelope" if market_quotes and not saved_valid else "receipts_available" if quotes else "awaiting_market_receipts", quote_count=len(quotes),
                                   generated=saved.get("generated", saved.get("generated_at")) if isinstance(saved, dict) else None,
                                   collection=saved.get("collection", saved.get("coverage", {})) if isinstance(saved, dict) else {}),
                       repeated_observations=duplicates, conflicts=len(conflicts), portfolio=portfolio,
                       structural_research=dict(schema=structural["schema"], status=structural["status"],
                                                limits=structural["limits"], assumptions=structural["assumptions"]),
                       safeguards=dict(original_forecasts_unchanged=True, no_backfill=True, execution_enabled=False,
                                       closing_used_for_entry=False, primary_devig="proportional", automatic_promotion=False))
