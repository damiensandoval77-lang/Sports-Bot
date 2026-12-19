"""Small, deterministic primitives for the full-game prediction pipeline.

Simulation frequencies are model estimates, never calibrated confidence claims.
Both totals and margins come from the same score pairs. No market price enters
the independent scoring model or its random seed.
"""

from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path

UTC = dt.timezone.utc
SCHEMA = "DAMES_GAME_PREDICTIONS_V1"


def stamp(value):
    try:
        result = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def read(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
    temporary.replace(path)


def canonical_team(sport, value):
    value = str(value or "").upper().strip()
    aliases = ({"GS": "GSW", "NY": "NYK", "NO": "NOP", "SA": "SAS", "UTAH": "UTA", "PHO": "PHX", "BRK": "BKN", "WSH": "WAS"}
               if sport == "NBA" else {"LAR": "LA", "JAC": "JAX", "WSH": "WAS"})
    return aliases.get(value, value)


def game_key(game):
    return (game.get("sport"), str(game.get("game_id", "")), game.get("start"), game.get("home"), game.get("away"))


def _cdf_from_scores(support, target, standard_deviation):
    """Fit two moments on observed NFL integer support without inventing scores.

    At a fixed mean, a finite support imposes exact lower/upper variance
    bounds. An infeasible requested variance is explicitly clamped just inside
    those bounds. Nested monotone bisections use log weights; no optimizer or
    market price is involved. The mean must itself be inside the support.
    """
    counts = {}
    for key, value in (support or {}).items():
        try:
            score = int(key)
        except (ValueError, TypeError):
            continue
        if str(score) != str(key) or not 0 <= score <= 100 or not finite(value) or value <= 0:
            continue
        counts[score] = float(value)
    values = sorted(counts)
    if (len(values) < 4 or not finite(target) or not values[0] < target < values[-1]
            or not finite(standard_deviation) or standard_deviation <= 0):
        raise ValueError("Insufficient prior NFL score support for this projection")
    adjacent = bisect.bisect_left(values, target)
    minimum = (target - values[adjacent - 1]) * (values[adjacent] - target)
    maximum = (target - values[0]) * (values[-1] - target)
    requested = standard_deviation ** 2
    if not math.isfinite(requested):
        raise ValueError("Invalid NFL score variance")
    guard = max(1e-8, (maximum - minimum) * 1e-6)
    applied = max(minimum + guard, min(maximum - guard, requested))
    scale = max(1.0, math.sqrt(maximum))
    centered = [(x - target) / scale for x in values]
    squares = [x * x for x in centered]
    bases = [math.log(counts[x]) for x in values]

    def weights(linear, quadratic):
        logs = [base + linear * x + quadratic * square for base, x, square in zip(bases, centered, squares)]
        shift = max(logs)
        raw = [math.exp(x - shift) for x in logs]
        total = sum(raw)
        return [x / total for x in raw]

    def fit_mean(quadratic):
        low, high = -1.0, 1.0
        for _ in range(60):
            lower = sum(x * w for x, w in zip(centered, weights(low, quadratic)))
            upper = sum(x * w for x, w in zip(centered, weights(high, quadratic)))
            if lower <= 0 <= upper:
                break
            if lower > 0:
                low *= 2
            if upper < 0:
                high *= 2
        else:
            raise ValueError("NFL mean tilt could not be bracketed")
        for _ in range(90):
            middle = (low + high) / 2
            fitted = weights(middle, quadratic)
            error = sum(x * w for x, w in zip(centered, fitted))
            if abs(error) < 1e-12:
                break
            if error < 0:
                low = middle
            else:
                high = middle
        return fitted, sum(x * w for x, w in zip(squares, fitted)) * scale ** 2

    fitted, variance = fit_mean(0.0)
    tolerance = max(1e-7, applied * 1e-9)
    if abs(variance - applied) > tolerance:
        low, high = (-1.0, 0.0) if variance > applied else (0.0, 1.0)
        for _ in range(60):
            _, lower = fit_mean(low)
            _, upper = fit_mean(high)
            if lower <= applied <= upper:
                break
            if lower > applied:
                low *= 2
            if upper < applied:
                high *= 2
        else:
            raise ValueError("NFL variance tilt could not be bracketed")
        for _ in range(65):
            middle = (low + high) / 2
            fitted, variance = fit_mean(middle)
            if abs(variance - applied) <= tolerance:
                break
            if variance < applied:
                low = middle
            else:
                high = middle
    fitted_mean = sum(x * w for x, w in zip(values, fitted))
    fitted_variance = sum((x - fitted_mean) ** 2 * w for x, w in zip(values, fitted))
    if abs(fitted_mean - target) > 1e-6 or abs(fitted_variance - applied) > max(1e-5, applied * 1e-6):
        raise ValueError("NFL two-moment score fit did not converge")
    cumulative, total = [], 0.0
    for w in fitted:
        total += w
        cumulative.append(total)
    cumulative[-1] = 1.0
    diagnostic = {
        "method": "two_moment_exponential_tilt",
        "requested_mean": target, "requested_sd": standard_deviation,
        "requested_variance": requested, "applied_variance": applied,
        "fitted_mean": fitted_mean, "fitted_sd": math.sqrt(fitted_variance),
        "feasible_variance": {"minimum": minimum, "maximum": maximum},
        "variance_boundary_guard": guard, "variance_clamped": applied != requested,
        "support_min": values[0], "support_max": values[-1],
    }
    return values, cumulative, diagnostic


def _quantile(counts, probability):
    target = max(1, math.ceil(sum(counts.values()) * probability))
    total = 0
    for value, n in sorted(counts.items()):
        total += n
        if total >= target:
            return value
    raise ValueError("Empty simulated distribution")


def simulate(game, forecast, draws=20_000):
    if not isinstance(draws, int) or isinstance(draws, bool) or not 1000 <= draws <= 100_000:
        raise ValueError("Simulation draw count outside supported range")
    if forecast.get("status") != "ready" or game.get("sport") not in {"NBA", "NFL"}:
        raise ValueError("A ready scoring forecast is required")
    projection, uncertainty = forecast["projection"], forecast["uncertainty"]
    home, away = projection["home_score"], projection["away_score"]
    hs, aws = uncertainty["home_sd"], uncertainty["away_sd"]
    rho = uncertainty.get("score_correlation", 0.0)
    if not all(finite(v) for v in (home, away, hs, aws, rho)) or min(home, away, hs, aws) <= 0 or not -0.95 <= rho <= 0.95:
        raise ValueError("Invalid scoring distribution parameters")
    if abs(projection["total"] - home - away) > 0.025 or abs(projection["home_margin"] - home + away) > 0.025:
        raise ValueError("Incoherent projected score, total or margin")
    signature = {"game": game_key(game), "model": forecast["model"], "projection": projection, "uncertainty": uncertainty, "draws": draws}
    nfl = game["sport"] == "NFL"
    if nfl and "tie_allowed" in forecast:
        if not isinstance(forecast["tie_allowed"], bool):
            raise ValueError("NFL season type must determine overtime tie rules")
        tie_allowed = forecast["tie_allowed"]
    else:
        tie_allowed = nfl and str(game.get("game_type", "REG")).upper() not in {"POST", "POSTSEASON", "WC", "DIV", "CON", "SB"}
    tie_target = uncertainty.get("final_tie_probability") if nfl and tie_allowed else 0.0
    if nfl and (not finite(tie_target) or not 0 <= tie_target < 1):
        raise ValueError("Observed regular-season final-tie probability is required")
    if nfl:
        signature.update(tie_allowed=tie_allowed, final_tie_probability=tie_target)
    seed = digest(signature)
    rng = random.Random(int(seed[:16], 16))
    empirical = nfl and bool(uncertainty.get("score_support"))
    marginal_fits = {}
    if empirical:
        home_values, home_cdf, marginal_fits["home"] = _cdf_from_scores(uncertainty["score_support"], home, hs)
        away_values, away_cdf, marginal_fits["away"] = _cdf_from_scores(uncertainty["score_support"], away, aws)
    hc, ac, margins, totals = Counter(), Counter(), Counter(), Counter()
    rejected_ties, rejected_non_ties, proposals, proposal_ties = 0, 0, 0, 0

    def propose():
        z = rng.gauss(0, 1)
        other = rho * z + math.sqrt(1 - rho * rho) * rng.gauss(0, 1)
        if empirical:
            uh, ua = (0.5 * (1 + math.erf(v / math.sqrt(2))) for v in (z, other))
            h = home_values[min(bisect.bisect_left(home_cdf, uh), len(home_values) - 1)]
            a = away_values[min(bisect.bisect_left(away_cdf, ua), len(away_values) - 1)]
        else:
            h, a = max(0, round(home + hs * z)), max(0, round(away + aws * other))
        return h, a

    def record(h, a):
        hc[h] += 1
        ac[a] += 1
        margins[h - a] += 1
        totals[h + a] += 1

    if nfl:
        # Stratify whole integer-score pairs by final tie vs non-tie. The
        # observed full-game tie prior supplies the mass; coincidental equality
        # under the score copula must not be mistaken for an overtime outcome.
        # Both strata keep their conditional copula distribution. Conditioning
        # changes marginal moments slightly, which is reported below.
        desired_ties = round(draws * tie_target)
        needed = {True: desired_ties, False: draws - desired_ties}
        for _ in range(max(10_000, draws * 20)):
            if not (needed[True] or needed[False]):
                break
            h, a = propose()
            is_tie = h == a
            proposals += 1
            proposal_ties += is_tie
            if needed[is_tie]:
                record(h, a)
                needed[is_tie] -= 1
            elif is_tie:
                rejected_ties += 1
            else:
                rejected_non_ties += 1
        if needed[True] or needed[False]:
            raise ValueError("NFL score support cannot supply the required final-tie strata within the simulation limit")
    else:
        # Preserve the original NBA sampler and seed; NBA V1 evidence is not
        # changed by the separately versioned NFL distribution correction.
        for _ in range(draws):
            for attempt in range(100):
                h, a = propose()
                proposals += 1
                proposal_ties += h == a
                if h != a:
                    break
                rejected_ties += 1
            else:
                raise ValueError("Distribution cannot resolve a no-tie game")
            record(h, a)
    home_win = sum(n for x, n in margins.items() if x > 0) / draws
    away_win = sum(n for x, n in margins.items() if x < 0) / draws
    tie = margins.get(0, 0) / draws
    distribution = {
        "draws": draws,
        "method": "empirical_football_score_copula_v2" if empirical else "correlated_final_score_normal_v1",
        "seed": seed,
        "includes_overtime": True,
        "tie_allowed": tie_allowed,
        "tie_handling": "condition_on_observed_regular_final_tie_mass" if tie_allowed else "condition_final_scores_on_no_tie",
        "final_tie_probability_target": tie_target,
        "rejected_tie_draws": rejected_ties,
        "rejected_non_tie_draws": rejected_non_ties,
        "margin_counts": {str(k): v for k, v in sorted(margins.items())},
        "total_counts": {str(k): v for k, v in sorted(totals.items())},
    }
    home_mean = sum(x * n for x, n in hc.items()) / draws
    away_mean = sum(x * n for x, n in ac.items()) / draws
    home_sd = math.sqrt(sum((x - home_mean) ** 2 * n for x, n in hc.items()) / draws)
    away_sd = math.sqrt(sum((x - away_mean) ** 2 * n for x, n in ac.items()) / draws)
    cross = (sum(x * x * n for x, n in totals.items()) - sum(x * x * n for x, n in margins.items())) / (4 * draws)
    realized_correlation = (cross - home_mean * away_mean) / (home_sd * away_sd) if home_sd and away_sd else None
    diagnostics = {
        "marginal_fits": marginal_fits,
        "final_tie_probability_target": tie_target, "realized_tie_probability": tie,
        "proposal_tie_probability": proposal_ties / proposals,
        "proposal_count": proposals,
        "mean_drift_from_projection": {"home": home_mean - home, "away": away_mean - away},
        "sd_drift_from_requested": {"home": home_sd - hs, "away": away_sd - aws},
        "realized_score_correlation": realized_correlation,
        "note": "Final-tie conditioning and Monte Carlo sampling can shift fitted marginal moments; these are research distributions, not calibrated intervals.",
    }
    return {
        "distribution": distribution,
        "probabilities": {"home_win": round(home_win, 6), "away_win": round(away_win, 6), "tie": round(tie, 6)},
        "ranges": {"home_score_80": [_quantile(hc, .1), _quantile(hc, .9)],
                   "away_score_80": [_quantile(ac, .1), _quantile(ac, .9)],
                   "total_80": [_quantile(totals, .1), _quantile(totals, .9)],
                   "home_margin_80": [_quantile(margins, .1), _quantile(margins, .9)]},
        "simulated_means": {"home_score": round(home_mean, 3), "away_score": round(away_mean, 3)},
        "simulated_sds": {"home_score": round(home_sd, 3), "away_score": round(away_sd, 3)},
        "simulation_diagnostics": diagnostics,
        "calibrated": False,
    }
