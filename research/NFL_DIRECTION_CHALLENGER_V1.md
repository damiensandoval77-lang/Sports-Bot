# NFL frozen standard-line direction challenger v1

**Decision: research only; do not change the live model.** Version `nfl-direction-median-residual-v1`. Historical input is pinned at Sports-Bot commit `4d347a7cb09fe7513571c11821086ee691129306` ([graded CSV](https://github.com/damiensandoval77-lang/Sports-Bot/blob/4d347a7cb09fe7513571c11821086ee691129306/docs/nfl/data/pp_graded_2026.csv), [schedule](https://github.com/damiensandoval77-lang/Sports-Bot/blob/4d347a7cb09fe7513571c11821086ee691129306/docs/nfl/data/schedule_2026.json)). Input SHA-256s and all fixed parameters are emitted by the script. Nothing in this branch is linked to the application, scheduled, or deployed.

## Historical chronological challenge

One original frozen closing regular PrizePicks line per game/player/stat. Check captured time is strictly before kickoff and game status and both final scores exist. Use verified grade rows only. Across the entire pinned graded archive, 2,343 directional results, 55 pushes, and 38 verified inactive voids; the latter two do not enter binary hit rate. A separate 479 pending rows are not results. Score original More/Less rather than re-creating the baseline from projection. Restrict fitting to Weeks 9–11 and label games whose kickoff precedes a scored row's original capture by 8+ hours (a conservative proxy for the outcome becoming available; actual publication stamps are not available). For each stat, compute the median actual-minus-projection residual using a minimum 25 rows and shrink it toward zero with n/(n+100). A target/position residual median with at least 25 rows shrinks toward that target correction using the same weight. Preserve an original lean whenever it differs from the raw projection's side; never call pushes winners. Score Weeks 12–14 only, with no tuning or reranking on their outcomes. This is a retrospective reproduction, not an independently timestamped historical preregistration.

| Scope | Decisions | Original hits | Challenger hits | Delta |
|---|---:|---:|---:|---:|
| All tested | 866 | 452 (52.19%) | 466 (53.81%) | +14 |
| Week 12 | 165 | 81 | 88 | +7 |
| Week 13 | 655 | 353 | 357 | +4 |
| Week 14 (one final game) | 46 | 18 | 21 | +3 |
| QB passing markets | 138 | 82 | 88 | +6 |
| Receiving markets | 455 | 225 | 231 | +6 |
| Rushing markets | 170 | 87 | 88 | +1 |
| Combined markets | 89 | 48 | 49 | +1 |
| Fantasy/TD | 14 | 10 | 10 | 0 |

52 directions flipped. QB-role +7 on 221, TE +6 on 114, RB +1 on 272, and WR unchanged on 259. Receiving **yards** was −1/204 despite the receiving group improving; don't make a market-level claim from this result. The holdout has no graded fantasy-score rows (the Fantasy/TD category here is all Anytime TD). Game-cluster bootstrap (5,000 draws, week-stratified, seed 20261212) yields **−0.24 to +3.60 percentage points**, including no benefit. Only 21 games; correlated props and selective missing fantasy outcomes limit inference. This is a direction challenger, not a calibrated hit probability or a wager result.

## Forward preregistration, frozen Dec 12, 2026 UTC

- Use the unchanged v1 algorithm, original Weeks 9–11 fitting only, for 2026 NFL regular-season Weeks 15–18. Run offline from a caller-provided original archived authorized capture and record its checksum and as-of timestamp. No paid pulls, remapping based on finals, retroactive predictions, or tuning on these weeks. Use one prospective receipt per original, fresh standard line, with exact provider event ID, kickoff, teams, athlete, market ID/threshold/side, and capture. Require publication before kickoff and within 90 minutes of the validated capture. Exclude ambiguous mappings, unsupported targets, pushes and verified voids from binary decisions; report them separately instead of treating them as wins/losses. Match the exact verified final stats and grade both sides against the same line.
- **Promotion gate:** aggregate at least 500 paired decisions across at least 20 distinct games and report eligible/captured/settled coverage and unresolved rows by target. Paired week-stratified game bootstrap's lower 95% bound must exceed zero. Report each major group, and investigate any decline instead of assuming its result is random. No production promotion, advertised hit probability, or fantasy-score improvement on this research alone. If the sample is short or a gate fails, record it rather than selecting favorable subgroups.
- **Shadow readiness at 14:05 UTC Dec 12:** no contemporary authenticated eligible quote. Merged NFL original frozen capture `2026-12-09T01:14:31.711054+00:00` ([manifest](https://github.com/damiensandoval77-lang/Sports-Bot/blob/4d347a7cb09fe7513571c11821086ee691129306/docs/nfl/data/latest_2026.json)); standalone NFL original frozen capture `2026-12-12T07:28:22.021666+00:00` ([manifest](https://github.com/damiensandoval77-lang/Nfl-Bot/blob/0cd0e0964ca39403f17531e08e5e5d4e9e7fbd81/docs/data/latest_2026.json)). Both exceed the 90-minute policy, so **zero live shadow observations were written**, and no provider was contacted. A synthetic exact-event upcoming input is accepted; a 105-minute-old version is refused.

From repository root, with copies of the pinned public data in the input directory:

```sh
python research/nfl_direction_challenger.py /path/to/pinned/nfl/data
python research/nfl_direction_challenger.py /path/to/pinned/nfl/data \
  --shadow-csv /path/to/original/provider-observations.csv --as-of '2026-12-19T16:00:00Z'
```

The script writes JSON to stdout only. The example timestamp is illustrative, not a schedule.
