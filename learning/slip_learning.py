"""Prospective paper-slip comparisons using already captured, exact-line evidence.

This module makes no requests and places no entries. An unvalidated probability
can produce a clearly labelled paper scenario; it can never qualify a pick.
Published base payouts are scenarios, never evidence of an offered payout.
Only the first observation of each daily comparison strategy is frozen. Finals
can append settlement revisions but cannot rewrite its selection or prediction.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import itertools
import json
import math
from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

from . import market_reference, slip_math, quote_currentness, slip_review


SCHEMA = "DAMES_SLIP_VALUE_V1"
LEDGER_SCHEMA = "DAMES_PAPER_SLIPS_V1"
STRATEGY_VERSION = "exact_line_cross_game_v1"
MAX_CANDIDATES = 12
STRESS_DROP = 0.02
UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
SPORTS = ("NBA", "NFL")
INTEGER_STATS = frozenset({
    "PTS", "REB", "AST", "PRA", "REC", "REC_YDS", "TGT", "RUSH_ATT",
    "RUSH_YDS", "RUSH_REC_YDS", "PASS_ATT", "PASS_CMP", "PASS_YDS",
    "PASS_TD", "PASS_INT", "PASS_RUSH_YDS", "ANY_TD", "Longest Reception",
    "Longest Rush", "Longest Completion", "Kicking Points", "FG Made",
})


def moment(value):
    try:
        value = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return value.astimezone(UTC) if value.tzinfo else None
    except (TypeError, ValueError):
        return None


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def probability(value):
    return number(value) and 0 <= value <= 1


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def format_label(key):
    size, kind = key.split("_")
    return f"{size}-pick {kind.title()}"


def _event(leg):
    return (leg.get("sport"), leg.get("fixture") or leg.get("game"), leg.get("start"))


def _identity(q):
    """Exact contract identity; a newer quote cannot change an existing leg."""
    return dict(sport=q["sport"], game=str(q["game"]), fixture=q.get("fixture", q["game"]),
                start=moment(q["start"]).isoformat(), team=q["team"], pid=str(q["pid"]),
                stat=q["stat"], line=float(q["line"]), side=q["side"], bookmaker="prizepicks",
                period=q["period"], quote_id=q["quote_id"], observed=moment(q["observed"]).isoformat())


def _cohort(q):
    prefix = q["sport"] + " " + q["stat"]
    if isinstance(q.get("cohort"), str) and q["cohort"].startswith("v1|"):
        expected = "v1|" + prefix + "|" + str(q.get("chosen"))
        if q.get("chosen") == "E":
            expected += "|" + str(q.get("revision"))
        if q.get("probability_revision"):
            expected += "|" + str(q["probability_revision"])
        return expected
    return prefix + "|" + str(q.get("source_model"))


def _candidate(q, report, now, current_quotes=None):
    """Return (leg or None, audit). Data eligibility and wagering qualification differ."""
    sport = q.get("sport", "unknown")
    sport = sport if isinstance(sport, str) else "unknown"
    audit = {k: q.get(k) for k in ("sport", "game", "player", "pid", "stat", "line", "side")}
    audit["sport"] = sport
    reasons = []
    required = ("game", "team", "pid", "player", "stat", "quote_id", "source", "cohort", "period")
    if sport not in SPORTS or any(not isinstance(q.get(k), str) or not q[k] for k in required):
        reasons.append("missing_identity_or_provenance")
    if q.get("is_standard") is not True or q.get("bookmaker") != "prizepicks" or q.get("period") != "full_game":
        reasons.append("not_exact_standard_full_game_line")
    if not number(q.get("line")) or q["line"] < 0 or type(q.get("side")) is not int or q["side"] not in (-1, 1):
        reasons.append("invalid_line_or_direction")
    if "fixture" in q and (not isinstance(q["fixture"], str) or not q["fixture"]):
        reasons.append("invalid_fixture_identity")
    start, observed, captured = (moment(q.get(k)) for k in ("start", "observed", "capture"))
    if current_quotes is None:
        current_quotes = quote_currentness.index(report.get("quote_currentness"), now)
    line_currentness = quote_currentness.observation(q, now, current_quotes)
    latest_observed = quote_currentness.observed_at(q, now, current_quotes)
    if not start or not observed or not captured or not observed <= captured <= now < start:
        reasons.append("not_fresh_pregame_evidence")
    elif line_currentness["status"] == "saved_only":
        reasons.append("line_absent_from_latest_verified_response")
    elif not latest_observed or now - latest_observed >= dt.timedelta(minutes=30 if sport == "NBA" else 720):
        reasons.append("stale_quote")
    models, chosen = q.get("models", {}), q.get("chosen")
    projection = models.get(chosen) if isinstance(models, dict) and isinstance(chosen, str) and chosen in ("A", "B", "C", "D", "E") else None
    if not number(projection) or not number(q.get("line")) or type(q.get("side")) is not int or q["side"] not in (-1, 1) or (projection - q["line"]) * q["side"] <= 0:
        reasons.append("model_direction_mismatch")
    expected = _cohort(q) if sport in SPORTS and isinstance(q.get("stat"), str) else None
    if (q.get("cohort") != expected or q.get("probability_cohort") != q.get("cohort")
            or type(q.get("probability_side")) is not int or q.get("probability_side") != q.get("side")
            or not number(q.get("probability_line")) or q.get("probability_line") != q.get("line")
            or q.get("probability_model") != chosen):
        reasons.append("probability_identity_mismatch")
    if not probability(q.get("p")):
        reasons.append("missing_original_probability")
    push = q.get("push_probability")
    # An integer-valued statistic cannot tie a noninteger line. Other missing
    # push masses remain unknown; they are never silently counted as losses.
    if push is None and isinstance(q.get("stat"), str) and q["stat"] in INTEGER_STATS and number(q.get("line")) and not float(q["line"]).is_integer():
        push = 0.0
    if not probability(push) or (probability(q.get("p")) and q["p"] + (push or 0) > 1 + 1e-9):
        reasons.append("unknown_or_inconsistent_push_probability")
    upstream_reasons = q.get("reasons") if isinstance(q.get("reasons"), list) else []
    if not isinstance(q.get("reasons"), list) or not all(isinstance(x, str) for x in upstream_reasons):
        reasons.append("missing_upstream_decision")
    if (not isinstance(q.get("context"), dict) or not isinstance(q.get("context", {}).get("flags"), list)
            or not all(isinstance(x, str) for x in q.get("context", {}).get("flags", []))):
        reasons.append("missing_upstream_context")
    if "research_only" in q and type(q["research_only"]) is not bool:
        reasons.append("invalid_research_classification")
    if q.get("probability_revision") is not None and (not isinstance(q["probability_revision"], str) or not q["probability_revision"]):
        reasons.append("invalid_probability_revision")
    flags = q.get("context", {}).get("flags", []) if isinstance(q.get("context"), dict) else []
    flags = flags if isinstance(flags, list) else []
    if "availability" in flags or "availability" in upstream_reasons:
        reasons.append("availability_hold")
    if reasons:
        return None, dict(audit, eligible=False, qualified=False, reasons=sorted(set(reasons)))

    calibrations = report.get("calibration", {})
    cohort = calibrations.get(q["cohort"], {}) if isinstance(calibrations, dict) else {}
    cohort = cohort if isinstance(cohort, dict) else {}
    calibrated = q.get("calibrated")
    qualified = (cohort.get("validated") is True and probability(calibrated)
                 and calibrated >= 0.56 and calibrated + push <= 1 + 1e-9
                 and not q["reasons"] and q.get("research_only") is not True
                 and not (sport == "NBA" and q.get("provider_start")))
    holds = list(q["reasons"])
    if cohort.get("validated") is not True:
        holds.append("cohort_calibration_unvalidated")
    if not probability(calibrated):
        holds.append("calibration_pending")
    elif calibrated < 0.56:
        holds.append("below_existing_56_percent_gate")
    elif calibrated + push > 1 + 1e-9:
        holds.append("calibration_push_inconsistent")
    if q.get("research_only") is True or (sport == "NBA" and q.get("provider_start")):
        holds.append("upstream_research_only")
    identity = _identity(q)
    leg = dict(identity, leg_id=digest(identity), player_id=str(q["pid"]), player=q["player"],
               source=q["source"], capture=captured.isoformat(), projection=projection,
               model=chosen, model_revision=q.get("revision"), probability_revision=q.get("probability_revision"), cohort=q["cohort"],
               raw_probability=float(q["p"]), calibrated_probability=calibrated,
               p=float(q["p"]), push_probability=float(push), qualified=qualified,
               line_currentness=line_currentness,
               quote_identity={k: q.get(k) for k in quote_currentness.IDENTITY_FIELDS},
               qualification_reasons=sorted(set(holds)), market_reference=copy.deepcopy(q.get("market_reference", {"status": "unavailable"})))
    return leg, dict(audit, leg_id=leg["leg_id"], eligible=True, qualified=qualified,
                     calibration_verified=cohort.get("validated") is True, reasons=leg["qualification_reasons"])


def _deduplicate(legs):
    groups = defaultdict(list)
    for leg in legs:
        groups[(*_event(leg), leg["team"], leg["pid"], leg["stat"])].append(leg)
    selected, duplicates, conflicts = [], 0, []
    for key, values in sorted(groups.items()):
        latest = max((x["observed"], x["capture"]) for x in values)
        candidates = [x for x in values if (x["observed"], x["capture"]) == latest]
        unique = {digest(x): x for x in candidates}
        duplicates += len(values) - 1
        if len(unique) != 1:
            conflicts.extend(x["leg_id"] for x in candidates)
        else:
            selected.append(next(iter(unique.values())))
    return selected, duplicates, conflicts


def _evaluate(legs, fmt, vector, reverted=None, stress=0.0):
    probabilities = [max(0.0, leg["p"] - stress) for leg in legs]
    if all(leg["push_probability"] == 0 for leg in legs):
        return slip_math.evaluate(probabilities, vector)
    states = [{"win": p, "loss": max(0.0, 1.0 - p - leg["push_probability"]),
               "tie": leg["push_probability"]} for p, leg in zip(probabilities, legs)]
    return slip_math.evaluate_states(states, fmt, teams=[x["team"] for x in legs],
                                    payout_vector=vector, reverted_payouts=reverted)


def _bound_quote(quote, legs, fmt, now):
    """Check a receipt's contract and time without assuming tie reversions."""
    if (not isinstance(quote, dict) or not isinstance(legs, (list, tuple))
            or not isinstance(fmt, str) or fmt not in slip_math.BASE_PAYOUTS
            or len(legs) != int(fmt[0]) or any(not isinstance(leg, dict) for leg in legs)):
        return None
    captures = [moment(leg.get("capture")) for leg in legs]
    starts = [moment(leg.get("start")) for leg in legs]
    if (not all(captures) or not all(starts)
            or any(not isinstance(leg.get("leg_id"), str) or not leg["leg_id"] for leg in legs)):
        return None
    at = moment(quote.get("observed_at"))
    ids = quote.get("leg_ids")
    if (quote.get("verified") is not True or quote.get("offered") is not True
            or quote.get("format") != fmt or not isinstance(quote.get("id"), str) or not quote["id"]
            or not isinstance(quote.get("source"), str) or not quote["source"] or not at
            or not isinstance(ids, list) or not all(isinstance(uid, str) and uid for uid in ids)
            or len(ids) != len(legs) or len(set(ids)) != len(ids)
            or not max(captures) <= at <= now
            or now - at >= dt.timedelta(minutes=30) or at >= min(starts)
            or sorted(ids) != sorted(x["leg_id"] for x in legs)):
        return None
    try:
        # Validate the original gross schedule separately: an unknown adjusted
        # tie schedule on a newer offer must not resurrect an older offer.
        slip_math.evaluate([0.5] * len(legs), quote["payout_vector"])
        by_id = {x["leg_id"]: x for x in legs}
        return [by_id[uid] for uid in ids]
    except (KeyError, TypeError, ValueError):
        return None


def _quote(quote, legs, fmt, now):
    ordered = _bound_quote(quote, legs, fmt, now)
    if ordered is None:
        return None
    try:
        result = _evaluate(ordered, fmt, quote["payout_vector"], quote.get("reverted_payouts"))
    except (KeyError, TypeError, ValueError):
        return None
    return (quote, result, ordered) if result.get("status") == "evaluated" else None


def _latest_quote(receipts, legs, fmt, now):
    """A newer receipt supersedes the same contract's earlier payout.

    Payout shopping among superseded observations creates a nonexistent edge.
    Simultaneous conflicting schedules are ambiguous and are withheld.
    """
    bound = [quote for quote in receipts if _bound_quote(quote, legs, fmt, now) is not None]
    if not bound:
        return None, None
    latest = max(moment(quote["observed_at"]) for quote in bound)
    current = [quote for quote in bound if moment(quote["observed_at"]) == latest]

    def schedule(quote):
        reversions = quote.get("reverted_payouts") or {}
        indexed = isinstance(reversions, dict) and any(isinstance(key, str) and "@" in key for key in reversions)
        return dict(payout_vector=quote["payout_vector"], reverted_payouts=reversions,
                    leg_ids=quote["leg_ids"] if indexed else sorted(quote["leg_ids"]))

    first = schedule(current[0])
    if any(schedule(quote) != first for quote in current[1:]):
        return None, "conflicting_payout_receipts"
    return min(current, key=lambda quote: (quote["source"], quote["id"])), None


def _comparison(legs, fmt, now, quote=None):
    legs = sorted(copy.deepcopy(legs), key=lambda x: x["leg_id"])
    quoted = _quote(quote, legs, fmt, now) if quote else None
    if quoted:
        # Index-specific reversion receipts refer to the offered leg order.
        legs = quoted[2]
    vector = list(quoted[0]["payout_vector"] if quoted else slip_math.BASE_PAYOUTS[fmt])
    reverted = quoted[0].get("reverted_payouts") if quoted else None
    evaluation = quoted[1] if quoted else _evaluate(legs, fmt, vector)
    if evaluation.get("status") != "evaluated":
        return None
    stress = _evaluate(legs, fmt, vector, reverted, STRESS_DROP)
    selected_methods = [x for x in legs if x.get("probability_kind") == "method_selected"]
    method_verified = bool(selected_methods) and all(
        isinstance(x.get("method_decision"), dict)
        and x["method_decision"].get("promoted") is True
        and x["method_decision"].get("eligible") is True
        and x["method_decision"].get("leg_id") == x["leg_id"]
        and x["method_decision"].get("selected_probability") == x["p"]
        and x["method_decision"].get("selected_push_probability") == x["push_probability"]
        for x in selected_methods)
    calibration_verified = all(x["qualified"] and (x.get("probability_kind") == "calibrated"
        or x.get("probability_kind") == "method_selected" and method_verified) for x in legs)
    offered = quoted is not None
    qualifies = (calibration_verified and offered and evaluation["expected_net_return"] > 0
                 and stress.get("status") == "evaluated" and stress["expected_net_return"] > 0)
    strategy = ("selected_method_probability" if method_verified and calibration_verified else
                "calibrated_probability" if calibration_verified else "raw_probability")
    if offered:
        strategy += "_offered_payout"
    return dict(sport=legs[0]["sport"], format=fmt, format_label=format_label(fmt),
                strategy=strategy, status="qualified" if qualifies else "research",
                research_only=not qualifies, recommendation=qualifies, legs=legs,
                expected_return=evaluation["expected_net_return"], **{k: evaluation.get(k) for k in (
                    "expected_net_return", "expected_gross_return", "profit_probability", "any_return_probability",
                    "partial_return_probability", "loss_probability", "full_loss_probability", "break_even_probability", "variance", "stddev")},
                payouts={str(k): value for k, value in enumerate(vector)}, payout_vector=vector,
                payout_version=slip_math.PAYOUT_VERSION, payout_verified=offered,
                payout_source=quoted[0]["source"] if quoted else "Published standard base payout scenario",
                payout_quote=copy.deepcopy(quoted[0]) if quoted else None,
                calibration_verified=calibration_verified, method_selection_verified=method_verified,
                independence_assumed=True,
                dependency_status="cross_game_independence_assumed",
                assumes_no_dnp_or_reboot=True,
                stress={"kind": "sensitivity_scenario_not_confidence_interval", "probability_drop": STRESS_DROP,
                        "status": stress.get("status"), "expected_return": stress.get("expected_net_return")},
                pass_reasons=[] if qualifies else (["payout_not_verified"] if not offered else [])
                    + ([] if calibration_verified else ["probabilities_not_validated"])
                    + (["nonpositive_or_fragile_expected_return"] if stress.get("expected_net_return", -1) <= 0 else []))


def _search(pool, fmt, now, quotes):
    n = int(fmt[0])
    ordered = sorted(pool, key=lambda x: (-x["p"], x["leg_id"]))
    # Reserve room for distinct games before adding alternate markets. A board
    # with many props in one game must not crowd out other available fixtures.
    bounded, seen_games, seen_players = [], set(), set()
    for leg in ordered:
        if _event(leg) not in seen_games and leg["pid"] not in seen_players:
            bounded.append(leg)
            seen_games.add(_event(leg))
            seen_players.add(leg["pid"])
            if len(bounded) == MAX_CANDIDATES:
                break
    if len(bounded) < MAX_CANDIDATES:
        included = {x["leg_id"] for x in bounded}
        bounded += [x for x in ordered if x["leg_id"] not in included][:MAX_CANDIDATES-len(bounded)]
    best, offered_best, evaluated = None, None, 0
    receipt_holds = Counter()
    for combo in itertools.combinations(bounded, n):
        # Shared-game dependence is not estimated here. No same-player props,
        # including different statistics or different versions of a line.
        if len({x["game"] for x in combo}) != n or len({_event(x) for x in combo}) != n or len({x["pid"] for x in combo}) != n or len({x["team"] for x in combo}) < 2:
            continue
        candidate = _comparison(combo, fmt, now)
        if candidate:
            evaluated += 1
            if best is None or candidate["expected_return"] > best["expected_return"]:
                best = candidate
        ids = sorted(x["leg_id"] for x in combo)
        receipt, hold = _latest_quote(quotes.get((fmt, tuple(ids)), []), combo, fmt, now)
        if hold:
            receipt_holds[hold] += 1
        if receipt is not None:
            candidate = _comparison(combo, fmt, now, receipt)
            if candidate and candidate["payout_verified"] and (offered_best is None or (candidate["recommendation"], candidate["expected_return"]) > (offered_best["recommendation"], offered_best["expected_return"])):
                offered_best = candidate
    result = offered_best or best
    if result:
        result["search"] = dict(candidate_cap=MAX_CANDIDATES, candidates_considered=len(bounded),
                                pool_size=len(pool), combinations_evaluated=evaluated, exhaustive=False,
                                payout_receipt_holds=dict(receipt_holds))
    return result


def _selection(record):
    return {k: v for k, v in record.items() if k not in ("selection_digest", "settlement_history")}


def _contracts(record):
    # A fresh quote timestamp on the same future contracts is not a new paper
    # trial. This also prevents an NFL Sunday slip being counted again daily.
    legs = [dict({k: leg.get(k) for k in ("pid", "stat", "line", "side", "period", "model", "model_revision", "cohort")},
                 event=list(_event(leg))) for leg in record["legs"]]
    legs.sort(key=digest)
    return digest(dict(format=record["format"], strategy=record["strategy"], legs=legs))


def _verified_provider_outcome(detail, outcome, leg):
    """Use the same provider-receipt contract at ingestion and restore."""
    return (isinstance(detail, dict) and outcome in ("dnp", "reboot")
            and detail.get("verified") is True and isinstance(detail.get("source"), str)
            and bool(detail["source"]) and detail.get("outcome") == outcome
            and (outcome != "reboot" or leg["side"] == 1))


def _validate_settlements(record, now):
    """Restore only results supported by the original, chronological receipts."""
    prior = moment(record["frozen_at"])
    last_start = max(moment(leg["start"]) for leg in record["legs"])
    for revision, entry in enumerate(record["settlement_history"], 1):
        if not isinstance(entry, dict):
            raise ValueError("invalid paper-slip settlement receipt")
        observed = moment(entry.get("observed_at"))
        outcomes, evidence = entry.get("outcomes"), entry.get("evidence")
        if (not observed or not last_start < observed <= now or observed < prior
                or type(entry.get("revision")) is not int or entry["revision"] != revision
                or not isinstance(outcomes, list) or not isinstance(evidence, list)
                or len(outcomes) != len(record["legs"]) or len(evidence) != len(outcomes)):
            raise ValueError("invalid paper-slip settlement chronology or shape")
        for leg, outcome, detail in zip(record["legs"], outcomes, evidence):
            if not isinstance(detail, dict):
                raise ValueError("missing paper-slip outcome evidence")
            if outcome in ("win", "loss", "tie"):
                actual = detail.get("actual")
                if not number(actual) or detail.get("source") != "verified_upstream_final_map":
                    raise ValueError("unverified paper-slip final statistic")
                derived = "tie" if actual == leg["line"] else "win" if (actual-leg["line"])*leg["side"] > 0 else "loss"
                valid = outcome == derived
            elif outcome in ("dnp", "reboot"):
                valid = ((outcome == "dnp" and detail == {"status": "verified_nonparticipant"})
                         or _verified_provider_outcome(detail, outcome, leg))
            else:
                valid = False
            if not valid:
                raise ValueError("paper-slip outcome does not match its evidence")
        quote = record.get("payout_quote") or {}
        expected = slip_math.settle(outcomes, record["format"], teams=[leg["team"] for leg in record["legs"]],
                                   payout_vector=record["payout_vector"], reverted_payouts=quote.get("reverted_payouts"))
        payload = {key: entry.get(key) for key in ("outcomes", "evidence", "result")}
        if entry.get("result") != expected or entry.get("evidence_digest") != digest(payload):
            raise ValueError("invalid or mutated paper-slip settlement result")
        prior = observed


def _restore(ledger, now):
    if ledger is None or ledger == {}:
        return dict(schema=LEDGER_SCHEMA, strategy_version=STRATEGY_VERSION, created_at=now.isoformat(), records=[], candidate_records=[])
    state = copy.deepcopy(ledger)
    if not isinstance(state, dict) or state.get("schema") != LEDGER_SCHEMA or not isinstance(state.get("records"), list):
        raise ValueError("incompatible paper-slip ledger")
    keys, ids = set(), set()
    for record in state["records"]:
        if (not isinstance(record, dict) or record.get("key") in keys or record.get("id") in ids
                or record.get("selection_digest") != digest(_selection(record))
                or not moment(record.get("frozen_at")) or moment(record["frozen_at"]) > now
                or any(moment(record["frozen_at"]) >= moment(x["start"]) for x in record["legs"])
                or not isinstance(record.get("settlement_history"), list)):
            raise ValueError("invalid or mutated frozen paper-slip selection")
        keys.add(record["key"])
        ids.add(record["id"])
        _validate_settlements(record, now)
    state.setdefault("candidate_records", [])
    if not isinstance(state["candidate_records"], list):
        raise ValueError("invalid frozen candidate collection")
    candidate_ids = set()
    for candidate in state["candidate_records"]:
        if (not isinstance(candidate, dict) or candidate.get("id") in candidate_ids
                or candidate.get("selection_digest") != digest({k: v for k, v in candidate.items() if k != "selection_digest"})
                or not moment(candidate.get("frozen_at")) or moment(candidate["frozen_at"]) > now
                or not isinstance(candidate.get("leg"), dict)
                or not moment(candidate["leg"].get("start"))
                or moment(candidate["frozen_at"]) >= moment(candidate["leg"]["start"])
                or candidate.get("id") != _candidate_id(candidate["leg"])):
            raise ValueError("invalid or mutated frozen candidate")
        candidate_ids.add(candidate["id"])
    return state


def _final(leg, finals, now):
    start = moment(leg["start"])
    if now <= start:
        return "pending", None
    key = (leg["sport"], leg.get("fixture", leg["game"]), start, leg["team"], leg["pid"], leg["stat"])
    value = finals.get(key)
    if value is None and leg.get("fixture") != leg["game"]:
        value = finals.get((leg["sport"], leg["game"], start, leg["team"], leg["pid"], leg["stat"]))
    if value == "excluded":
        return "dnp", dict(status="verified_nonparticipant")
    if number(value):
        outcome = "tie" if value == leg["line"] else "win" if (value - leg["line"]) * leg["side"] > 0 else "loss"
        return outcome, dict(actual=value, source="verified_upstream_final_map")
    if isinstance(value, dict) and _verified_provider_outcome(value, value.get("outcome"), leg):
        return value["outcome"], copy.deepcopy(value)
    return "pending", None


def _grade(record, finals, now):
    outcomes, evidence = zip(*(_final(x, finals, now) for x in record["legs"]))
    if "pending" in outcomes:
        return
    quote = record.get("payout_quote") or {}
    result = slip_math.settle(list(outcomes), record["format"], teams=[x["team"] for x in record["legs"]],
                             payout_vector=record["payout_vector"], reverted_payouts=quote.get("reverted_payouts"))
    observation = dict(outcomes=list(outcomes), evidence=list(evidence), result=result)
    receipt = digest(observation)
    history = record["settlement_history"]
    if not history or history[-1]["evidence_digest"] != receipt:
        history.append(dict(observation, observed_at=now.isoformat(), evidence_digest=receipt, revision=len(history) + 1))


def _performance(records):
    def summarize(rows):
        settled = [x["settlement_history"][-1]["result"] for x in rows if x["settlement_history"] and x["settlement_history"][-1]["result"].get("status") == "settled"]
        net = math.fsum(x["net_return"] for x in settled)
        return dict(entries=len(rows), settled=len(settled), open=len(rows)-len(settled), net_units=net,
                    roi=net / len(settled) if settled else None,
                    profit_rate=sum(x["gross_return"] > 1 for x in settled) / len(settled) if settled else None,
                    any_return_rate=sum(x["gross_return"] > 0 for x in settled) / len(settled) if settled else None,
                    partial_returns=sum(0 < x["gross_return"] < 1 for x in settled),
                    refunds=sum(x.get("refunded") is True for x in settled),
                    break_even_returns=sum(x["gross_return"] == 1 and x.get("refunded") is not True for x in settled),
                    settlement_revisions=sum(max(0, len(x["settlement_history"])-1) for x in rows))
    result = {}
    for sport in SPORTS:
        selected = [r for r in records if r["sport"] == sport]
        result[sport] = dict(summarize(selected), by_format=[dict(format=fmt, format_label=format_label(fmt),
            **summarize([x for x in selected if x["format"] == fmt])) for fmt in slip_math.BASE_PAYOUTS],
            by_strategy={s: summarize([x for x in selected if x["strategy"] == s]) for s in sorted({x["strategy"] for x in selected})},
            overlap_note="Formats reuse legs and games. These are overlapping one-unit paper comparisons, not independent bets or a validated bankroll strategy.")
    return result


def _candidate_id(leg):
    identity = dict(event=list(_event(leg)), player=leg["pid"], stat=leg["stat"],
                       model=leg["model"], revision=leg["model_revision"], cohort=leg["cohort"],
                       probability_kind=leg.get("probability_kind", "raw"))
    if leg.get("probability_kind") == "method_selected":
        choice = leg.get("method_decision", {})
        identity.update(selected_method=choice.get("selected_method"), method_version=choice.get("model_version"))
    return digest(identity)


def _freeze_candidates(state, eligible, comparisons, now):
    """Capture current eligible evidence only; no reconstruction from old slips."""
    selected = {(leg["leg_id"], leg["probability_kind"]) for row in comparisons for leg in row["legs"]}
    existing = {x["id"] for x in state["candidate_records"]}
    for raw in sorted(eligible, key=lambda x: x["leg_id"]):
        versions = [("raw", raw["raw_probability"])]
        calibrated = raw.get("calibrated_probability")
        if probability(calibrated) and calibrated + raw["push_probability"] <= 1 + 1e-9:
            versions.append(("calibrated", calibrated))
        for kind, p in versions:
            leg = dict(copy.deepcopy(raw), p=p, probability_kind=kind)
            uid = _candidate_id(leg)
            if uid in existing:
                continue
            record = dict(id=uid, frozen_at=now.isoformat(), leg=leg,
                qualified_at_freeze=leg["qualified"] and kind == "calibrated",
                selected_at_freeze=(leg["leg_id"], kind) in selected,
                qualification_reasons=leg["qualification_reasons"])
            record["selection_digest"] = digest(record)
            state["candidate_records"].append(record)
            existing.add(uid)
    state["candidate_records"].sort(key=lambda x: (x["frozen_at"], x["id"]))


def _quality_pool(first, finals, now):
    groups = defaultdict(list)
    pairs = defaultdict(list)
    exclusions = Counter()
    decisions = defaultdict(lambda: Counter(examples=0, wins=0, losses=0, pushes=0))
    for item in first.values():
        leg, frozen = item["leg"], item["frozen_at"]
        outcome, _ = _final(leg, finals, now)
        if outcome in ("pending", "dnp", "reboot"):
            exclusions[outcome] += 1
            continue
        cohort = leg["sport"] + "|" + leg["cohort"] + "|" + leg.get("probability_kind", "raw")
        if leg.get("probability_kind") == "method_selected":
            choice = leg.get("method_decision", {})
            cohort += "|" + str(choice.get("selected_method")) + "|" + str(choice.get("model_version"))
        groups[cohort].append((leg, outcome))
        for category in ("qualified_at_freeze" if item.get("qualified_at_freeze") else "held_at_freeze",
                         "selected_at_freeze" if item.get("selected_at_freeze") else "not_selected_at_freeze"):
            decisions[category]["examples"] += 1
            decisions[category][{"win": "wins", "loss": "losses", "tie": "pushes"}[outcome]] += 1
        reference = leg.get("market_reference")
        if (isinstance(reference, dict) and reference.get("status") == "matched"
                and reference.get("exact_line") is True and probability(reference.get("probability"))
                and moment(reference.get("observed_at")) and moment(reference["observed_at"]) <= moment(frozen)):
            pairs[cohort].append(dict(candidate_id=_candidate_id(leg), frozen_at=frozen, start=leg["start"],
                settled_at=now.isoformat(), sport=leg["sport"], game=leg.get("fixture") or leg["game"],
                won=int(outcome == "win"), model_probability=leg["p"], market_probability=reference["probability"]))
    result = {}
    for cohort, rows in sorted(groups.items()):
        wins = sum(outcome == "win" for _, outcome in rows)
        pushes = sum(outcome == "tie" for _, outcome in rows)
        mean = math.fsum(leg["p"] for leg, _ in rows) / len(rows)
        result[cohort] = dict(examples=len(rows), games=len({_event(leg) for leg, _ in rows}),
            wins=wins, losses=len(rows)-wins-pushes, pushes=pushes, mean_probability=mean,
            unconditional_win_rate=wins/len(rows), hit_rate=wins/(len(rows)-pushes) if len(rows)>pushes else None,
            brier=math.fsum((leg["p"]-int(outcome=="win"))**2 for leg,outcome in rows)/len(rows),
            calibration_gap=wins/len(rows)-mean, validated=False)
    paired = {key: market_reference.paired_scores(rows) for key, rows in sorted(pairs.items())}
    count = sum(x["samples"] for x in paired.values())
    return dict(groups=result, exclusions=dict(exclusions), distinct_first_predictions=len(first),
        decision_groups={k: dict(v) for k, v in sorted(decisions.items())},
        market_comparison=dict(status="diagnostic_only" if count else "insufficient_matched_final_pairs",
            samples=count, by_cohort=paired, automatically_promoted=False,
            reason="Model and market scored on identical frozen cases" if count else "No frozen exact-line market references with verified finals",
            note="Raw and calibrated model cohorts are separate comparisons, not additional independent games."))


def _probability_quality(candidate_records, records, finals, now):
    candidates = {x["id"]: x for x in candidate_records}
    selected = {}
    for record in sorted(records, key=lambda x: (x["frozen_at"], x["id"])):
        for leg in record["legs"]:
            selected.setdefault(_candidate_id(leg), dict(leg=leg, frozen_at=record["frozen_at"],
                qualified_at_freeze=record["calibration_verified"], selected_at_freeze=True))
    all_quality = _quality_pool(candidates, finals, now)
    selected_quality = _quality_pool(selected, finals, now)
    return dict(all_quality, candidate_pool=all_quality, selected_pool=selected_quality,
        selected_groups=selected_quality["groups"],
        note="Prospective descriptive diagnostics only. All eligible candidates, including held and unselected cases, are frozen separately from selected slips. First observations are immutable; repeated quotes and overlapping slip copies never increase a cohort's sample size. Pushes are nonwins for unconditional scoring. No retrospective probability reconstruction or automatic calibration promotion.")


def _payout_receipts(value):
    if value is None:
        return [], []
    if isinstance(value, dict):
        if value.get("schema") != "DAMES_PAYOUT_QUOTES_V1" or not isinstance(value.get("quotes"), list):
            return [], ["invalid_payout_quote_envelope"]
        value = value["quotes"]
    if not isinstance(value, list):
        return [], ["invalid_payout_quote_collection"]
    valid, rejected = [], []
    for quote in value:
        if not isinstance(quote, dict) or not isinstance(quote.get("format"), str) or quote["format"] not in slip_math.BASE_PAYOUTS or not isinstance(quote.get("leg_ids"), list) or not all(isinstance(x, str) for x in quote["leg_ids"]):
            rejected.append("invalid_payout_quote_receipt")
        else:
            valid.append(quote)
    return valid, rejected


def build(now, model_report, ledger=None, finals=None, payout_quotes=None):
    """Return (ledger, public report); callers own atomic persistence/publication.

    ``finals`` must be the existing verified final map keyed by
    (sport, fixture-or-game, aware start datetime, team, player id, stat).
    Numeric values are official final statistics; 'excluded' is verified DNP.
    ``payout_quotes`` accepts a list or DAMES_PAYOUT_QUOTES_V1 envelope with
    a quotes list, containing optional already-captured evidence. Every quote needs
    id, source, observed_at, verified=True, offered=True, format, exact leg_ids,
    and gross payout_vector. Its absence never triggers a provider request.
    """
    now = moment(now)
    if not now:
        raise ValueError("now must be timezone-aware")
    state = _restore(ledger, now)
    finals = finals or {}
    malformed_report = not isinstance(model_report, dict)
    model_report = model_report if isinstance(model_report, dict) else {}
    report_time = moment(model_report.get("generated"))
    report_ok = (model_report.get("schema") == "DAMES_LEARNING_V1" and report_time is not None
                 and report_time <= now and now-report_time < dt.timedelta(minutes=90))
    cards = model_report.get("cards", [])
    malformed_cards = not isinstance(cards, list)
    if not isinstance(cards, list):
        cards = []
    audit, eligible, method_choices, review_cards = [], [], {}, {}
    current_quotes = quote_currentness.index(model_report.get("quote_currentness"), now)
    for q in cards:
        if not isinstance(q, dict):
            audit.append(dict(sport="unknown", eligible=False, qualified=False, reasons=["invalid_candidate_record"]))
            continue
        if not report_ok:
            audit.append(dict(sport=q.get("sport", "unknown"), player=q.get("player"), eligible=False, qualified=False, reasons=["stale_or_invalid_model_report"]))
            continue
        leg, evidence = _candidate(q, model_report, now, current_quotes)
        audit.append(evidence)
        if leg:
            eligible.append(leg)
            # Same source identity with different original evidence is ambiguous
            # to the shadow reviewers, even if the existing baseline accepts it.
            uid = leg["leg_id"]
            if uid not in review_cards:
                review_cards[uid] = q
            elif review_cards[uid] != q:
                review_cards[uid] = None
            if model_report.get("method_selection") is not None:
                from . import method_selection
                selected = method_selection.decision_for_card(q, model_report, now)
                if selected is not None and selected.get("promoted") is True:
                    method_choices[leg["leg_id"]] = selected
    eligible, duplicates, conflicts = _deduplicate(eligible)
    conflict_set = set(conflicts)
    for row in audit:
        if row.get("leg_id") in conflict_set:
            row.update(eligible=False, qualified=False, reasons=["conflicting_same_time_quote"])
    quote_index = defaultdict(list)
    receipts, receipt_reasons = _payout_receipts(payout_quotes)
    for quote in receipts:
        quote_index[quote["format"], tuple(sorted(quote["leg_ids"]))].append(quote)
    comparisons, reasons, coverage = [], Counter(), {}
    for reason in receipt_reasons:
        reasons["all", reason] += 1
    if malformed_report or not report_ok:
        reasons["all", "stale_or_invalid_model_report"] += 1
    if malformed_cards:
        reasons["all", "invalid_model_report_cards"] += 1
    for row in audit:
        for reason in row["reasons"]:
            sport = row.get("sport", "unknown")
            reasons[sport if isinstance(sport, str) else "unknown", reason] += 1
    for sport in SPORTS:
        pool = [x for x in eligible if x["sport"] == sport]
        qualified = [x for x in pool if x["qualified"]]
        coverage[sport] = dict(candidates=sum(q.get("sport") == sport for q in cards if isinstance(q, dict)),
            eligible=len(pool), calibrated=len(qualified), qualified=len(qualified),
            excluded=sum(q.get("sport") == sport and not q["eligible"] for q in audit),
            distinct_games=len({_event(x) for x in pool}))
        for fmt in slip_math.BASE_PAYOUTS:
            n = int(fmt[0])
            selected_pool = qualified if len({_event(x) for x in qualified}) >= n else pool
            calibrated = selected_pool is qualified
            prepared = []
            for original in selected_pool:
                leg = dict(original, p=original["calibrated_probability"] if calibrated else original["raw_probability"],
                           probability_kind="calibrated" if calibrated else "raw")
                selected = method_choices.get(original["leg_id"]) if calibrated else None
                if selected is not None:
                    leg.update(p=selected["selected_probability"], push_probability=selected["selected_push_probability"],
                               original_push_probability=original["push_probability"],
                               probability_kind="method_selected", method_decision=copy.deepcopy(selected))
                prepared.append(leg)
            comparison = _search(prepared, fmt, now, quote_index)
            if comparison:
                comparisons.append(comparison)
                for code, count in comparison["search"].get("payout_receipt_holds", {}).items():
                    reasons[sport, code] += count
            else:
                enough = len({_event(x) for x in prepared}) >= n and len({x["pid"] for x in prepared}) >= n
                reasons[sport, "unresolved_settlement_probabilities" if enough else "insufficient_independent_game_candidates"] += 1
    recommendation = {sport: None for sport in SPORTS}
    for sport in SPORTS:
        matches = [x for x in comparisons if x["sport"] == sport and x["recommendation"]]
        if matches:
            recommendation[sport] = max(matches, key=lambda x: x["expected_return"])
        else:
            reasons[sport, "no_qualified_positive_value_slip"] += 1
    # Independent shadow review runs only on already-selected baseline comparisons.
    # Never use review decisions to rank/select baseline candidates.
    current_reviews = [slip_review.review(x, review_cards, model_report, now) for x in comparisons]
    keys = {x["key"] for x in state["records"]}
    contracts = {_contracts(x) for x in state["records"]}
    local_day = str(now.astimezone(ET).date())
    for comparison, review in zip(comparisons, current_reviews):
        key = "|".join((local_day, comparison["sport"], comparison["format"], comparison["strategy"], STRATEGY_VERSION))
        contract = _contracts(comparison)
        if key in keys or contract in contracts:
            continue
        record = dict(copy.deepcopy(comparison), key=key, id=digest(key), frozen_at=now.isoformat(),
                      strategy_version=STRATEGY_VERSION, stake_units=1.0, five_review=review)
        record["selection_digest"] = digest(record)
        record["settlement_history"] = []
        state["records"].append(record)
        keys.add(key)
        contracts.add(contract)
    for record in state["records"]:
        _grade(record, finals, now)
    _freeze_candidates(state, eligible, comparisons, now)
    state["records"].sort(key=lambda x: (x["frozen_at"], x["key"]))
    public_slips = [dict(r, settlement=r["settlement_history"][-1]["result"] if r["settlement_history"] else {"status": "pending"}) for r in state["records"]]
    public = dict(schema=SCHEMA, generated=now.isoformat(), strategy_version=STRATEGY_VERSION,
        research_only=True, source_generated=model_report.get("generated"), coverage=coverage,
        method_selection_generated=(model_report["method_selection"].get("generated")
            if isinstance(model_report.get("method_selection"), dict) else None),
        pass_reasons=[dict(sport=sport, code=reason, message=reason.replace("_", " "), count=count) for (sport, reason), count in sorted(reasons.items())],
        candidates=audit, repeated_observations=duplicates, conflicting_observations=len(conflicts),
        comparisons=comparisons, recommendation=recommendation, slips=public_slips,
        five_review=slip_review.summarize(current_reviews, state["records"], now),
        performance=_performance(state["records"]), probability_quality=_probability_quality(state["candidate_records"], state["records"], finals, now),
        payout_receipts=dict(received=len(receipts), rejected=len(receipt_reasons),
            status="invalid_receipts_withheld" if receipt_reasons else "available_for_exact_match" if receipts else "unavailable"),
        notices=["Paper comparisons only; no entries are submitted.",
            "Published base multipliers are hypothetical until the exact offered payout is verified.",
            "Different-game legs assume independence; same-game and repeated-player combinations are withheld.",
            "The two-percentage-point stress is a sensitivity example, not a confidence bound.",
            "Expected returns depend on probability accuracy. An unvalidated estimate cannot become a recommendation.",
            "Selected market or blend probabilities require current future-test evidence and retain the original model estimates separately.",
            "Only the first daily comparison per sport, format and strategy is frozen. Later display updates do not rewrite it.",
            "Refreshing the same future contracts on a later day does not create another paper trial.",
            "Format comparisons reuse legs; cumulative paper units are not independent bankroll results.",
            "DNP and reboot probabilities are not estimated. Verified final exclusions change settlement according to the payout rules."])
    return state, public

