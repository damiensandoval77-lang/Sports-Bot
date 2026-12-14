# NBA model and probability revision — December 13, 2026

## What is selected

Points and PRA use the validated 76-feature `NBA_PRIOR_OPPORTUNITY_EFFICIENCY_MATCHUP_V3` model. Rebounds and assists retain the 27-feature V2 model because the proposed replacement did not pass both required uncertainty bounds. All four markets use the validated projection-conditioned empirical error distribution when its provenance and sample requirements pass. An invalid or incompatible selection artifact retains the previous model or global error distribution.

This is a retrospective model improvement, not evidence of an improved live prop hit rate. The interface continues to label probabilities as uncalibrated model estimates. The calibrated-only Top 5 gate is unchanged.

## Inputs used by the advanced point model

All rolling statistics are from games before the forecast date and from the player's current team stint. Training and publication share the feature definitions.

- Playing time: recent 3-, 5-, and 10-game minutes, minute trend, variability, and a weighted prior-minute blend.
- Opportunity: field-goal, three-point and free-throw attempts per minute, offensive/defensive rebounds, assists and turnovers per minute, plus full-team box-action, rebound and assist shares.
- Efficiency: effective field-goal percentage, true shooting percentage, three-point attempt share and free-throw attempt rate.
- Game context: own/opponent estimated possessions, geometric matchup possession estimate, rest and prior workload.
- Opponent context: points, rebounds, assists, shooting attempts and free throws allowed per 100 estimated possessions, and offensive-rebound share.

Possession estimates and full-team action shares are explicitly box-score proxies. They are not official NBA pace, on-court usage, potential assists, rebound chances, defender assignments or historical teammate on/off effects. The current verified injury gate continues to withhold official OUT players; it does not invent an unvalidated injury-related projection boost.

The minute-source audit found recent archive values recorded as MM.SS. For example, 34.39 represents 34:39, or 34.65 decimal minutes. Whole-game reciprocal team-clock evidence identifies that format. The normalizer corrected 51,769 numeric values across 2,446 verified games, preserved 2,466 older games with coarse integer precision and one verified decimal-minute game, and retained the original source values. It does not invent missing seconds.

## Point-estimate evaluation

The fixed model uses an earlier fitting period and a later chronological evaluation period. The paired evaluation contains 19,175 player-games over 129 dates from November 25, 2025 through April 12, 2026. The high-minute comparison is selected using prior average minutes, never the target game's actual minutes.

| Market | V2 mean absolute error | V3 mean absolute error | Production choice |
|---|---:|---:|---|
| Points | 4.6752 | 4.6490 | V3 |
| Rebounds | 1.9273 | 1.9207 | Retain V2 |
| Assists | 1.3839 | 1.3791 | Retain V2 |
| PRA | 6.1434 | 6.0865 | V3 |

Promotion requires the upper end of a 95% date-clustered confidence interval for the error change to be below zero both overall and among players with prior average minutes of at least 24. Only points and PRA pass both conditions. Their mean bias increases slightly, which is disclosed in the machine-readable results. The history was previously inspected; these are retrospective results rather than an untouched prospective trial.

## Probability estimates

Previously, every player within a market shared one empirical error pool. The replacement divides earlier calibration predictions into four fixed projection quartiles and uses the real residuals in the applicable quartile. Each quartile must contain at least 1,000 observations. The full-precision model prediction selects the bin; only its screen presentation is rounded.

The comparison holds the point projection fixed and evaluates the entire discrete outcome distribution with CRPS, where lower is better. No sportsbook lines are synthesized for evaluation.

| Market | Global-error CRPS | Conditional-error CRPS |
|---|---:|---:|
| Points | 3.28468 | 3.26021 |
| Rebounds | 1.35823 | 1.34544 |
| Assists | 0.96586 | 0.94739 |
| PRA | 4.29637 | 4.28151 |

All four pass the overall and prior-high-minute confidence-interval gates. This supports the changed distribution method, but does not establish calibrated market hit percentages. Integer outcomes retain distinct More, Less and Push probabilities. Reference receipts include the actual bin bounds, actual sample counts, model and data provenance, and the selection-evidence hash. Python publication and browser consumption validate the same contract.

## Production and verification

Training checks the source archive, measured model code, numerical-library versions, selected feature schema, evaluation cutoffs and selection-artifact hashes before adopting a change. The numerical stack is pinned in `iphone_bot/requirements-nba-provisional.txt`.

The existing free scheduled player-history and schedule refresh builds projections. Standard-line collection joins only an exact eligible player, game and stat to an authentic captured line. Earlier pregame snapshots and their model references remain immutable. The 450-credit monthly and 12-credit daily application limits are unchanged.

The release tests prior-only feature parity, incomplete optional-stat windows, minute formats, retained-model gates, conditional-bin bounds, reference hashes, full-precision publication, actual-line joins and archive preservation. Public assets and actual automatically published model receipts are checked after deployment.

### Evidence and definitions

- [Point-model evaluation](nba_advanced_model_validation.json)
- [Conditional-distribution evaluation](nba_conditional_uncertainty_validation.json)
- [Minute-source audit](nba_archive_minutes_source_audit.json)
- [NBA statistics glossary](https://www.nba.com/stats/help/glossary)
- [NBA official box score used for minute-format verification](https://www.nba.com/game/min-vs-lal-0022400062/box-score)
