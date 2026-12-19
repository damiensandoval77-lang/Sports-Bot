"""Full-game prices from one frozen scoring distribution, never a betting promise."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math

MARKETS = ("moneyline", "spread", "total")
SPORTS = ("NBA", "NFL")
MAX_QUOTE_AGE_SECONDS = {"NBA": 7200, "NFL": 21600}


def moment(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def iso(value):
    parsed = moment(value)
    return parsed.isoformat() if parsed else None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def identity(value):
    return (value.get("sport"), str(value.get("game_id", "")), iso(value.get("start")),
            value.get("home"), value.get("away"))


def valid_identity(value):
    sport, game_id, start, home, away = identity(value)
    return (sport in SPORTS and bool(game_id) and bool(start) and
            isinstance(home, str) and bool(home.strip()) and
            isinstance(away, str) and bool(away.strip()) and home != away)


def _histogram(distribution, name):
    draws, values = distribution.get("draws"), distribution.get(name)
    if not isinstance(draws, int) or isinstance(draws, bool) or draws < 100:
        raise ValueError("simulation requires at least 100 coherent draws")
    if not isinstance(values, dict) or not values:
        raise ValueError("missing simulation histogram")
    result = {}
    for raw, count in values.items():
        try:
            value = int(raw)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("histogram values must be integers") from None
        if str(value) != str(raw) or not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            raise ValueError("invalid histogram count")
        if name == "total_counts" and value < 0:
            raise ValueError("negative game total")
        result[value] = count
    if sum(result.values()) != draws:
        raise ValueError("histogram counts do not equal simulation draws")
    return result, draws


def validate_forecast(forecast, now=None):
    """Reject forecasts that cannot be frozen as genuine pregame evidence."""
    if not isinstance(forecast, dict) or not valid_identity(forecast):
        raise ValueError("invalid forecast identity")
    captured, start = moment(forecast.get("captured_at")), moment(forecast.get("start"))
    clock = moment(now) if now is not None else captured
    if not captured or not clock or not captured <= clock < start:
        raise ValueError("forecast must be observed before game start")
    if (forecast.get("status") != "ready" or not isinstance(forecast.get("model"), str)
            or not forecast["model"].strip() or "|" in forecast["model"]):
        raise ValueError("forecast is not ready or has no model version")
    projection = forecast.get("projection", {})
    home, away = projection.get("home_score"), projection.get("away_score")
    if not finite(home) or not finite(away) or min(home, away) < 0:
        raise ValueError("invalid projected scores")
    if not finite(projection.get("total")) or abs(projection["total"] - home - away) > .05:
        raise ValueError("incoherent projected total")
    if not finite(projection.get("home_margin")) or abs(projection["home_margin"] - home + away) > .05:
        raise ValueError("incoherent projected margin")
    distribution = forecast.get("distribution", {})
    margins, draws = _histogram(distribution, "margin_counts")
    totals, total_draws = _histogram(distribution, "total_counts")
    if total_draws != draws or max(abs(x) for x in margins) > max(totals):
        raise ValueError("incoherent score distribution")
    if forecast["sport"] == "NBA" and margins.get(0, 0):
        raise ValueError("NBA final scores must resolve overtime ties")
    return forecast


def validate_quote(quote, forecast, now=None, *, fresh=True):
    if not isinstance(quote, dict) or not valid_identity(quote) or identity(quote) != identity(forecast):
        raise ValueError("quote fixture does not match forecast")
    if quote.get("market") not in MARKETS:
        raise ValueError("unsupported game market")
    if quote.get("period") != "full_game" or quote.get("includes_overtime") is not True:
        raise ValueError("full-game overtime settlement must be explicit")
    if not all(isinstance(quote.get(k), str) and quote[k].strip() for k in ("book", "source")):
        raise ValueError("missing bookmaker or source")
    observed, captured, start = (moment(quote.get(k)) for k in ("observed_at", "captured_at", "start"))
    clock = moment(now) if now is not None else captured
    if not observed or not captured or not clock or not observed <= captured <= clock < start:
        raise ValueError("quote is not observed pregame")
    if fresh and (clock - observed).total_seconds() > MAX_QUOTE_AGE_SECONDS[quote["sport"]]:
        raise ValueError("stale source quote")
    line = quote.get("line")
    if quote["market"] == "moneyline":
        if line is not None:
            raise ValueError("moneyline has no handicap")
        if quote["sport"] == "NFL" and quote.get("draw_rule") != "push":
            raise ValueError("NFL two-way moneyline draw rule must be explicit")
    elif not finite(line) or not math.isclose(line * 2, round(line * 2), abs_tol=1e-9):
        raise ValueError("only standard whole/half game thresholds are supported")
    elif quote["market"] == "total" and line <= 0:
        raise ValueError("game total must be positive")
    elif abs(line) > (400 if quote["sport"] == "NBA" else 150):
        raise ValueError("implausible game threshold")
    sides = quote.get("sides") or {}
    allowed = {"over", "under"} if quote["market"] == "total" else {"home", "away"}
    if not isinstance(sides, dict) or set(sides) - allowed:
        raise ValueError("unsupported price sides")
    for value in sides.values():
        if value is not None and (not finite(value) or value <= 1 or value > 1001):
            raise ValueError("invalid decimal payout")
    return quote


def _probabilities(forecast, market, line):
    name = "total_counts" if market == "total" else "margin_counts"
    histogram, draws = _histogram(forecast["distribution"], name)
    threshold = line if market == "total" else -line if market == "spread" else 0
    upper = sum(count for value, count in histogram.items() if value > threshold) / draws
    lower = sum(count for value, count in histogram.items() if value < threshold) / draws
    push = sum(count for value, count in histogram.items() if value == threshold) / draws
    names = ("over", "under") if market == "total" else ("home", "away")
    return {names[0]: upper, names[1]: lower}, push


def probability_for(forecast, market="moneyline", line=None):
    probabilities, push = _probabilities(forecast, market, line)
    return dict(probabilities=probabilities, push_probability=push)


def compare(forecast, quote, now=None):
    """Price both sides of an exact source contract; keep research status explicit."""
    validate_forecast(forecast, now)
    validate_quote(quote, forecast, now)
    probabilities, push = _probabilities(forecast, quote["market"], quote.get("line"))
    prices = quote.get("sides") or {}
    paired = all(finite(prices.get(side)) for side in probabilities)
    denominator = sum(1 / prices[side] for side in probabilities) if paired else None
    outcomes = {}
    for side, win in probabilities.items():
        decimal = prices.get(side)
        loss = max(0.0, 1 - win - push)
        conditional = win / (1 - push) if push < 1 else None
        market_probability = (1 / decimal) / denominator if paired else None
        ev = win * (decimal - 1) - loss if finite(decimal) else None
        outcomes[side] = dict(win_probability=round(win, 8), push_probability=round(push, 8),
                              loss_probability=round(loss, 8), conditional_win_probability=round(conditional, 8) if conditional is not None else None,
                              decimal_odds=decimal, market_no_vig_probability=round(market_probability, 8) if market_probability is not None else None,
                              edge=round(conditional - market_probability, 8) if conditional is not None and market_probability is not None else None,
                              expected_profit_per_unit=round(ev, 8) if ev is not None else None)
    selected = max(outcomes, key=lambda side: (
        outcomes[side]["expected_profit_per_unit"] if outcomes[side]["expected_profit_per_unit"] is not None else -math.inf,
        outcomes[side]["win_probability"], side))
    return dict(market=quote["market"], line=quote.get("line"), book=quote["book"],
                source=quote["source"], observed_at=quote["observed_at"], captured_at=quote["captured_at"],
                period="full_game", includes_overtime=True, draw_rule=quote.get("draw_rule"),
                outcomes=outcomes, selected_side=selected, paired_prices=paired,
                status="research_only", calibrated=False, recommended=False,
                forecast_digest=digest(forecast), quote_digest=digest(quote), quote=deepcopy(quote))


def grade(comparison, final):
    """Grade exactly the original line, never a later displayed line."""
    home, away = final.get("home_score"), final.get("away_score")
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (home, away)):
        raise ValueError("verified integer final scores required")
    market, line, side = comparison["market"], comparison.get("line"), comparison["selected_side"]
    value = home + away if market == "total" else home - away
    threshold = line if market == "total" else -line if market == "spread" else 0
    side_above = side in ("home", "over")
    outcome = "push" if value == threshold else "win" if ((value > threshold) == side_above) else "loss"
    price = comparison["outcomes"][side].get("decimal_odds")
    pnl = (0.0 if outcome == "push" else price - 1 if outcome == "win" else -1.0) if finite(price) else None
    return dict(outcome=outcome, actual=value, line=line, side=side, profit_per_unit=round(pnl, 8) if pnl is not None else None)


def closing_value(comparison, quote, forecast):
    """Compare last stored pregame observation, without calling it the true close."""
    validate_quote(quote, forecast, quote["captured_at"], fresh=False)
    original = comparison["quote"]
    if quote["market"] != original["market"] or quote["book"] != original["book"]:
        raise ValueError("closing observation is a different contract/book")
    side, old_line, new_line = comparison["selected_side"], original.get("line"), quote.get("line")
    line_movement = None
    if old_line is not None and new_line is not None:
        if comparison["market"] == "spread":
            line_movement = old_line - new_line if side == "home" else new_line - old_line
        else:
            line_movement = new_line - old_line if side == "over" else old_line - new_line
    old_price = (original.get("sides") or {}).get(side)
    new_price = (quote.get("sides") or {}).get(side)
    same_line = old_line == new_line
    later = moment(quote["observed_at"]) > moment(original["observed_at"])
    if not later:
        line_movement = None
    price_clv = old_price / new_price - 1 if later and same_line and finite(old_price) and finite(new_price) else None
    return dict(observed_at=quote["observed_at"], source=quote["source"], book=quote["book"],
                label="Last saved pregame observation", verified_final_close=False, later_observation=later,
                same_threshold=same_line, line_movement=round(line_movement, 6) if line_movement is not None else None,
                price_clv=round(price_clv, 8) if price_clv is not None else None)
