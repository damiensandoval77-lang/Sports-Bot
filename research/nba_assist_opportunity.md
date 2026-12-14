# Assisted-basket opportunity challenger (research only)

This branch adds a reproducible AST candidate without changing the live model, picks, grades, confidence or provider workflows. It compares the frozen baseline to a minutes/role blend and to the same blend plus one fixed, shrunk opponent adjustment. The extra inputs are team field goals made per game minute and assisted-field-goal share allowed, based on the last six complete reciprocal box scores strictly before the baseline capture date. A team's total assisted baskets are **not** an individual player's potential assists, teammate on-court availability, or opponent position defense. No probabilities are computed.

Sources: [ESPN primary box example](https://www.espn.com/nba/boxscore/_/gameId/401909090), [hoopR's ESPN-sourced box schema](https://hoopr.sportsdataverse.org/reference/load_nba_player_box.html), [official NBA passing tracking](https://www.nba.com/stats/players/passing), and [official NBA stat definitions](https://www.nba.com/stats/help/glossary). Actual potential assists would require verified game-level NBA tracking with source and availability timestamps; none was used here.

The saved-input CLI checks exact event, sides, tip time and score reconciliation for each box, ignores same-day games relative to the frozen capture, and bridges earlier ESPN role records only after two identity corroborations before that date. Local form snapshots corroborate legacy player IDs rather than supply the shot counts. Saved historical exports may contain later corrections and do not prove when features were originally available. Therefore the later chronological slice is retrospective and not a model promotion test. Each source digest is recorded in the report, alongside its dates and exclusions. November standard quotes come from the original frozen exact-line ledger; December snapshots are exclusively model-only.

- November exact standard lines: 98 pairs across 20 games on three dates; 96 decisions and two pushes. Baseline 49 wins; workload-only 50; opportunity 49. Later slice: baseline 17/35, workload 15/35, opportunity 16/35. Approximate game-cluster delta interval for opportunity vs baseline: −12.2 to +7.1 percentage points for that slice; only two dates.
- December later model-only slice: 366 pairs across 19 games on three dates. Mean error: 1.40902 frozen baseline, 1.39091 workload-only, 1.39377 opportunity. No evidence the added opponent factor beats workload alone across this sample, and no standard lines, so no hit-rate estimate.
- December 12 forward freeze: 187 model-only AST forecasts across eight games before tip. Compare each fixed arm when verified played finals arrive; do not join a line retroactively or publish picks. Exclude proxies from primary use unless an independent forward cohort with genuine lines supports promotion.

Run from the repo with an existing saved research input bundle (no requests made by CLI):
- `python -m iphone_bot.assist_opportunity_trial INPUT_DIR`
- `python -m iphone_bot.assist_opportunity_trial INPUT_DIR --freeze`
- `python -m iphone_bot.assist_opportunity_trial INPUT_DIR --settle research/nba_assist_opportunity_2026-12-12_pretip.json`

Inputs: schedule/final cache/final ledger/original-standard archive pinned to repository commit `b603c02ce0f8ade4011ea3ac5f81adf21156a2f8`, ESPN 2026–27 saved player box export, saved Nov. 16–18 identity form snapshots, and original pre-tip archival commits enumerated by hash in the replay receipt. The observed December 12 source forecast snapshot is commit `24321b05c3053c5150f691b36c3bdad136abcbca`.
