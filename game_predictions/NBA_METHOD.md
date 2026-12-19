# NBA full-game model v1

`game_predictions.nba` forecasts each team's final score independently of sportsbook prices and player-prop forecasts. It is a new, uncalibrated model. Implementation checks establish software behavior, not predictive accuracy.

## Inputs and provenance

`history_from_sources(root, now)` reads the existing `data/model_lab/feeds.json` NBA cache. Its upstream importer uses the public [hoopR NBA dataset](https://github.com/sportsdataverse/hoopR-nba-data). The adapter checks team identities, player-score reconciliation, minutes, possessions and the existing six-hour completion guard. It retains the actual cache observation time. No exact final-whistle timestamp is invented.

`context_from_sources(root, game, now)` reads the official saved NBA injury report, the existing exact-ID confirmed-starter cache, and verified former-team departure evidence. `forecast(game, history, context, now=...)` independently checks freshness, date, fixture, identity and source. A missing injury entry does not assert the player is available. A missing lineup does not assert the expected starters are confirmed.

Normalized game input has `sport: NBA`, `game_id`, `start`, `home`, `away`, and upcoming `status`. Final history also has scores, `source`, `observed_at`, `status: final`, and `home_stats` / `away_stats` with `possessions`. The adapter supplies per-player `PTS`, `m` and `s` plus `complete_player_boxscore`. A provided `completed_at` must be consistent with the observation clock. Source rows acquired after the forecast time cannot influence that forecast. Reconstructed historical studies require a separate, explicitly retrospective data contract; they cannot fabricate earlier source observation times.

## Model

The NBA defines offensive/defensive efficiency per 100 possessions and pace per 48 minutes ([NBA definitions](https://jr.nba.com/basictraditional-stats-vs-advanced-stats/)). The model fits offense and opponent-defense effects jointly with home court, rest and a venue-distance travel proxy. The fit uses fixed ridge penalties and a 35-day recency half-life, limited to 240 days of already-observed completed results. Team pace is shrunk toward league pace with eight prior game weights. There must be at least 30 completed possession-bearing games and five for each team.

Estimated game possessions combine the two teams' shrunk paces and the historical mean game duration. Game duration comes from reconciled rounded player minutes, so overtime duration is explicitly an estimate. Point forecasts combine expected possessions and adjusted efficiency. The output's `home_margin` is home score minus away score; `total` is their sum.

Rest is elapsed time between scheduled starts, capped for the model feature. Travel is the straight-line distance between observed venue coordinates, discounted for rest time. It is not an assertion about the team's actual flight itinerary. If coordinates are absent, distance is `null`, the effect is withheld, and coverage says so. The engine does not invent arena locations.

For verified OUT players and verified former-team departures, a same-team presence-versus-absence residual comparison is used only when at least three prior complete games support each condition. It is strongly shrunk toward zero, capped per player and per team, and adjusted relative to historical presence frequency. This prevents repeatedly subtracting the full value of a player already absent from most of the training window. The association is observational, not an identified causal injury effect. Uncertain availability widens the provisional score distribution without inventing participation probabilities. A confirmed five-player, exact-fixture starting lineup can add similarly shrunk starter-role associations. Conflicting OUT/starting-lineup evidence blocks the lineup adjustment.

At least two earlier meetings are required for a small, shrunk opponent-specific residual adjustment. All these inputs are exposed in `features`; unsupported effects are reported explicitly. Fixed caps, penalty weights and uncertainty adjustments are first-version design assumptions, not parameters selected using this release's future outcomes.

## Uncertainty and evaluation

The engine supplies per-team score residual scales and their measured paired correlation to the shared simulator. Scales use league shrinkage, a conservative floor and unresolved-availability allowance. These are provisional distribution parameters, not calibrated hit percentages. The shared pipeline handles consistent score simulations, moneylines, spreads, totals, original pregame receipts, final grading and market-specific prospective evaluation.

The engine rejects live/finished target fixtures, target-game outcomes in history, future or unobserved results, conflicting duplicate finals and insufficient histories. It does not use a game's sportsbook line as a model input. Existing player-prop models and their validation evidence are unchanged.
