"""Bounded research diagnostics from already saved paired sportsbook prices.

No provider requests, stake execution, or recommendations. Every price passes
the exact identity/time/scoring matcher. Sportsbook thresholds other than the
current PrizePicks threshold are explicitly labelled; the model's probability
is never copied onto those different contracts. Unknown middle probabilities,
fees, acceptance, limits and cross-book void rules remain unknown.
"""

from __future__ import annotations

import itertools
import json
import math
from collections import Counter, defaultdict
from statistics import median

from . import market_math, market_reference
from .feeds import dt, stamp


SCHEMA = "DAMES_MARKET_STRUCTURES_V1"
MAX_RESULTS = 20
MAX_IDENTITIES = 200
MAX_LINE_LEVELS = 12
SPORTS = ("NBA", "NFL")


def _key(row):
    start = stamp(row.get("start"))
    if not start:
        return None
    try:
        scoring = json.dumps(row.get("scoring_rules") if row.get("stat") in ("FPTS", "FANTASY", "Fantasy Score") else None,
                             sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return tuple(str(row.get(k, "")) for k in ("sport", "game", "pid", "team", "stat", "period")) + (start.isoformat(), scoring)


def _valid_card(card, now):
    if not isinstance(card, dict) or card.get("sport") not in SPORTS:
        return False
    if any(not isinstance(card.get(k), str) or not card[k] for k in ("game", "pid", "team", "stat")):
        return False
    observed, captured, start = (stamp(card.get(k)) for k in ("observed", "capture", "start"))
    window = dt.timedelta(minutes=30 if card["sport"] == "NBA" else 720)
    return bool(observed and captured and start and observed <= captured <= now < start
                and now-observed < window and market_reference.finite(card.get("line"))
                and type(card.get("side")) is int and card["side"] in (-1, 1)
                and card.get("period") == "full_game"
                and ("is_standard" not in card or card["is_standard"] is True)
                and ("bookmaker" not in card or card["bookmaker"] == "prizepicks"))


def _side_probability(book, side, method="proportional"):
    result = book["methods"][method]
    p = result.get("probability")
    if p is None:
        return None
    # All structural matches are evaluated with side=More; retain push mass.
    return p if side == 1 else max(0.0, 1-book["push_probability"]-p)


def _price(book, side):
    return market_math.decimal_from_american(book["over_odds"] if side == 1 else book["under_odds"])


def _cannot_push(card, line):
    """Zero estimated push mass does not prove a complete settlement support."""
    if card["stat"] in market_reference.INTEGER_STATS:
        grid = 1.0
    elif card["stat"] in ("FPTS", "FANTASY", "Fantasy Score"):
        grid = .02 if card["sport"] == "NFL" else .1
    else:
        return False
    scaled = line/grid
    return math.isfinite(scaled) and not math.isclose(scaled, round(scaled), abs_tol=1e-8, rel_tol=0)


def _source(book, side):
    return dict(bookmaker=book["bookmaker"], source=book["source"], quote_id=book["quote_id"],
                observed_at=book["observed_at"], captured_at=book["captured_at"],
                side="More" if side == 1 else "Less", decimal_odds=_price(book, side))


def _identity(card, line):
    return dict(sport=card["sport"], game=card["game"], start=card["start"], pid=card["pid"],
                player=card.get("player", card["pid"]), team=card["team"], stat=card["stat"],
                line=line, current_candidate_line=card["line"], period="full_game",
                scoring_rules=card.get("scoring_rules"), scope="sportsbook_prices_not_prizepicks_payouts")


def _keep(rows, row, value):
    rows.append(row)
    rows.sort(key=lambda item: (value(item), str(item.get("pid")), str(item.get("line"))), reverse=True)
    del rows[MAX_RESULTS:]


def diagnose(saved, current_cards, now):
    """Return by-sport price arithmetic, leave-one-book-out gaps and middles.

    Current cards establish the player's current fixture and stat scope. Nearby
    saved sportsbook thresholds are matched separately, solely for structural
    price analysis. All result lists are bounded, all decisions remain paper.
    """
    now = stamp(now)
    if not now:
        raise ValueError("diagnose requires a timezone-aware current time")
    sports = {sport: dict(counts=Counter(), arbitrage=[], quote_gaps=[], middles=[],
                          unavailable_reasons=Counter()) for sport in SPORTS}
    result = dict(schema=SCHEMA, generated=now.isoformat(), research_only=True,
                  execution_enabled=False, recommendations=[], sports=sports,
                  limits=dict(max_results_per_kind=MAX_RESULTS, max_identities=MAX_IDENTITIES,
                              max_line_levels_per_identity=MAX_LINE_LEVELS),
                  assumptions=["Only saved current paired prices are used", "Prices are estimates, not true probabilities",
                               "Zero fees are an explicit arithmetic scenario, not verified costs",
                               "Acceptance, cross-book settlement and limits are not verified",
                               "No range probability is inferred from a point projection"])
    source_ok = isinstance(saved, dict) and saved.get("schema") == market_reference.SCHEMA and isinstance(saved.get("quotes"), list)
    if source_ok:
        source_ok = all(field not in saved or (stamp(saved[field]) and stamp(saved[field]) <= now)
                        for field in ("generated", "generated_at"))
    if not source_ok or not isinstance(current_cards, list):
        result["status"] = "unavailable"
        for report in sports.values():
            report["unavailable_reasons"]["Valid saved prices and current cards are required"] = 1
        return result
    quote_families = defaultdict(list)
    for quote in saved["quotes"]:
        if isinstance(quote, dict) and market_reference.finite(quote.get("line")):
            key = _key(quote)
            if key is not None:
                quote_families[key].append(quote)
    anchors = {}
    for card in current_cards:
        sport = card.get("sport") if isinstance(card, dict) else None
        if sport in SPORTS:
            sports[sport]["counts"]["current_cards"] += 1
        if not _valid_card(card, now):
            if sport in SPORTS:
                sports[sport]["unavailable_reasons"]["Invalid, stale or started current identity"] += 1
            continue
        key = _key(card)
        if key is None:
            continue
        previous = anchors.get(key)
        if previous is None or (stamp(card["observed"]), stamp(card["capture"])) > (stamp(previous["observed"]), stamp(previous["capture"])):
            anchors[key] = card
    available = [(key, card) for key, card in anchors.items() if key in quote_families]
    available.sort(key=lambda pair: (stamp(pair[1]["start"]), pair[0]))
    result["identities_limited"] = max(0, len(available)-MAX_IDENTITIES)
    for key, card in available[:MAX_IDENTITIES]:
        report = sports[card["sport"]]
        report["counts"]["identities_considered"] += 1
        quotes = quote_families[key]
        levels = sorted({q["line"] for q in quotes}, key=lambda line: (abs(line-card["line"]), line))
        report["counts"]["line_levels_limited"] += max(0, len(levels)-MAX_LINE_LEVELS)
        matched = {}
        for line in levels[:MAX_LINE_LEVELS]:
            scoped = dict(saved, quotes=quotes)
            reference = market_reference.match(dict(card, line=line, side=1), scoped, now)
            if reference["status"] != "matched":
                report["unavailable_reasons"][reference["reason"]] += 1
                continue
            matched[line] = reference
            books = reference["books"]
            report["counts"]["matched_line_levels"] += 1
            report["counts"]["matched_book_pairs"] += len(books)
            over = max(books, key=lambda book: (_price(book, 1), book["bookmaker"]))
            under = max(books, key=lambda book: (_price(book, -1), book["bookmaker"]))
            # A possible tie is a third settlement state even if an estimate
            # assigns it zero mass. Only off-grid lines remove that outcome.
            no_push = _cannot_push(card, line) and over["push_probability"] == under["push_probability"] == 0
            calculation = market_math.arbitrage([_price(over, 1), _price(under, -1)],
                complete_outcomes=no_push, feasibility=dict(quotes_verified=True,
                    simultaneous=False, settlement_compatible=False, limits_verified=False))
            arb = dict(_identity(card, line), status=calculation["status"], calculation=calculation,
                       expected_net_return=calculation["expected_net_return"],
                       sources=[_source(over, 1), _source(under, -1)],
                       push_settlement_unresolved=not no_push, recommendation=False,
                       fee_assumption="Zero fees; actual costs unverified")
            report["counts"]["arbitrage_price_sets"] += 1
            report["counts"]["positive_arbitrage_arithmetic"] += int(calculation["positive_payoff_under_assumptions"])
            _keep(report["arbitrage"], arb, lambda row: row["expected_net_return"] if row["expected_net_return"] is not None else -2)
            if len(books) < 2:
                report["unavailable_reasons"]["Another distinct book is required for a leave-one-book-out benchmark"] += 1
                continue
            for target in books:
                others = [book for book in books if book["bookmaker"] != target["bookmaker"]]
                for side in (1, -1):
                    p = median(_side_probability(book, side) for book in others)
                    push = median(book["push_probability"] for book in others)
                    estimate = market_math.binary_ev(p, _price(target, side), push)
                    methods = {}
                    for method in market_math.DEVIG_METHODS:
                        values = [_side_probability(book, side, method) for book in others]
                        values = [value for value in values if value is not None]
                        methods[method] = median(values) if values else None
                    gap = dict(_identity(card, line), side="More" if side == 1 else "Less",
                               target=_source(target, side), reference_books=[book["bookmaker"] for book in others],
                               reference_book_count=len(others), benchmark_probability=p,
                               benchmark_push_probability=push, benchmark_method="proportional_leave_one_book_out",
                               method_probabilities=methods, expected_net_return=estimate["expected_net_return"],
                               fair_probability_is_known=False, recommendation=False,
                               status="price_gap_research", fee_assumption="Zero fees; actual costs unverified")
                    report["counts"]["leave_one_book_out_cases"] += 1
                    report["counts"]["positive_quote_gaps"] += int(gap["expected_net_return"] > 1e-12)
                    _keep(report["quote_gaps"], gap, lambda row: row["expected_net_return"])
        if card["stat"] not in market_reference.INTEGER_STATS:
            if len(matched) > 1:
                report["unavailable_reasons"]["Integer-stat halfpoint middle model does not cover this scoring grid"] += 1
            continue
        halfpoints = [line for line in matched if float(line).is_integer() is False and float(2*line).is_integer()]
        for lower, upper in itertools.combinations(sorted(halfpoints), 2):
            over = max(matched[lower]["books"], key=lambda book: (_price(book, 1), book["bookmaker"]))
            under = max(matched[upper]["books"], key=lambda book: (_price(book, -1), book["bookmaker"]))
            calculation = market_math.middle(lower, upper, _price(over, 1), _price(under, -1))
            item = dict(_identity(card, lower), upper_line=upper, status="range_probability_missing",
                        range_inclusive=calculation["range_inclusive"],
                        break_even_middle_probability=calculation["break_even_middle_probability"],
                        break_even_middle_probability_range=calculation["break_even_middle_probability_range"],
                        middle_probability=None, expected_net_return=None,
                        net_profit_by_region=calculation["net_profit_by_region"],
                        roi_by_region=calculation["roi_by_region"], total_stake=calculation["total_stake"],
                        sources=[_source(over, 1), _source(under, -1)], recommendation=False,
                        reason="Requires a verified probability for this exact integer range and compatible settlement")
            report["counts"]["middle_price_ranges"] += 1
            _keep(report["middles"], item, lambda row: -max(row["break_even_middle_probability_range"]))
    result["status"] = "research_available" if any(report["counts"].get("matched_line_levels") for report in sports.values()) else "unavailable"
    for report in sports.values():
        report["counts"] = dict(report["counts"])
        report["unavailable_reasons"] = dict(report["unavailable_reasons"])
    return result
