# NFL workload challenger v1

**Research only: do not replace the current model.** The checksummed runner replayed the exact same published regular PrizePicks lines, original directions and verified outcomes, leaving unsupported or stale/missing inputs on the original direction. It is separate from the [median-residual challenger](https://github.com/damiensandoval77-lang/Sports-Bot/pull/534); the two were not stacked or selected retrospectively.

## Source, feature, and time gates

- Baseline is the unchanged [frozen closing standard archive at 6c41a2a7d](https://github.com/damiensandoval77-lang/Sports-Bot/tree/6c41a2a7dc381f9877c1d3dba31292bb5921eb8a/docs/nfl/data). One line/game/player/market, original capture strictly before verified kickoff, exact opponent and team, final scores, and separately reported pushes, DNP/voids and pending results. Hit rates include wins and losses only.
- Join [published snap counts](https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_2026.csv) to [the published player registry](https://github.com/nflverse/nflverse-data/releases/download/players/players.csv) by one-to-one PFR/GSIS identity; matched final season/week/game/team/opponent, never name alone. Use positive offensive snap counts and snap share as observed prior participation and inferred role, separately from [recorded targets/carries](https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2026.csv). Exact prior team game data from [the team stat source](https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2026.csv) supplies rolling mean attempts + carries + sacks suffered as an offensive-plays proxy. Require both team rows.
- Contributions must predate each **original** quote capture by at least eight hours after the prior game's kickoff, and cannot be from the selected event. This is a time-ordered reconstruction using later-downloadable source artifacts, not proof of historical grade publication timestamps or that the actual model used them. Missing/ambiguous stats never become zeros. Source panels had 4,734 eligible positive-snap rows excluding ambiguous identities, of which **571** lacked matching player-opportunity stat rows. No use of route participation, published depth-role status, injury timestamps, point spreads, or a game-script feature without original pretip evidence.
- One declared fixed adjustment: recent three same-team offensive appearances versus up to eight; at least four prior appearances and team games; at least 75% measured opportunities in both windows. Multiply relative snap share, opportunities per snap (targets for receiving, carries for rushing) and team plays, clip the relative multiplier to 0.75–1.25 and use a 25% blend with the frozen projection. Thus maximum point displacement is ±6.25%. A saved side that already differs from the raw projection side is not overridden. No parameters fitted to outcomes in either fold. Weeks 9–11 are descriptive older checks; Weeks 12–14 are the chronologically later evaluation. No calibration or probability improvement was evaluated.

## Paired directional replay

| Evaluation cohort | Decisions | Original wins | Challenger wins | Notes |
|---|---:|---:|---:|---|
| Earlier Weeks 9–11 | 1,477 | 737 | 735 | −2 wins |
| Later Weeks 12–14, entire ledger | 866 | 452 (52.19%) | 458 (52.89%) | +6 wins, 20 changed directions, 21 games |
| Later, five supported markets | 625 | 312 | 318 | Remaining markets unchanged |
| Later, passed feature checks | 574 | 284 (49.48%) | 290 (50.52%) | 91.84% of supported decisions; 66.28% of all |

All 1,162 later frozen finals remain represented: 866 directions, 27 pushes, 0 verified voids, 269 pending. Cluster paired 95% interval for all-decision hit-rate change = **−0.11 to +1.56 percentage points**. Eligible-only interval = **−0.17 to +2.33 points**. Game-cluster draws are stratified by NFL week. Small sample, existing starting models are not retrained, original news timestamps and fantasy outcomes incomplete, only one Week 14 final.

| Market, eligible decision rows | N | Original → Challenger wins | Original → Challenger MAE (market units) |
|---|---:|---:|---:|
| Receptions | 108 | 58 → 60 | 1.729 → 1.739 |
| Receiving yards | 188 | 90 → 93 | 22.744 → 22.897 |
| Receiving targets | 125 | 60 → 62 | 2.135 → 2.146 |
| Rushing attempts | 70 | 39 → 40 | 4.089 → 4.148 |
| Rushing yards | 83 | 37 → 35 | 25.308 → 25.234 |

The modest positive directional delta is not robust, and point error worsened on four of five eligible markets. Do not call this a better projection model or advertise better odds. Keep the pinned original baseline and archive; to revisit, freeze features and exact line receipts before upcoming games and validate from a new time period. Do not treat the fastest-changing roles as independent bets or assume missing-opportunity games belong in a zero-filled training set.

Run the tested entry point with the pinned production schedule and grading/pending CSVs, plus checksummed NFL feature-source inputs named above in a single local directory:

```sh
python research/nfl_workload_challenger.py /path/to/input
python -m unittest discover -s research -p 'test_nfl_workload_challenger.py'
```

Hashes and all blocked reasons are emitted in JSON. Source URLs are mutable releases; check SHA-256s against the report fixture if rerunning later. The runner itself performs no network calls and does not write data.
