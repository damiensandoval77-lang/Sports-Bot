# Supplementary archive replay

Run `node research/forecast_validation_20261226/archive_replay.cjs --selftest` and `node research/forecast_validation_20261226/archive_replay.cjs > /tmp/forecast-archive-replay.json` from repository root. The pinned initial results are in archive_replay_report.json. No additional dependencies or network access.

NBA: paired minutes V2, V3 rotation-only, last-five, median-ten and conservative blend; separate stat forecast based on minutes times historical per-minute production vs past-five game average. Strictly older same-team history with three-day date embargo. Actual current team and played status define the evaluated cohort, not information captured pretip; no roster or injury predictions are backfilled. Joint PRA 90% empirical interval experiment compares same residual population, same count of draws and same holdout to independent component draws. Historical settlement receipts are missing, so these are descriptive out-of-time replays, not verified prospective forecasts or betting probabilities.

NFL: existing ESPN explicit verified final player-stat receipts, same-team history observed before a hypothetical 60-minute pregame cutoff, no missing-to-zero inference. Targets/receptions/yards opportunity proxy and fixed 50% blend vs recent five observed receiving games. No inferred routes, no snap forecast measurement on ESPN's partial-stat archive. Require independent frozen prospective validation and sufficient sample before promotion.

Date-clustered confidence intervals account for within-day dependence but do not solve all serial correlation. No production or live picks changed. All comparisons are against the specified research baseline, not necessarily current live model.
