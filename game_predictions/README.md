# Independent NBA and NFL game predictions

This package adds independent full-game score forecasts to Dame’s Picks. Existing player-prop models, paid-provider limits, original prop evidence, and prop validation requirements remain separate.

## Published forecasts

`docs/game_predictions.json` contains projected final scores, home margin, total, coherent simulated win/tie probabilities and model ranges, exact-fixture sportsbook comparisons, input coverage, and prospective results. The UI adds compact score estimates to Today, details inside the existing game dialog, and a separate Game forecast results disclosure.

All initial probabilities and ranges are **uncalibrated research estimates**. A positive calculated edge is not proof of an advantage. There are no automatic wagers. A market receives a passed label only when its own active model revision has reproducible passing future evidence. Passing does not itself create a probability calibration model.

The NBA engine uses possession-based opponent-adjusted ratings, pace, home court, rest, available venue-distance inputs, recent form, prior-meeting residuals, and supported verified availability associations. The NFL engine uses opponent-adjusted scoring per scrimmage play, projected play volume, home field, rest, venue-distance proxies, available weather, and supported confirmed-QB context. See [NBA_METHOD.md](NBA_METHOD.md) and [NFL_METHOD.md](NFL_METHOD.md) for assumptions, source contracts, and coverage limits.

Missing confirmations are not invented. Unconfirmed lineups/QBs are labeled. Critical conflicting or unsupported QB changes cause an availability hold. Effects without sufficient injury or replacement evidence are withheld. NBA venue-coordinate coverage is currently incomplete; the travel feature exposes that condition.

## Capture and grading

The displayed horizon is seven days. Original study forecasts freeze within 24 hours of an NBA start or 72 hours of an NFL start, after all inputs and model computation are available. A game that starts during production computation cannot gain a backdated first forecast. Cached input observation clocks remain unchanged.

`data/game_predictions/evidence.json` retains original forecasts, model revisions, initial matching quotes, paired-price receipts, final evidence, and fixed future-study enrollment. Refreshing a forecast never overwrites the original. A current report carries the original receipt separately so the browser can switch to that saved pregame score at kickoff, even between publication runs.

Verified exact-fixture final scores grade the original score forecast and original quoted threshold. Missing finals stay pending; conflicting sources block settlement; corrections preserve the original and withdraw affected promotion authority. Duplicates and refreshed forecast versions cannot inflate a model/market’s distinct-game count. Historical replays cannot enter prospective evidence.

Score and winner results are tracked even without sportsbook prices. Market-edge validation additionally requires complete paired source prices. Pushes/ties remain explicit; conditional model probabilities are compared with the two-way no-vig benchmark. Paper returns use recorded payouts and are not realized betting results.

## Free sportsbook observations

The collector reads free ESPN public scoreboards. It accepts DraftKings standard full-game moneyline, spread and total contracts only when ordered teams and start match the canonical schedule. Spread orientation comes from explicit home/away handicaps, not a guessed favorite. Incomplete prices do not produce invented EV or no-vig probabilities. Contradictory side lines are withheld.

Source rules: [DraftKings basketball](https://sportsbook.draftkings.com/help/sport-rules/basketball), [football](https://sportsbook.draftkings.com/help/sport-rules/football), and [general betting rules](https://sportsbook.draftkings.com/help/general-betting-rules). Supported standard contracts include overtime; NFL two-way moneyline ties push. Other periods or settlement rules are rejected.

An ESPN field named `close` is treated as a quote observed at receipt time, **not a certified closing line**. The ledger tracks the last saved pregame observation and labels it accordingly. True closing-line proof is unavailable from this feed.

No API keys or paid odds endpoints are used. The collector shares a maximum of 12 scoreboard requests per 20-minute window across repeated invocations. Current dates have priority; old pending recovery is bounded to four date requests and 14 days. Failed requests preserve their receipts and remain visible during cooldown.

## Separate prospective policy

These are new full-game studies, separate from existing player-prop calibration trials:

1. Each sport, market and model revision needs 200 paired, settled, scoreable training games across 20 UTC game dates.
2. It registers a fixed future study, waits a 12-hour embargo, and enrolls the first 60 eligible games with at most six per date.
3. Every selected outcome must resolve, followed by a 24-hour final verification grace period. At least 50 nonpush cases across 10 dates must remain scoreable.
4. Passing requires Brier improvement, a positive date-block uncertainty bound after six-market multiplicity adjustment, no worse log loss, and an acceptable aggregate calibration gap. The protocol has a fixed 90-day enrollment deadline.
5. Failed or corrected studies cannot be silently reset. A changed scoring/distribution recipe needs a new model revision. Previously saved revisions remain visible in historical performance and cannot authorize the current engine.

See [EVIDENCE.md](EVIDENCE.md) for the exact fixed protocol. Counts alone never promote a market.

## Automation

`Publish independent NBA and NFL full-game predictions` runs every 30 minutes, after successful trusted main learning runs, on relevant source changes, and manually. It commits observations, evidence and the public report together. Both Pages and Cloudflare staging receive successful trusted publication events.

Publication retries merge original source receipts with newer main observations and recompute against main’s current evidence. They never restore an old evidence ledger over newer forecasts or grades. The shared sports publisher checks actual input dependencies before rebasing an output commit.

```bash
OPENBLAS_NUM_THREADS=1 python -m game_predictions.pipeline --refresh
OPENBLAS_NUM_THREADS=1 python -m game_predictions.pipeline
```

The second command uses saved observations without a network refresh. Tests use isolated temporary ledgers and explicit clocks; synthetic cases never enter production files.

```bash
OPENBLAS_NUM_THREADS=1 python -m unittest discover -s tests -p 'test_game_predictions_*.py'
node --test tests/test_game_predictions_ui.cjs tests/test_ds5_game_lines.cjs tests/test_simple_today_data.js
python tests/test_game_predictions_browser.py
```
