"""Match saved, authorized two-sided prices to the exact prospective decision.

This module makes no network requests. A market probability is an estimate,
never ground truth. Different thresholds and incomplete identities stay out.
"""

import math
from collections import Counter
from statistics import median
from .feeds import stamp, dt
from . import market_math, quote_currentness

SCHEMA = "DAMES_MARKET_QUOTES_V1"
INTEGER_STATS = frozenset({
    "PTS", "REB", "AST", "PRA", "REC", "REC_YDS", "TGT", "RUSH_ATT",
    "RUSH_YDS", "RUSH_REC_YDS", "PASS_ATT", "PASS_CMP", "PASS_YDS",
    "PASS_TD", "PASS_INT", "PASS_RUSH_YDS", "ANY_TD", "Longest Reception",
    "Longest Rush", "Longest Completion", "Kicking Points", "FG Made",
})


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def implied(odds):
    if not finite(odds) or abs(odds) < 100:
        raise ValueError("American odds must be finite and have magnitude at least 100")
    return -odds / (100 - odds) if odds < 0 else 100 / (100 + odds)


def devig(over_odds, under_odds, method="proportional"):
    """Paired margin removal, conditional on no push; proportional stays primary.

    The original three-key result and default behavior are preserved. Alternate
    methods are explicit sensitivity calculations, never selected to maximize EV.
    """
    # Preserve the existing strict input contract (no bools or numeric strings).
    implied(over_odds)
    implied(under_odds)
    result = market_math.devig_probabilities([
        market_math.decimal_from_american(over_odds),
        market_math.decimal_from_american(under_odds),
    ], method)
    if result["status"] != "estimated":
        raise ValueError(result["reason"])
    return dict(more=result["probabilities"][0], less=result["probabilities"][1],
                overround=result["overround"])


def _method_evidence(over_odds, under_odds, side, push):
    odds = [market_math.decimal_from_american(over_odds),
            market_math.decimal_from_american(under_odds)]
    methods = {}
    for method in market_math.DEVIG_METHODS:
        result = market_math.devig_probabilities(odds, method)
        available = result["status"] == "estimated"
        conditional = result["probabilities"][0 if side == 1 else 1] if available else None
        methods[method] = dict(status=result["status"], probability=conditional * (1 - push) if available else None,
                               conditional_probability=conditional, parameter=result["parameter"],
                               reason=result.get("reason"), input_is_underround=result["input_is_underround"])
    return methods


def _dispersion(values):
    center = median(values)
    mean = math.fsum(values) / len(values)
    return dict(count=len(values), median=center, range=[min(values), max(values)],
                span=max(values)-min(values),
                population_stddev=math.sqrt(math.fsum((value-mean)**2 for value in values)/len(values)),
                median_absolute_deviation=median(abs(value-center) for value in values),
                is_confidence_interval=False)


def _identity_value(value):
    if isinstance(value, str) and value.strip():
        return value
    if type(value) is int and value > 0:
        return str(value)
    return None


def _same_identity(card, quote):
    for name in ("sport", "game", "pid", "team", "stat"):
        expected = _identity_value(card.get(name))
        if expected is None or expected != _identity_value(quote.get(name)):
            return False
    return stamp(card.get("start")) == stamp(quote.get("start"))


def match(card, saved, now, current_quotes=None):
    """Return a fresh exact-line estimate, or explain why it is unavailable.

    Required quote fields: sport/game/start/pid/team/stat/line/period,
    bookmaker/source/quote_id, identity_verified, observed_at/captured_at,
    over_odds and under_odds. Fantasy markets also require matching explicit
    scoring_rules. Integer-line odds need a supplied market push probability.
    """
    out = dict(status="unavailable", probability=None, exact_line=False,
               books=[], method="median_proportional_devig",
               reason="No matching saved two-sided sportsbook prices")
    now = stamp(now)
    if not isinstance(card, dict) or not now:
        return dict(out, reason="Candidate and timezone-aware decision time are required")
    if not isinstance(saved, dict) or saved.get("schema") != SCHEMA:
        return out
    for field in ("generated", "generated_at"):
        if field in saved and (not stamp(saved[field]) or stamp(saved[field]) > now):
            return dict(out, reason="Sportsbook envelope has an invalid or future generation time")
    quotes = saved.get("quotes")
    if not isinstance(quotes, list):
        return dict(out, reason="Invalid sportsbook receipt collection")
    observed = stamp(card.get("observed", card.get("capture")))
    candidate_capture = stamp(card.get("capture"))
    start = stamp(card.get("start"))
    if (not isinstance(card.get("stat"), str) or not card["stat"]
            or card.get("sport") not in ("NBA", "NFL")
            or any(_identity_value(card.get(field)) is None for field in ("game", "pid", "team"))
            or not observed or not start or not candidate_capture or not observed <= candidate_capture <= now < start
            or not finite(card.get("line")) or type(card.get("side")) is not int
            or card.get("side") not in (1, -1)
            or card.get("period") != "full_game"):
        return dict(out, reason="Candidate identity, time or scope is incomplete")
    max_age = dt.timedelta(minutes=30) if card.get("sport") == "NBA" else dt.timedelta(hours=12)
    observed = quote_currentness.observed_at(card, now, current_quotes)
    if not observed:
        return dict(out, reason="Candidate line is absent from the latest verified response")
    if now - observed >= max_age:
        return dict(out, reason="Candidate line is stale")
    rejected = Counter()
    selected, conflicts = {}, set()
    for q in quotes:
        if not isinstance(q, dict) or not _same_identity(card, q):
            continue
        if not finite(q.get("line")) or q["line"] != card["line"]:
            rejected["different threshold"] += 1
            continue
        if q.get("period") != card["period"]:
            rejected["different period"] += 1
            continue
        if card["stat"] in ("FPTS", "FANTASY", "Fantasy Score") and (
            not card.get("scoring_rules") or card["scoring_rules"] != q.get("scoring_rules")
        ):
            rejected["unmatched fantasy scoring"] += 1
            continue
        book = q.get("bookmaker", "")
        book = book.strip().lower() if isinstance(book, str) else ""
        if (q.get("identity_verified") is not True or not isinstance(q.get("source"), str) or not q["source"].strip()
                or not isinstance(q.get("quote_id"), str) or not q["quote_id"].strip() or not book or book == "prizepicks"
                or any(word in book for word in ("test", "demo", "example", "mock"))):
            rejected["missing verified provenance"] += 1
            continue
        seen, capture = stamp(q.get("observed_at")), stamp(q.get("captured_at"))
        if (not seen or not capture or not seen <= capture <= now < start
                or now - seen >= max_age
                or abs((seen - observed).total_seconds()) > 900):
            rejected["stale or misaligned price"] += 1
            continue
        try:
            probabilities = devig(q.get("over_odds"), q.get("under_odds"))
        except ValueError:
            rejected["invalid paired prices"] += 1
            continue
        fantasy = card["stat"] in ("FPTS", "FANTASY", "Fantasy Score")
        grid = (0.02 if card["sport"] == "NFL" else 0.1) if fantasy else 1.0 if card["stat"] in INTEGER_STATS else None
        scaled_line = card["line"] / grid if grid else None
        if scaled_line is not None and not math.isfinite(scaled_line):
            rejected["invalid threshold geometry"] += 1
            continue
        can_tie = grid is None or math.isclose(scaled_line, round(scaled_line), abs_tol=1e-8, rel_tol=0)
        push = q.get("push_probability") if can_tie else 0.0
        if not finite(push) or not 0 <= push <= 1:
            rejected["market push probability unavailable"] += 1
            continue
        conditional = probabilities["more" if card["side"] == 1 else "less"]
        methods = _method_evidence(q["over_odds"], q["under_odds"], card["side"], push)
        evidence = dict(bookmaker=book, source=q["source"], quote_id=str(q["quote_id"]),
                        observed_at=q["observed_at"], captured_at=q["captured_at"],
                        probability=conditional * (1 - push), conditional_probability=conditional,
                        push_probability=push, overround=probabilities["overround"],
                        over_odds=q["over_odds"], under_odds=q["under_odds"],
                        decimal_odds=market_math.decimal_from_american(q["over_odds"] if card["side"] == 1 else q["under_odds"]),
                        primary_method="proportional", methods=methods,
                        method_range=[min(x["probability"] for x in methods.values() if x["probability"] is not None),
                                      max(x["probability"] for x in methods.values() if x["probability"] is not None)],
                        is_known_true_probability=False)
        old = selected.get(book)
        if old is not None and seen == stamp(old["observed_at"]):
            if any(evidence[k] != old[k] for k in ("probability", "push_probability", "overround")):
                conflicts.add(book)
            continue
        if old is None or seen > stamp(old["observed_at"]):
            selected[book] = evidence
            conflicts.discard(book)
    rows = [v for k, v in sorted(selected.items()) if k not in conflicts]
    if not rows:
        if conflicts:
            rejected["conflicting same-time quotes"] += len(conflicts)
        return dict(out, rejected=dict(rejected), reason=(
            "; ".join(sorted(rejected)) if rejected else out["reason"]))
    value = median(r["probability"] for r in rows)
    method_consensus = {}
    all_estimates = []
    for method in market_math.DEVIG_METHODS:
        values = [r["methods"][method]["probability"] for r in rows
                  if r["methods"][method]["probability"] is not None]
        all_estimates.extend(values)
        method_consensus[method] = dict(status="estimated" if values else "unavailable",
                                        probability=median(values) if values else None,
                                        books=len(values))
    consensus_values = [x["probability"] for x in method_consensus.values() if x["probability"] is not None]
    method_sensitivity = dict(_dispersion(consensus_values), primary_method="proportional",
                              by_method=method_consensus,
                              interpretation="Differences between fixed pricing assumptions; not a confidence interval")
    book_dispersion = dict(_dispersion([r["probability"] for r in rows]),
                           interpretation="Across-book disagreement under the primary proportional method")
    return dict(status="matched", probability=value, exact_line=True,
                method="median_proportional_devig", books=rows,
                observed_at=min((r["observed_at"] for r in rows), key=stamp),
                range=[min(r["probability"] for r in rows), max(r["probability"] for r in rows)],
                method_sensitivity=method_sensitivity, book_dispersion=book_dispersion,
                sensitivity_range=[min(all_estimates), max(all_estimates)],
                sensitivity_is_confidence_interval=False, primary_method="proportional",
                method_selection="fixed_primary_not_maximum_expected_value",
                pricing_version=market_math.VERSION,
                reason="Exact line, identity, scoring and contemporaneous paired prices",
                is_known_true_probability=False, rejected=dict(rejected))


def paired_scores(rows):
    """Compare frozen model and market probabilities on the identical cases.

    This is diagnostic only; a blend is not promoted on the evaluation data.
    Repeated observations of the same candidate do not multiply its sample.
    """
    first, conflicts = {}, set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        uid = _identity_value(r.get("candidate_id"))
        game = _identity_value(r.get("game"))
        if uid is None or game is None or r.get("sport") not in ("NBA", "NFL"):
            continue
        # Canonical identifiers prevent re-serialized IDs from inflating sample sizes.
        r = dict(r, candidate_id=uid, game=game)
        saved, start, settled = (stamp(r.get(k)) for k in ("frozen_at", "start", "settled_at"))
        if not saved or not start or not settled or not saved < start <= settled:
            continue
        if type(r.get("won")) is not int or r.get("won") not in (0, 1):
            continue
        if any(not finite(r.get(k)) or not 0 <= r[k] <= 1 for k in ("model_probability", "market_probability")):
            continue
        old = first.get(uid)
        if old is None or saved < stamp(old["frozen_at"]):
            first[uid] = r
            conflicts.discard(uid)
        elif saved == stamp(old["frozen_at"]) and r != old:
            conflicts.add(uid)
    cases = [v for k, v in first.items() if k not in conflicts]
    out = dict(samples=len(cases), games=len({(r.get("sport"), r.get("game")) for r in cases}),
               status="diagnostic_only", automatically_promoted=False)
    for name in ("model", "market"):
        if not cases:
            out[name] = dict(brier=None, log_loss=None)
            continue
        probabilities = [min(1 - 1e-12, max(1e-12, r[name + "_probability"])) for r in cases]
        out[name] = dict(
            brier=sum((r[name + "_probability"] - r["won"]) ** 2 for r in cases) / len(cases),
            log_loss=-sum(r["won"] * math.log(p) + (1 - r["won"]) * math.log(1 - p)
                          for r, p in zip(cases, probabilities)) / len(cases))
    return out
