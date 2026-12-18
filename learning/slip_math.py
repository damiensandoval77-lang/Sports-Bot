"""Exact, provider-free payout arithmetic for standard PrizePicks player slips.

The base schedule is a *scenario*, not a quote for an actual entry. Callers must
retain the entry's offered payout and verify eligibility before recommending it.
``evaluate`` assumes independent, binary win/loss legs. Integer lines with push
mass must use ``evaluate_states``; known ties must never become losses or wins.

Settlement source: https://www.prizepicks.com/help-center/dnps-reboots-and-ties
Payout source: https://www.prizepicks.com/help-center/payouts (2026-12-10).
An authoritative ``reboot`` is accepted as an outcome; this module never infers
one from an injury, participation, minutes played, or a selected side.

``reverted_payouts`` maps a smaller format to its verified gross-return vector.
An optional ``format@0,2,4`` key applies only to those retained original indices
and takes precedence over the format-only key. For a single tie in a two-leg
slip, ``2_power:tie`` / ``2_flex:tie`` contain (loss_return, win_return); an index
suffix then identifies the one non-tied leg. A format-only key is the caller's
explicit assertion that its quote applies to every such reversion of this slip.
Adjusted payouts never silently fall back to the standard reversion schedule.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from itertools import product
from numbers import Real
from typing import Any


PAYOUT_VERSION = "prizepicks-standard-2026-12-10"
BASE_PAYOUTS = {
    "2_power": (0.0, 0.0, 3.0),
    "3_power": (0.0, 0.0, 0.0, 6.0),
    "4_power": (0.0, 0.0, 0.0, 0.0, 10.0),
    "5_power": (0.0, 0.0, 0.0, 0.0, 0.0, 20.0),
    "6_power": (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 37.5),
    "2_flex": (0.0, 0.5, 2.0),
    "3_flex": (0.0, 0.0, 1.0, 3.0),
    "4_flex": (0.0, 0.0, 0.0, 1.5, 6.0),
    "5_flex": (0.0, 0.0, 0.0, 0.4, 2.0, 10.0),
    "6_flex": (0.0, 0.0, 0.0, 0.0, 0.4, 2.0, 25.0),
}
_STATES = frozenset({"win", "loss", "tie", "push", "dnp", "reboot", "pending"})
_VOIDS = frozenset({"dnp", "reboot"})
_SUM_TOLERANCE = 1e-9
_METRICS = (
    "expected_gross_return", "expected_net_return", "profit_probability",
    "any_return_probability", "full_loss_probability", "partial_return_probability", "loss_probability",
    "break_even_probability", "variance", "stddev",
)


def _items(values: Iterable[Any], name: str) -> list[Any]:
    if isinstance(values, (str, bytes, Mapping)):
        raise ValueError(f"{name} must be a sequence, not text or a mapping")
    try:
        return list(values)
    except TypeError as exc:
        raise ValueError(f"{name} must be an iterable sequence") from exc


def _number(value: Any, name: str, *, probability: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must contain real numbers, not booleans or text")
    value = float(value)
    if not math.isfinite(value) or value < 0 or (probability and value > 1):
        limit = "finite numbers between 0 and 1" if probability else "finite nonnegative numbers"
        raise ValueError(f"{name} must contain {limit}")
    return value


def _probabilities(values: Iterable[float], name: str) -> list[float]:
    return [_number(value, name, probability=True) for value in _items(values, name)]


def _distribution(values: Iterable[float], name: str) -> list[float]:
    result = _probabilities(values, name)
    total = math.fsum(result)
    if not result or not math.isclose(total, 1.0, abs_tol=_SUM_TOLERANCE, rel_tol=0):
        raise ValueError(f"{name} must sum to one")
    # Remove only floating-point accumulation error, never missing outcome mass.
    return [value / total for value in result]


def _payouts(values: Iterable[float], length: int) -> list[float]:
    result = [_number(value, "payout_vector") for value in _items(values, "payout_vector")]
    if len(result) != length:
        raise ValueError(f"payout_vector must have {length} entries, indexed by win count")
    return result


def _format(format_key: str) -> tuple[int, str]:
    if not isinstance(format_key, str) or format_key not in BASE_PAYOUTS:
        raise ValueError("format_key must name a supported standard power or flex format")
    count, kind = format_key.split("_")
    return int(count), kind


def hit_distribution(probabilities: Iterable[float]) -> list[float]:
    """Return P(K=k) for unequal independent Bernoulli legs, k=0..n.

    The empty product returns [1.0]. This is useful internally; a complete slip
    evaluation still requires at least one leg. Each input is unconditional
    P(win), and this binary helper assumes zero tie/void probability.
    """
    distribution = [1.0]
    for probability in _probabilities(probabilities, "probabilities"):
        updated = [0.0] * (len(distribution) + 1)
        for wins, mass in enumerate(distribution):
            updated[wins] += mass * (1.0 - probability)
            updated[wins + 1] += mass * probability
        distribution = updated
    return distribution


def _metrics(masses: Iterable[float], returns: Iterable[float]) -> dict[str, float]:
    pairs = list(zip(masses, returns))
    try:
        gross = math.fsum(mass * value for mass, value in pairs)
        variance = math.fsum(mass * (value - gross) ** 2 for mass, value in pairs if mass)
    except OverflowError as exc:
        raise ValueError("payout magnitudes exceed supported numerical range") from exc
    if not math.isfinite(gross) or not math.isfinite(variance):
        raise ValueError("payout magnitudes exceed supported numerical range")
    return {
        "expected_gross_return": gross,
        "expected_net_return": gross - 1.0,
        "profit_probability": math.fsum(mass for mass, value in pairs if value > 1),
        "any_return_probability": math.fsum(mass for mass, value in pairs if value > 0),
        "full_loss_probability": math.fsum(mass for mass, value in pairs if value == 0),
        "partial_return_probability": math.fsum(mass for mass, value in pairs if 0 < value < 1),
        "loss_probability": math.fsum(mass for mass, value in pairs if value < 1),
        "break_even_probability": math.fsum(mass for mass, value in pairs if value == 1),
        "variance": variance,
        "stddev": math.sqrt(variance),
    }


def evaluate_joint(
    hit_count_probabilities: Iterable[float], payout_vector: Iterable[float]
) -> dict[str, Any]:
    """Evaluate an explicitly supplied joint distribution of total wins.

    Validation checks probability arithmetic, not empirical credibility. The
    caller is responsible for a defensible joint model. No independence is
    introduced by this helper. Win counts suffice only for binary settlements
    whose payout depends solely on that count.
    """
    masses = _distribution(hit_count_probabilities, "hit_count_probabilities")
    if len(masses) < 2:
        raise ValueError("a slip evaluation requires at least one leg")
    payouts = _payouts(payout_vector, len(masses))
    return_mass: dict[float, list[float]] = defaultdict(list)
    for mass, gross in zip(masses, payouts):
        if mass:
            return_mass[gross].append(mass)
    return {
        "status": "evaluated",
        **_metrics(masses, payouts),
        "outcome_probabilities": masses,
        "payout_vector": payouts,
        "return_distribution": [
            {"gross_return": gross, "probability": math.fsum(probabilities)}
            for gross, probabilities in sorted(return_mass.items())
        ],
        "dependence_assumption": "provided_joint_hit_count_distribution",
    }


def evaluate(probabilities: Iterable[float], payout_vector: Iterable[float]) -> dict[str, Any]:
    """Evaluate independent binary legs against the supplied actual/scenario quote."""
    result = evaluate_joint(hit_distribution(probabilities), payout_vector)
    result["dependence_assumption"] = "independent_binary_legs"
    return result


def break_even(format_key: str) -> float:
    """Equal-leg independent break-even p for a named *base* payout schedule."""
    count, _ = _format(format_key)
    low, high = 0.0, 1.0
    for _ in range(60):
        midpoint = (low + high) / 2
        ev = evaluate([midpoint] * count, BASE_PAYOUTS[format_key])["expected_net_return"]
        if ev < 0:
            low = midpoint
        else:
            high = midpoint
    return (low + high) / 2


def _reversion(format_key: str) -> str | None:
    count, kind = _format(format_key)
    if count == 2:
        return None
    # The official three-pick Flex reverts to two-pick Power, not two-pick Flex.
    return "2_power" if count == 3 and kind == "flex" else f"{count - 1}_{kind}"


def _schedule(
    reverted_payouts: Mapping[str, Iterable[float]] | None, count: int
) -> dict[str, list[float]]:
    if reverted_payouts is None:
        return {}
    if not isinstance(reverted_payouts, Mapping):
        raise ValueError("reverted_payouts must be a mapping of verified format quotes")
    result = {}
    for key, vector in reverted_payouts.items():
        if not isinstance(key, str):
            raise ValueError("reverted_payouts keys must be format names")
        parts = key.split("@")
        if len(parts) > 2:
            raise ValueError("malformed reversion quote key")
        target = parts[0]
        if target in {"2_power:tie", "2_flex:tie"}:
            expected_count, vector_length = 1, 2
        else:
            expected_count, _ = _format(target)
            vector_length = expected_count + 1
        if len(parts) == 2:
            tokens = parts[1].split(",")
            if not all(token.isascii() and token.isdigit() for token in tokens):
                raise ValueError("reversion quote indices must be comma-separated integers")
            indices = [int(token) for token in tokens]
            if (
                len(indices) != expected_count or indices != sorted(set(indices))
                or any(index >= count for index in indices)
                or parts[1] != ",".join(str(index) for index in indices)
            ):
                raise ValueError("reversion quote indices must identify the retained original legs")
        result[key] = _payouts(vector, vector_length)
    return result


def _quote(
    target: str, indices: list[int], schedule: Mapping[str, list[float]], adjusted: bool
) -> list[float] | None:
    specific = target + "@" + ",".join(str(index) for index in indices)
    if specific in schedule:
        return schedule[specific]
    if target in schedule:
        return schedule[target]
    if adjusted:
        return None
    if target in {"2_power:tie", "2_flex:tie"}:
        return [0.0, 1.5]
    return list(BASE_PAYOUTS[target])


def settle(
    outcomes: Iterable[str],
    format_key: str,
    teams: Iterable[str] | None = None,
    payout_vector: Iterable[float] | None = None,
    reverted_payouts: Mapping[str, Iterable[float]] | None = None,
) -> dict[str, Any]:
    """Settle one authoritative outcome vector, or return pending/unresolved.

    ``push`` is accepted as an alias for ``tie``. A tie counts as a player for
    the two-team eligibility rule; DNPs and reboots
    do not. After a void, missing team identities fail closed when two or more
    legs survive. A supplied original all-one-team lineup is invalid, not an
    invented payable entry. Multiple ties lack a verified rule here and remain
    unresolved. No money is moved by this pure function.
    """
    count, _ = _format(format_key)
    states = _items(outcomes, "outcomes")
    if len(states) != count or any(not isinstance(state, str) or state not in _STATES for state in states):
        raise ValueError(f"outcomes must contain {count} supported settlement states")
    states = ["tie" if state == "push" else state for state in states]
    labels = None
    if teams is not None:
        labels = _items(teams, "teams")
        if len(labels) != count or any(not isinstance(team, str) or not team.strip() for team in labels):
            raise ValueError("teams must provide one nonempty identity per original leg")
        labels = [team.strip().upper() for team in labels]
    original_payouts = _payouts(
        BASE_PAYOUTS[format_key] if payout_vector is None else payout_vector, count + 1
    )
    adjusted = tuple(original_payouts) != BASE_PAYOUTS[format_key]
    schedule = _schedule(reverted_payouts, count)
    void_indices = [index for index, state in enumerate(states) if state in _VOIDS]
    retained = [index for index, state in enumerate(states) if state not in _VOIDS]
    result = {
        "status": "unresolved", "reason": None,
        "format_key": format_key, "effective_format_key": format_key,
        "gross_return": None, "net_return": None,
        "classification": "unresolved", "refunded": False,
        "wins": states.count("win"), "losses": states.count("loss"),
        "ties": states.count("tie"), "voids": len(void_indices),
        "void_indices": void_indices, "retained_indices": retained,
        "payout_vector": None, "payout_version": PAYOUT_VERSION,
    }

    def unresolved(reason: str, status: str = "unresolved") -> dict[str, Any]:
        result.update(status=status, reason=reason, classification=status)
        return result

    def paid(gross: float, reason: str, *, refund: bool = False) -> dict[str, Any]:
        classification = (
            "refund" if refund else "profit" if gross > 1 else
            "break_even" if gross == 1 else "full_loss" if gross == 0 else "partial_loss"
        )
        result.update(
            status="settled", reason=reason, gross_return=gross,
            net_return=gross - 1.0, classification=classification, refunded=refund,
        )
        return result

    if labels is not None and len(set(labels)) < 2:
        return unresolved("original_lineup_requires_two_teams")
    if "pending" in states:
        return unresolved("outcome_pending", "pending")
    if void_indices:
        if len(retained) < 2:
            result["effective_format_key"] = None
            return paid(1.0, "void_leaves_fewer_than_two_players", refund=True)
        if labels is None:
            return unresolved("surviving_team_eligibility_unknown")
        if len({labels[index] for index in retained}) < 2:
            result["effective_format_key"] = None
            return paid(1.0, "void_leaves_only_one_team", refund=True)
    if states.count("tie") > 1:
        return unresolved("multiple_tie_settlement_not_verified")

    effective = format_key
    for _ in void_indices:
        effective = _reversion(effective)
        # The fewer-than-two-player refund above already handles this case.
        if effective is None:
            raise AssertionError("unexpected exhausted format after void reversion")
    result["effective_format_key"] = effective
    active = [index for index in retained if states[index] != "tie"]
    wins = states.count("win")
    if "tie" in states:
        active_count, _ = _format(effective)
        if active_count == 2:
            target = effective + ":tie"
            vector = _quote(target, active, schedule, adjusted)
            result["effective_format_key"] = target
        else:
            target = _reversion(effective)
            vector = _quote(target, active, schedule, adjusted)
            result["effective_format_key"] = target
        if vector is None:
            return unresolved("adjusted_tie_reversion_quote_missing")
        result["payout_vector"] = vector
        return paid(vector[wins], "single_tie_reversion")
    if void_indices:
        vector = _quote(effective, retained, schedule, adjusted)
        if vector is None:
            return unresolved("adjusted_void_reversion_quote_missing")
    else:
        vector = original_payouts
    result["payout_vector"] = vector
    return paid(vector[wins], "void_reversion" if void_indices else "ordinary_settlement")


def evaluate_states(
    leg_state_probabilities: Iterable[Mapping[str, float]],
    format_key: str,
    teams: Iterable[str] | None = None,
    payout_vector: Iterable[float] | None = None,
    reverted_payouts: Mapping[str, Iterable[float]] | None = None,
) -> dict[str, Any]:
    """Enumerate independent leg states, including explicit push/void mass.

    Each leg's supplied state probabilities must sum to one. Missing loss mass
    is never inferred. Any positive-mass unresolved settlement makes the full
    EV unavailable; known scenarios are not renormalized into a false estimate.
    Multiple ties or unknown adjusted reversion therefore fail closed. Maximum
    enumeration is 6**6 scenarios for the supported six-leg standard formats.
    """
    count, _ = _format(format_key)
    legs = _items(leg_state_probabilities, "leg_state_probabilities")
    if len(legs) != count:
        raise ValueError(f"leg_state_probabilities must contain {count} legs")
    support = []
    for leg in legs:
        if not isinstance(leg, Mapping) or not leg or any(state not in _STATES for state in leg):
            raise ValueError("each leg must map supported settlement states to probabilities")
        if "tie" in leg and "push" in leg:
            raise ValueError("use tie or its push alias, not both on the same leg")
        keys = list(leg)
        values = _distribution([leg[key] for key in keys], "leg_state_probabilities")
        support.append([("tie" if key == "push" else key, value) for key, value in zip(keys, values) if value > 0])
    # Materialize caller iterators once: every scenario must see the same quote.
    labels = None if teams is None else _items(teams, "teams")
    vector = None if payout_vector is None else _items(payout_vector, "payout_vector")
    schedule = _schedule(reverted_payouts, count)
    returns: dict[float, list[float]] = defaultdict(list)
    failures: dict[tuple[str, str], list[float]] = defaultdict(list)
    win_mass = [[] for _ in range(count + 1)]
    for combination in product(*support):
        states = [state for state, _ in combination]
        mass = math.prod(probability for _, probability in combination)
        if mass == 0:
            continue
        win_mass[states.count("win")].append(mass)
        settlement = settle(states, format_key, labels, vector, schedule)
        if settlement["status"] == "settled":
            returns[settlement["gross_return"]].append(mass)
        else:
            failures[(settlement["status"], settlement["reason"])].append(mass)
    return_distribution = [
        {"gross_return": gross, "probability": math.fsum(masses)}
        for gross, masses in sorted(returns.items())
    ]
    failure_distribution = [
        {"status": status, "reason": reason, "probability": math.fsum(masses)}
        for (status, reason), masses in sorted(failures.items())
    ]
    pending_mass = math.fsum(item["probability"] for item in failure_distribution if item["status"] == "pending")
    unresolved_mass = math.fsum(item["probability"] for item in failure_distribution if item["status"] == "unresolved")
    result = {
        "status": "unresolved" if unresolved_mass else "pending" if pending_mass else "evaluated",
        "format_key": format_key, "payout_version": PAYOUT_VERSION,
        "dependence_assumption": "independent_leg_states",
        "outcome_probabilities": [math.fsum(masses) for masses in win_mass],
        "return_distribution": return_distribution,
        "unresolved_scenarios": failure_distribution,
        "pending_probability": pending_mass, "unresolved_probability": unresolved_mass,
        "settled_probability": math.fsum(item["probability"] for item in return_distribution),
        **dict.fromkeys(_METRICS),
    }
    if failures:
        result["reason"] = "positive_probability_settlement_unresolved"
        return result
    result.update(_metrics(
        [item["probability"] for item in return_distribution],
        [item["gross_return"] for item in return_distribution],
    ))
    return result
