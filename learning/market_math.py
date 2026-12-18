"""Provider-free market arithmetic and bounded *paper* allocation diagnostics.

Prices are not true probabilities. None of these helpers place entries or
authorize a real-money allocation. Fees are explicit rather than silently
omitted; missing outcome/range/feasibility evidence remains unavailable.

De-vig methods follow Clarke, Kovalchik & Ingram (2017),
https://doi.org/10.11648/j.ajss.20170506.12 . Power means p_i = q_i**k.
Shin is solved on z in [0, 1] using its cancellation-resistant equivalent.
Sample planning follows the normal known-sigma approximation in
https://itl.nist.gov/div898/handbook/prc/section2/prc222.htm .
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from numbers import Real
from statistics import NormalDist
from typing import Any


VERSION = "market_math_v1"
DEVIG_METHODS = ("proportional", "power", "shin")
_TOL = 1e-10
_RESEARCH = {"research_only": True, "execution_enabled": False}


def _number(value: Any, name: str, minimum: float = 0.0, maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a real number")
    value = float(value)
    if not math.isfinite(value) or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is outside its finite supported range")
    return value


def _items(values: Iterable[Any], name: str) -> list[Any]:
    if isinstance(values, (str, bytes, Mapping)):
        raise ValueError(f"{name} must be a sequence")
    try:
        return list(values)
    except TypeError as exc:
        raise ValueError(f"{name} must be a sequence") from exc


def _odds(value: Any) -> float:
    value = _number(value, "decimal_odds", 1.0)
    if value == 1:
        raise ValueError("decimal_odds must exceed one")
    return value


def _odds_list(values: Iterable[float]) -> list[float]:
    result = [_odds(value) for value in _items(values, "decimal_odds")]
    if len(result) < 2:
        raise ValueError("a complete market requires at least two outcomes")
    return result


def _distribution(values: Iterable[float]) -> list[float]:
    result = [_number(value, "probabilities", 0, 1) for value in _items(values, "probabilities")]
    total = math.fsum(result)
    if not result or not math.isclose(total, 1, abs_tol=_TOL, rel_tol=0):
        raise ValueError("probabilities must sum to one without missing outcome mass")
    return [value / total for value in result]


def decimal_from_american(odds: float) -> float:
    if isinstance(odds, bool) or not isinstance(odds, Real) or not math.isfinite(odds) or abs(odds) < 100:
        raise ValueError("American odds must be finite with magnitude at least 100")
    return 1 + (100 / -odds if odds < 0 else odds / 100)


def devig_probabilities(decimal_odds: Iterable[float], method: str = "proportional") -> dict[str, Any]:
    """Estimate probabilities for a complete market; never choose a method by EV.

    Shin's nonnegative-insider-fraction model is unavailable for an underround.
    Proportional/power values for an underround remain descriptive transforms,
    not an assertion that the prices came from a conventional positive margin.
    """
    odds = _odds_list(decimal_odds)
    if not isinstance(method, str) or method not in DEVIG_METHODS:
        raise ValueError("unsupported de-vig method")
    raw = [1 / value for value in odds]
    total = math.fsum(raw)
    output = dict(status="estimated", method=method, overround=total - 1,
                  implied_probabilities=raw, probabilities=None, parameter=None,
                  is_known_true_probability=False, input_is_underround=total < 1 - _TOL,
                  version=VERSION)
    if method == "proportional":
        probabilities = [value / total for value in raw]
    elif method == "shin" and total < 1 - _TOL:
        return dict(output, status="unavailable", reason="Shin requires a nonnegative overround")
    elif abs(total - 1) <= _TOL:
        probabilities = [value / total for value in raw]
        output["parameter"] = {"power_exponent": 1.0} if method == "power" else {"insider_fraction": 0.0}
    elif method == "power":
        logs = [math.log(value) for value in raw]

        def powers(exponent):
            return [math.exp(exponent * value) for value in logs]

        low, high = 0.0, 1.0
        for _ in range(64):
            if math.fsum(powers(high)) <= 1:
                break
            high *= 2
        else:
            return dict(output, status="unavailable", reason="Power root could not be bracketed")
        for _ in range(100):
            middle = (low + high) / 2
            if math.fsum(powers(middle)) > 1:
                low = middle
            else:
                high = middle
        exponent = (low + high) / 2
        probabilities = powers(exponent)
        output["parameter"] = {"power_exponent": exponent}
    else:
        squared = [value * (value / total) for value in raw]

        def shin(z):
            # Rationalization avoids sqrt(...) - z cancellation near z=1.
            return [2 * value / (math.sqrt(z * z + 4 * (1 - z) * value) + z)
                    if value else 0.0 for value in squared]

        low, high = 0.0, 1.0
        for _ in range(100):
            middle = (low + high) / 2
            if math.fsum(shin(middle)) > 1:
                low = middle
            else:
                high = middle
        z = (low + high) / 2
        probabilities = shin(z)
        output["parameter"] = {"insider_fraction": z}
    mass = math.fsum(probabilities)
    if (not math.isclose(mass, 1, abs_tol=_TOL, rel_tol=0)
            or any(not math.isfinite(p) or not 0 <= p <= 1 for p in probabilities)):
        return dict(output, status="unavailable", reason="De-vig solution failed probability validation")
    output["probabilities"] = [p / mass for p in probabilities]
    return output


def _binary(p_win, decimal_odds, p_push, commission, fee):
    p = _number(p_win, "p_win", 0, 1)
    push = _number(p_push, "p_push", 0, 1)
    if p + push > 1:
        if p + push > 1 + _TOL:
            raise ValueError("win and push probabilities exceed one")
        p = 1 - push
    odds = _odds(decimal_odds)
    commission = _number(commission, "commission", 0, 1)
    fee = _number(fee, "fee", 0)
    effective_odds = 1 + (odds - 1) * (1 - commission)
    cost = 1 + fee
    if not math.isfinite(cost):
        raise ValueError("entry cost exceeds supported numerical range")
    return [max(0.0, 1 - p - push), push, p], [0.0, 1 / cost, effective_odds / cost], effective_odds, cost


def binary_ev(p_win, decimal_odds, p_push=0.0, *, commission=0.0, fee=0.0,
              probability_floor=None) -> dict[str, Any]:
    """Binary win/loss with explicit push probability and cost assumptions.

    ``commission`` is a fraction of positive winnings, not returned stake.
    ``fee`` is charged on every entry, in units per one unit of posted stake.
    ROI uses total capital (1 + fee). A supplied probability_floor is a caller's
    sensitivity scenario, not an estimated confidence bound.
    """
    masses, payouts, effective, cost = _binary(p_win, decimal_odds, p_push, commission, fee)
    gross = math.fsum(p * value for p, value in zip(masses, payouts))
    try:
        variance = math.fsum(p * (value - gross) ** 2 for p, value in zip(masses, payouts) if p)
    except OverflowError as exc:
        raise ValueError("payout moments exceed supported numerical range") from exc
    if not math.isfinite(gross) or not math.isfinite(variance):
        raise ValueError("payout moments exceed supported numerical range")
    floor_roi = None
    if probability_floor is not None:
        floor = _number(probability_floor, "probability_floor", 0, 1)
        if floor > masses[2]:
            raise ValueError("probability_floor cannot exceed p_win")
        floor_roi = (floor * effective + masses[1] - cost) / cost
    return dict(status="evaluated", expected_net_return=gross - 1,
                expected_gross_return=gross, expected_profit_per_stake=(gross - 1) * cost,
                expected_return_at_floor=floor_roi, probability_floor=probability_floor,
                floor_is_confidence_bound=False, entry_cost_per_stake=cost,
                effective_decimal_odds=effective, commission=commission, fee=fee,
                break_even_win_probability=(cost - masses[1]) / effective,
                outcome_probabilities=dict(loss=masses[0], push=masses[1], win=masses[2]),
                total_capital_payouts=dict(loss=payouts[0], push=payouts[1], win=payouts[2]),
                variance=variance, stddev=math.sqrt(variance), **_RESEARCH)


def arbitrage(decimal_odds, *, complete_outcomes=False, total_stake=1.0,
              commission_rates=None, fee_rate=0.0, max_stakes=None,
              feasibility=None) -> dict[str, Any]:
    """Equal-return analysis for complete exclusive outcomes, with execution off.

    ``total_stake`` excludes fees; ``fee_rate`` applies to all posted stakes.
    Required feasibility assertions are quotes_verified, simultaneous,
    settlement_compatible, limits_verified. These label a paper candidate;
    even all-true assertions never enable execution or claim accepted wagers.
    """
    odds = _odds_list(decimal_odds)
    if type(complete_outcomes) is not bool:
        raise ValueError("complete_outcomes must be an explicit boolean")
    stake = _number(total_stake, "total_stake")
    if stake == 0:
        raise ValueError("total_stake must be positive")
    fee = _number(fee_rate, "fee_rate")
    commissions = [0.0] * len(odds) if commission_rates is None else [
        _number(value, "commission_rates", 0, 1) for value in _items(commission_rates, "commission_rates")]
    if len(commissions) != len(odds):
        raise ValueError("one commission rate is required per outcome")
    limits = None if max_stakes is None else [_number(value, "max_stakes") for value in _items(max_stakes, "max_stakes")]
    if limits is not None and len(limits) != len(odds):
        raise ValueError("one maximum stake is required per outcome")
    if feasibility is not None and not isinstance(feasibility, Mapping):
        raise ValueError("feasibility must be a mapping of explicit assertions")
    effective = [1 + (price - 1) * (1 - rate) for price, rate in zip(odds, commissions)]
    booksum = math.fsum(1 / price for price in effective)
    result = dict(status="unavailable", complete_outcomes=complete_outcomes,
                  inverse_odds_sum=booksum, effective_decimal_odds=effective,
                  total_stake=stake, fee_rate=fee, allocations=None,
                  expected_net_return=None, guaranteed_profit=False,
                  positive_payoff_under_assumptions=False, **_RESEARCH)
    if not complete_outcomes:
        return dict(result, reason="Complete mutually exclusive outcomes have not been verified")
    allocations = [(stake / booksum) / price for price in effective]
    cost, gross = stake * (1 + fee), stake / booksum
    if not all(math.isfinite(value) for value in [cost, gross, *allocations]):
        raise ValueError("arbitrage amounts exceed supported numerical range")
    roi = gross / cost - 1
    assertions = feasibility or {}
    blockers = [key for key in ("quotes_verified", "simultaneous", "settlement_compatible", "limits_verified")
                if assertions.get(key) is not True]
    if limits is not None and any(amount > limit + 1e-12 for amount, limit in zip(allocations, limits)):
        blockers.append("stake_exceeds_verified_limit")
    positive = roi > 1e-12
    status = "no_arbitrage" if not positive else "unverified_paper_candidate" if blockers else "paper_candidate"
    return dict(result, status=status, allocations=allocations, entry_cost=cost,
                gross_return_each_outcome=gross, net_profit_each_outcome=gross - cost,
                expected_net_return=roi, positive_payoff_under_assumptions=positive,
                feasibility_blockers=blockers,
                reason="Arithmetic assumes all quoted stakes are accepted with the stated settlement and fees")


def middle(over_line, under_line, over_decimal, under_decimal, *,
           middle_probability=None, below_probability=None, stake_each=1.0,
           commission=0.0, fee_rate=0.0) -> dict[str, Any]:
    """Integer-stat half-point middle, with no guessed range probability.

    With unequal prices, P(middle) alone cannot determine exact EV: the lower
    and upper outside regions have different payouts. Supply below_probability
    as well, or use the returned sensitivity range (never a point estimate).
    """
    def half_point(value):
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
            raise ValueError("middle lines must be finite numeric half-points")
        doubled = 2 * float(value)
        if not math.isfinite(doubled) or not math.isclose(doubled, round(doubled), abs_tol=1e-9, rel_tol=0) or round(doubled) % 2 != 1:
            raise ValueError("this helper requires half-point lines on an integer statistic")
        return float(value)

    lower, upper = half_point(over_line), half_point(under_line)
    d_over, d_under = _odds(over_decimal), _odds(under_decimal)
    stake = _number(stake_each, "stake_each")
    if stake == 0:
        raise ValueError("stake_each must be positive")
    commission = _number(commission, "commission", 0, 1)
    fee = _number(fee_rate, "fee_rate")
    cost = 2 * stake * (1 + fee)
    d_over, d_under = (1 + (value - 1) * (1 - commission) for value in (d_over, d_under))
    net = dict(below=stake * d_under - cost,
               middle=stake * (d_over + d_under) - cost,
               above=stake * d_over - cost)
    if not all(math.isfinite(value) for value in [cost, *net.values()]):
        raise ValueError("middle amounts exceed supported numerical range")
    result = dict(status="unavailable", range_inclusive=[math.ceil(lower), math.floor(upper)],
                  total_stake=2 * stake, entry_cost=cost, net_profit_by_region=net,
                  roi_by_region={key: value / cost for key, value in net.items()},
                  expected_net_return=None, expected_return_range=None,
                  probability_source="caller_supplied_only", **_RESEARCH)
    if lower >= upper:
        return dict(result, range_inclusive=None, reason="No overlapping winning integer range")
    thresholds = []
    for outside, extra_return in ((net["below"], stake * d_over), (net["above"], stake * d_under)):
        threshold = -outside / extra_return
        thresholds.append(threshold)
    result["break_even_middle_probability_range"] = sorted(thresholds)
    result["break_even_middle_probability"] = thresholds[0] if math.isclose(thresholds[0], thresholds[1], abs_tol=1e-12, rel_tol=0) else None
    mid = None if middle_probability is None else _number(middle_probability, "middle_probability", 0, 1)
    below = None if below_probability is None else _number(below_probability, "below_probability", 0, 1)
    if mid is None:
        return dict(result, reason="Probability of the exact middle range is unavailable")
    if below is not None and mid + below > 1 + _TOL:
        raise ValueError("middle and lower-region probabilities exceed one")
    bounds = sorted((mid * net["middle"] + (1 - mid) * outside) / cost for outside in (net["below"], net["above"]))
    result.update(middle_probability=mid, expected_return_range=bounds)
    if below is None and not math.isclose(net["below"], net["above"], abs_tol=1e-12, rel_tol=0):
        return dict(result, status="range_only", reason="Unequal outside payouts require the lower-region probability")
    roi = bounds[0] if below is None else (mid * net["middle"] + below * net["below"] + max(0, 1 - mid - below) * net["above"]) / cost
    return dict(result, status="evaluated", expected_net_return=roi,
                below_probability=below, reason="Conditional on the supplied range probabilities and settlement")


def payout_growth(probabilities, payouts, *, kelly_fraction=0.25,
                  max_fraction=0.01, fraction=None, cap=None) -> dict[str, Any]:
    """Numerically maximize expected log growth with no borrowing.

    ``payouts`` are gross returns per unit of total capital, including all fees.
    Full Kelly here is constrained to [0,1] of available paper capital. The
    proposed paper allocation is fractional Kelly capped by max_fraction.
    This single-entry calculation does not assume other entries are independent
    and must be passed through portfolio_exposure before combined paper use.
    """
    masses = _distribution(probabilities)
    returns = [_number(value, "payouts") for value in _items(payouts, "payouts")]
    if len(masses) != len(returns):
        raise ValueError("one payout is required per outcome probability")
    # Short aliases are used by the prospective research allocator. Conflicting
    # explicitly changed spellings fail rather than silently changing a limit.
    if fraction is not None:
        if kelly_fraction != 0.25 and kelly_fraction != fraction:
            raise ValueError("conflicting fractional Kelly arguments")
        kelly_fraction = fraction
    if cap is not None:
        if max_fraction != 0.01 and max_fraction != cap:
            raise ValueError("conflicting paper allocation caps")
        max_fraction = cap
    fraction = _number(kelly_fraction, "kelly_fraction", 0, 1)
    cap = _number(max_fraction, "max_fraction", 0, 1)
    pairs = [(p, value - 1) for p, value in zip(masses, returns) if p]
    ev = math.fsum(p * value for p, value in pairs)
    if not math.isfinite(ev):
        raise ValueError("expected payoff exceeds supported numerical range")

    def derivative(f):
        terms = []
        for p, value in pairs:
            denominator = 1 + f * value
            if denominator <= 0:
                return -math.inf
            terms.append(p * value / denominator)
        return math.fsum(terms)

    full = 0.0
    if ev > 0:
        if derivative(1.0) >= 0:
            full = 1.0
        else:
            low, high = 0.0, 1.0
            for _ in range(80):
                midpoint = (low + high) / 2
                if derivative(midpoint) > 0:
                    low = midpoint
                else:
                    high = midpoint
            full = min((low + high) / 2, math.nextafter(1.0, 0.0))
    proposed = min(cap, fraction * full)
    growth = math.fsum(p * math.log1p(proposed * value) for p, value in pairs) if proposed else 0.0
    return dict(status="paper_allocation" if proposed else "pass", full_kelly_fraction=full,
                kelly_fraction= fraction, max_fraction=cap,
                proposed_paper_fraction=proposed, allocated_fraction=proposed, live_fraction=0.0,
                expected_net_return=ev, expected_log_growth=growth,
                capped=fraction * full > cap, leverage_allowed=False,
                probability_accuracy_verified=False,
                reason="Uses supplied probabilities; no model confidence or portfolio independence is inferred",
                **_RESEARCH)


def binary_kelly(p_win, decimal_odds, p_push=0.0, *, commission=0.0,
                 fee=0.0, kelly_fraction=0.25, max_fraction=0.01) -> dict[str, Any]:
    """Kelly research calculation including neutral pushes and nonneutral fees."""
    masses, payouts, _, _ = _binary(p_win, decimal_odds, p_push, commission, fee)
    return payout_growth(masses, payouts, kelly_fraction=kelly_fraction, max_fraction=max_fraction)


def portfolio_exposure(allocations, *, max_total=0.05, max_game=0.02,
                       max_player=0.01, max_entry=0.01) -> dict[str, Any]:
    """Conservative paper exposure limits without claiming covariance estimates.

    Each item supplies id, fraction, game_ids and player_ids. The entire entry
    fraction counts against every included game/player; splitting a six-leg
    stake six ways would hide concentrated exposure. Entries must have unique
    IDs. No independence, offsets, or netting of opposite selections is assumed.
    """
    limits = {name: _number(value, name, 0, 1) for name, value in (
        ("total", max_total), ("game", max_game), ("player", max_player), ("entry", max_entry))}
    rows = _items(allocations, "allocations")
    ids, amounts = set(), []
    games, players = defaultdict(list), defaultdict(list)
    violations = []
    for row in rows:
        if not isinstance(row, Mapping) or not isinstance(row.get("id"), str) or not row["id"]:
            raise ValueError("every allocation needs a nonempty string id")
        if row["id"] in ids:
            raise ValueError("duplicate allocation id")
        ids.add(row["id"])
        amount = _number(row.get("fraction"), "fraction", 0, 1)
        amounts.append(amount)
        for key, store in (("game_ids", games), ("player_ids", players)):
            values = _items(row.get(key), key)
            if not values or any(not isinstance(value, str) or not value for value in values):
                raise ValueError("each allocation needs explicit game and player identities")
            if len(values) != len(set(values)):
                violations.append(dict(code="repeated_identity_within_entry", entry=row["id"], dimension=key))
            for value in set(values):
                store[value].append((row["id"], amount))
        if amount > limits["entry"] + 1e-12:
            violations.append(dict(code="entry_limit", entry=row["id"], fraction=amount, limit=limits["entry"]))
    total = math.fsum(amounts)
    if total > limits["total"] + 1e-12:
        violations.append(dict(code="total_limit", fraction=total, limit=limits["total"]))
    exposure = {}
    shared = {}
    for name, groups in (("game", games), ("player", players)):
        exposure[name] = {key: math.fsum(value for _, value in records) for key, records in sorted(groups.items())}
        shared[name] = {key: [uid for uid, value in records if value > 0]
                        for key, records in sorted(groups.items()) if sum(value > 0 for _, value in records) > 1}
        for key, value in exposure[name].items():
            if value > limits[name] + 1e-12:
                violations.append(dict(code=name + "_limit", identity=key, fraction=value, limit=limits[name]))
    return dict(status="blocked" if violations else "within_paper_limits", within_limits=not violations,
                total_fraction=total, worst_case_loss_fraction=total,
                game_exposure=exposure["game"], player_exposure=exposure["player"],
                shared_games=shared["game"], shared_players=shared["player"],
                dependence_present=bool(shared["game"] or shared["player"]),
                covariance_estimated=False, limits=limits, violations=violations, **_RESEARCH)


def sample_size(edge, sigma, alpha=0.05, power=0.8, *, two_sided=False,
                design_effect=1.0) -> dict[str, Any]:
    """Normal planning approximation for a fixed review, including test power.

    Edge and sigma are in the same net-return units, not win-rate percentage
    points. design_effect is a supplied dependence scenario, not an estimate.
    This is neither a significance test on observed results nor a release gate.
    """
    edge, sigma = _number(edge, "edge"), _number(sigma, "sigma")
    alpha, power = _number(alpha, "alpha", 0, 0.5), _number(power, "power", 0.5, 1)
    effect = _number(design_effect, "design_effect", 1)
    if edge == 0 or sigma == 0 or not 0 < alpha < 0.5 or not 0.5 < power < 1 or type(two_sided) is not bool:
        raise ValueError("require positive edge/sigma, 0<alpha<.5, .5<power<1 and boolean two_sided")
    z_alpha = NormalDist().inv_cdf(1 - alpha / (2 if two_sided else 1))
    z_power = NormalDist().inv_cdf(power)
    try:
        independent = ((z_alpha + z_power) * sigma / edge) ** 2
        adjusted = independent * effect
    except OverflowError as exc:
        raise ValueError("sample-size scenario exceeds supported numerical range") from exc
    if not math.isfinite(independent) or not math.isfinite(adjusted):
        raise ValueError("sample-size scenario exceeds supported numerical range")
    return dict(status="planning_only", minimum_independent_observations=max(1, math.ceil(independent)),
                planned_observations=max(1, math.ceil(adjusted)), unrounded_independent=independent,
                edge=edge, sigma=sigma, alpha=alpha, power=power, two_sided=two_sided,
                z_critical=z_alpha, z_power=z_power, design_effect=effect,
                assumptions=["Known or pre-specified return standard deviation", "Fixed review without repeated peeking",
                             "Stationary independent observations before the supplied design-effect adjustment",
                             "Edge is net return per unit, not win-probability difference"],
                is_validation_result=False, automatically_promoted=False,
                correction="One-sided alpha=.05 uses z=1.64485; z=2.32635 corresponds to one-sided alpha=.01",
                **_RESEARCH)
