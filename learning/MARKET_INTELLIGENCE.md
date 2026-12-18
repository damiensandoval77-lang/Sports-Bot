# Market Intelligence: implementation and evidence contract

This feature compares Dame’s forecasts with saved sportsbook prices, freezes a separate research blend, tracks comparable closing prices, and allocates a shared paper budget. Original model probabilities and grades remain immutable. The separate [method-selection policy](METHOD_SELECTION.md) may change current advice only after the exact calibrated market cohort passes its registered future test. These features never submit entries or access an account balance. The original slip feature and receipt formats are documented in [SLIP_VALUE.md](SLIP_VALUE.md).

## Data flow and schemas

`learning.pipeline` supplies its current `DAMES_LEARNING_V1` report, verified finals, saved market receipts, and Slip Value comparisons to:

```python
state, public = market_learning.build(
    now, model_report, ledger=previous_state, finals=verified_finals,
    market_quotes=saved_receipts, slip_report=current_slip_report
)
```

`now` must be timezone-aware. No network calls occur inside `market_learning`, `market_reference`, or `market_math`.

| File | Schema and role |
| --- | --- |
| `data/model_lab/market_quotes.json` | `DAMES_MARKET_QUOTES_V1`; exact, two-sided saved quote receipts. |
| `docs/market_quote_collection.json` | `DAMES_MARKET_QUOTE_COLLECTION_V1`; collection status and limited-coverage explanation. |
| `data/model_lab/market_learning.json` | `DAMES_MARKET_LEARNING_V1`; immutable decisions, frozen cohort models, evaluation samples and paper portfolios. |
| `docs/market_intelligence.json` | `DAMES_MARKET_INTELLIGENCE_V1`; current comparisons and historical research diagnostics. |

The public report contains `generated`, `source`, `sports.NBA`, `sports.NFL`, shared `portfolio`, and `safeguards`. Each sport includes `coverage`, `experiment`, `closing`, `portfolio`, `diagnostics`, and `candidates`. Missing probabilities and scores stay `null`; zero samples never imply perfect accuracy.

Current candidate fields include exact event/player/stat/line/side identity; `observed`, `start`, `reference_observed_at`; separate model, market and blend probabilities; disagreement; book count; method spread; and a conservative scenario floor with its uncertainty explanation. Raw and calibrated cohorts remain distinct. The UI displays one version per contract, favoring a qualified calibrated version and otherwise the raw version.

## Source availability and matching

The collector status describes limited NBA points (`PTS`) and NFL receiving-yards (`REC_YDS`) pilots. NFL collection requires verified schedule and full-name player identity inputs; unavailable inputs remain explicit. Optional captures and quotes returned alongside core requests share the existing free-credit budget. The configured ceiling remains 450 monthly and 12 daily credits. NBA and NFL share one optional two-credit daily cap, with eight credits protected for core work. This is not full-slate or continuous closing-price coverage. The UI follows published per-sport status, including `awaiting_collection`, `unavailable_inputs` or a retained `not_connected` status, instead of assuming that receipts exist.

Each sport may use one initial optional attempt inside its verified six-hour pregame window. An NBA initial does not block NFL's first initial, or vice versa. When both sports are due, a sport without a reference attempt or successful core piggyback that UTC day precedes a second optional observation for the other sport; otherwise closing observations retain priority. Both sports still share only two reserved attempts, including uncertain or empty responses, so there is no promise of a closing observation for every entry. Confirmed core debits count toward the protected eight-credit daily allocation; the remaining core allocation and any larger scheduled first-pass requirement remain reserved. Unknown, optional, duplicate or overlapping debits cannot release this reserve. Reports publish both confirmed core spending and the remaining protection. Each run refreshes each sport's current eligibility reason while preserving its genuine capture and source observation times.

When the other sport has a verified capture window opening later in the same UTC budget day, its first optional attempt is reserved before spending the last shared slot on another observation for a sport already served. This planning requires current schedule and player identities; it creates no quote or credit debit. A window on a later budget day does not reserve today's capacity.

The matcher requires the same player, event start, team, market, period and exact threshold. Fantasy scoring definitions must match explicitly. It rejects unsupported prices, stale/future observations, mismatched receipt identities and contradictory same-time book quotes. NBA references expire after 30 minutes; NFL references after 12 hours. Reference and candidate observation times must align within 15 minutes. Duplicate book receipts do not become independent evidence.

Proportional de-vig remains the primary market estimate. Power and Shin methods are sensitivity comparisons. Their spread is neither permission to choose the most favorable probability nor a confidence interval. Integer or other tie-capable lines need explicit push mass; a probability conditional on no push cannot silently become an unconditional win probability.

`diagnostics.reference_quality` scores proportional, power and Shin on identical settled cases and the same book set. The UI shows their table only with a valid nonzero common pool. Individual books retain their own matched coverage and same-case market baseline; different coverage is not an overall book ranking. Neither methods nor books are selected automatically.

## Frozen blend and prospective evaluation

`market_learning.py` uses version `prospective_market_blend_v1`. Each first matched event/player/market/cohort observation is immutable. A later threshold or refreshed quote cannot create another independent trial. Records preserve model and market probabilities, receipt evidence, training cutoff, blend version, and settlement revision history. Selection digests detect mutation. Closing observations are stored separately and cannot enter the original decision.

A cohort first needs **100 settled pairs, 20 games and seven dates**. The blend weight is selected from `0.00…1.00` in increments of `0.01`, minimizing mean log loss plus `0.01 × model_weight²`. It is then frozen. The blend is `(1 − model_weight) × market + model_weight × model`; absent training, its probability is unavailable rather than an invented average.

Training preregisters a future sample target: **at least 250 frozen cases, 30 games and 14 dates per cohort**. Whole games are included chronologically using decision metadata; scores and outcomes cannot decide which cases enter the sample. Training IDs remain excluded. Once the target is reached, the chosen case IDs are immutable. Collection progress is reported without imposing a short calendar cutoff on the limited market-data pilot.

Each cohort’s `sample_plan` exposes targets, metadata-only progress, selected counts and case IDs, plan digest, freeze time, latest selected start and final deadline. An unfrozen sample has empty selected IDs and no digest. The plan must freeze before its latest selected game starts; `selection_window_missed` is blocked and cannot recover by adding later games. Whole-game selection can exceed 250 cases. Later forecasts cannot expand the frozen set.

Evaluation waits until **24 hours after the latest selected game start** and requires verified outcomes for every selected case. Each baseline and blend is scored on the same fixed cases. Minimum scoreable support remains **200 cases, 30 games and 14 dates**; a fixed sample with insufficient support stays insufficient. A failed check cannot extend the selected sample to search for a better result. Interim scores are descriptive.

Evidence checks require the blend’s date-block bootstrap Brier-difference interval to favor it over both baselines, lower log loss than both, and absolute calibration gap no greater than `0.05`. Bootstrap resampling uses 500 whole-date replicates to retain within-date dependence.

These are research checks with explicit minimums, not proof of a profitable strategy. Comparisons across cohorts remain exploratory. This research result alone grants no production authority: the separate method-selection policy requires its registered challenger, completed fixed sample, current calibration identity and current authoritative finals. Repeated fitting against held-out results is prohibited. Training cases, prospective cases, distinct games and score scope are reported separately.

## Uncertainty, disagreement and closing prices

A model/market gap of at least ten percentage points prompts review of minutes, role, availability and calibration. It is not automatically an edge.

The conservative scenario uses earlier errors from the same cohort and probability band. It needs **40 cases, ten games and seven dates**. A date-block interval for historical mean calibration bias and book/method sensitivity can reduce the current probability. Missing support leaves the floor unavailable. This estimates historical average error uncertainty; it is not a confidence bound for an individual player or protection against future drift.

A closing reference must match the **original threshold and contract**, have been observed within 15 minutes before the game, and have been captured before start. In-play or retrospectively acquired prices cannot establish it. Positive probability movement is diagnostic, not realized profit.

`closing_reference_ev` uses the best saved sportsbook entry price and later comparable market probability, including push return when known. It is **not PrizePicks slip EV**. No closing price means no closing result. Once frozen, closing evidence is protected by its own digest.

## Shared paper allocation

The allocator starts from slips with a verified actual offered payout, validated upstream probability evidence and measured uncertainty. It reevaluates the full payout distribution using conservative scenario probabilities. Nonpositive expected return, missing uncertainty, unsupported settlement or absent receipts produces a pass.

It uses quarter-Kelly growth arithmetic with a cap of **0.25 paper units per position**, against a hypothetical 100-unit paper bankroll. A **one-unit daily budget is shared across NBA and NFL**. Entries sharing any player or game are excluded from the same allocation. An equal-allocation comparator uses the same selected entries and total exposure; neither comparator places real bets.

First daily allocations preserve exact offered payout vectors, reversion receipts and leg ordering. Repeated future contracts cannot become another day’s stake. Final corrections append settlement revisions. Per-sport reports expose `allocated_units`, `allocated_elsewhere_units`, `shared_allocated_units` and shared `unallocated_units`; sport totals must not each receive a separate one-unit allowance.

Started games and expired offered quotes remove current position displays, but never restore the recorded daily budget. The UI labels a valid frozen allocation as historical and retains its own-sport, other-sport and held-back totals. Shared paper performance compares equal allocation and quarter-Kelly across the same NBA-plus-NFL history; it is not a separate return for whichever sport tab is open.

## Saved price structures and mathematical limits

`learning/market_structures.py` evaluates bounded saved-price diagnostics using current verified event/player/stat identities. Public `sports[league].structures` contains `counts`, `arbitrage`, `quote_gaps`, `middles` and `unavailable_reasons`; top-level `structural_research` records status, limits and assumptions. Nearby sportsbook thresholds are matched separately and never inherit the probability for a different PrizePicks line.

Arbitrage output is conditional price arithmetic, with actual fees, simultaneous acceptance, limits and cross-book settlement unverified. Price gaps compare a target book with a benchmark that excludes that book. Middle examples report an exact integer overlap and break-even requirements; without an observed range probability, both middle probability and point expected return stay unavailable. A player’s point projection cannot fill that gap.

The scan considers at most 200 identities and 12 line levels per identity, retaining at most 20 results of each kind. Results has one compact disclosure with report-time counts and at most three current examples. These are research records, not executable opportunities.

`learning/market_math.py` also provides:

- `binary_ev` and `binary_kelly`, with explicit prices, push probabilities, fees and commissions.
- `arbitrage`, requiring complete exclusive outcomes plus quote, simultaneous availability, settlement and limit assertions before labeling even a paper candidate.
- `middle`, requiring the exact overlap probability; unequal outside payouts additionally require the lower-region probability for point EV.
- `payout_growth` and `portfolio_exposure`, using full return distributions and full entry exposure against each player/game.
- `sample_size`, a fixed-review normal planning approximation with effect size, return variability, significance, power and a supplied dependence scenario. It is not an observed validation result.

These helpers do not execute trades or verify sportsbook acceptance. Missing feasibility/probability evidence stays explicit. Mathematical assumptions and primary references are recorded in the module docstrings.

## UI and verification

Market Check lives inside Today; Model vs market evidence lives inside Results. The browser expires reports after 90 minutes and independently checks quote age, identity, starts and selected day. Historical scores remain labeled; expired current comparisons and position displays are withheld. Limited coverage and unavailable collection inputs remain visible for each sport.

Run from the repository root:

```bash
python -m unittest discover -s tests -p 'test_market*.py' -v
python -m unittest discover -s tests -p 'test_slip*.py' -v
node --test tests/test_market_intelligence_ui.cjs
node --test tests/test_slip_value_ui.cjs
```

Do not infer a live deployment, complete market coverage, a profitable model or a validated blend merely from passing local tests. Those require the corresponding published evidence.
