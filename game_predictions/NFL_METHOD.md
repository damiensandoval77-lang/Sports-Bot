# NFL full-game model V2

`NFL_GAME_V2` produces independent home and away final-score means, a spread
(`home_score - away_score`), a game total, and parameters for a joint score
distribution. It reads no sportsbook lines or prices. Its first release is
research-only. Forecast generation is not a claim of a calibrated probability,
profitable selection rule, or improved accuracy.

V2 corrects two simulation defects found in the initial engineering review:
the V1 empirical sampler matched score means but ignored the supplied score
variances, and equality of its score pairs overstated final ties after overtime.
V2 uses both moments and a separately estimated final-tie mass. Previously
frozen `NFL_GAME_V1` forecasts remain unchanged. V1 and V2 have separate
prospective market cohorts, and only V2 is the active NFL revision. No validation
result or accuracy claim transfers from the earlier revision.

## Existing data and provenance

The adapter reads the repository's `docs/nfl/data/schedule_2026.json` and
`data/model_lab/feeds.json`. It makes no network requests and spends no odds
credits. In the initial reviewed snapshot, it recovered **209 completed games
covering all 32 teams**.

A historical game requires all of the following:

- A unique schedule identity, explicit final status, home and away teams, final
  scores, kickoff time, and actual source observation timestamps.
- A reconciled `NFL_RECONCILED_PASSING_FINAL_V1` receipt. The existing replay
  checks its complete passing plays and final game boundaries against the
  schedule. Both the recorded digest and replayed actuals must agree.
- Observation before the current forecast time, a kickoff before the target,
  and no conflicting copy of the fixture or game ID. Results whose timestamp is
  in the future cannot affect either the score forecast or score support.

The historical source is [nflverse/nfldata](https://github.com/nflverse/nfldata)
and the repository's [nflfastR](https://www.nflfastr.com/) derived feed. In the
stored play-count summary, a defensive team's `passes` and `runs` are the plays
it **faced**. The adapter therefore uses the opponent's defensive counts for
each offense's scrimmage-play volume. Sacks are already included in pass plays
and are not counted a second time.

The observation clock is not backdated to historical kickoff. Downloading or
replaying historical facts now cannot manufacture prospective predictions.

## Score model

The core estimate uses shrunk, opponent-adjusted scoring rates and projected
scrimmage plays. Historical observations receive exponential weights with a
42-day half-life. The model uses up to 400 days of supplied history, requires at
least 24 prior games and four prior games for each target team, and withholds
forecasts if either team's latest completed appearance is older than 42 days.

The scoring-rate fit alternates offensive and defensive estimates for 24
iterations. Each team rate has four game-equivalents of shrinkage toward the
observed league rate. The location effect is estimated from historical
home-versus-away residuals with an 80-game zero-centered prior and a bounded
margin adjustment. Confirmed neutral venues receive no home-field adjustment.

Projected offensive play volume is the mean of the team's recent weighted
offensive plays and its opponent's recent weighted plays faced. These estimates
also shrink toward the historical league average. Model score equals expected
play volume multiplied by the team/offense and opponent/defense rate estimate,
plus the location and context adjustments below.

The rate is **full-team points per scrimmage play**, including points scored by
defense and special teams. It is not offensive EPA, points per drive, or a
play-by-play possession simulator. This distinction is exposed in the report.
If adequate play-count coverage is unavailable, the model explicitly falls
back to opponent-adjusted points per game. Missing play counts remain null.

## Context features and limits

| Input | Treatment |
| --- | --- |
| Recent performance | Exponential weights apply directly to the scoring and tempo fits. |
| Opponent strength | Both scoring and points allowed are adjusted for opposing team ratings. |
| Home field | Estimated from prior scores; suppressed at known neutral venues. |
| Rest | Actual days between prior and upcoming kickoff. A fixed research prior of 0.15 margin points per extra rest day is capped at one point. Rest beyond 14 days receives no extra bonus. |
| Travel | Straight-line distance from the team's observed home venue to the target venue, where reviewed coordinates exist. A fixed research prior of 0.12 margin points per 1,000 km difference is capped at 0.5 points. It is a home-base distance proxy, not an observed itinerary. Missing coordinates remain null. |
| Weather | Exact-game, fresh, sourced forecasts only at confirmed outdoor/open venues. The fixed V1 research prior reduces both score means by 0.3% per mph above 15 mph, capped at 6%, plus 0.1% per degree Fahrenheit below 25, capped at 2%. Covered venues receive no adjustment. |
| Starting quarterback | Only an exact-game, source-verified, confirmed record can establish the starter. A changed QB receives a heavily shrunk same-team historical score adjustment only with at least two relevant prior games; it is capped at four points. Otherwise the output has an availability hold and increased uncertainty. |
| Other injuries | Exact-game official observations are surfaced. Numeric deductions are withheld until replacement-value evidence exists. Missing reports do not mean every player is healthy. |
| Head-to-head history | Reported descriptively. These games already enter the opponent ratings; no duplicated matchup bonus is added. |

The rest, travel and weather coefficients above are declared modeling priors,
not effects estimated from this dataset or validated improvements. Future-game
comparison must determine whether retaining each term improves predictions.
Starting-QB historical splits are observational and do not establish a causal
player effect.

Official inactives are adapted from the existing verified inactive file. An
optional `docs/nfl/data/game_availability_2026.json` may provide a
`starting_qbs` array with `game_id`, `team`, `player_id`, `source`,
`observed_at`, `verified: true`, and `confirmed: true`. The module does not
create confirmations or require that optional file. Records must be no more
than 48 hours old and precede kickoff. Current source snapshots lacked such
starting-QB confirmations, which remains visible in the output.

## Distribution and final ties

Forecasts expose residual-based home/away score standard deviations, a bounded
and shrunk score correlation, and `uncertainty.score_support` containing counts
for the integer final scores present in accepted historical games. The shared
simulator retains the observed integer score support and fits both model score
means and variances. Score support itself
uses no target, live, future, or late-observed result.

Variance combines fitted residual variance with historical score variance and
a small-sample allowance. It is not a calibrated interval. The parameter fit is
not scored as an independent validation test.

For each team's score, the simulator fits weights proportional to
`observed_count(score) * exp(a * centered_score + b * centered_score^2)`.
The linear coefficient matches the projected mean; the quadratic coefficient
matches the requested variance. Stable log weights and nested monotone
bisections solve these constraints. This changes the empirical probabilities
without adding unobserved integer scores.

A finite support restricts the variance at a given mean. The minimum is the
variance of a mixture of the adjacent scores bracketing that mean; the maximum
is `(mean - minimum_score) * (maximum_score - mean)`. Requested variances outside
those bounds are clamped just inside the feasible interval, using a relative
boundary guard of one millionth of its width (and a numerical floor of
`1e-8`). The report explicitly exposes the requested and applied variances,
feasible bounds, fitted moments, and a `variance_clamped` flag. A projected mean
outside the supported range, or a failed numerical fit, withholds the sampled
forecast. The simulator never silently replaces it with a normal distribution.

A Gaussian copula couples the fitted integer marginals. Its bounded correlation
parameter is derived from historical residuals and acts on the latent normal
variables; it is not a guarantee of the exact final-score Pearson correlation.
The realized score correlation is reported.

NFL regular-season ties remain possible. Postseason games cannot end in a tie,
as specified by [Rule 16 of the 2026 NFL playing rules](https://media.nfl.com/content/dam/communications/Official%20Playing%20Rules/2026%20Official%20Playing%20Rules.pdf).
`tie_allowed` is true for an explicitly regular-season fixture or a known
nflverse week 01–18 ID, false for explicit postseason, and null with a hold if
the season type is unknown. The shared market evaluator must preserve the
actual sportsbook tie/push contract.

The regular-season final-tie probability is a declared league-level research
prior, `(observed_ties + 0.5) / (eligible_regular_finals + 1)`. This is a Jeffreys
Beta(0.5, 0.5) smoothing rule: it prevents an observed run of zero ties from
asserting that a tie is impossible. At least 24 eligible prior regular-season
finals are required. Postseason and unknown-season rows do not enter this
denominator; future, late-observed, live, conflicting, or impossible postseason
tied finals are excluded. This prior is not a calibrated matchup-specific tie
model or an overtime possession simulation.

Whole generated score pairs are sampled conditionally within two strata:
equal scores and unequal scores. Out of 20,000 output pairs, the equal-score
quota is the nearest integer to `20,000 * final_tie_probability`; its frequency
therefore differs from the target by at most half a simulation draw.
Postseason tie quotas are zero. Conditional pairs preserve integer score
support, and every margin, total and winner probability comes from those same
accepted pairs. A bounded proposal limit withholds a distribution whose support
cannot supply the required strata; it never silently substitutes a different
tie rate.

Conditioning and finite Monte Carlo sampling can shift the fitted means,
standard deviations and correlation. `simulated_means`, `simulated_sds` and
`simulation_diagnostics` report the realized moments, differences from requested
values, the proposal tie frequency, and the target and realized final-tie
frequencies. Those differences are visible rather than presented as exact
moment matching after conditioning. The NBA V1 seed and sampling behavior are
unchanged by these NFL corrections.

## Public Python interface

```python
history = history_from_sources(repo_root, now)
context = context_from_sources(repo_root, game, now)
result = forecast(game, history, context, now=now)
```

The fixture provides `sport`, `game_id`, `start`, `home`, `away`, `status`, and
optionally `neutral_site`, `venue`, and `season_type`. Times require timezone
offsets. Historical rows add explicit `final` status, integer scores,
`observed_at`, and `source`; optional `home_stats`/`away_stats` supply `plays`,
`pass_plays`, and `primary_qb`. Source and history digests bind the reviewed input
facts to the generated forecast. Team aliases map to the repository's existing
NFL convention: Rams `LA`, Jaguars `JAX`, and Washington `WAS`.

Forecast output includes `status`, `model`, `projection`, `uncertainty`,
`features`, `training`, `availability_hold`, `hold_reasons`, `warnings`, and
`source`. `status: ready` means a research score can be computed. It never means
that a wager is qualified or a market has passed prospective validation.
