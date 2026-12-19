# Prediction evidence contract for the Dame's Picks fleet

This document defines the work and acceptance criteria for prediction research,
audits and repairs. It does not authorize a model promotion, certify a data
provider, or report that workers are running. A configured role, completed code
review, passing test, deployed change and validated model are separate results.

## Source scope

The owner supplied two recent educational screenshot series: **How to Use
Statistics to Win on PrizePicks** and **The Quantitative Edge in Sports Pricing**.
The first covers payout break-even, heterogeneous leg probabilities, variance,
no-vig comparisons and avoiding weak filler selections. The second covers odds
conversion, proportional/power/Shin normalization, uncertainty, costs, price
gaps, closing prices, holdouts and fractional Kelly exposure.

These are research requirements and illustrative examples. They are not current
offered payout receipts, player observations, calibrated probabilities, official
finals or proof of profitable results. Original images and private file
identifiers stay outside this public repository. Requirements below paraphrase
their ideas and correct the limitations. Trading screenshots from other projects
are outside this scope unless separately reviewed for sports applicability.

Current source contracts remain in [learning/README.md](../../learning/README.md),
[MARKET_INTELLIGENCE.md](../../learning/MARKET_INTELLIGENCE.md),
[METHOD_SELECTION.md](../../learning/METHOD_SELECTION.md) and
[SLIP_VALUE.md](../../learning/SLIP_VALUE.md). Workers must inspect the current
implementation before changing it. Existing working features should be audited
and extended rather than recreated in a parallel pipeline.

## Evidence work packages

Each identifier is a stable requirement that a queued task can cite. The final
column describes evidence required for acceptance, not a claim already achieved.

| ID | Screenshot theme or project requirement | Existing implementation | Required acceptance evidence |
|---|---|---|---|
| PRED-01 | Convert offered odds to probabilities and remove market margin | `learning/market_math.py`, `learning/market_reference.py` | Independent arithmetic for exact two-sided prices; complete-outcome checks; proportional baseline with power/Shin sensitivity; no choice of whichever method gives the largest edge |
| PRED-02 | Compare model, market and blend | `learning/market_learning.py` | Identical contract and outcome pool; immutable first observations; separate raw/calibrated cohorts; a weight fitted only on earlier data and frozen before evaluation |
| PRED-03 | Disagreement and uncertainty can require PASS | `learning/market_learning.py`, `learning/policy.py` | Same-cohort uncertainty support, explicit missing evidence, correct conditional/push semantics, and no automatic confidence increase from a large disagreement |
| PRED-04 | Entry versus closing price | `learning/market_learning.py::_closing` | Same original contract/threshold; a real observation within 15 minutes before start and captured before start; absent closes remain unavailable; report coverage and count |
| PRED-05 | Payout, break-even and full slip return | `learning/slip_math.py`, `learning/slip_learning.py` | Exact offered payout/reversion receipts, heterogeneous probabilities, win/loss/push states and reproducible distribution; examples and actual terms labeled separately |
| PRED-06 | Fractional Kelly and shared exposure | `learning/market_math.py`, `learning/market_learning.py::_portfolio_plan` | Paper-only allocation, validated inputs and uncertainty, one shared NBA/NFL budget, exposure caps, overlap exclusions and preserved settlement revisions |
| PRED-07 | Price gaps, middles and cross-venue arithmetic | `learning/market_structures.py` | Exact event/line/settlement matching, supported range probability or explicit absence, complete outcomes and execution limitations; saved prices never labeled completed trades |
| PRED-08 | Future evidence and calibration | `learning/validation.py`, `learning/policy.py` | Frozen training/mapping/sample receipts, untouched later outcomes, independent game counts, calibration and proper scores, correction-triggered revocation |
| PRED-09 | Controlled method selection and fallback | `learning/method_selection.py` | Preregistered challenger, exact calibrated cohort, completed fixed future assessment, authoritative finals, current references, eligible-incumbent/PASS fallback |
| PRED-10 | Outcome processing and exclusion audit | `learning/evidence_audit.py`, `learning/nfl_final_markets.py`, `learning/nfl_passing_finals.py`, `learning/pipeline.py` | Correct assists and other market outcomes; distinguish verified nonparticipant, insufficient history, missing prediction and pending final; no inferred zero/DNP from absence |
| PRED-11 | Minutes, usage, opportunity, injuries and matchup hypotheses | `learning/nba.py`, `learning/nfl.py`, `learning/receiver.py`, `learning/shadow.py`, `learning/nba_sparse_shadow.py` | Timestamped available-at features, explicit source definitions and model revision, paired baseline comparison, predeclared scope and independent review |
| PRED-12 | NBA and NFL game-line forecasts | `game_predictions/` and `tests/test_game_predictions_*.py` | Event-level moneyline/spread/total distributions, exact price/period/push semantics, original pregame forecast, verified final and separate model cohorts; no borrowed player-prop calibration |
| PRED-13 | All variants and holdout discipline | Per-task research declaration and existing immutable ledgers | Record every attempted variant, training cutoff, evaluation plan, all outcomes and stopping rule; independent reviewer can reproduce failures as well as successes |
| PRED-14 | Collection consistency within the free budget | `docs/market_quote_collection.json`, `data/model_lab/market_quotes.json`, existing collectors | Actual usable NBA PTS/NFL REC_YDS pairs and settlements; reason codes for missing evidence; no additional provider spending by research workers |

## Mathematical corrections and interpretation

### Break-even depends on the complete offered contract

For a two-leg, independent, equal-probability example paying 3 times the entry,
the break-even equation is `3 * p**2 = 1`, giving about 57.735%. With unequal
probabilities the expression is `3 * p1 * p2`; the common-rate shortcut no longer
describes each individual leg. Correlation changes the joint probability.

The guides' approximately 54.2% examples depend on particular payout schedules
and independence assumptions. They must not become a universal selection rule,
replace this repository's calibrated 56% eligibility gate, or justify filling a
slip with unsupported picks. Evaluate the actual payout distribution including
push/reversion rules. Missing payout or dependence evidence means value is
withheld. A toy simulation's hit rate is never attributed to this bot.

### No-vig probabilities and closing prices are estimates

Removing an overround normalizes the quoted market; it does not reveal a true
probability. Proportional is the primary benchmark; power and Shin are
sensitivity checks. Their spread is not an individual prediction confidence
interval. Compare methods on the same eligible records and book set.

A model/market difference can indicate missing news, bad identity, a changed role
or estimation error. A ten-percentage-point gap triggers review under the
existing policy. It does not independently authorize a pick or larger exposure.
Positive movement toward a position at the close is a diagnostic, not a realized
return or proof of calibration. Price improvement for one threshold cannot be
credited to a different threshold.

### Correct the guide's significance calculation

For the standard normal approximation, the one-sided 5% critical value is
`NormalDist().inv_cdf(0.95)`, approximately **1.644854**. Approximately **2.326348**
is the one-sided 1% value. The supplied guide's association of roughly 2.33 with
5% must not be copied into tests or model gates.

`learning.market_math.sample_size` already derives the value from the requested
significance level and includes power and a supplied dependence adjustment.
This is planning arithmetic under stated assumptions, not proof that a sample
is adequate after looking at its outcomes. Neither a large number of correlated
props nor repeated observations of the same contract creates independent games.

### Keep execution and estimation assumptions explicit

Expected return depends on the actual available price, fees, pushes and payout
terms. A cross-venue arithmetic opportunity does not verify simultaneous fills,
limits or settlement compatibility. Paper allocation cannot submit real entries,
increase account exposure or access a user's balance. Those actions are not
part of this fleet's remit.

## Existing promotion gates remain binding

The implementation and its matching receipts are authoritative. If a documented
number disagrees with the current source, report the conflict and preserve the
stricter existing behavior pending review; do not silently rewrite a gate.

| Gate | Existing requirement and evidence |
|---|---|
| Point-model challenger | 200 earlier results over 20 games and 50 later results over eight games; at least 2% MAE improvement in both splits, later game-level margin above 2.6 standard errors, and improvement over the latest four start times |
| Calibration training | 200 verified examples over 20 games, supported probability-bin evidence including the existing 25-example minimum, and a frozen calibration mapping |
| Calibration future test | Metadata-selected whole-game sample; at least 50 scored predictions over eight later games; existing Brier/incumbent/stability checks, 12-hour embargo and final grace; completed failed trials stay terminal |
| Market/blend training | 100 settled exact pairs, 20 games and seven dates; fit the existing regularized log-loss weight once and freeze it |
| Market future plan | At least 250 frozen cases, 30 games and 14 dates; selection before the latest selected kickoff; every selected final plus 24-hour grace; at least 200 scoreable cases, 30 games and 14 dates after exclusions |
| Method authority | Preregistered challenger, exact calibrated mapping and assessment; greater than 0.001 Brier improvement at the date-block interval upper bound versus each distinct registered alternative, lower log loss and absolute aggregate calibration gap at most 0.05 |
| Method multiplicity within a cohort | Existing 2,000 fixed-seed whole-date bootstrap replicates and 0.025 upper-tail budget divided among the registered comparisons; this is not fleet-wide multiplicity protection |
| Uncertainty scenario support | 40 cases, ten games and seven dates in the matching cohort/band; describe historical mean-error uncertainty, not a guaranteed bound for one player |
| Current recommendation | Current exact standard quote, eligible source and availability, model agreement, verified calibrated evidence and existing 56% threshold; research-only sources remain restricted independently |

A failed future sample cannot be extended until it passes. Training IDs cannot
enter the holdout. Later forecasts, refreshed prices and reconstructed outputs
cannot acquire original pregame provenance. Keep model quality separate from
software acceptance, provider certification and operational uptime.

## Controls for many parallel researchers

Two hundred roles must not produce two hundred unrecorded opportunities to
select a favorable result. Every model-changing task must create a reviewable
declaration before evaluating untouched outcomes. Include:

- Stable task and hypothesis ID; sport, market, player/event unit and exact model
  version; owner, independent reviewer and current code commit.
- The proposed mechanism and one primary metric; baseline; secondary metrics;
  minimum worthwhile improvement; expected failure modes and PASS behavior.
- Available-at feature definitions, authorized sources, data snapshot digest,
  training cutoff, exclusions and deduplication keys.
- Complete candidate family and all hyperparameter trials, including abandoned
  variants. Choose among them using training or inner chronological splits only.
- A fixed outer future evaluation plan, selected from metadata without outcomes;
  whole-game/date dependence treatment; final grace; stopping and correction
  rules; a declared multiplicity budget across the related family.
- Reproduction command, seed, artifact path and hashes; independent code and
  evidence review; result for every variant and terminal failure reasons.

Group related hypotheses before the outer evaluation. Use a declared
family-level error-control procedure appropriate to the planned comparisons,
or keep the result exploratory and require a new untouched confirmatory sample.
Do not reinterpret an existing per-cohort pass as simultaneous confirmation of
all markets or all fleet experiments. New candidate versions require fresh
future evidence; changing a name or seed does not create a new holdout.

Evaluation workers can see outcomes required to score a frozen test. Model
design workers must not tune that test after viewing those outcomes. Reviewers
check immutable declarations and hashes, record selection-window failures and
retain discarded cases with reasons. Backtests, synthetic thresholds, replayed
forecasts and user screenshots must be labeled by their actual evidence class.

## Data access and cost

Preserve **450 monthly and 12 daily sports-provider credits**, with no paid
upgrade. Use the existing central collectors and saved receipts. The limited
NBA points and NFL receiving-yards pilots share their existing optional
two-credit daily allowance; eight core credits stay protected under current
collector rules. Research or QA workers must not each call the paid provider,
duplicate optional requests, extend coverage by spending extra credits, or
change a source timestamp to make retained data look fresh.

Retain the existing paper portfolio limits: hypothetical 100-unit bankroll,
quarter-Kelly arithmetic, at most 0.25 paper units per position and one daily
unit shared across NBA and NFL. Exclude overlapping player/game allocations.
These are research defaults, not instructions for real-money wagering.

## Runnable verification and task completion receipts

Choose the smallest relevant existing suite from the repository root. These
commands are offline checks; passing them does not establish live deployment or
future prediction improvement.

```bash
python -m unittest discover -s tests -p 'test_market_math.py'
python -m unittest discover -s tests -p 'test_market_learning.py'
python -m unittest discover -s tests -p 'test_market_method_selection*.py'
python -m unittest discover -s tests -p 'test_model_learning_validation*.py'
python -m unittest discover -s tests -p 'test_model_learning_evidence_audit.py'
python -m unittest discover -s tests -p 'test_slip*.py'
python -m unittest discover -s tests -p 'test_game_predictions_*.py'
node --test tests/test_market_method_selection_consumers.cjs
```

Browser suites can require separate runtime dependencies; report unavailable
dependencies rather than calling an unexecuted suite passed. Do not run a
network producer merely to check a pure arithmetic change.

Every task returns the requirement IDs it addressed, exact source commit,
changed paths, reproducible commands with observed outcomes, evidence artifact
paths and observation times, remaining limitations, independent reviewer result
and rollback/fallback behavior. A model task also returns its declaration,
training/holdout counts and distinct games/dates, metrics on identical records,
intervals and all failure/exclusion reasons.

Use explicit status fields: **configured**, **queued**, **running**, **tested
locally**, **merged**, **deployed**, **live verified**, **future evidence pending**
and **validated**. A worker may complete an implementation task while its model
remains future-evidence-pending. No worker can close an evidence deficit by
changing its label, weakening a check, inventing a receipt or counting another
review of the same games as new data.
