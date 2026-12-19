"""Immutable full-game forecasts, source-line grades and fixed future trials.

This ledger is independent of the player-prop calibration system. Historic
replays cannot enter it: a forecast must first be recorded before its game.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import timedelta
import math
import random
from statistics import mean

from . import markets

SCHEMA = "DAMES_GAME_EVIDENCE_V1"
REPORT_SCHEMA = "DAMES_GAME_EVIDENCE_REPORT_V1"
POLICY = dict(protocol="fixed_game_market_future_v1", train_games=200, train_dates=20,
              future_games=60, future_scoreable_games=50, future_dates=10,
              max_per_date=6, embargo_hours=12, final_grace_hours=24,
              deadline_days=90, min_brier_improvement=.001, max_calibration_gap=.08,
              familywise_alpha=.05, market_hypotheses=6, bootstrap_draws=5000)


def _uid(forecast):
    return markets.digest([*markets.identity(forecast), forecast["model"]])


def _cohort(forecast, market):
    return "|".join((forecast["sport"], market, forecast["model"]))


def _case_id(entry_id, market):
    return entry_id + ":" + market


def _final_signature(final):
    return markets.digest([*markets.identity(final), final.get("status"),
                           final.get("home_score"), final.get("away_score"),
                           final.get("void_verified") if final.get("status") == "void" else None])


def _valid_final(final, now):
    if not isinstance(final, dict) or not markets.valid_identity(final):
        return False
    start, observed = markets.moment(final.get("start")), markets.moment(final.get("observed_at"))
    if not observed or not start < observed <= now or not final.get("source"):
        return False
    complete = markets.moment(final.get("completed_at"))
    if final.get("completed_at") is not None and (not complete or not start < complete <= observed):
        return False
    if final.get("status") == "void":
        return final.get("void_verified") is True and bool(final.get("reason"))
    if final.get("status") != "final":
        return False
    scores = [final.get("home_score"), final.get("away_score")]
    if not all(isinstance(s, int) and not isinstance(s, bool) and 0 <= s <= (300 if final["sport"] == "NBA" else 150) for s in scores):
        return False
    return final["sport"] != "NBA" or scores[0] != scores[1]


def _final_index(finals, now):
    found, conflict = {}, set()
    for final in finals:
        if not _valid_final(final, now):
            continue
        key = (final["sport"], str(final["game_id"]))
        old = found.get(key)
        if old and _final_signature(old) != _final_signature(final):
            conflict.add(key)
        elif not old or markets.moment(final["observed_at"]) > markets.moment(old["observed_at"]):
            found[key] = final
    return found, conflict


def _validate_state(state, policy, now):
    if state.get("schema") != SCHEMA or state.get("policy") != policy:
        raise ValueError("game evidence schema or immutable policy changed")
    if markets.moment(state.get("updated_at")) and markets.moment(state["updated_at"]) > now:
        raise ValueError("game evidence cannot move backward in time")
    for key, entry in state.get("entries", {}).items():
        forecast = entry["forecast"]
        markets.validate_forecast(forecast, entry["recorded_at"])
        if key != _uid(forecast) or entry.get("forecast_digest") != markets.digest(forecast):
            raise ValueError("saved forecast integrity failure")
        original_final = entry.get("final_original")
        if original_final is not None and (not _valid_final(original_final, now) or
                _final_signature(original_final) != entry.get("final_original_signature")):
            raise ValueError("saved original final integrity failure")
        for market, bundle in entry.get("markets", {}).items():
            if market not in markets.MARKETS:
                raise ValueError("unsupported saved market")
            for name in ("first", "paired"):
                case = bundle.get(name)
                if not case:
                    continue
                expected = markets.compare(forecast, case["quote"], bundle[name + "_recorded_at"])
                if case != expected or case["market"] != market:
                    raise ValueError("saved market comparison integrity failure")
                if name == "paired" and not case["paired_prices"]:
                    raise ValueError("saved paired evidence has no complete source prices")
    for cohort, trial in state.get("trials", {}).items():
        training, selected = trial["training"], trial["selected"]
        if (len(training) != len(set(training)) or len(selected) != len(set(selected)) or set(training) & set(selected)
                or len(selected) > policy["future_games"] or
                (trial["selection_complete"] and len(selected) != policy["future_games"])):
            raise ValueError("saved study selection integrity failure")
        if set(trial.get("enrolled_at", {})) != set(selected):
            raise ValueError("saved study enrollment receipt missing")
        counts = Counter()
        for case_id in training + selected:
            uid, market = case_id.rsplit(":", 1)
            entry = state["entries"].get(uid)
            if not entry or market not in entry["markets"] or "paired" not in entry["markets"][market] or _cohort(entry["forecast"], market) != cohort:
                raise ValueError("saved study case identity failure")
            if case_id in selected:
                start = markets.moment(entry["forecast"]["start"])
                captured, paired = markets.moment(entry["recorded_at"]), markets.moment(entry["markets"][market]["paired_recorded_at"])
                registered, enrolled = markets.moment(trial["registered_at"]), markets.moment(trial["enrolled_at"][case_id])
                if (not enrolled or not registered <= captured <= enrolled < start or not registered <= paired <= enrolled
                        or start < markets.moment(trial["embargo_until"]) or start > markets.moment(trial["deadline"])):
                    raise ValueError("saved study pregame enrollment timing failure")
                counts[start.date().isoformat()] += 1
        if counts and max(counts.values()) > policy["max_per_date"]:
            raise ValueError("saved study date cap exceeded")


def _capture(state, forecasts, quotes, now, rejected):
    current = set()
    # Resolve same-time conflicting inputs before freezing any of them. Refresh
    # ordering therefore cannot select a convenient version of an ambiguity.
    candidates, conflicts = {}, set()
    for forecast in forecasts:
        if isinstance(forecast, dict) and forecast.get("availability_hold") is True:
            rejected["forecast availability hold; diagnostic only"] += 1
            continue
        try:
            markets.validate_forecast(forecast, now)
        except (ValueError, TypeError, KeyError) as error:
            rejected[str(error)] += 1
            continue
        uid = _uid(forecast)
        old = candidates.get(uid)
        if old and markets.moment(old["captured_at"]) == markets.moment(forecast["captured_at"]) and old != forecast:
            conflicts.add(uid)
        elif not old or markets.moment(forecast["captured_at"]) < markets.moment(old["captured_at"]):
            candidates[uid] = forecast
    for uid, forecast in sorted(candidates.items()):
        if uid in conflicts:
            rejected["conflicting same-time forecast"] += 1
            continue
        current.add(_cohort(forecast, "moneyline").rsplit("|", 2)[0] + "|" + forecast["model"])
        if uid not in state["entries"]:
            existing = [value for value in state["entries"].values() if
                        (value["forecast"]["sport"], str(value["forecast"]["game_id"]), value["forecast"]["model"]) ==
                        (forecast["sport"], str(forecast["game_id"]), forecast["model"])]
            if existing:
                for value in existing:
                    value["invalidated"] = True
                    value["identity_conflict"] = "Pregame fixture identity changed after original capture."
                rejected["changed fixture identity after freeze"] += 1
                continue
            state["entries"][uid] = dict(forecast=deepcopy(forecast), forecast_digest=markets.digest(forecast),
                                         recorded_at=now.isoformat(), markets={}, final_original=None,
                                         final_original_signature=None, first_final_seen_at=None, invalidated=False)
    grouped_quotes = defaultdict(list)
    for quote in quotes:
        if isinstance(quote, dict):
            grouped_quotes[markets.identity(quote)].append(quote)
    for uid, entry in state["entries"].items():
        forecast = entry["forecast"]
        if now >= markets.moment(forecast["start"]):
            continue
        offered = defaultdict(list)
        for quote in grouped_quotes.get(markets.identity(forecast), []):
            try:
                case = markets.compare(forecast, quote, now)
            except (ValueError, TypeError, KeyError) as error:
                rejected[str(error)] += 1
                continue
            offered[quote["market"]].append((quote, case))
        for market, options in sorted(offered.items()):
            # First observation, then lexicographic bookmaker, fixed before the
            # outcome. Multiple source rows from one bookmaker must agree.
            options.sort(key=lambda x: (markets.moment(x[0]["captured_at"]), x[0]["book"], markets.digest(x[0])))
            signatures = defaultdict(set)
            for quote, case in options:
                key = (quote["book"], markets.iso(quote["observed_at"]))
                signatures[key].add(markets.digest([quote.get("line"), quote.get("sides"), quote.get("draw_rule")]))
            options = [(q, c) for q, c in options if len(signatures[q["book"], markets.iso(q["observed_at"])]) == 1]
            if not options:
                rejected["ambiguous same-time source prices"] += 1
                continue
            bundle = entry["markets"].setdefault(market, {})
            if "first" not in bundle:
                bundle.update(first=deepcopy(options[0][1]), first_recorded_at=now.isoformat())
            if "paired" not in bundle:
                paired = next((case for _, case in options if case["paired_prices"]), None)
                if paired:
                    bundle.update(paired=deepcopy(paired), paired_recorded_at=now.isoformat())
            for name in ("first", "paired"):
                case = bundle.get(name)
                if not case:
                    continue
                for quote, _ in options:
                    if (quote["book"] == case["book"] and markets.moment(quote["observed_at"]) == markets.moment(case["observed_at"]) and
                            [quote.get("line"), quote.get("sides"), quote.get("draw_rule")] !=
                            [case["quote"].get("line"), case["quote"].get("sides"), case["quote"].get("draw_rule")]):
                        entry["invalidated"] = True
                        entry["quote_conflict"] = "A saved source timestamp subsequently carried conflicting prices."
                        continue
                    if quote["book"] != case["book"] or markets.moment(quote["observed_at"]) < markets.moment(case["observed_at"]):
                        continue
                    old = bundle.get(name + "_last_quote")
                    if not old or markets.moment(quote["observed_at"]) > markets.moment(old["observed_at"]):
                        bundle[name + "_last_quote"] = deepcopy(quote)
    return current


def _settle(state, finals, now):
    index, conflicts = _final_index(finals, now)
    settlements = {}
    for uid, entry in state["entries"].items():
        forecast = entry["forecast"]
        key = (forecast["sport"], str(forecast["game_id"]))
        start = markets.moment(forecast["start"])
        final = index.get(key)
        status = "upcoming" if start > now else "pending_final"
        reason = None
        if key in conflicts:
            status, reason = "conflicting_final", "Verified score sources disagree."
            final = None
        elif final and markets.identity(final) != markets.identity(forecast):
            status, reason = "fixture_changed", "Final fixture identity or kickoff differs from frozen forecast."
            final = None
        elif final:
            signature = _final_signature(final)
            if entry["final_original"] is None:
                entry.update(final_original=deepcopy(final), final_original_signature=signature,
                             first_final_seen_at=now.isoformat())
            elif signature != entry["final_original_signature"]:
                entry["invalidated"] = True
                entry.setdefault("corrections", {})[signature] = dict(observed_at=now.isoformat(), final=deepcopy(final))
            status = "void" if final["status"] == "void" else "corrected" if entry["invalidated"] else "settled"
        elif entry["final_original"] is not None and reason is None:
            status, reason = "final_unavailable", "Previously settled result lacks current authoritative evidence."
        grades = {}
        if final and final["status"] == "final":
            for market, bundle in entry["markets"].items():
                grades[market] = {name: markets.grade(bundle[name], final) for name in ("first", "paired") if name in bundle}
        settlements[uid] = dict(status=status, reason=reason, final=deepcopy(final), grades=grades,
                                overdue=status == "pending_final" and (now - start).total_seconds() > 12 * 3600)
    return settlements


def _cases(state, settlements):
    cases = {}
    for uid, entry in state["entries"].items():
        forecast, settlement = entry["forecast"], settlements[uid]
        for market, bundle in entry["markets"].items():
            if "paired" not in bundle:
                continue
            comparison = bundle["paired"]
            grade = settlement["grades"].get(market, {}).get("paired")
            cases[_case_id(uid, market)] = dict(id=_case_id(uid, market), entry=uid, cohort=_cohort(forecast, market),
                date=markets.moment(forecast["start"]).date().isoformat(), start=forecast["start"],
                recorded_at=entry["recorded_at"], paired_recorded_at=bundle["paired_recorded_at"],
                comparison=comparison, grade=grade, status=settlement["status"], invalidated=entry["invalidated"],
                first_final_seen_at=entry["first_final_seen_at"], final_signature=_final_signature(settlement["final"]) if settlement["final"] else None)
    return cases


def _score(case):
    if case["status"] != "settled" or not case["grade"] or case["grade"]["outcome"] == "push":
        return None
    outcome = case["comparison"]["outcomes"][case["comparison"]["selected_side"]]
    probability, baseline = outcome["conditional_win_probability"], outcome["market_no_vig_probability"]
    if not markets.finite(probability) or not markets.finite(baseline):
        return None
    y = int(case["grade"]["outcome"] == "win")
    p, q = max(1e-6, min(1 - 1e-6, probability)), max(1e-6, min(1 - 1e-6, baseline))
    return dict(date=case["date"], p=probability, baseline=baseline, win=y,
                brier=(probability - y) ** 2, baseline_brier=(baseline - y) ** 2,
                log_loss=-(y * math.log(p) + (1 - y) * math.log(1 - p)),
                baseline_log_loss=-(y * math.log(q) + (1 - y) * math.log(1 - q)))


def _assessment(selected, policy, seed):
    scored = [value for case in selected if (value := _score(case)) is not None]
    dates = {row["date"] for row in scored}
    if len(scored) < policy["future_scoreable_games"] or len(dates) < policy["future_dates"]:
        return dict(passed=False, reason="fixed sample lacks sufficient scoreable games or dates", games=len(scored), dates=len(dates))
    groups = defaultdict(list)
    for row in scored:
        groups[row["date"]].append(row["baseline_brier"] - row["brier"])
    blocks = [groups[key] for key in sorted(groups)]
    rng = random.Random(seed)
    bootstrap = []
    for _ in range(policy["bootstrap_draws"]):
        chosen = [blocks[rng.randrange(len(blocks))] for _ in blocks]
        bootstrap.append(sum(sum(values) for values in chosen) / sum(len(values) for values in chosen))
    bootstrap.sort()
    alpha = policy["familywise_alpha"] / policy["market_hypotheses"]
    lower = bootstrap[max(0, int(len(bootstrap) * alpha) - 1)]
    brier, baseline_brier = mean(row["brier"] for row in scored), mean(row["baseline_brier"] for row in scored)
    loss, baseline_loss = mean(row["log_loss"] for row in scored), mean(row["baseline_log_loss"] for row in scored)
    gap = abs(mean(row["p"] for row in scored) - mean(row["win"] for row in scored))
    checks = dict(brier_improves=baseline_brier - brier > policy["min_brier_improvement"],
                  date_block_lower_bound=lower > policy["min_brier_improvement"],
                  log_loss_not_worse=loss <= baseline_loss, calibration_gap=gap <= policy["max_calibration_gap"])
    return dict(passed=all(checks.values()), reason="passed fixed future-game study" if all(checks.values()) else "failed fixed future-game study",
                games=len(scored), dates=len(dates), checks=checks, model_brier=round(brier, 8), market_brier=round(baseline_brier, 8),
                brier_improvement=round(baseline_brier - brier, 8), improvement_lower_bound=round(lower, 8),
                model_log_loss=round(loss, 8), market_log_loss=round(baseline_loss, 8), calibration_gap=round(gap, 8),
                uncertainty_method="fixed-seed UTC-date block bootstrap; six-market multiplicity adjustment",
                adjusted_one_sided_alpha=alpha)


def _evidence_proof(cases):
    return markets.digest([dict(id=case["id"], forecast=case["comparison"]["forecast_digest"],
                                quote=case["comparison"]["quote_digest"], final=case["final_signature"])
                           for case in sorted(cases, key=lambda value: value["id"])])


def _advance_trials(state, cases, active, now, policy):
    by_cohort = defaultdict(list)
    for case in cases.values():
        by_cohort[case["cohort"]].append(case)
    for sport_model in active:
        sport, model = sport_model.split("|", 1)
        for market in markets.MARKETS:
            by_cohort.setdefault("|".join((sport, market, model)), [])
    public = {}
    for key in sorted(set(by_cohort) | set(state["trials"])):
        sport, market, model = key.split("|", 2)
        eligible = sorted(by_cohort.get(key, []), key=lambda value: (markets.moment(value["start"]), value["id"]))
        training = [case for case in eligible if _score(case) is not None and not case["invalidated"]]
        trial = state["trials"].get(key)
        if trial is None and len(training) >= policy["train_games"] and len({case["date"] for case in training}) >= policy["train_dates"]:
            trial = dict(status="collecting_future", registered_at=now.isoformat(),
                         embargo_until=(now + timedelta(hours=policy["embargo_hours"])).isoformat(),
                         deadline=(now + timedelta(days=policy["deadline_days"])).isoformat(),
                         training=[case["id"] for case in training], training_proof=_evidence_proof(training),
                         selected=[], enrolled_at={}, selection_complete=False, assessment=None, invalidated=False)
            state["trials"][key] = trial
        base = dict(sport=sport, market=market, model=model, active=sport + "|" + model in active,
                    validated=False, promotion_authorized=False, calibrated=False,
                    train_games=len(training), train_dates=len({case["date"] for case in training}),
                    training_games_needed=max(0, policy["train_games"] - len(training)),
                    training_dates_needed=max(0, policy["train_dates"] - len({case["date"] for case in training})),
                    future_games=0, future_resolved=0, future_scoreable=0, future_dates=0,
                    status="collecting_training", reason="Collect paired pregame forecasts and verified settled results.")
        if trial is None:
            public[key] = base
            continue
        registered = markets.moment(trial["registered_at"])
        training_current = [cases.get(case_id) for case_id in trial["training"]]
        selected_current = [cases.get(case_id) for case_id in trial["selected"]]
        original_cases = training_current + selected_current
        if any(case and case["invalidated"] for case in original_cases):
            trial["invalidated"] = True
            trial["status"] = "invalidated"
            trial["reason"] = "A frozen study fixture or authoritative final was corrected. Start a new model revision."
        training_ready = (all(case and case["status"] == "settled" for case in training_current)
                          and _evidence_proof(training_current) == trial["training_proof"])
        if not trial["invalidated"] and trial["status"] == "collecting_future":
            day_counts = Counter(case["date"] for case in selected_current if case)
            if not trial["selection_complete"] and now <= markets.moment(trial["deadline"]):
                for case in eligible:
                    if case["id"] in trial["selected"] or case["id"] in trial["training"]:
                        continue
                    # Enrollment must occur before the game's outcome exists.
                    if (case["status"] != "upcoming" or case["invalidated"] or
                        markets.moment(case["recorded_at"]) < registered or
                        markets.moment(case["paired_recorded_at"]) < registered or
                        markets.moment(case["start"]) < markets.moment(trial["embargo_until"]) or
                        markets.moment(case["start"]) > markets.moment(trial["deadline"]) or
                        day_counts[case["date"]] >= policy["max_per_date"]):
                        continue
                    trial["selected"].append(case["id"])
                    trial["enrolled_at"][case["id"]] = now.isoformat()
                    day_counts[case["date"]] += 1
                    if len(trial["selected"]) == policy["future_games"]:
                        trial.update(selection_complete=True, selection_completed_at=now.isoformat())
                        break
            selected_current = [cases.get(case_id) for case_id in trial["selected"]]
            if now > markets.moment(trial["deadline"]) and not trial["selection_complete"]:
                trial.update(status="failed", reason="Fixed enrollment deadline passed without a complete future sample.",
                             completed_at=now.isoformat(), assessment=dict(passed=False, reason="insufficient fixed future sample"))
            elif trial["selection_complete"]:
                resolved = all(case and case["status"] in ("settled", "void") for case in selected_current)
                grace_complete = resolved and all(markets.moment(case["first_final_seen_at"]) +
                    timedelta(hours=policy["final_grace_hours"]) <= now for case in selected_current)
                if resolved and grace_complete and training_ready:
                    assessment = _assessment(selected_current, policy, markets.digest([key, trial["registered_at"], trial["selected"]]))
                    trial.update(status="passed" if assessment["passed"] else "failed", reason=assessment["reason"],
                                 completed_at=now.isoformat(), assessment=assessment,
                                 future_proof=_evidence_proof(selected_current))
        selected_current = [cases.get(case_id) for case_id in trial["selected"]]
        completed_current = all(case and case["status"] in ("settled", "void") for case in selected_current)
        current_proof = completed_current and _evidence_proof(selected_current) == trial.get("future_proof")
        reproduced = False
        if trial["status"] == "passed" and training_ready and current_proof:
            reproduced = _assessment(selected_current, policy, markets.digest([key, trial["registered_at"], trial["selected"]])) == trial["assessment"]
        authorized = bool(trial["status"] == "passed" and not trial["invalidated"] and training_ready and current_proof and reproduced)
        base.update(status=trial["status"], reason=trial.get("reason", "Collect the registered future-game sample."),
                    registered_at=trial["registered_at"], embargo_until=trial["embargo_until"], deadline=trial["deadline"],
                    train_games=len(trial["training"]), train_dates=len({case["date"] for case in training_current if case}),
                    training_games_needed=0, training_dates_needed=0,
                    future_games=len(trial["selected"]), future_resolved=sum(case is not None and case["status"] in ("settled", "void") for case in selected_current),
                    future_scoreable=sum(case is not None and _score(case) is not None for case in selected_current),
                    future_dates=len({case["date"] for case in selected_current if case}),
                    selection_complete=trial["selection_complete"], assessment=deepcopy(trial["assessment"]),
                    current_training_evidence=bool(training_ready), current_future_evidence=bool(current_proof),
                    validated=authorized, promotion_authorized=authorized and base["active"],
                    probability_scope="Two-way conditional on no push; push probability remains explicit.")
        if trial["status"] == "passed" and not authorized:
            base["status"] = "authority_withdrawn"
            base["reason"] = "Saved passing result lacks reproducible current training/future evidence."
        elif trial["status"] == "collecting_future" and trial["selection_complete"]:
            base["reason"] = "Wait for every fixed-sample final and the final verification grace period."
        public[key] = base
    return public


def _market_summary(rows):
    wins = sum(grade["outcome"] == "win" for _, grade in rows)
    losses = sum(grade["outcome"] == "loss" for _, grade in rows)
    pushes = sum(grade["outcome"] == "push" for _, grade in rows)
    priced = [grade["profit_per_unit"] for _, grade in rows if grade["profit_per_unit"] is not None]
    return dict(games=len(rows), wins=wins, losses=losses, pushes=pushes,
                hit_rate=round(wins / (wins + losses), 6) if wins + losses else None,
                priced_games=len(priced), paper_profit_units=round(sum(priced), 6) if priced else None,
                paper_roi=round(mean(priced), 6) if priced else None,
                paper_only=True, quote_basis="First frozen source quote per game/market/model revision.")


def _public_report(state, settlements, cohorts, rejected, now):
    counts = Counter(value["status"] for value in settlements.values())
    grouped = defaultdict(list)
    score_errors = defaultdict(list)
    results = []
    for uid, entry in state["entries"].items():
        forecast, settlement = entry["forecast"], settlements[uid]
        final = settlement["final"]
        row = {key: deepcopy(forecast[key]) for key in ("sport", "game_id", "start", "home", "away", "model", "captured_at", "projection")}
        row.update(id=uid, status=settlement["status"], reason=settlement["reason"],
                   first_recorded_at=entry["recorded_at"], invalidated=entry["invalidated"],
                   probability=markets.probability_for(forecast), markets={}, grades=settlement["grades"])
        if final:
            row["actual"] = {key: final.get(key) for key in ("home_score", "away_score", "source", "observed_at", "completed_at")}
        if settlement["status"] == "settled":
            projected, actual_margin, actual_total = forecast["projection"], final["home_score"] - final["away_score"], final["home_score"] + final["away_score"]
            probabilities = markets.probability_for(forecast)
            winner_side = max(probabilities["probabilities"], key=lambda side: (probabilities["probabilities"][side], side))
            winner_outcome = "push" if actual_margin == 0 else "win" if ((actual_margin > 0) == (winner_side == "home")) else "loss"
            row["winner_grade"] = dict(side=winner_side, outcome=winner_outcome,
                                       win_probability=probabilities["probabilities"][winner_side],
                                       draw_probability=probabilities["push_probability"], quote_required=False)
            score_errors[forecast["sport"], forecast["model"]].append(dict(home=abs(projected["home_score"] - final["home_score"]),
                away=abs(projected["away_score"] - final["away_score"]), margin=abs(projected["home_margin"] - actual_margin),
                total=abs(projected["total"] - actual_total), winner=winner_outcome))
        for market, bundle in entry["markets"].items():
            comparison = deepcopy(bundle["first"])
            comparison.pop("quote", None)
            if bundle.get("first_last_quote"):
                comparison["closing_observation"] = markets.closing_value(bundle["first"], bundle["first_last_quote"], forecast)
            cohort = cohorts.get(_cohort(forecast, market), {})
            comparison["validation_status"] = cohort.get("status", "collecting_training")
            comparison["quote_current"] = (now < markets.moment(forecast["start"]) and
                (now - markets.moment(comparison["observed_at"])).total_seconds() <= markets.MAX_QUOTE_AGE_SECONDS[forecast["sport"]])
            comparison["promotion_authorized"] = cohort.get("promotion_authorized", False) and comparison["quote_current"] and not entry["invalidated"]
            comparison["status"] = "validated_model" if comparison["promotion_authorized"] else "research_only"
            row["markets"][market] = comparison
            grade = settlement["grades"].get(market, {}).get("first")
            if grade and settlement["status"] == "settled":
                grouped[_cohort(forecast, market)].append((forecast, grade))
        results.append(row)
    performance = {}
    for (sport, model), errors in sorted(score_errors.items()):
        wins = sum(e["winner"] == "win" for e in errors)
        losses = sum(e["winner"] == "loss" for e in errors)
        performance[sport + "|" + model] = dict(games=len(errors),
            score_mae=round(mean((e["home"] + e["away"]) / 2 for e in errors), 4),
            margin_mae=round(mean(e["margin"] for e in errors), 4), total_mae=round(mean(e["total"] for e in errors), 4),
            winner_wins=wins, winner_losses=losses, winner_pushes=sum(e["winner"] == "push" for e in errors),
            winner_hit_rate=round(wins / (wins + losses), 6) if wins + losses else None)
    results.sort(key=lambda row: (markets.moment(row["start"]), row["sport"], row["game_id"]))
    current = [row for row in results if row["status"] == "upcoming"]
    past = [row for row in results if row["status"] != "upcoming"]
    # Keep the entire UI's seven-day window even when model revisions produce
    # more than 100 entries. Older sparse seasons still retain 100 outcomes.
    recent = [row for i, row in enumerate(past) if i >= len(past) - 100 or
              markets.moment(row["start"]) >= now - timedelta(days=7)][::-1]
    return dict(schema=REPORT_SCHEMA, generated=now.isoformat(),
                counts=dict(frozen_forecasts=len(state["entries"]), **dict(counts), overdue=sum(value["overdue"] for value in settlements.values())),
                unit="Frozen game/model versions; study cohorts each contain distinct games.",
                markets={key: _market_summary(rows) for key, rows in sorted(grouped.items())},
                projection_accuracy=performance, current=current, results=recent,
                validation=dict(requirements=deepcopy(state["policy"]), cohorts=cohorts,
                    registered=len(state["trials"]), validated=sum(row["validated"] for row in cohorts.values()),
                    promotion_authorized=sum(row["promotion_authorized"] for row in cohorts.values())),
                rejected_inputs=dict(rejected), research_only=True, automatic_wagers=False,
                limitations=["Displayed probabilities are simulation estimates unless a completed prospective study authorizes their model/market.",
                    "NBA and NFL, and moneyline/spread/total, each require separate future evidence.",
                    "Paper ROI uses recorded source payouts; it is not realized betting performance.",
                    "Last saved pregame odds are not certified closing odds.",
                    "Missing or corrected current authoritative finals withdraw promotion authority."])


def advance(previous_state, forecasts, quotes, finals, now, *, active_models=None, _requirements=None):
    """Capture/settle independently of provider collection; return new state/report.

    ``_requirements`` is exclusively an offline-test seam. A test-policy ledger
    cannot subsequently be used by production (the pinned policy must match).
    Callers must publish the state and report atomically and retain the state.
    """
    clock = markets.moment(now)
    if clock is None:
        raise ValueError("an explicit timezone-aware current time is required")
    policy = deepcopy(POLICY)
    if _requirements is not None:
        policy.update(_requirements)
        policy["offline_test_policy"] = True
    if previous_state is None:
        state = dict(schema=SCHEMA, policy=policy, entries={}, trials={}, updated_at=clock.isoformat())
    else:
        state = deepcopy(previous_state)
        _validate_state(state, policy, clock)
    rejected = Counter()
    active = _capture(state, forecasts, quotes, clock, rejected)
    if active_models is not None:
        if not isinstance(active_models, dict) or any(sport not in markets.SPORTS or not isinstance(model, str)
                or not model.strip() or "|" in model for sport, model in active_models.items()):
            raise ValueError("explicit active game model versions are invalid")
        active = {sport + "|" + model for sport, model in active_models.items()}
    settlements = _settle(state, finals, clock)
    cases = _cases(state, settlements)
    cohorts = _advance_trials(state, cases, active, clock, policy)
    state["updated_at"] = clock.isoformat()
    report = _public_report(state, settlements, cohorts, rejected, clock)
    return state, report
