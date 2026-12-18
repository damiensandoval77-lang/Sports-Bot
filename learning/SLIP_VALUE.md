# Slip Value: developer contract

Slip Value evaluates saved predictions against payout schedules and records prospective, one-unit paper comparisons. It submits no entries. A positive scenario return does not establish calibrated probabilities or an available payout.

## Modules and persisted files

| Component | Responsibility |
| --- | --- |
| `learning/slip_math.py` | Pure payout arithmetic, independent or supplied joint outcome distributions, settlement and reversion rules. |
| `learning/market_reference.py` | Exact-line, two-sided saved sportsbook comparison; paired model/market scores. No network requests. |
| `learning/slip_learning.py` | `build(now, model_report, ledger=None, finals=None, payout_quotes=None)` returns `(ledger, public_report)`. |
| `learning/pipeline.py` | Supplies current model cards and verified finals; reads optional receipts and persists outputs. |
| `docs/dames-picks/slip-value.js` | Read-only Today/Results panels and an independent manual calculator. |

The pipeline reads `data/model_lab/market_quotes.json` and `payout_quotes.json` when available. It writes `data/model_lab/slips.json` and `docs/slip_value.json`. The existing model report remains `docs/model_learning.json`. The feature adds no provider requests or paid feed; existing credit limits remain unchanged.

## Input, report and ledger schemas

The model input uses `DAMES_LEARNING_V1`, with `generated`, `cards`, and `calibration`. Every usable card identifies `sport`, `game`, optional `fixture`, `start`, `team`, `pid`, `player`, `stat`, `line`, integer `side` (`1` or `-1`), `period`, `bookmaker`, `source`, `quote_id`, `observed`, and `capture`. Only standard PrizePicks full-game lines qualify for this feature.

Probability provenance includes `chosen`, `models`, `cohort`, `p`, `push_probability`, `calibrated`, and `probability_cohort`, `probability_side`, `probability_line`, `probability_model`. Model/probability revisions participate in their appropriate cohort identities. `reasons` and `context.flags` must be explicit lists. Use pipeline-produced cards; never reconstruct historical pregame probabilities from final statistics.

`DAMES_SLIP_VALUE_V1` includes:

- `generated`, `source_generated`, `strategy_version`, per-sport `coverage`, candidate audit and `pass_reasons`.
- `comparisons`, `recommendation: {NBA: object|null, NFL: object|null}`, and frozen `slips`.
- `performance`: settled/open counts, net units, ROI, profit/any-return rates, partial losses, refunds, break-even returns, and format/strategy breakdowns.
- `probability_quality`: all-candidate and selected-pool diagnostics, exclusions, decision groups and matched market comparisons.

Formats use keys such as `2_power` and `5_flex`. `expected_return` is net return per unit, not gross payout; `payout_vector[k]` is gross return when exactly `k` picks win. A `0.4` return is a partial loss. Report-level `research_only: true` identifies paper tracking; individual rows carry their own qualification flags.

`DAMES_PAPER_SLIPS_V1` stores `records` and `candidate_records`. Selection digests detect mutation. Only the first daily sport/format/strategy selection is frozen; refreshing identical future contracts on another day does not create another trial. Verified final corrections append settlement revisions without changing the original selection.

All data-eligible candidates, including held and unselected candidates, receive immutable first observations by event/player/market/model/revision/cohort/probability kind. Raw and calibrated observations remain separate. Invalid evidence is audited, not trained on. `candidate_pool` and `selected_pool` expose separate diagnostics; top-level quality aliases refer to the candidate pool. Repeated quotes or overlapping slips do not multiply a cohort's sample. These descriptive results never automatically promote calibration or a market blend.

## Qualification and current-display gates

Raw probabilities can support labeled research comparisons. A qualified recommendation additionally requires the existing cohort's `validated: true`, a calibrated probability of at least `0.56`, consistent push mass, no upstream holds, and no research-only/provider-fixture override. This existing threshold is an eligibility policy, not a universal mathematical break-even.

Timestamps must be timezone-aware and satisfy `observed <= capture <= now < start`. NBA observations expire after 30 minutes; NFL observations after 12 hours. Future captures, changed identities/thresholds, conflicting observations, malformed numbers and unavailable push probabilities are withheld.

Only an exact, actually offered payout receipt can qualify a slip. Expected net return must remain positive after every hit probability is reduced by two percentage points. This is a sensitivity scenario, not a confidence interval. Missing receipts leave `recommendation` null even when a published-base comparison looks positive. The browser independently checks report age (90 minutes), source/offer freshness, starts, selected day and qualification flags.

Search considers at most 12 candidates, reserving distinct games before alternate markets; it is not globally exhaustive. Slips require different players, different game/fixture identities and at least two teams. Cross-game independence is explicitly assumed, not empirically established. Shared model errors and overlapping entries remain risks; paper-unit totals are not an independent bankroll simulation.

## Optional saved sportsbook receipts

Illustrative structure, using fictional identities and receipt provenance:

```json
{
  "schema": "DAMES_MARKET_QUOTES_V1",
  "quotes": [{
    "sport": "NBA", "game": "nba-1", "start": "2026-12-18T02:00:00Z",
    "pid": "player-7", "team": "BOS", "stat": "PTS", "line": 25.5,
    "period": "full_game", "bookmaker": "Book A",
    "source": "authorized_saved_feed", "quote_id": "receipt-a",
    "identity_verified": true,
    "observed_at": "2026-12-18T00:50:00Z",
    "captured_at": "2026-12-18T00:51:00Z",
    "over_odds": -130, "under_odds": 105
  }]
}
```

Both sides must describe the same exact contract. Observation times must align within 15 minutes of the candidate and pass its sport's freshness limit. Fantasy markets require identical explicit `scoring_rules`; tie-capable lines require `push_probability`. The proportional de-vig example above yields `533/993`, approximately `0.5367573`, conditional on no push. It is an estimate, not known truth. Duplicate books count once; contradictory same-time prices are withheld. Matched model and market probabilities are scored only on identical frozen, settled cases.

## Optional offered-payout receipts

The direct API accepts a list or this envelope. Replace illustrative leg IDs with the exact current comparison IDs and retain the offer's ordering:

```json
{
  "schema": "DAMES_PAYOUT_QUOTES_V1",
  "quotes": [{
    "id": "offer-receipt-1", "source": "verified_offer_receipt",
    "observed_at": "2026-12-18T00:55:00Z",
    "verified": true, "offered": true, "format": "2_power",
    "leg_ids": ["exact-first-leg-id", "exact-second-leg-id"],
    "payout_vector": [0, 0, 3]
  }]
}
```

These flags must represent verified saved evidence, not a manually assumed payout. Receipt time must follow every leg capture, precede every game, and be less than 30 minutes old. There is no new receipt collector in this feature.

Adjusted offers needing reversion must also provide `reverted_payouts`. Keys such as `3_flex@0,2,4` refer to retained original indices. `2_power:tie@1` uses a two-value loss/win vector for the one non-tied leg. A format-only key explicitly asserts that quote applies to every matching reversion; adjusted offers never silently inherit standard reversion prices.

## Settlement and tests

Finals use the existing verified map keyed by `(sport, fixture-or-game, aware_start, team, pid, stat)`. Numeric values are final statistics; verified exclusions represent DNPs. Explicit verified reboot outcomes are accepted, never inferred from injury or minutes. Ties remain separate. DNP/reboot probabilities are not forecast; their verified outcomes affect settlement. Multiple ties and missing adjusted reversion rules remain unresolved instead of receiving invented payouts. Rules and base schedule are pinned in `slip_math.py` to the [PrizePicks payout](https://www.prizepicks.com/help-center/payouts) and [settlement](https://www.prizepicks.com/help-center/dnps-reboots-and-ties) sources.

Run from the repository root:

```bash
python -m unittest discover -s tests -p 'test_slip*.py' -v
node --test tests/test_slip_value_ui.cjs
```

The suites cover unequal probabilities, payout classification, identity/freshness gates, original-observation preservation, all-candidate diagnostics, matched market scoring, receipt ordering and settlement edge cases. Historical paper totals and the manual calculator remain distinguishable from qualified current recommendations.
