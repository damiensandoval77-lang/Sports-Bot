# NBA frozen miss audit and equal-coverage replay

Run from the checkout root:

```sh
python scripts/audit_nba_frozen_misses.py > /tmp/nba-frozen-misses.json
python -m unittest discover -s scripts -p 'test_audit_nba_frozen_misses.py'
```

This audit does not publish, fit a new model, spend API credits, change
frozen grades, or update site hit rates. It reuses the frozen-standard
cluster calibration and prospective shadow source checks from #545.
Inputs are identified by SHA-256 in the output.

## What the archive shows

On the original NBA research forecast, selected-side estimates of at least
70% produced 131 wins and 103 losses: **56.0% over 234 decisions**, excluding
3 pushes and 17 voids. Per market: AST 19/34, PRA 42/76, PTS 41/73, REB 29/51.
This is not the overall or live hit rate. The archived estimates were
uncalibrated; actual wins against a bin also differ from mean estimated
probability in that bin. See the JSON for reliability bins, probability
coverage, and date/game-weighted Brier computed by #545.

Of the 103 losses, 57 had official final minutes with the same source and
game ID, NBA player ID, team, opponent, Eastern date, and exact final
market count. None had a verifiable minutes projection belonging to the
same original freeze. The other 46 lacked this exact final minutes join.
None can therefore be called a minutes, role or shooting-variance miss.

The optional `minutes_diagnostic` field for a **future** exact freeze is
`{schema: "SAME_FROZEN_FORECAST_MINUTES_V1", projection_method,
forecast_captured_at, observed_at, expected_minutes}`. Capture and model
must be the same as the frozen line's forecast, and observed time cannot be
later. No producer, retroactive backfill, or production field was added.
A compatible future record may get a descriptive four-minute diagnostic and
same-rate-at-actual-minutes comparison. It is not causal attribution: there
is no claim that minutes changed independently of utilization or box-score rate.

## Equal coverage

Within each exact game/market, the incumbent and position/opponent shadow
rank the **same original sides** by their timestamp-verified probabilities.
For deterministic 50%, 75%, and 90% targets both rankers retain exactly
the same number of candidates before consulting results. Actual coverage
can be smaller due to per-game rounding. Candidates with missing scores on
either side are not silently treated as Pass; input, union and paired
coverage are reported. Because chosen rows can have different counts of
pushes and voids, each retained hit rate is reported alongside its decision
count. A paired wins-per-common-decision comparison provides a common
denominator with dates clustered above games. All folds are separate
chronological Eastern dates; no outcomes choose a cutoff.

The overlap covers November 11–15, 2026 Eastern (five dates), so the
cluster interval is deliberately not reported here. At the 75% target the
assists sample kept 141 candidates each, yielding 66/128 (51.56%) incumbent
vs. 62/128 (48.44%) position/opponent shadow. Assists favored the incumbent
at all three cutoffs, while the other markets were mixed. These are
retrospective sensitivity results on original lines, not new picks or a
prospective promotion. Learning a fresh calibration would separately
require exact final observation timestamps and a completely later untouched
holdout; the native grading ledger does not expose those timestamps.
