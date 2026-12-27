# Forecast validation lab — 2026-12-26

Research only. Base commit 93e7f1c51fc009b0eba025f5bec271368ab2850a. No live code, model routing, published picks, production data, or workflows changed.

## Reproduce
From repository root (Node 18+):
```sh
node research/forecast_validation_20261226/lab.cjs --selftest
node research/forecast_validation_20261226/lab.cjs > /tmp/dames-validation.json
python -m research.forecast_validation_20261226.nfl_export > /tmp/dames-nfl-prob.json
node research/forecast_validation_20261226/lab.cjs --nfl-prob-json /tmp/dames-nfl-prob.json > /tmp/dames-validation-with-nfl.json
```
The first report uses pinned archived sources. The large NFL raw CSV exporter is provided, not executed in this review. No CI workflow is enabled automatically. Optional `--opportunity-json` accepts verified historical normalized NFL player game rows, including a genuine pregame forecast_at cutoff, game_start, settled_at, source, authorized, final_verified, participation_verified, team, player_id, game_id, snaps, team_snaps, team_dropbacks, targets, receptions, receiving_yards, and optional routes + routes_verified. Do not populate receipt timestamps or authorization from assumptions.

## Experiments and gates
1. Fixed logistic, monotone beta, isotonic, and 7-day decay logistic calibration. Group by market and UTC date; fit only prior settled grades, with earliest forecast in target day defining cutoff. Missing settlement receipts block strict fitting; a separate 72-hour embargoed retrospective arm is exploratory only. All candidates reported on identical held-out rows; never choose the best and claim the same test as independent proof. NBA half-point Standard only; NFL unconditional selected-win incl. push non-wins. Compare frozen raw, flat .5, then independently compare against current production and timestamped no-vig baselines when available.
2. Frozen NBA injury minutes: original scenario and fixed 25%/50% shrinkage vs same-game baseline. Optional complete pregame roster allocator uses verified labels only, shrinks one teammate effect, 240 regulation minutes and 48/player cap. It cannot validate availability/lineup redistribution until genuine historical inputs exist.
3. Frozen NFL receiving-yard paired forecasts: compare long/recent catch-rate and fixed shrinkage. Optional opportunity model and walk-forward replay forecast snaps, targets, receptions and yards from verified same-team past participation. Routes remain null unless at least five verified prior route games; target-share fallback is not observed routes.
4. Joint empirical residual vector simulation preserves correlated components and coherent multiple thresholds. Requires actual frozen vector receipts; synthetic tests alone do not demonstrate gains. No historical Goblin line reconstruction.
5. Report paired MAE/RMSE, Brier/log loss, reliability bins/ECE, date-clustered paired bootstrap 95% intervals where at least five days exist, and 90% residual intervals where enough *timestamped* training errors exist. Small samples leave interval metrics null. Initial screen 200 predictions / 20 games, promotion research gate 1,000 / 100 games, ≥20 dates, Brier -3%, log loss -2%, ECE ≤.03, upper confidence bound below zero and better than flat; point screens MAE -5% minutes or -3% other, no RMSE regression. All promotion flags remain unauthorized; point promotion requires untouched prospective evaluation and coverage checks (87–93% nominal 90% interval). Require data leakage audit, missing-record accounting and independent baseline verification before any deployment.

## Important caveats
Existing minutes V3 historical MAE worsened 4.9081→5.0375; its prospective report has zero graded pairs. Existing matchup calibration is worse than frozen baseline. Existing historical source decoder `iphone_bot/nba_archive_minutes.py` must be applied to raw NBA minutes; this lab consumes already frozen scenario minute values, not uncorrected archive MIN. Injury/route/lineup data gaps remain explicit. Date clusters are not independent players or bets. The source repo may change after the pinned run; `initial_report.json` records the actual input pin. Data are not downloaded, no paid services or odds credits used. No claims of model improvement or production readiness.
