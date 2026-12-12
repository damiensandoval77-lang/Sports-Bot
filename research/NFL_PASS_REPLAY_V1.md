# NFL close-edge PASS screens: frozen Weeks 12–14

**Purpose:** Compare two fixed abstention policies without changing original picks or grades. This is an offline reproduction, not a current slate or a live model promotion. Data pinned to [Sports-Bot's exact published inputs](https://github.com/damiensandoval77-lang/Sports-Bot/tree/4d347a7cb09fe7513571c11821086ee691129306/docs/nfl/data). All 1,162 frozen standard finals across 21 games are included: 866 win/loss decisions, 27 pushes, no voids in this window, and 269 still pending. Pushes/voids/pending aren't losses or counted in hit rate. Alternative tiers aren't part of this cohort. This pass replay tests the original direction, not the v1 challenger direction.

- **Fixed UI edge**: keep only the directional gap from the original saved side when strictly greater than the larger of 0.25 stat units and 4% of the line. The signed gap is projection minus the line for More and line minus projection for Less, so an opposing projection is passed, never flipped. The absolute floor and proportional buffer were the preexisting thin-edge convention, not tuned here.
- **Original probability sensitivity**: keep only with defensible provenance and unconditional original-side modeled win probability at least 55%, a fixed illustrative five-point margin over 50%. Check the source's separate More, Less, and push masses, original capture, event, team, player, market, side and line. These inputs were not prospectively calibrated. Do **not** infer Less as one minus More: doing so would have retained 54 extra rows, including 12 actual pushes. A further fixed sensitivity based on one-quarter of robust prior target residual scale is emitted by the script and was not selected.

| Scope | Frozen finals | Decisions | Wins–losses | Hit rate | Pushes | Pending |
|---|---:|---:|---:|---:|---:|---:|
| Unfiltered | 1,162 | 866 | 452–414 | 52.19% | 27 | 269 |
| UI edge retained | 708 | 521 | 264–257 | 50.67% | 15 | 172 |
| UI edge PASS | 454 | 345 | 188–157 | 54.49% | 12 | 97 |
| Probability retained | 642 | 491 | 249–242 | 50.71% | 6 | 145 |
| Probability PASS, too close | 471 | 328 | 171–157 | 52.13% | 21 | 122 |
| Probability PASS, unverified | 49 | 47 | 32–15 | 68.09% | 0 | 2 |

The fixed UI screen retained 60.93% of all frozen finals and 60.16% of decisions. The signed gap was negative (opposed the original side) on 296 passed rows, including 217 decisions (118–99), 8 pushes, and 71 pending. Probability retained 55.25% of frozen finals and 56.70% of decisions. Paired game-cluster bootstrap 95% intervals for retained minus unfiltered: UI −5.65 to +2.87 percentage points; probability −4.56 to +1.55. Neither policy improved this observed sample. The unverified probability subset also had a nonrandom target mix, so this is not a universal, comparable accuracy score.

| UI edge group | Unfiltered wins / decisions | Retained wins / decisions | Passed wins / decisions |
|---|---:|---:|---:|
| QB passing | 82 / 138 | 36 / 67 | 46 / 71 |
| Receiving | 225 / 455 | 136 / 273 | 89 / 182 |
| Rushing | 87 / 170 | 59 / 124 | 28 / 46 |
| Combined | 48 / 89 | 30 / 54 | 18 / 35 |
| Fantasy/TD | 10 / 14 | 3 / 3 | 7 / 11 |

All 14 gradeable Fantasy/TD rows are Anytime TD, not fantasy scores; 221 in that group were pending. High apparent rates on sparse slices aren't evidence of an advantage. Coverage and both sides of the filter must be reported alongside the result. If deployed as UX, label this an abstention policy, not improved hit rate. Keep immutable picks, original directions and all historical settlements, and evaluate a forward sample rather than tuning these thresholds on hindsight.

Reproduce with `python research/nfl_pass_replay.py /path/to/pinned/nfl/data`. JSON includes input SHA-256s, complete partition counts and secondary statistics. The analyzer has no network or file writes.

## Absolute-gap display variants

A saved probability-side direction can reasonably differ from the raw point estimate. These variants therefore check closeness only; they neither change direction nor automatically pass opposing estimates.

| Absolute gap variant | Frozen finals retained | Decisions retained | Retained record | Passed record | Passed pushes / pending |
|---|---:|---:|---:|---:|---:|
| Pass at gap ≤ 0.25 | 982 / 1,162 (84.51%) | 730 / 866 | 375–355 (51.37%) | 77–59 | 10 / 34 |
| Pass at gap ≤ max(0.25, 4% of the line) | 856 / 1,162 (73.67%) | 622 / 866 | 310–312 (49.84%) | 142–102 | 10 / 52 |

Both retained cohorts had 17 pushes. Paired cluster 95% intervals versus the overall 52.19% were −2.48 to +0.84 pp for the narrow rule and −5.67 to +1.08 pp for the broad rule. The narrow rule changes fewer displays. Neither is evidence of improving accuracy.
