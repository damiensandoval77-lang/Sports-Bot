# All saved pick history and alternate-line replay — December 19, 2026

**Pinned evidence:** [source commit](https://github.com/damiensandoval77-lang/Sports-Bot/tree/101d6d47375b15dc9c3fcd54482f8d5bf96487db). **Snapshot, not a live or auto-refreshed production report.** Raw archives overlap. This is not a validated betting result or evidence of profit.

| Source | Rows |
|---|---:|
| NBA primary frozen picks | 2,338 |
| NBA baseline research | 1,696 |
| NBA early standard research | 2,624 |
| NBA older mixed-tier research | 9,414 |
| NBA points-only challenger | 542 |
| NBA recent exact-line research | 2,830 |
| NBA new frozen Goblin forecasts | 102 |
| NFL demon archive | 17,364 |
| NFL goblin archive | 9,376 |
| NFL standard archive | 3,894 |
| Total raw archive rows | 50,180 |

The NFL full archived standard ledger has 1,847 wins, 1,805 losses, 82 pushes, 136 voids and 24 pending/quarantined rows. Of 1,130 matching earlier easier Goblin-labeled thresholds, original outcomes are 572 wins / 546 losses / 12 pushes; replay yields 839 wins / 290 losses / 1 push. 255 original losses become wins. Selection uses the easiest archived same-direction threshold at or before original capture, not the result. Old NFL tier labels and predictions do not prove provider-side availability.

NBA older quote archive has 343 Goblin-labeled observations on only two Eastern game dates. Across the four older main archives, a distinct-contract deduplication (exact player, fixture, stat, line, direction, priority primary then baseline then early then legacy) gives 74 matched contracts: 28 wins / 45 losses / 1 push on original standard lines, 32 wins / 42 losses on easier thresholds. 3 losses become wins; the push becomes a win. Raw per-archive counts in the explorer may repeat contracts and are not this deduplicated sample. Older NBA quotes lack verified offered-side metadata. Missing historical quotes are not invented. Points-only rows lack independently verified tier and are retained without replay. New Goblin evidence has 102 pending predictions. Additional projection-only, game, paper and model-lab quote-version archives are linked separately rather than counted as independent original props.

## Review
Open `docs/dames-picks/saved-history-audit.html` with a static HTTP server. Use the archive selector, dates, player/stat, original outcome, alternate outcome and filtered CSV export. This snapshot preserves each row in the ten named principal archives with its original record reference. All original source files are linked at the pinned revision. NFL original row numbers refer to the concatenated graded then pending CSV records, not physical line numbers. Dates are UTC in this view. No existing grading or forecasting code, source ledger, or spending cap is modified.

Snapshot generation was performed offline against the pinned repository. Automatic refresh and live browser acceptance are not completed. Do not treat a draft pull request as a deployment.
