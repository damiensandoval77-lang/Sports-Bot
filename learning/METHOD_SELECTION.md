# Controlled prediction-method selection

`learning.method_selection` chooses between the calibrated source prediction,
the exact sportsbook probability and the frozen blend. It preserves every
original `p`, `calibrated`, quote, forecast, frozen record and grade. It neither
collects prices nor submits entries.

## Prospective registration and assessment

At the existing 100-pair / 20-game / seven-date training gate, the market
experiment registers one challenger before future outcomes exist. Selection
minimizes training log loss, with deterministic ties preferring model, market,
then blend. An endpoint blend is the same predictor as its endpoint. The
declaration, training receipt and calibration mapping identity become part of
the frozen model digest. A preexisting model lacking this declaration stays
unregistered; it cannot acquire authority after observing its future results.

The existing outcome-independent whole-game plan still requires at least 250
selected cases / 30 games / 14 dates. The selection module waits for every
selected authoritative final and the final 24-hour grace. At least 200
scoreable cases / 30 games / 14 dates must remain after exclusions.

The registered challenger must beat all distinct registered alternatives by
more than 0.001 Brier error at the date-block bootstrap upper bound, have lower
log loss, and have an absolute aggregate calibration gap no greater than .05.
The 2,000 fixed-seed bootstrap replicates resample whole dates. A .025 upper-tail
budget is divided among the registered comparisons. These are per-cohort
research criteria, not a guarantee of profitability or simultaneous proof
across every market. A model selected in training remains the incumbent.

The first completed assessment is permanent. Later favorable cases cannot
expand or replace it. Every publication independently rechecks current finals
for both training and future cases. Missing evidence withholds authority while
retaining the assessment. Confirmed changes invalidate it permanently. A saved
assessment must reproduce from its original fixed sample, even if a modified
JSON file has been rehashed.

## Production eligibility and fallback

Only an exact calibrated comparison cohort can govern current cards. Its
calibration mapping must match the active prospective calibration receipt.
Raw comparisons remain research. Calibrated cohort identities contain the
mapping digest, so a new mapping starts its own comparison. Legacy records
retain their original identities and cannot inherit new authority.

The source card must still pass the existing source restrictions, availability,
model agreement, current standard quote, calibrated-probability and 56% gates.
Bare validation flags are insufficient: the current model and prospective
calibration reports must share their timestamp and contain matching trial,
training, mapping, plan and assessment receipts.

A selected market probability requires an exact current reference. Market push
mass is the median of the matched books' explicit push masses; blend push mass
uses the same frozen weight as the win probability. Invalid sums, missing or
expired prices, changed model/calibration versions, or unavailable authority
fall back to the eligible calibrated incumbent. If the incumbent itself is
ineligible, the decision is a pass. No raw forecast becomes a recommendation.

The operator can set `enabled=False` to keep current decisions on the eligible
calibrated model or PASS. Evidence collection and completed future assessments
continue, and existing assessments, invalidations and history remain intact.
The report explicitly publishes `enabled=False`, the `operator_baseline_only`
override reason and zero production-authorized cohorts. Reenabling selection
still requires all current evidence, calibration and quote gates to pass.

## Integration contract

```python
policy_state, policy_report = method_selection.build(
    now, model_report, market_state,
    finals=current_authoritative_final_map,
    market_quotes=current_saved_quote_receipts,
    ledger=previous_policy_state,  # optional; defaults to market_state key
    enabled=True,  # set False for the operator's baseline-only override
)
market_state['method_selection'] = policy_state
market_report['method_selection'] = policy_report
model_report['method_selection'] = policy_report
```

Reuse the existing atomic market/model publication paths. The report includes
per-cohort authority, exact decisions keyed by the Slip `leg_id`, transition
counts and explicit pass/fallback reasons. State retains fixed assessments,
invalidations and transition history.
Ineligible PASS receipts retain their contract identity, binding digest, clocks,
status and reasons, but omit duplicated input, calibration and probability
context. They cannot authorize a consumer. Eligible selections retain the full
verification receipt, and frozen ledger evidence is unchanged.

`decision_for_card(card, model_report, now)` returns a currently verified
decision or `None`. Its `selected_probability`, `selected_push_probability`
and `selected_method` are separate from source values. It checks the exact
contract and input binding, current calibration receipt, source/report clocks,
reference expiry, frozen authority and method arithmetic. It does not call
Slip's candidate constructor, avoiding recursive consumer integration.
Original observed/captured/saved clocks must be ordered before the current
time and kickoff, with a saved age below 90 minutes and original observation
age below 30 minutes for NBA or 12 hours for NFL. A newer line confirmation
cannot renew the age of an old model probability.

Browser adapters must compare the explicit `input.card` and `input.calibration`
objects semantically. Digests detect mutation but are not signatures. Preserve
the same source, calibration, identity, timing, arithmetic and pass gates in
both Today and Slip.
Market and blend decisions additionally require report `enabled` to be exactly
`True`; a disabled or absent flag cannot authorize a cached promoted decision.

## Verification

`python -m unittest discover -s tests -p 'test_market_method_selection.py' -v`
exercises genuine market-ledger construction using synthetic training/future
games. Tests cover completed promotion, independent raw/calibrated and mapping
cohorts, immutable source probabilities, missing/corrected authoritative finals,
terminal failures, quote loss, source holds, clocks, push probabilities and
mutated assessments. Synthetic success is never production validation evidence.
