# NFL receiving opportunity chain

Research only. No production changes, no calibration fitted to these outcomes, no new odds calls, no changes to rushing or archived grades. This is a retrospective sensitivity on the already used exact standard frozen archive, not fresh forward evidence.

## Locked evaluation

- For a known player and team at the original freeze, build an exact-ID history from the prior complete same-team games. Match positive snap history and recorded player stats to the two verified team-game rows. Missing or incoherent counts are not zeros. Demand at least four prior appearances and at least 75% populated history; recent-three therefore require all three. Require enough observed target and catch support for rates.
- All history must exclude the evaluated game and predate capture by an eight-hour buffer after prior kickoff. The public [nflverse archive](https://github.com/nflverse/nflverse-data) is hash-pinned with #546's exact inputs but retains a time-ordered retrospective limitation: it does not prove original per-feature publication times.
- Chain: team pass attempts, then targets per team attempt, catches per target, and receiving yards per catch. A long-window control uses pools of up to eight games. Individual recent-three rate swaps shrink toward the same player's long-window rate using fixed denominators (20 prior attempts, 8 prior targets, 5 prior catches). Six locked arms: long, four one-stage substitutions, and joint recent.
- Each eligible forecast gets 1,500 correlated integer simulations, keeping targets ≤ attempts and catches ≤ targets. Yardage uses centered game-level receiving-yards-per-catch variation, not measured yards on each catch. Points direction is based on the deterministic stage expectations against the original line, without calibration or Monte Carlo tuning. Missing information and exact forecast ties retain the archived side; pushes are tracked separately. Three-way Brier values are raw research diagnostics, not promoted probabilities.
- Team pass-attempt MAE counts each team and game once at its earliest eligible frozen capture. Market MAE uses identical matched TGT/REC/REC_YDS rows across arms. Game-cluster intervals are week-stratified, paired against the frozen model; individual market results are exploratory, not adjusted for simultaneous comparisons.

## Results: Weeks 12–14

455 exact standard wins/losses over 21 games, 25 pushes and 29 pending. All six arms share the same 421 eligible decisions (92.53%); baseline directions remain on the others. There are 42 team-game pass-volume outcomes.

| Arm | W / 455 | Hit rate | Team attempts MAE |
|---|---:|---:|---:|
| Frozen baseline | 225 | 49.45% | Not available |
| Long chain | 216 | 47.47% | 7.51 |
| Recent team pass volume only | 230 | 50.55% | 7.18 |
| Recent target share only | 213 | 46.81% | 7.51 |
| Recent catch rate only | 223 | 49.01% | 7.51 |
| Recent yards per catch only | 221 | 48.57% | 7.51 |
| Recent all stages | 229 | 50.33% | 7.18 |

The volume-only aggregate change is +1.10 points (game-cluster interval −4.06 to +5.69 points). It improved receiving-yards direction 90→104/188 on eligible rows (exploratory raw interval +1.59 to +13.83 points), but worsened yards MAE 22.74→23.02. The same arm reduced receptions hits 58→50/108 and increased receptions MAE 1.73→1.77; targets 60→59/125 and MAE 2.13→2.19. Recent yards per catch only improved direction 90→101/188 and chain-control yards MAE 23.31→22.98, still worse than the frozen model's 22.74. On earlier Weeks 9–11 the pass-volume-only whole-receiving cohort recorded 337/703 versus 355/703, while receiving yards eligible direction was 137/282 versus 133/282.

**Keep no production change.** Future priority is testing recent team pass volume only for receiving yards on fresh frozen lines, with separate point accuracy and directional coverage gates, not choosing the apparently best retrospective leg. Keep unsupported plays and pushes separately visible. Actual routes were not used; target share is a box-score measure, not routes.

## Reproduce

    python research/nfl_receiving_opportunity_chain.py /path/to/exact-seven-input-files
    python -m unittest discover -s research -p 'test_nfl_receiving_opportunity_chain.py'

Six focused tests passed. Report includes SHA-256 values, all arms, cohort splits, block reasons, per-market coverage, MAE, results and raw three-way diagnostics. The runner is offline and writes no input or production data.
