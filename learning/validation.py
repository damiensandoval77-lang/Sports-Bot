"""Frozen prospective calibration trials; no provider access or source certification.

Inputs are the pipeline's verified settled cohorts, current cards and exact
authoritative finals. Raw clocks remain original. Calibrated predictions are
enrolled before tip; each fixed future sample is assessed exactly once.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import datetime as dt
import hashlib
import json
from math import isfinite, sqrt
from statistics import fmean, stdev
from . import policy
from .feeds import stamp

STATE_SCHEMA = "DAMES_PREDICTION_VALIDATION_STATE_V1"
REPORT_SCHEMA = "DAMES_PREDICTION_VALIDATION_V1"
PROTOCOL = "frozen_prospective_calibration_v1"
TRAIN_ROWS, TRAIN_GAMES, TEST_ROWS, TEST_GAMES = 200, 20, 50, 8
EMBARGO_HOURS, FINAL_GRACE_HOURS = 12, 24
TERMINAL = {"passed", "failed", "insufficient_final_sample", "invalidated"}


class _SelectionWindowMissed(ValueError):
    pass


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def _time(x):
    value = stamp(x)
    if value is None:
        raise ValueError("Invalid validation timestamp")
    return value


def _family(cohort):
    if not isinstance(cohort, str):
        raise ValueError("Invalid probability cohort")
    parts = cohort.split("|")
    market = parts[1] if parts[0] == "v1" and len(parts) >= 3 else parts[0]
    sport, sep, stat = market.partition(" ")
    if not sep or sport not in ("NBA", "NFL") or not stat:
        raise ValueError("Invalid probability cohort")
    if parts[0] == "v1":
        if parts[2] not in policy.CANDIDATES:
            raise ValueError("Invalid probability model")
        return dict(sport=sport, stat=stat, model=parts[2], source_model=None,
                    revision="|".join(parts[3:]) or None)
    if len(parts) != 2 or not parts[1]:
        raise ValueError("Invalid source probability cohort")
    return dict(sport=sport, stat=stat, model="A", source_model=parts[1], revision=None)


def _revision_matches(family, row):
    parts = (family["revision"] or "").split("|")
    grid = next((p for p in parts if p.startswith("grid_")), None)
    if row.get("probability_revision") != grid:
        return False
    return family["model"] != "E" or row.get("revision") == parts[0]


def _training(cohort, rows, now):
    """First original decision, selected by metadata and never by its outcome."""
    family, first = _family(cohort), {}
    for row in rows:
        start, capture = _time(row.get("start")), _time(row.get("capture"))
        p, win = row.get("p"), row.get("win")
        player, game = row.get("pid") or row.get("player"), row.get("fixture") or row.get("game")
        model = row.get("model") or row.get("probability_model") or row.get("chosen")
        if (not player or not game or not capture < start < now
                or not _number(p) or not 0 <= p <= 1
                or type(win) not in (int, float) or win not in (0, 1)
                or model != (family["source_model"] or family["model"])
                or row.get("market", row.get("stat")) != family["stat"]
                or row.get("cohort", cohort) != cohort or not _revision_matches(family, row)):
            raise ValueError("Invalid original training decision or model cohort")
        if row.get("saved") is not None and not capture <= _time(row["saved"]) < start:
            raise ValueError("Invalid original training freeze")
        push, line = row.get("push_probability"), row.get("line")
        side = row.get("side", {"MORE": 1, "LESS": -1}.get(row.get("direction")))
        if (not _number(line) or side not in (-1, 1) or type(side) is bool
                or (push is not None and (not _number(push) or not 0 <= push <= 1 or p+push > 1+1e-8))):
            raise ValueError("Invalid original training contract")
        item = dict(game=str(game), start=start.isoformat(), capture=capture.isoformat(),
                    player=str(player), team=str(row.get("team") or ""), line=line, side=side,
                    p=p, win=int(win), push_probability=push, model=model,
                    probability_revision=row.get("probability_revision"), artifact=row.get("artifact"),
                    source_row_digest=_digest(row))
        key = item["game"], item["start"], item["player"]
        prior = first.get(key)
        if prior is None or capture < prior[0]:
            first[key] = capture, item
        elif capture == prior[0] and prior[1] != item:
            first[key] = capture, None
    accepted = []
    for _, item in first.values():
        if item is not None:
            item["id"] = _digest({k: v for k, v in item.items() if k not in {"win", "source_row_digest"}})
            accepted.append(item)
    return sorted(accepted, key=lambda r: (r["start"], r["game"], r["capture"], r["id"]))


def _mapping(rows, method):
    grouped = defaultdict(list)
    for row in rows:
        grouped[policy.bucket(row["p"])].append(row)
    bins = {str(k): dict(samples=len(v), wins=sum(r["win"] for r in v))
            for k, v in sorted(grouped.items()) if len(v) >= 25}
    if method == "monotone":
        apply = policy.monotone_fit(rows)
        for k in bins:
            bins[k]["value"] = apply((int(k)+0.5)/10)
    elif method != "regularized_bins":
        raise ValueError("Unknown frozen calibration mapping")
    return dict(method=method, prior_strength=30, minimum_bin_samples=25, bins=bins)


def _apply(mapping, p):
    if not _number(p) or not 0 <= p <= 1:
        return None
    item = mapping["bins"].get(str(policy.bucket(p)))
    if item is None:
        return None
    return item["value"] if mapping["method"] == "monotone" else (item["wins"]+30*p)/(item["samples"]+30)


def _trial(cohort, rows, now):
    factory, development = policy.choose_calibrator(rows)
    method = "monotone" if factory is policy.monotone_fit else "regularized_bins"
    training = dict(rows=deepcopy(rows), ids=[r["id"] for r in rows], digest=_digest(rows),
                    samples=len(rows), games=len({r["game"] for r in rows}), through=max(r["start"] for r in rows))
    frozen = dict(cohort=cohort, protocol=PROTOCOL, frozen_at=now.isoformat(), family=_family(cohort),
                  training=training, mapping=_mapping(rows, method),
                  incumbent=_mapping(rows, "regularized_bins"), development=development)
    if not frozen["mapping"]["bins"] or not frozen["incumbent"]["bins"]:
        return None  # An empty immutable map can never collect a supported test.
    return {**frozen, "trial_id": _digest(frozen), "mapping_digest": _digest(frozen["mapping"]),
            "decisions": {}, "plan": None, "assessment": None,
            "status": "collecting_future_decisions", "invalidated": None}


def _card(card, cohort, trial, now):
    family = trial["family"]
    p, push, line, side = (card.get(k) for k in ("p", "push_probability", "line", "side"))
    if (card.get("cohort") != cohort or card.get("sport") != family["sport"]
            or card.get("stat") != family["stat"] or card.get("chosen") != family["model"]
            or card.get("probability_model") != family["model"] or card.get("probability_cohort") != cohort
            or card.get("probability_side") != side or card.get("probability_line") != line
            or side not in (-1, 1) or type(side) is bool or not _number(line)
            or not _number(p) or not 0 <= p <= 1 or not _number(push)
            or not 0 <= push <= 1 or p+push > 1+1e-8
            or not all(card.get(k) for k in ("game", "team", "pid"))
            or (family["source_model"] and card.get("source_model") != family["source_model"])
            or not _revision_matches(family, card)
            or "old line" in card.get("reasons", [])):
        return None
    try:
        start, capture, saved = (_time(card.get(k)) for k in ("start", "capture", "saved"))
        observed = _time(card.get("observed", card["capture"]))
    except ValueError:
        return None
    if (not observed <= capture <= saved <= now < start or saved < _time(trial["frozen_at"])
            or start < _time(trial["training"]["through"])+dt.timedelta(hours=EMBARGO_HOURS)):
        return None
    fixture = str(card.get("fixture") or card["game"])
    if fixture in {r["game"] for r in trial["training"]["rows"]}:
        return None
    item = dict(cohort=cohort, sport=family["sport"], game=str(card["game"]), fixture=fixture,
                start=start.isoformat(), team=str(card["team"]), pid=str(card["pid"]), stat=family["stat"],
                line=line, side=side, raw_probability=p, push_probability=push, capture=capture.isoformat(),
                observed=observed.isoformat(), saved=saved.isoformat(), model=family["model"],
                source_model=family["source_model"], revision=card.get("revision"),
                probability_revision=card.get("probability_revision"),
                enrolled_at=now.isoformat(), trial_id=trial["trial_id"])
    item["decision_id"] = _digest([cohort, item["sport"], fixture, item["start"], item["team"], item["pid"], item["stat"]])
    item["game_key"] = _digest([item["sport"], fixture, item["start"]])
    item["calibrated_probability"] = _apply(trial["mapping"], p)
    item["incumbent_probability"] = _apply(trial["incumbent"], p)
    adjusted = item["calibrated_probability"]
    item["exclusion"] = ("unsupported_probability_bin" if adjusted is None or item["incumbent_probability"] is None
                         else "incompatible_push_distribution" if adjusted+push > 1+1e-8 else None)
    item["id"] = _digest(item)
    return item


def _restore_case(case, trial):
    """Digest integrity does not replace canonical fixture/model validation."""
    card = {k: case[k] for k in ("cohort", "sport", "game", "fixture", "start", "team", "pid", "stat",
                                  "line", "side", "push_probability", "capture", "observed", "saved",
                                  "source_model", "revision", "probability_revision")}
    card.update(p=case["raw_probability"], chosen=case["model"], probability_model=case["model"],
                probability_cohort=case["cohort"], probability_side=case["side"], probability_line=case["line"])
    expected = _card(card, trial["cohort"], trial, _time(case["enrolled_at"]))
    if expected is None:
        raise ValueError("Invalid restored prediction contract")
    if case.get("exclusion") == "ambiguous_first_decision":
        conflicts = case.get("conflicting_first_decisions", [])
        if len(conflicts) < 2 or len({_digest(r) for r in conflicts}) < 2:
            raise ValueError("Missing first-decision conflict evidence")
        for other in conflicts:
            if (other.get("exclusion") == "ambiguous_first_decision"
                    or _restore_case(other, trial) != other
                    or other["decision_id"] != expected["decision_id"]
                    or other["capture"] != expected["capture"]):
                raise ValueError("Invalid first-decision conflict evidence")
        if expected not in conflicts:
            raise ValueError("Ambiguous decision is not in its original receipts")
        expected["exclusion"] = "ambiguous_first_decision"
        expected["conflicting_first_decisions"] = conflicts
        expected["id"] = _digest({k: v for k, v in expected.items() if k != "id"})
    if expected != case:
        raise ValueError("Restored prediction changed canonical identity or probability")
    return expected


def _select_plan(trial, now):
    games = defaultdict(list)
    for item in trial["decisions"].values():
        if item["exclusion"] is None:
            games[item["game_key"]].append(item)
    selected, selected_games = [], []
    for game, items in sorted(games.items(), key=lambda pair: (pair[1][0]["start"], pair[0])):
        selected.extend(sorted(items, key=lambda r: r["id"]))
        selected_games.append(game)
        if len(selected) >= TEST_ROWS and len(selected_games) >= TEST_GAMES:
            break
    if len(selected) < TEST_ROWS or len(selected_games) < TEST_GAMES:
        return None
    latest = max(_time(r["start"]) for r in selected)
    if now >= latest:
        raise _SelectionWindowMissed("Prospective sample was not frozen before its last game")
    plan = dict(selection_method="chronological_whole_games", outcome_independent=True,
                case_ids=[r["id"] for r in selected], games=selected_games,
                samples=len(selected), game_count=len(selected_games), frozen_at=now.isoformat(),
                latest_start=latest.isoformat(),
                final_deadline=(latest+dt.timedelta(hours=FINAL_GRACE_HOURS)).isoformat())
    plan["digest"] = _digest(plan)
    return plan


def _enroll(trial, cards, now):
    if trial["plan"] is not None or trial["status"] in TERMINAL:
        return
    offered = defaultdict(list)
    for card in cards:
        item = _card(card, trial["cohort"], trial, now)
        if item is not None:
            offered[item["decision_id"]].append(item)
    for decision, items in offered.items():
        if decision in trial["decisions"]:
            continue  # Never substitute a later line, side, or model estimate.
        first = min(r["capture"] for r in items)
        earliest = {_digest(r): r for r in items if r["capture"] == first}
        item = deepcopy(earliest[min(earliest)])
        if len(earliest) > 1:
            item["exclusion"] = "ambiguous_first_decision"
            item["conflicting_first_decisions"] = [earliest[k] for k in sorted(earliest)]
            item["id"] = _digest({k: v for k, v in item.items() if k != "id"})
        trial["decisions"][decision] = item
    try:
        plan = _select_plan(trial, now)
    except _SelectionWindowMissed:
        trial["invalidated"] = dict(at=now.isoformat(), reason="prospective selection window missed")
        trial["status"] = "invalidated"
        return
    if plan is not None:
        trial["plan"], trial["status"] = plan, "awaiting_selected_finals"


def _outcomes(trial, finals):
    selected = set(trial["plan"]["case_ids"])
    resolved, missing = {}, []
    for case in trial["decisions"].values():
        if case["id"] not in selected:
            continue
        key = (case["sport"], case["fixture"], _time(case["start"]), case["team"], case["pid"], case["stat"])
        value = finals.get(key)
        if value == "excluded" or _number(value):
            resolved[case["id"]] = value
        else:
            missing.append(case["id"])
    return resolved, sorted(missing)


def _evaluate(trial, outcomes, now):
    selected = set(trial["plan"]["case_ids"])
    scored, excluded = [], 0
    for case in trial["decisions"].values():
        if case["id"] not in selected:
            continue
        actual = outcomes[case["id"]]
        if actual == "excluded":
            excluded += 1
            continue
        if not _number(actual):
            raise ValueError("Invalid authoritative final")
        scored.append(dict(case, win=int((actual-case["line"])*case["side"] > 0), push=actual == case["line"]))
    games = {r["game_key"] for r in scored}
    result = dict(evaluated_at=now.isoformat(), outcomes=deepcopy(outcomes), outcome_digest=_digest(outcomes),
                  tested=len(scored), tested_games=len(games), excluded=excluded,
                  pushes=sum(r["push"] for r in scored), validated=False,
                  reason="insufficient final sample after verified exclusions", status="insufficient_final_sample")
    if scored:
        raw = fmean((r["win"]-r["raw_probability"])**2 for r in scored)
        adjusted = fmean((r["win"]-r["calibrated_probability"])**2 for r in scored)
        incumbent = fmean((r["win"]-r["incumbent_probability"])**2 for r in scored)
        per_game = defaultdict(list)
        for row in scored:
            per_game[row["game_key"]].append((row["win"]-row["raw_probability"])**2
                                             -(row["win"]-row["calibrated_probability"])**2)
        delta = [fmean(v) for v in per_game.values()]
        error = stdev(delta)/sqrt(len(delta)) if len(delta) >= 2 else None
        result.update(raw_brier=raw, adjusted_brier=adjusted, incumbent_brier=incumbent,
                      improvement=raw-adjusted, game_mean_gain=fmean(delta), game_standard_error=error,
                      game_stability_multiplier=2.6,
                      stability_guard_passed=len(delta) >= TEST_GAMES and fmean(delta) > 2.6*error)
    if len(scored) >= TEST_ROWS and len(games) >= TEST_GAMES:
        passed = result["improvement"] > 0.001 and adjusted <= incumbent and result["stability_guard_passed"]
        reason = ("passed frozen prospective validation" if passed else
                  "worse than frozen incumbent on future games" if adjusted > incumbent else
                  "insufficient improvement in probability error" if raw-adjusted <= 0.001 else
                  "improvement inconsistent across future games")
        result.update(validated=passed, status="passed" if passed else "failed", reason=reason)
    result["digest"] = _digest(result)
    return result


def _advance_trial(trial, finals, now):
    if trial["status"] == "invalidated":
        return {}, []
    if trial["plan"] is None:
        try:
            plan = _select_plan(trial, now)
        except _SelectionWindowMissed:
            trial["invalidated"] = dict(at=now.isoformat(), reason="prospective selection window missed")
            trial["status"] = "invalidated"
            return {}, []
        if plan is None:
            return {}, []
        trial["plan"], trial["status"] = plan, "awaiting_selected_finals"
    outcomes, missing = _outcomes(trial, finals)
    assessment = trial["assessment"]
    if assessment is not None:
        if any(assessment["outcomes"].get(k) != v for k, v in outcomes.items()):
            trial["invalidated"] = dict(at=now.isoformat(), reason="authoritative final correction")
            trial["status"] = "invalidated"
        return outcomes, missing
    if not missing and now >= _time(trial["plan"]["final_deadline"]):
        trial["assessment"] = _evaluate(trial, outcomes, now)
        trial["status"] = trial["assessment"]["status"]
    return outcomes, missing


def _check_trial(cohort, trial, now):
    required = {"cohort", "protocol", "frozen_at", "family", "training", "mapping", "incumbent", "development"}
    if not isinstance(trial, dict) or not required <= trial.keys():
        raise ValueError("Invalid saved validation trial")
    if trial["cohort"] != cohort or trial["protocol"] != PROTOCOL or trial["family"] != _family(cohort):
        raise ValueError("Saved validation cohort changed")
    frozen = _time(trial["frozen_at"])
    if frozen > now or trial["trial_id"] != _digest({k: trial[k] for k in required}):
        raise ValueError("Invalid saved training receipt")
    train, rows = trial["training"], trial["training"]["rows"]
    if (train["digest"] != _digest(rows) or train["ids"] != [r["id"] for r in rows]
            or train["samples"] != len(rows) or len(set(train["ids"])) != len(rows)
            or train["games"] != len({r["game"] for r in rows})
            or len(rows) < TRAIN_ROWS or train["games"] < TRAIN_GAMES
            or not trial["mapping"]["bins"] or not trial["incumbent"]["bins"]
            or any(not _time(r["capture"]) < _time(r["start"]) < frozen for r in rows)
            or train["through"] != max(r["start"] for r in rows)
            or trial["mapping"] != _mapping(rows, trial["mapping"]["method"])
            or trial["incumbent"] != _mapping(rows, "regularized_bins")
            or trial["mapping_digest"] != _digest(trial["mapping"])):
        raise ValueError("Corrupt frozen calibration mapping or training data")
    for decision, case in trial["decisions"].items():
        _restore_case(case, trial)
        if (case["decision_id"] != decision or case["trial_id"] != trial["trial_id"] or case["cohort"] != cohort
                or case["id"] != _digest({k: v for k, v in case.items() if k != "id"})
                or not _time(case["capture"]) <= _time(case["saved"]) <= _time(case["enrolled_at"]) < _time(case["start"])
                or not frozen <= _time(case["saved"]) <= _time(case["enrolled_at"]) <= now
                or _time(case["start"]) < _time(train["through"])+dt.timedelta(hours=EMBARGO_HOURS)
                or case["calibrated_probability"] != _apply(trial["mapping"], case["raw_probability"])
                or case["incumbent_probability"] != _apply(trial["incumbent"], case["raw_probability"])):
            raise ValueError("Corrupt or nonprospective saved prediction")
    plan = trial["plan"]
    if plan is not None:
        at = _time(plan["frozen_at"])
        if at > now or not frozen <= at < _time(plan["latest_start"]):
            raise ValueError("Invalid prospective plan time")
        if any(_time(case["enrolled_at"]) > at for case in trial["decisions"].values()):
            raise ValueError("Prediction added after sample freeze")
        if plan != _select_plan(trial, at):
            raise ValueError("Saved prospective sample changed")
    assessment = trial["assessment"]
    if assessment is not None:
        at = _time(assessment["evaluated_at"])
        if plan is None or not _time(plan["final_deadline"]) <= at <= now:
            raise ValueError("Premature or future validation assessment")
        if set(assessment["outcomes"]) != set(plan["case_ids"]) or assessment != _evaluate(trial, assessment["outcomes"], at):
            raise ValueError("Saved validation assessment changed")
    if trial["status"] not in TERMINAL | {"collecting_future_decisions", "awaiting_selected_finals"}:
        raise ValueError("Unknown trial lifecycle status")
    expected = assessment["status"] if assessment else ("awaiting_selected_finals" if plan else "collecting_future_decisions")
    if trial["status"] != ("invalidated" if trial.get("invalidated") else expected):
        raise ValueError("Saved trial lifecycle changed")
    if trial.get("invalidated") and _time(trial["invalidated"]["at"]) > now:
        raise ValueError("Future trial invalidation")


def _training_evidence(trial, rows):
    exact = {r["id"]: r for r in rows}
    origins = {(r["game"], r["player"], r["capture"]): r for r in rows}
    missing, changed = [], []
    for old in trial["training"]["rows"]:
        current = exact.get(old["id"])
        if current == old:
            continue
        origin = old["game"], old["player"], old["capture"]
        if current is not None or origin in origins:
            changed.append(old["id"])
        else:
            missing.append(old["id"])
    return dict(verified=not missing and not changed, missing=len(missing), changed=len(changed))


def _report(cohort, rows, active, trial, outcomes, missing, training_evidence=None):
    train_games = len({r["game"] for r in rows})
    out = dict(active=active, protocol=PROTOCOL, validated=False,
               status="awaiting_training_evidence" if active else "historical_only",
               reason="insufficient verified training examples or games" if active else
                      "not present in current probability cards; historical diagnostics retained",
               train=len(rows), train_games=train_games, holdout=0, holdout_games=0,
               historical_samples=len(rows), historical_games=train_games,
               requirements=dict(train_examples_needed=max(0, TRAIN_ROWS-len(rows)),
                                 train_games_needed=max(0, TRAIN_GAMES-train_games),
                                 holdout_examples_needed=TEST_ROWS, holdout_games_needed=TEST_GAMES),
               research_only=True, source_certification_unchanged=True)
    if trial is None:
        if active and len(rows) >= TRAIN_ROWS and train_games >= TRAIN_GAMES:
            counts = Counter(policy.bucket(r["p"]) for r in rows)
            if max(counts.values(), default=0) < 25:
                out.update(status="awaiting_probability_support",
                           reason="waiting for 25 original training examples in a probability bin")
                out["requirements"]["examples_needed_for_first_supported_bin"] = 25-max(counts.values(), default=0)
            else:
                out.update(status="ready_to_freeze_training", reason="waiting for current cards to freeze eligible training")
        return out
    candidates = list(trial["decisions"].values())
    eligible = [r for r in candidates if r["exclusion"] is None]
    plan, assessment = trial["plan"], trial["assessment"]
    out.update(status=trial["status"], trial_id=trial["trial_id"], frozen_at=trial["frozen_at"],
               mapping_digest=trial["mapping_digest"], training_digest=trial["training"]["digest"],
               method=trial["mapping"]["method"], supported_bins=sorted(map(int, trial["mapping"]["bins"])),
               train=trial["training"]["samples"], train_games=trial["training"]["games"],
               holdout=plan["samples"] if plan else len(eligible),
               holdout_games=plan["game_count"] if plan else len({r["game_key"] for r in eligible}),
               enrollment_exclusions=dict(Counter(r["exclusion"] for r in candidates if r["exclusion"])),
               plan_digest=plan["digest"] if plan else None,
               plan_frozen_at=plan["frozen_at"] if plan else None,
               final_deadline=plan["final_deadline"] if plan else None,
               resolved=len(outcomes), pending=len(missing) if plan else 0,
               reason="collecting a fixed future sample" if not plan else
                      "waiting for all selected verified finals and the fixed final grace")
    out["requirements"] = dict(train_examples_needed=0, train_games_needed=0,
                                holdout_examples_needed=max(0, TEST_ROWS-out["holdout"]),
                                holdout_games_needed=max(0, TEST_GAMES-out["holdout_games"]))
    if assessment is not None:
        out.update({k: v for k, v in assessment.items() if k not in {"outcomes", "status", "digest"}})
        out["assessment_digest"] = assessment["digest"]
        out["assessment_status"] = assessment["status"]
        out["requirements"].update(holdout_examples_needed=max(0, TEST_ROWS-assessment["tested"]),
                                    holdout_games_needed=max(0, TEST_GAMES-assessment["tested_games"]))
        out["validated"] = trial["status"] == "passed" and not missing
        if missing:
            out["status"] = "evidence_unavailable"
            out["reason"] = "saved assessment retained; authoritative finals currently unavailable"
    proof = training_evidence or {"verified": True, "missing": 0, "changed": 0}
    out["training_evidence"] = proof
    if not proof["verified"]:
        out.update(validated=False, status="evidence_unavailable",
                   reason="frozen original training receipts unavailable or changed")
    if trial["status"] == "invalidated":
        out.update(validated=False, status="invalidated", reason=trial["invalidated"]["reason"])
    return out


def _lifecycle(report, trial, missing, now):
    """Explain the next evidence event; never change or restart a trial.

    A selected final that is still absent after the fixed grace needs recovery,
    not replacement predictions. Retired trials continue to settle, but their
    verified results never count as an active validation.
    """
    plan = trial["plan"] if trial else None
    status = trial["status"] if trial else None
    grace_complete = now >= _time(plan["final_deadline"]) if plan else None
    blocked = Counter()
    missing_ids = set(missing)
    if plan:
        for case in trial["decisions"].values():
            if case["id"] in missing_ids:
                blocked[(case["sport"], case["fixture"], case["start"], case["stat"])] += 1
    blocking_games = [dict(sport=sport, fixture=fixture, start=start, stat=stat, pending=count)
                      for (sport, fixture, start, stat), count in sorted(blocked.items())]
    diagnostic = dict(trial_status=status, grace_complete=grace_complete,
                      overdue_selected_finals=len(missing) if grace_complete else 0,
                      pending_final_games=len(blocking_games), blocking_games=blocking_games[:8],
                      blocking_games_truncated=max(0, len(blocking_games)-8))
    if status in TERMINAL - {"passed"}:
        action, detail = ("review_terminal_trial",
                          "Review the terminal result; a revised candidate needs a separate future trial. "
                          "Keep this trial unchanged.")
    elif not report.get("training_evidence", {}).get("verified", True):
        action, detail = ("restore_training_evidence",
                          "Restore verification of the frozen original training receipts; "
                          "keep the mapping and assessment unchanged.")
    elif plan and missing:
        action = "recover_selected_finals" if grace_complete else "await_selected_finals"
        detail = (f"Recover {len(missing)} missing selected finals; keep the fixed sample."
                  if grace_complete else
                  f"Await {len(missing)} selected verified finals and the fixed final grace.")
    elif plan and trial["assessment"] is None:
        action, detail = ("wait_final_grace",
                          f"Assess the fixed sample on the first learning run at or after {plan['final_deadline']}.")
    elif report["validated"]:
        action, detail = (("monitor_validated_mapping", "Keep verifying the frozen training and final evidence.")
                          if report["active"] else
                          ("retain_verified_history", "Retain the verified result; this family has no current cards."))
    elif not report["active"]:
        action, detail = ("await_active_family",
                          "Await current cards from this exact family; keep its historical evidence and trial.")
    elif trial:
        need = report["requirements"]
        remaining = []
        if need["holdout_examples_needed"]:
            remaining.append(f"{need['holdout_examples_needed']} more eligible pregame decisions")
        if need["holdout_games_needed"]:
            remaining.append(f"{need['holdout_games_needed']} more distinct future games")
        action, detail = ("collect_future_decisions",
                          "Collect at least " + " and ".join(remaining) + ".")
    elif report["status"] == "awaiting_probability_support":
        action, detail = ("collect_probability_support",
                          "Collect original training evidence until a probability bin has the required support.")
    elif report["status"] == "ready_to_freeze_training":
        action, detail = ("await_current_cards",
                          "Freeze qualifying training when the next current cards from this family are produced.")
    else:
        need = report["requirements"]
        remaining = []
        if need["train_examples_needed"]:
            remaining.append(f"{need['train_examples_needed']} more verified training predictions")
        if need["train_games_needed"]:
            remaining.append(f"{need['train_games_needed']} more distinct training games")
        action, detail = ("collect_training",
                          "Collect at least " + " and ".join(remaining) + ".")
    diagnostic.update(next_action=action, next_action_detail=detail)
    return diagnostic


def advance(cohorts, cards, finals, now, state=None, *, refresh_active=False):
    """Return (persistable state, report, verified passed mappings).

    Empty cards is the pre-card settlement phase by default. The final card
    phase passes refresh_active=True to record a genuinely empty board. Trials
    are never erased. Finals use the pipeline's exact six-part identity.
    """
    now = _time(now)
    if not isinstance(cohorts, dict) or not isinstance(cards, list) or not isinstance(finals, dict):
        raise ValueError("Invalid validation inputs")
    if state is None:
        state = dict(schema=STATE_SCHEMA, protocol=PROTOCOL, created_at=now.isoformat(),
                     updated_at=now.isoformat(), active={}, active_observed_at=None, trials={})
    else:
        state = deepcopy(state)
    if (not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA
            or state.get("protocol") != PROTOCOL
            or not _time(state.get("created_at")) <= _time(state.get("updated_at")) <= now
            or not isinstance(state.get("active"), dict) or not isinstance(state.get("trials"), dict)):
        raise ValueError("Invalid or future validation state")
    normalized = {cohort: _training(cohort, rows, now) for cohort, rows in cohorts.items()}
    training_proofs = {}
    for cohort, trial in state["trials"].items():
        try:
            _check_trial(cohort, trial, now)
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError("Malformed saved validation trial") from exc
        proof = _training_evidence(trial, normalized.get(cohort, []))
        training_proofs[cohort] = proof
        if proof["changed"] and not trial.get("invalidated"):
            trial["invalidated"] = dict(at=now.isoformat(), reason="original training evidence corrected")
            trial["status"] = "invalidated"
    active_cards = defaultdict(list)
    for card in cards:
        if isinstance(card, dict) and card.get("cohort") and _number(card.get("p")):
            _family(card["cohort"])
            active_cards[card["cohort"]].append(card)
    if cards or refresh_active:
        state["active"] = {c: dict(cards=len(v), observed_at=now.isoformat()) for c, v in active_cards.items()}
        state["active_observed_at"] = now.isoformat()
    if state.get("active_observed_at") is not None and _time(state["active_observed_at"]) > now:
        raise ValueError("Future active inventory")
    for value in state["active"].values():
        if _time(value["observed_at"]) > now:
            raise ValueError("Future active-cohort observation")
    for cohort, current in active_cards.items():
        rows = normalized.get(cohort, [])
        if (cohort not in state["trials"] and len(rows) >= TRAIN_ROWS
                and len({r["game"] for r in rows}) >= TRAIN_GAMES):
            trial = _trial(cohort, rows, now)
            if trial is not None:
                state["trials"][cohort] = trial
                training_proofs[cohort] = dict(verified=True, missing=0, changed=0)
        if cohort in state["trials"] and training_proofs[cohort]["verified"]:
            _enroll(state["trials"][cohort], current, now)
    reports, mappings = {}, {}
    keys = set(normalized) | set(state["active"]) | set(state["trials"])
    for cohort in sorted(keys):
        trial = state["trials"].get(cohort)
        proof = training_proofs.get(cohort)
        if trial and proof["verified"]:
            outcomes, missing = _advance_trial(trial, finals, now)
        else:
            outcomes, missing = _outcomes(trial, finals) if trial and trial["plan"] else ({}, [])
        reports[cohort] = _report(cohort, normalized.get(cohort, []), cohort in state["active"],
                                  trial, outcomes, missing, proof)
        reports[cohort]["lifecycle"] = _lifecycle(reports[cohort], trial, missing, now)
        if reports[cohort]["validated"]:
            mapping = deepcopy(trial["mapping"])
            mappings[cohort] = lambda p, mapping=mapping: _apply(mapping, p)
    state["updated_at"] = now.isoformat()
    summary = dict(active_cohorts=len(state["active"]), historical_cohorts=len(normalized),
                   historical_only=sum(not r["active"] for r in reports.values()),
                   active_without_history=sum(not normalized.get(c) for c in state["active"]),
                   trials=len(state["trials"]), validated=sum(r["active"] and r["validated"] for r in reports.values()),
                   verified_historical_passes=sum(not r["active"] and r["validated"] for r in reports.values()),
                   status_counts=dict(Counter(r["status"] for r in reports.values())),
                   active_next_action_counts=dict(Counter(r["lifecycle"]["next_action"]
                                                         for r in reports.values() if r["active"])),
                   overdue_selected_finals=sum(r["lifecycle"]["overdue_selected_finals"]
                                               for r in reports.values() if r["active"]))
    report = dict(schema=REPORT_SCHEMA, protocol=PROTOCOL, generated=now.isoformat(),
                  active_observed_at=state.get("active_observed_at"),
                  research_only=True, source_certification_unchanged=True,
                  retrospective_diagnostics_have_promotion_authority=False,
                  requirements=dict(training_examples=TRAIN_ROWS, training_games=TRAIN_GAMES,
                                    scored_future_examples=TEST_ROWS, scored_future_games=TEST_GAMES,
                                    minimum_bin_examples=25, embargo_hours=EMBARGO_HOURS,
                                    final_grace_hours=FINAL_GRACE_HOURS, minimum_brier_improvement=0.001,
                                    game_stability_multiplier=2.6),
                  summary=summary, cohorts=reports)
    return state, report, mappings
