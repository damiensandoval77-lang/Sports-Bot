# December 12 exact frozen NFL sensitivity

Research only. This is a repeat look at the same previously used cohort, not a new untouched holdout and not a production promotion. Rules were fixed before their outputs were examined. No pick, grade, threshold, or site changed.

Cohort: standard frozen exact pregame lines, Weeks 12–14, published archive `6c41a2a7dc381f9877c1d3dba31292bb5921eb8a`. 21 games, 866 verified wins/losses, 27 pushes, 269 pending, 0 voids in this window. All original archive hashes and four public source-file hashes exactly match the [#546](https://github.com/damiensandoval77-lang/Sports-Bot/pull/546) inputs. #546's feature timestamps are time-ordered reconstructions using a prior kickoff lag, not timestamped proof of original historical feature availability. No new odds feed, paid calls, synthetic grades, or substitutions. Intervals use game-cluster draws stratified by week.

| Rule | Wins/decisions | Rate | Coverage | Change, 95% game-cluster interval |
|---|---:|---:|---:|---:|
| Original line and side | 452/866 | 52.19% | 100% | baseline |
| Pass abs(projection−line) ≤ 0.25 | 375/730 | 51.37% | 84.30% | −0.82pp [−2.48, +0.84] |
| Pass abs(projection−line) ≤ max(0.25, 4% × abs(line)) | 310/622 | 49.84% | 71.82% | −2.35pp [−5.67, +1.08] |
| Fixed 25% workload adjustment | 458/866 | 52.89% | unchanged model output; 574/866 usable feature rows | +0.69pp [−0.11, +1.56] |
| Fixed 50% workload adjustment | 456/866 | 52.66% | unchanged model output; 574/866 usable feature rows | +0.46pp [−0.72, +1.55] |

Pass keeps original sides; outside threshold nothing is repriced or predicted. Workload weights keep unsupported/incomplete rows on the baseline and never overwrite a saved side that differs from its own unadjusted projection sign. The relative 4% cutoff removed 142 wins and 102 losses; the fixed 0.25 cutoff removed 77 wins and 59 losses. The best-looking fixed cutoff in receiving yards erased just five decisions (one win, four losses); this is an exploratory split, not standalone promotion evidence.

With 50% workload, receptions went 58→60/108 W, receiving yards 90→94/188 W, and targets 60→64/125 W, while MAE worsened in all three (and in rushing attempts); rushing attempts fell 39→35/70 and rushing yards 37→35/83. All individual decision deltas are in the report. The 50% setting changes 38 sides vs 20 at 25%, yielding fewer net wins. Keep the original production model and reject blanket NFL Pass cutoffs; any candidate must clear the existing forward-validation and comparable-coverage rules.

Replay from a checkout containing the pinned decision archive:

    python research/nfl_frozen_thin_sensitivity.py --repo /path/to/Sports-Bot
    python research/nfl_workload_weight_sensitivity.py /path/to/exact-seven-input-files

The scripts are offline. The first verifies the tracked archive against exact hashes before any processing. The second verifies the seven input file hashes; hashes in both report outputs identify the exact versions for repeatability. No checked-in data is written.
