#!/usr/bin/env python3
"""Generate the deterministic role catalog. This script never starts a worker."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path


SPEC = "company/orca/PREDICTION_EVIDENCE.md"
DEPARTMENT_COUNTS = {
    "NBA Prediction Models": 40,
    "NFL Prediction Models": 35,
    "Statistical Research": 25,
    "Independent Validation": 25,
    "Data Quality": 25,
    "Production Automation": 20,
    "Website Experience": 10,
    "Infrastructure Security": 10,
    "Coordination": 10,
}
INITIAL_ROLE_IDS = [
    "data-no-vig", "data-capture", "data-dnp", "data-late-finals",
    "nba-ast-errors", "ops-nba-pilot", "ops-nfl-pilot", "research-fallback",
    "research-multiplicity", "validation-temporal", "validation-statistics",
    "ops-cohorts",
]

# Explicit market mechanisms keep similarly named reviews from becoming copies
# of one another. Player and event models deliberately use different evidence.
NBA_MARKETS = [
    ("PTS", "Points", "minutes, field-goal attempts, three-point attempts and free throws", "learning/nba.py"),
    ("REB", "Rebounds", "rebound opportunities, team pace and offensive/defensive rebound rates", "learning/nba.py"),
    ("AST", "Assists", "passing opportunity, role, teammate conversion and verified assist outcomes", "learning/nba.py"),
    ("PRA", "Points rebounds assists", "the joint distribution and covariance of points, rebounds and assists", "learning/nba.py"),
    ("FANTASY", "Fantasy score", "the exact fantasy scoring definition, stocks, turnovers and component covariance", "learning/nba.py"),
    ("3PM", "Three-pointers", "three-point attempt volume, shooting uncertainty and discrete made-shot tails", "learning/nba.py"),
    ("ML", "Moneyline", "team win probability, expected margin, lineup availability and overtime semantics", "game_predictions/nba.py"),
    ("SPREAD", "Spread", "the team margin distribution, home/away orientation and exact spread threshold", "game_predictions/nba.py"),
    ("TOTAL", "Game total", "possessions, offensive/defensive efficiency, shared pace and overtime totals", "game_predictions/nba.py"),
]
NFL_MARKETS = [
    ("PASS_YDS", "Passing yards", "team dropbacks, pass attempts, completions and yards per completion", "learning/nfl.py"),
    ("RUSH_YDS", "Rushing yards", "carry volume, player share, game script and yards per carry", "learning/nfl.py"),
    ("REC_YDS", "Receiving yards", "target volume, catch rate and yards per catch with same-team history", "learning/receiver.py"),
    ("RECEPTIONS", "Receptions", "route participation when authorized, target share and catch conversion", "learning/receiver.py"),
    ("LONGEST_REC", "Longest reception", "opportunity-conditioned extreme-play tails and explicit longest-catch finals", "learning/nfl_final_markets.py"),
    ("KICKING_POINTS", "Kicking points", "field-goal opportunities, extra points, scoring rules and weather", "learning/nfl_final_markets.py"),
    ("FANTASY", "Fantasy score", "the exact scoring definition and covariance of passing, rushing and receiving", "learning/nfl.py"),
    ("ML", "Moneyline", "team win probability, scoring margin, overtime and tie settlement", "game_predictions/nfl.py"),
    ("SPREAD", "Spread", "integer scoring margins, push probability and home/away spread orientation", "game_predictions/nfl.py"),
    ("TOTAL", "Game total", "pace, possessions, team scoring dependence, weather and total push mass", "game_predictions/nfl.py"),
]


def role(role_id, name, department, focus, mode, evidence, requirements, *, sport=None, market=None):
    item = {
        "id": role_id,
        "name": name,
        "department": department,
        "focus": focus,
        "mode": mode,
        "evidence": list(dict.fromkeys([SPEC, *evidence])),
        "evidence_requirements": list(requirements),
        "write_scope": [f"research/orca_candidates/{role_id}/", f"tests/orca_candidates/{role_id}/"],
        "depends_on": [],
    }
    if sport is not None:
        item["sport"] = sport
    if market is not None:
        item["market"] = market
    return item


def catalog(prefix, department, entries):
    """Expand explicit topic/name/focus/evidence declarations, not numbered roles."""
    return [role(f"{prefix}-{slug}", name, department, focus, mode, paths, reqs)
            for slug, name, focus, mode, paths, reqs in entries]


def market_roles():
    result = []
    for sport, markets, department, lenses in (
        ("NBA", NBA_MARKETS, "NBA Prediction Models", ("forecast", "calibration", "market", "errors")),
        ("NFL", NFL_MARKETS, "NFL Prediction Models", ("forecast", "calibration", "market")),
    ):
        for code, label, mechanism, implementation in markets:
            event_market = code in {"ML", "SPREAD", "TOTAL"}
            for lens in lenses:
                task_id = f"{sport.lower()}-{code.lower().replace('_', '-')}-{lens}"
                if lens == "forecast":
                    focus = (f"Preregister one {sport} {label.lower()} shadow hypothesis about {mechanism}. "
                             "Use only features available before each saved decision; compare on identical future cases, "
                             "keep current forecasts immutable and return a candidate plus reproduction evidence.")
                    paths, reqs, mode = [implementation, "learning/README.md"], ["PRED-11", "PRED-13"], "research"
                elif lens == "calibration":
                    focus = (f"Audit {sport} {label.lower()} probabilities for {mechanism}. "
                             "Reproduce proper scores, probability-bin support, push/conditional semantics and independent-game counts. "
                             "Retain failed frozen trials and withhold unsupported calibrated labels.")
                    paths = [implementation, "game_predictions/evidence.py" if event_market else "learning/validation.py"]
                    reqs, mode = ["PRED-08", "PRED-13"], "review"
                elif lens == "market":
                    focus = (f"Compare saved {sport} {label.lower()} forecasts with exact current sportsbook contracts while checking {mechanism}. "
                             "Use matching player/event, period, threshold, source clocks and push mass; report no-vig, blend and close coverage "
                             "without collecting new paid quotes or treating market prices as truth.")
                    paths = [implementation, "game_predictions/markets.py" if event_market else "learning/market_reference.py", "learning/market_learning.py"]
                    reqs, mode = ["PRED-01", "PRED-02", "PRED-04", "PRED-14"], "review"
                else:
                    focus = (f"Trace {sport} {label.lower()} forecast misses and unavailable results to {mechanism}. "
                             "Separate model error, wrong identity, missing original forecasts, verified exclusions and pending finals. "
                             "Retain the full candidate pool and propose the smallest reproducible repair.")
                    paths, reqs, mode = [implementation, "learning/evidence_audit.py"], ["PRED-10", "PRED-13"], "review"
                if event_market:
                    reqs = list(dict.fromkeys([*reqs, "PRED-12"]))
                result.append(role(task_id, f"{sport} {label} {lens}", department, focus, mode, paths, reqs, sport=sport, market=code))
    return result


def build_manifest():
    roles = market_roles()
    roles += catalog("nba", "NBA Prediction Models", [
        ("minutes", "NBA minutes allocation", "Research a registered minutes challenger using prior starts, recent workload and complete team allocation; audit 240-minute constraints and blowout scenarios without labeling inferred starters confirmed.", "research", ["learning/nba.py", "learning/README.md"], ["PRED-11", "PRED-13"]),
        ("injury", "NBA injury availability", "Audit exact-game injury freshness, teammate-absence context and role changes; preserve unknown status and distinguish historical associations from confirmed lineup effects.", "review", ["learning/nba.py", "learning/feeds.py"], ["PRED-10", "PRED-11"]),
        ("coherence", "NBA cross-market coherence", "Check that points, rebounds, assists, PRA and fantasy forecasts share compatible component definitions and distributions; identify impossible sums or independence assumptions without rewriting frozen predictions.", "review", ["learning/nba.py", "tests/test_model_learning_distribution.py"], ["PRED-05", "PRED-11"]),
        ("selection", "NBA candidate selection", "Compare all eligible NBA candidates with selected and PASS populations by frozen market cohort; quantify selection bias, missingness and model-disagreement exclusions before proposing ranking changes.", "research", ["learning/policy.py", "learning/slip_learning.py"], ["PRED-03", "PRED-13"]),
    ])
    roles += catalog("nfl", "NFL Prediction Models", [
        ("receiving-chain", "NFL receiving opportunity chain", "Reproduce the scoped recent-catch-rate receiving-yards arm from three qualifying same-team appearances with eight long-rate target pseudo-observations; preserve longer-window pass volume, target share and yards per catch.", "review", ["learning/receiver.py", "tests/test_model_learning_receiver.py"], ["PRED-11", "PRED-13"]),
        ("availability", "NFL participation and availability", "Reconcile verified active/inactive status with offensive participation and frozen player contracts; distinguish absent box-score rows from explicit DNP and preserve unresolved evidence.", "review", ["learning/nfl.py", "tests/test_nfl_verified_participation.py"], ["PRED-10", "PRED-11"]),
        ("weather", "NFL weather uncertainty", "Research timestamped venue, roof and weather effects using authorized observations available before kickoff; declare uncertainty and an unchanged baseline when exact venue or weather evidence is absent.", "research", ["learning/nfl.py", "learning/feeds.py"], ["PRED-03", "PRED-11"]),
        ("volume", "NFL team volume consistency", "Audit team pass/rush volume, individual shares and game-script scenarios for mass balance; retain unassigned opportunity on incomplete rosters instead of forcing every player forecast upward.", "review", ["learning/nfl.py", "learning/receiver.py"], ["PRED-11", "PRED-13"]),
        ("routes", "NFL authorized route research", "Review authorized route exports for complete same-team windows and available-at timestamps. HeatRadar is manual-only: never scrape or automate its UI/API; missing route evidence stays unavailable.", "research", ["learning/receiver.py", "learning/README.md"], ["PRED-11", "PRED-14"]),
    ])
    roles += catalog("research", "Statistical Research", [
        ("fallback", "Method fallback research", "Reproduce controlled model/market/blend fallback when quotes expire, mappings change or current authoritative finals disappear; preserve eligible incumbent or PASS and propose only candidate repairs.", "review", ["learning/method_selection.py", "tests/test_market_method_selection.py"], ["PRED-09"]),
        ("multiplicity", "Multiple-hypothesis control", "Inventory every fleet experiment and related hypothesis family, including failed variants; require a predeclared outer holdout and multiplicity plan before interpreting a selected winner as confirmatory evidence.", "review", ["learning/METHOD_SELECTION.md", "learning/validation.py"], ["PRED-08", "PRED-13"]),
        ("chronology", "Chronological model design", "Design nested chronological training and evaluation splits with availability cutoffs and an untouched outer future sample; show that feature construction cannot read later games or revised future facts.", "research", ["learning/feeds.py", "learning/validation.py"], ["PRED-11", "PRED-13"]),
        ("ablation", "Feature ablation design", "Preregister a bounded ablation of one opportunity or matchup feature on the same eligible cases; keep the target metric and future sample fixed and report all attempted arms.", "research", ["learning/shadow.py", "learning/nba_sparse_shadow.py"], ["PRED-11", "PRED-13"]),
        ("shrinkage", "Probability shrinkage research", "Audit the fixed regularized probability-shrinkage challenger against raw and incumbent calibration on identical later games; measure proper-score gain without fitting the holdout.", "research", ["learning/shadow.py", "tests/test_model_learning_shadow.py"], ["PRED-02", "PRED-08"]),
        ("ensemble", "Ensemble weight research", "Evaluate training-only regularized blend weights and their stability across eligible cohorts; freeze the selected weight and preserve no-blend status when training support is insufficient.", "research", ["learning/market_learning.py", "learning/policy.py"], ["PRED-02", "PRED-13"]),
        ("tails", "Distribution tail research", "Compare registered discrete-tail models for rare assists, three-pointers and longest plays using appropriate opportunity conditioning; test tail calibration separately from point-error improvement.", "research", ["learning/nba.py", "learning/nfl.py"], ["PRED-08", "PRED-11"]),
        ("overdispersion", "Count overdispersion research", "Measure count variance versus mean in training windows and preregister one overdispersion challenger; validate on future full distributions rather than adding an arbitrary confidence multiplier.", "research", ["learning/nba.py", "learning/nfl.py"], ["PRED-08", "PRED-13"]),
        ("bootstrap", "Dependent-sample interval research", "Review game/date-block bootstrap units and fixed seeds so repeated player lines do not masquerade as independent samples; reproduce interval coverage diagnostics with clearly labeled synthetic checks.", "review", ["learning/market_learning.py", "learning/method_selection.py"], ["PRED-08", "PRED-13"]),
        ("bins", "Probability-bin support", "Audit calibration bins, support thresholds and empty mappings across active families; retain withholding where a bin lacks independent examples and prevent retired families from inflating active progress.", "review", ["learning/validation.py", "learning/policy.py"], ["PRED-08"]),
        ("log-loss", "Log-loss diagnostics", "Recompute bounded probability log loss on identical model, market and blend records, including impossible or malformed probabilities; identify whether large confident errors drive any apparent improvement.", "review", ["learning/market_learning.py", "learning/method_selection.py"], ["PRED-02", "PRED-08"]),
        ("brier", "Brier decomposition", "Decompose prospective probability error into interpretable calibration and discrimination diagnostics using frozen cohorts; keep proper scores separate from win percentage and optional subset selection.", "research", ["learning/validation.py", "learning/market_learning.py"], ["PRED-08", "PRED-13"]),
        ("drift", "Season and role drift", "Preregister monitoring for shifts in role, minutes and outcome distributions using earlier observations; define evidence-based rollback triggers without refitting terminal future tests.", "research", ["learning/memory.py", "learning/policy.py"], ["PRED-03", "PRED-11", "PRED-13"]),
        ("cold-start", "Sparse-history research", "Evaluate explicit sparse-history baselines and uncertainty for rookies, transfers and new roles; keep insufficient-history exclusions visible and label synthetic-line diagnostics separately from real offered-line evidence.", "research", ["learning/nba_sparse_shadow.py", "tests/test_model_learning_nba_sparse_shadow.py"], ["PRED-08", "PRED-11"]),
        ("covariance", "Joint-outcome covariance", "Study correlated components and shared-game exposure using only training data; quantify when independence assumptions distort PRA, fantasy or slip return and require a separate future test for changes.", "research", ["learning/slip_math.py", "learning/nba.py"], ["PRED-05", "PRED-06", "PRED-13"]),
        ("discrepancy", "Model-market disagreement", "Investigate large model-market gaps through minutes, role, availability, identity and quote timing; compare subsequent errors for the entire flagged population instead of treating every gap as an edge.", "review", ["learning/market_learning.py", "learning/market_reference.py"], ["PRED-02", "PRED-03"]),
        ("synthetic-lines", "Synthetic threshold boundaries", "Audit whether experiments use actual offered thresholds or constructed grids; prevent synthetic-threshold scores, reconstructed forecasts and diagnostic seasons from inheriting prospective betting evidence labels.", "review", ["learning/evidence_audit.py", "learning/nba_sparse_shadow.py"], ["PRED-08", "PRED-13"]),
        ("error-cost", "Uncertainty versus execution cost", "Reproduce conservative scenario floors against model error, quote sensitivity, fees and payout terms; preserve unavailable status when support is missing and avoid individual-confidence claims from mean-bias intervals.", "research", ["learning/market_math.py", "learning/market_learning.py"], ["PRED-03", "PRED-05"]),
        ("sample-power", "Sample-size planning", "Verify significance, power and dependence inputs in sample planning, including the 1.644854 one-sided five-percent critical value; distinguish a planning target from attained prospective validation.", "review", ["learning/market_math.py", "tests/test_market_math.py"], ["PRED-08", "PRED-13"]),
        ("slip-distribution", "Slip distribution research", "Reproduce exact heterogeneous-leg payout distributions and sensitivity to probability error; compare only supported payout receipts and do not infer real return from guide examples or independent-leg simulations.", "research", ["learning/slip_math.py", "learning/slip_learning.py"], ["PRED-05"]),
        ("paper-risk", "Paper allocation comparison", "Compare equal allocation and bounded quarter-Kelly on the same selected historical paper entries and shared exposure; preserve daily budgets, overlaps, corrections and missing settlement evidence.", "research", ["learning/market_learning.py", "learning/market_math.py"], ["PRED-06"]),
        ("closing", "Closing-price diagnostics", "Measure comparable pregame close coverage and relation to future forecast error on frozen original thresholds; keep missing closes visible and never use in-play or retrospectively fetched prices as original closes.", "research", ["learning/market_learning.py", "tests/test_market_learning.py"], ["PRED-04", "PRED-13"]),
        ("feature-timing", "Feature availability audit", "Trace each candidate feature to its observed and available-at clocks; identify leakage from revised injuries, postgame statistics or after-start roster changes before any model experiment is scored.", "review", ["learning/feeds.py", "learning/receiver.py"], ["PRED-11", "PRED-13"]),
        ("structures", "Price-structure diagnostics", "Review saved cross-venue price gaps, exact middle intervals and complete-outcome arbitrage arithmetic; require observed range probability, compatible settlement and explicit execution limits, with no claim that mathematical opportunities were filled.", "research", ["learning/market_structures.py", "tests/test_market_structures.py"], ["PRED-03", "PRED-07"]),
        ("reproducibility", "Experiment reproducibility", "Replay declared experiments from code, input and plan digests with fixed seeds; record environment differences and unexplained score changes without regenerating original forecasts after outcomes.", "review", ["learning/validation.py", "learning/market_learning.py"], ["PRED-08", "PRED-13"]),
    ])
    # Nineteen distinct market reviewers plus six cross-cutting reviewers.
    for sport, markets in (("NBA", NBA_MARKETS), ("NFL", NFL_MARKETS)):
        for code, label, mechanism, implementation in markets:
            roles.append(role(
                f"validation-{sport.lower()}-{code.lower().replace('_', '-')}",
                f"Independent {sport} {label} reviewer", "Independent Validation",
                f"Independently challenge {sport} {label.lower()} candidate claims about {mechanism}. "
                "Reproduce the declared baseline and future sample, audit excluded cases and source clocks, "
                "and return a pass/fail review with unresolved evidence; do not approve the author's own result.",
                "review", [implementation, "learning/validation.py", "learning/METHOD_SELECTION.md"],
                ["PRED-08", "PRED-13", *( ["PRED-12"] if code in {"ML", "SPREAD", "TOTAL"} else [] )],
                sport=sport, market=code,
            ))
    roles += catalog("validation", "Independent Validation", [
        ("temporal", "Independent temporal evidence reviewer", "Audit all first-observation, capture, saved, available-at and kickoff orderings; reject after-result reconstruction, late-selected holdouts and refreshed quotes used to renew old forecast clocks.", "review", ["learning/validation.py", "learning/quote_currentness.py", "learning/method_selection.py"], ["PRED-08", "PRED-09", "PRED-13"]),
        ("selection", "Independent selection-bias reviewer", "Reconcile the unfiltered candidate population with selected, held, excluded and PASS rows; require outcome-independent sampling and retained loser variants before accepting an accuracy claim.", "review", ["learning/policy.py", "learning/slip_learning.py"], ["PRED-03", "PRED-13"]),
        ("statistics", "Independent statistical reviewer", "Recompute score differences, independent-game support, block intervals, multiplicity allocation and terminal decisions; challenge optimistic uncertainty and confirm that significance is not substituted for practical improvement.", "review", ["learning/method_selection.py", "learning/validation.py", "learning/market_math.py"], ["PRED-08", "PRED-09", "PRED-13"]),
        ("reproduction", "Independent reproduction reviewer", "Run the author's declared reproduction commands on pinned inputs and compare complete artifacts; verify hashes and failure cases while keeping original ledgers immutable.", "review", ["learning/evidence_audit.py", "tests/test_model_learning_evidence_audit.py"], ["PRED-10", "PRED-13"]),
        ("release", "Independent release-evidence reviewer", "Review candidate changes and actual CI/deployed-artifact receipts separately; require existing gates and observed live verification, and return a review only without merging or deploying.", "review", ["tests/test_dames_production_release.py", "tests/test_cloudflare_deployment_verification.py"], ["PRED-09", "PRED-13"]),
        ("performance", "Independent performance-claims reviewer", "Verify claimed improvements against fixed same-case prospective baselines and full uncertainty/coverage reporting; separate hit rate, Brier, log loss, CLV and paper returns from proof of profitability.", "review", ["learning/market_learning.py", "learning/README.md"], ["PRED-02", "PRED-04", "PRED-08"]),
    ])
    roles += catalog("data", "Data Quality", [
        ("no-vig", "No-vig source arithmetic", "Independently recompute saved American/decimal conversions and proportional/power/Shin probabilities on exact paired quotes; catch incomplete outcomes, contradictory books and conditional push errors without making provider requests.", "review", ["learning/market_math.py", "learning/market_reference.py", "tests/test_market_math.py"], ["PRED-01"]),
        ("capture", "Original capture completeness", "Reconcile each source receipt's exact returned scope with frozen comparisons and justified exclusions; distinguish saved-only display rows from currently returned offers and never recreate missing pregame evidence.", "review", ["learning/quote_currentness.py", "tests/test_capture_snapshot_publication.py"], ["PRED-10", "PRED-14"]),
        ("dnp", "Verified nonparticipant evidence", "Trace every DNP or no-offense exclusion to an exact official fixture and explicit participation evidence; preserve missing outcomes as pending and never turn an absent box-score row into a zero or inactive fact.", "review", ["learning/evidence_audit.py", "tests/test_nfl_verified_participation.py", "tests/test_nfl_reviewed_dnp.py"], ["PRED-10"]),
        ("late-finals", "Late final-result processing", "Audit overdue selected finals, their source retries and lifecycle reasons; recover only authorized final evidence through existing paths and keep the original fixed sample and grace deadline intact.", "review", ["learning/validation.py", "learning/evidence_audit.py", "tests/test_model_learning_validation_lifecycle.py"], ["PRED-08", "PRED-10"]),
        ("identity", "Player identity reconciliation", "Audit canonical IDs, aliases, suffixes and team changes across model, quote and final feeds; identify ambiguous joins and retain unresolved identity instead of attaching a similarly named player's result.", "review", ["learning/market_reference.py", "learning/feeds.py"], ["PRED-01", "PRED-10"]),
        ("fixture", "Exact fixture reconciliation", "Verify ordered home/away teams, official event IDs, start times and season/week identities across receipts; reject same-day team heuristics that can attach a different game.", "review", ["game_predictions/common.py", "learning/feeds.py", "tests/test_nfl_provider_event.cjs"], ["PRED-10", "PRED-12"]),
        ("timezones", "Timezone boundary evidence", "Audit Eastern display dates, UTC provider budgets and overnight slate boundaries; reproduce midnight, daylight-saving and postponed-start cases without advancing source observation times.", "review", ["learning/feeds.py", "game_predictions/common.py", "tests/test_nfl_live_schedule.py"], ["PRED-10", "PRED-14"]),
        ("quotes", "Quote freshness and provenance", "Trace observed, captured and verified-current clocks separately for each exact contract; reject removed, future-dated or expired quotes and retain original probability age.", "review", ["learning/quote_currentness.py", "learning/market_reference.py", "tests/test_quote_freshness.cjs"], ["PRED-01", "PRED-09"]),
        ("line-types", "Standard market scope", "Check standard PrizePicks eligibility and distinguish alternate, promotional and nonstandard line variants; preserve per-market not-requested, budget-blocked, provider-none and saved accounting.", "review", ["learning/policy.py", "tests/test_nfl_standard_thresholds.cjs"], ["PRED-10", "PRED-14"]),
        ("periods", "Market period consistency", "Verify full-game versus period-specific quote and outcome definitions, overtime inclusion and settlement semantics; prevent full-game probabilities from being copied into another period.", "review", ["learning/market_reference.py", "game_predictions/markets.py"], ["PRED-01", "PRED-12"]),
        ("pushes", "Push probability provenance", "Audit integer and tie-capable thresholds for explicit win/loss/push mass and conditional-versus-unconditional interpretation; reject distributions that silently assign missing push mass to a win.", "review", ["learning/market_math.py", "learning/slip_math.py"], ["PRED-01", "PRED-05"]),
        ("score-definitions", "Fantasy scoring definitions", "Match fantasy quote and final scoring definitions component by component for each sport; keep fantasy separate from PRA and prevent incompatible scoring systems from sharing calibration.", "review", ["learning/nba.py", "learning/nfl.py", "tests/test_nfl_fantasy_scoring.py"], ["PRED-05", "PRED-10"]),
        ("duplicate-receipts", "Receipt deduplication", "Detect duplicate book receipts, repeated line refreshes and replayed contract versions that inflate evidence; preserve one first decision per declared unit and separate later movement observations.", "review", ["learning/market_learning.py", "learning/validation.py"], ["PRED-02", "PRED-08"]),
        ("rosters", "Roster history integrity", "Reconcile roster and team histories at the original decision time, including transfers and trades; use only qualifying same-team appearances and retain exact source provenance for exclusions.", "review", ["learning/receiver.py", "learning/nba.py", "learning/feeds.py"], ["PRED-10", "PRED-11"]),
        ("injuries", "Injury observation quality", "Audit timestamped injury and lineup inputs for exact-game relevance, freshness and source authority; preserve unknown status rather than fabricating healthy players or confirmed starters.", "review", ["learning/nba.py", "learning/nfl.py", "learning/feeds.py"], ["PRED-10", "PRED-11"]),
        ("minutes", "Minutes history evidence", "Check minute units, missing values, overtime totals and availability cutoffs in player histories; distinguish played-zero, absent and invalid rows before they feed volume estimates.", "review", ["learning/nba.py", "learning/feeds.py"], ["PRED-10", "PRED-11"]),
        ("assists", "Assists final-source quality", "Reconcile assist counts and exact player-game identities between training history and authoritative finals; investigate excluded and pending AST rows without converting missing assists to zero.", "review", ["learning/nba.py", "learning/evidence_audit.py"], ["PRED-10", "PRED-11"]),
        ("rebounds", "Rebound component quality", "Validate total, offensive and defensive rebound definitions and their reconciliation; locate duplicate team rebounds or missing player components before assessing REB/PRA errors.", "review", ["learning/nba.py", "learning/feeds.py"], ["PRED-10", "PRED-11"]),
        ("passing", "Passing outcome reconciliation", "Reconcile completions, attempts, passing yards and longest completion against exact final play and box-score evidence; do not substitute a receiver's longest catch for the passer's longest completion.", "review", ["learning/nfl_passing_finals.py", "tests/test_nfl_passing_finals.py"], ["PRED-10"]),
        ("receiving", "Receiving opportunity inputs", "Check target/catch pooling, same-team windows and yards-per-catch inputs at the forecast cutoff; distinguish zero targets with verified participation from unknown offensive activity.", "review", ["learning/receiver.py", "tests/test_nfl_zero_targets_gamebook.py"], ["PRED-10", "PRED-11"]),
        ("kicking", "Kicking final consistency", "Validate kicking points against field-goal and extra-point outcomes and exact scoring definitions; retain missing long-distance or play evidence instead of inventing final values.", "review", ["learning/nfl_final_markets.py", "tests/test_model_learning_nfl_finals.py"], ["PRED-10"]),
        ("longest", "Longest-play evidence", "Trace longest reception, rush and completion outcomes to explicit authoritative evidence with compatible definitions; verify player, fixture and lateral semantics independently of generic box-score totals.", "review", ["learning/nfl_final_markets.py", "learning/nfl_passing_finals.py"], ["PRED-10"]),
        ("weather", "Venue and weather data quality", "Check venue coordinates, roof state, forecast issue time and kickoff matching in saved weather inputs; exclude late or mismatched observations and keep uncertainty when venue metadata is incomplete.", "review", ["learning/nfl.py", "learning/feeds.py"], ["PRED-11", "PRED-14"]),
        ("routes", "Authorized route input quality", "Validate owner-authorized route exports for complete windows, dropback denominators and available-at timestamps. HeatRadar remains manual-only; never scrape or automate its UI/API or infer missing routes.", "review", ["learning/receiver.py", "learning/README.md"], ["PRED-11", "PRED-14"]),
        ("budget", "Central provider budget audit", "Reconcile the existing central collector ledger with 450 monthly and 12 daily caps, optional NBA/NFL sharing and protected core reserve; report unknown debits conservatively and never spend credits from a worker.", "review", ["learning/MARKET_INTELLIGENCE.md", "docs/market_quote_collection.json"], ["PRED-14"]),
    ])
    roles += catalog("ops", "Production Automation", [
        ("nba-pilot", "NBA sportsbook pilot reliability", "Trace saved NBA PTS pilot eligibility, initial/closing attempts, exact matches and settlement counts; propose the smallest fix for missing usable pairs while preserving the shared free budget and original source clocks.", "review", ["docs/market_quote_collection.json", "learning/market_reference.py", "learning/market_learning.py"], ["PRED-02", "PRED-04", "PRED-14"]),
        ("nfl-pilot", "NFL sportsbook pilot reliability", "Trace NFL REC_YDS pilot schedule/full-name eligibility, reserved first attempt, exact pairs and verified finals; repair candidate logic without stealing NBA credits, bypassing input checks or collecting retrospectively.", "review", ["docs/market_quote_collection.json", "learning/receiver.py", "learning/market_learning.py"], ["PRED-02", "PRED-10", "PRED-14"]),
        ("cohorts", "Calibration cohort lifecycle", "Audit active versus retired cohorts and each next action: training, future collection, grace, overdue finals, terminal failure or invalidation. Reproduce stalled progress from saved receipts without resetting trials.", "review", ["learning/validation.py", "tests/test_model_learning_validation_lifecycle.py", "docs/model_learning.json"], ["PRED-08", "PRED-10"]),
        ("scheduler", "Scheduled trigger reliability", "Inspect existing scheduled and source-completion workflow triggers for evidence of actual runs, skips and missed windows; preserve independent clocks and propose candidate fixes rather than duplicate schedulers.", "review", [".github/workflows/pregame_coverage_watchdog.yml", "tests/test_dames_scheduler_evidence.py"], ["PRED-10", "PRED-14"]),
        ("publication", "Atomic publication consistency", "Review source, model, market and validation report publication for matching snapshots and timestamps under concurrent publishers; identify torn releases and preserve guarded retries.", "review", ["learning/pipeline.py", "tests/test_model_learning_publication.py"], ["PRED-08", "PRED-09"]),
        ("retry", "Bounded failure recovery", "Audit source retry limits, exponential delays and terminal reason codes against observed failures; propose bounded retries that do not renew stale evidence or multiply paid requests.", "review", ["learning/feeds.py", "tests/test_stalled_feed_probe.py"], ["PRED-10", "PRED-14"]),
        ("idempotence", "Repeated-run idempotence", "Replay unchanged inputs and verify no extra trial cases, duplicated quote spend, paper allocation or settlement event appears; preserve one first decision and append-only correction history.", "review", ["learning/pipeline.py", "learning/market_learning.py", "learning/slip_learning.py"], ["PRED-02", "PRED-06", "PRED-08"]),
        ("rollbacks", "Model fallback recovery", "Exercise baseline-only and unavailable-evidence paths in isolated tests; preserve assessment history and ensure a rollback cannot reauthorize old market/blend decisions or alter frozen source predictions.", "review", ["learning/method_selection.py", "learning/policy.py"], ["PRED-09"]),
        ("alerts", "Actionable failure reasons", "Audit whether published problems identify a concrete owner, failed contract, observation time and next repair action; distinguish missing evidence, waiting windows and actual crashed automation.", "review", ["learning/evidence_audit.py", "docs/model_learning.json"], ["PRED-10", "PRED-14"]),
        ("final-recovery", "Verified final recovery", "Review recovery queues for overdue official finals and explicit exclusion facts; preserve source chronology, final corrections and fixed test membership while proposing reproducible recovery repairs.", "review", ["game_predictions/recovery.py", "learning/evidence_audit.py"], ["PRED-08", "PRED-10", "PRED-12"]),
        ("capture-window", "Pregame window completeness", "Audit upcoming and due capture windows against actual fixtures and collector receipts; keep not-yet-due separate from missed and never fill an irrecoverable original pregame gap with replayed forecasts.", "review", ["tests/test_capture_snapshot_publication.py", "docs/production_readiness.json"], ["PRED-10", "PRED-14"]),
        ("health-repair", "Health-to-repair routing", "Map recurring production health failures to one bounded candidate repair task and an independent verifier; prevent endless duplicate repair loops and report genuine unresolved causes instead of clearing alerts cosmetically.", "review", ["tests/test_critical_production_repair_contracts.py", "tests/test_intelligence_supervisor.py"], ["PRED-10", "PRED-14"]),
        ("model-version", "Model revision isolation", "Trace revision and calibration digest changes across ledgers and public cards; verify that a new model or mapping starts distinct evidence and cannot inherit an older family's pass.", "review", ["learning/validation.py", "learning/method_selection.py"], ["PRED-08", "PRED-09"]),
        ("retention", "Research evidence retention", "Audit retention of frozen predictions, original source receipts, terminal trials and settlement revisions; propose storage housekeeping that never removes evidence needed to reproduce authority.", "review", ["learning/validation.py", "learning/market_learning.py", "learning/README.md"], ["PRED-08", "PRED-13"]),
        ("report-consistency", "Cross-report consistency", "Compare counts and exact identities across model, quote collection, market intelligence and readiness outputs at matching snapshots; expose stale combinations instead of forcing totals to agree.", "review", ["docs/model_learning.json", "docs/market_quote_collection.json", "docs/market_intelligence.json"], ["PRED-02", "PRED-10", "PRED-14"]),
        ("artifact-integrity", "Artifact digest integrity", "Verify that saved plans, mapping receipts and public artifact digests reproduce their content and lineage; treat digests as mutation checks, not signatures or proof of source authority.", "review", ["learning/validation.py", "learning/method_selection.py", "tests/test_model_learning_publication.py"], ["PRED-08", "PRED-09"]),
        ("live-pacing", "Live score and pace reliability", "Audit the existing live score refresh and on-pace joins against the exact fixture and active player state; distinguish live measurements from frozen pregame forecasts and reject silent frozen-feed success.", "review", ["tests/test_live_night_integration.cjs", "tests/test_live_pace_sort.cjs"], ["PRED-10"]),
        ("week-rollover", "NFL week and season rollover", "Review week, season and kickoff rollover behavior in public/private NFL synchronization; preserve original frozen contracts and ensure schedule shifts do not erase pending historical outcomes.", "review", ["tests/test_nfl_schedule_freshness.py", "tests/test_nfl_private_sync.py"], ["PRED-10", "PRED-14"]),
        ("dependency-order", "Producer dependency ordering", "Map producer/consumer dependencies for feeds, forecasts, validation, market reports and publication; propose ordering fixes for real races without assuming a green skipped job produced fresh data.", "review", ["learning/pipeline.py", "game_predictions/pipeline.py"], ["PRED-08", "PRED-10"]),
        ("dry-run", "Repair dry-run evidence", "Reproduce candidate repairs against pinned saved inputs in isolated paths; record changed outputs, preserved immutable fields and rollback behavior before the existing review and release process considers deployment.", "review", ["tests/test_model_learning_evidence_audit.py", "tests/test_critical_production_repair_contracts.py"], ["PRED-10", "PRED-13"]),
    ])
    roles += catalog("web", "Website Experience", [
        ("probability", "Probability label clarity", "Review player cards for clear raw, calibrated, conditional and unavailable probability labels; ensure a nicer display never upgrades research evidence or rounds unsupported estimates into certainty.", "review", ["docs/dames-picks/model-card-evidence.js", "tests/test_model_card_evidence.cjs"], ["PRED-08", "PRED-09"]),
        ("pass", "PASS explanation clarity", "Check that Today and Slip explain the actual source, uncertainty, disagreement or evidence reason for PASS in compact language; retain reason distinctions instead of showing arbitrary picks.", "review", ["docs/dames-picks/simple-today.js", "tests/test_market_method_selection_consumers.cjs"], ["PRED-03", "PRED-09"]),
        ("comparison", "Model-market comparison display", "Audit the visible model, no-vig market and frozen blend comparison for identical contract identity and observation time; retain unavailable values and limited pilot coverage labels.", "review", ["tests/test_market_intelligence_ui.cjs", "learning/MARKET_INTELLIGENCE.md"], ["PRED-01", "PRED-02", "PRED-14"]),
        ("validation", "Validation progress display", "Verify that progress shows active cohort training/future counts, distinct games, deadlines and terminal failures; no configured worker count or passing code suite may appear as validated prediction progress.", "review", ["tests/test_model_learning_validation_ui.cjs", "learning/validation.py"], ["PRED-08", "PRED-13"]),
        ("pending", "Pending and exclusion display", "Inspect Results for truthful distinctions among pending finals, genuine DNP, supported exclusions, losses and pushes; make missing evidence understandable without hiding unresolved records.", "review", ["docs/dames-picks/results-watchlist.js", "tests/test_results_watchlist.cjs"], ["PRED-10"]),
        ("game-lines", "Game-line display integrity", "Review moneyline, spread and total cards for exact home/away orientation, quoted line, pushes and separate research status; prevent model outputs from appearing as currently offered prices.", "review", ["docs/dames-picks/game-lines.js", "tests/test_game_predictions_ui.cjs"], ["PRED-12"]),
        ("slip", "Slip evidence continuity", "Trace a selected player card through Slip and reload, preserving its line, side, probability, forecast time and offered payout evidence; reject stale or incompatible selections without mutating the original record.", "review", ["docs/dames-picks/slip-builder.js", "tests/test_slip_builder.cjs"], ["PRED-05", "PRED-09"]),
        ("live", "Live-state clarity", "Review loading, active, final, empty and failed live states on phone layouts; show scores and pacing only for verified current fixtures and avoid labeling a failed feed as successful empty coverage.", "review", ["tests/test_live_night_integration.cjs", "tests/test_nba_final_display.cjs"], ["PRED-10"]),
        ("mobile", "Mobile evidence readability", "Audit compact Today/Players/Slip/Live/Results navigation, accessible labels and information hierarchy on narrow screens; preserve evidence disclosures without adding operational implementation details to primary user flows.", "review", ["tests/test_ds5_first_concept_browser.py", "tests/test_mobile_card_scope.py"], ["PRED-03", "PRED-10"]),
        ("stale", "Stale evidence display", "Check quote confirmation, original forecast age and report age as separate clocks; ensure stale current advice disappears while historical diagnostics remain correctly labeled.", "review", ["docs/dames-picks/model-card-evidence.js", "tests/test_learning_quote_currentness_ui.cjs"], ["PRED-04", "PRED-09"]),
    ])
    roles += catalog("infra", "Infrastructure Security", [
        ("credentials", "Credential boundary review", "Inspect configuration references and logs for inadvertent credential exposure without reading secret values; ensure worker prompts contain no keys and account or provider authentication remains on the owner's approved path.", "review", [".github/workflows/research-safety-ci.yml", "learning/README.md"], ["PRED-14"]),
        ("permissions", "Least-scope task review", "Verify each worker's writable scope is its own candidate directories and that candidate review does not grant merge, deployment, ledger mutation or model-promotion authority; record that prompts are not an OS sandbox.", "review", ["company/orca/manifest.json", "scripts/orca_fleet.py"], ["PRED-09", "PRED-13"]),
        ("worktree", "Worktree isolation review", "Audit unique branch/worktree assignment and candidate output paths for concurrently dispatched roles; detect shared-file collisions and preserve unrelated work instead of resetting or force-updating branches.", "review", ["scripts/orca_fleet.py", "company/orca/manifest.json"], ["PRED-13"]),
        ("concurrency", "Concurrency cap review", "Verify global active-worker accounting, complete inventory pagination and four-worker cap; unknown worker state must halt dispatch, and roles must not create nested workers to evade the cap.", "review", ["scripts/orca_fleet.py", "company/orca/manifest.json"], ["PRED-13"]),
        ("process", "Runtime process recovery", "Review confirmed Orca version/runtime receipts, durable journal, lock ownership and uncertain mutations; avoid blind retries or falsely marking missing processes as completed workers.", "review", ["scripts/orca_fleet.py", "company/orca/manifest.json"], ["PRED-13"]),
        ("dependencies", "Dependency and action integrity", "Review pinned action/dependency evidence and actual runtime compatibility for candidate tests; propose scoped upgrades only with reproduction evidence and never bypass an existing security or approval failure.", "review", ["tests/test_action_pins.py", ".github/workflows/research-safety-ci.yml"], ["PRED-13"]),
        ("artifacts", "Artifact privacy boundary", "Inspect candidate reports for private screenshots, Library IDs, confidential feeds or secret material before public integration; keep only authorized paraphrases and reproducible public evidence.", "review", ["company/orca/PREDICTION_EVIDENCE.md", "learning/README.md"], ["PRED-13", "PRED-14"]),
        ("network", "Authorized source access", "Audit worker tasks for unauthorized source scraping or independent paid requests. HeatRadar is manual-only; use existing authorized collectors and never bypass provider restrictions or unavailable permissions.", "review", ["learning/README.md", "learning/MARKET_INTELLIGENCE.md"], ["PRED-11", "PRED-14"]),
        ("audit", "Fleet audit journal integrity", "Review task IDs, dispatch receipts, completion protocol and evidence links for durable attribution; retain failed and uncertain operations and avoid reporting configured roles as active agents.", "review", ["scripts/orca_fleet.py", "company/orca/manifest.json"], ["PRED-13"]),
        ("cost", "Compute and provider cost limits", "Verify subscription-based Codex use, no paid API keys, the finite 200-role run budget, twelve-task review batches and shared 450/12 sports caps; report unavailable usage rather than switching accounts or buying capacity.", "review", ["company/orca/manifest.json", "learning/MARKET_INTELLIGENCE.md"], ["PRED-14"]),
    ])
    roles += catalog("coord", "Coordination", [
        ("intake", "Evidence-backed work intake", "Translate owner requests and reviewed screenshot themes into a concrete task tied to PRED requirement IDs, existing evidence and acceptance criteria; do not invent missing screenshots or promise unmeasured accuracy.", "review", ["company/orca/PREDICTION_EVIDENCE.md", "company/orca/manifest.json"], ["PRED-13"]),
        ("triage", "Prediction defect triage", "Rank actual prediction and data failures by impact and reproducible evidence; deduplicate tasks, assign the responsible owner and reserve separate independent review rather than dispatching repeated broad audits.", "review", ["learning/evidence_audit.py", "docs/model_learning.json"], ["PRED-10", "PRED-13"]),
        ("nba", "NBA research queue coordination", "Prepare a bounded NBA queue across props and game lines with no more than one active challenger per market; prioritize assists, missing evidence and opportunity quality while preserving fixed future tests.", "review", ["learning/nba.py", "game_predictions/nba.py", "company/orca/manifest.json"], ["PRED-08", "PRED-11", "PRED-12"]),
        ("nfl", "NFL research queue coordination", "Prepare a bounded NFL queue that respects same-team receiving research, final evidence, weather and authorized routes; avoid cross-market calibration inheritance or duplicate sportsbook collection.", "review", ["learning/receiver.py", "learning/nfl.py", "company/orca/manifest.json"], ["PRED-08", "PRED-11", "PRED-14"]),
        ("research", "Experiment portfolio coordination", "Maintain the union of registered hypotheses, related families and attempted variants; schedule training-only exploration separately from frozen future evaluation and require explicit multiplicity treatment.", "review", ["company/orca/PREDICTION_EVIDENCE.md", "learning/validation.py"], ["PRED-08", "PRED-13"]),
        ("validation", "Independent review assignment", "Assign a reviewer distinct from each candidate author, with pinned code and evidence receipts; unresolved findings block recommendation to the existing promotion process and no coordinator overrides failed gates.", "review", ["learning/METHOD_SELECTION.md", "company/orca/manifest.json"], ["PRED-08", "PRED-09", "PRED-13"]),
        ("data", "Shared data queue coordination", "Coordinate identity, capture, quote, exclusion and final-quality tasks against one central evidence snapshot and budget owner; prioritize missing usable comparisons without allowing workers to request extra paid data.", "review", ["docs/market_quote_collection.json", "learning/feeds.py"], ["PRED-10", "PRED-14"]),
        ("operations", "Operational repair coordination", "Route observed scheduled-workflow failures into one bounded candidate repair and verification path; preserve waiting-window and missing-source distinctions and escalate genuine access blockers honestly.", "review", ["tests/test_critical_production_repair_contracts.py", "docs/production_readiness.json"], ["PRED-10", "PRED-14"]),
        ("integration", "Candidate integration review", "Review nonconflicting candidate patches, required evidence and independent findings for a reviewable integration bundle; do not merge, deploy or promote from this role and preserve all concurrent project work.", "review", ["tests/test_dames_production_release.py", "company/orca/PREDICTION_EVIDENCE.md"], ["PRED-09", "PRED-13"]),
        ("status", "Honest fleet and model status", "Summarize configured, queued, running, tested, merged, deployed, live-verified and future-evidence-pending states separately; include observation times and blockers without turning role counts into an accuracy claim.", "review", ["company/orca/manifest.json", "docs/model_learning.json", "docs/market_intelligence.json"], ["PRED-08", "PRED-13"]),
    ])
    counts = dict(Counter(item["department"] for item in roles))
    if counts != DEPARTMENT_COUNTS:
        raise ValueError(f"Unexpected department counts: {counts}")
    ids = [item["id"] for item in roles]
    if len(ids) != 200 or len(set(ids)) != 200 or not set(INITIAL_ROLE_IDS) <= set(ids):
        raise ValueError("Role identity or initial-priority contract failed")
    return {
        "schema": "DAMES_ORCA_FLEET_V1",
        "configured_roles": 200,
        "repository": "damiensandoval77-lang/Sports-Bot",
        "runtime": {
            "provider": "stablyai/orca", "tested_cli_version": "1.4.314",
            "agent": "codex", "coordinator_spec": "company/orca/COORDINATOR.md",
        },
        "execution": {
            "max_active_workers": 4, "max_active_challengers_per_market": 1,
            "max_tasks_per_session": 200, "max_dispatches_per_run": 200, "review_batch_size": 12,
            "auto_merge": False, "auto_promote_models": False, "allow_paid_api_keys": False,
            "unknown_worker_state": "halt_dispatch", "independent_review_required": True,
        },
        "data_budget": {
            "monthly_cap": 450, "daily_cap": 12, "provider_plan_credits": 500,
            "worker_credit_spending_allowed": False, "owner": "existing central collector ledger",
        },
        "boundaries": {
            "heatradar": "manual_only_no_ui_or_api_scraping",
            "candidate_changes_only": True,
            "preserve_frozen_trials": True,
            "source_images_and_private_library_ids": "excluded_from_public_repository",
            "real_money_execution": False,
        },
        "source_spec": SPEC,
        "department_counts": DEPARTMENT_COUNTS.copy(),
        "initial_role_ids": INITIAL_ROLE_IDS.copy(),
        "roles": roles,
    }


def serialize_manifest():
    return json.dumps(build_manifest(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the saved manifest differs; never write.")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("manifest.json"))
    args = parser.parse_args(argv)
    expected = serialize_manifest()
    if args.check:
        if not args.output.is_file() or args.output.read_text(encoding="utf-8") != expected:
            parser.exit(1, "Manifest differs from the deterministic catalog; regenerate it.\n")
        print("Manifest matches: 200 configured roles; this command starts no workers.")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(expected, encoding="utf-8")
    print("Generated 200 configured roles; this command starts no workers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
