# Full-game evidence and prospective validation

This ledger is separate from player-prop calibration. Only forecasts first
recorded before their game enter prospective evidence; historical replays do not.

## API and contracts

`markets.compare(forecast, quote, now)` returns both sides with explicit win,
push and loss probabilities from the same score simulation. Missing opposite
prices mean no no-vig benchmark. Missing payouts mean no EV or paper return.
The selected side is a deterministic paper-study side, not a wager.

`evidence.advance(previous_state, forecasts, quotes, finals, now,
active_models=None)` returns a new state and public report. Persist them
atomically. Only `None` initializes a ledger; never silently reset lost state.
Use `active_models={"NBA": "NBA_GAME_V1", "NFL": "NFL_GAME_V1"}` to pin current
engine versions even when no new games need capture. Without that argument,
eligible input forecasts establish active versions.

Forecasts contain sport, game_id, start, home, away, captured_at, status=ready,
model (version), projection with home_score/away_score/home_margin/total, and
distribution with draws/margin_counts/total_counts. Histogram integer-string
keys and positive integer counts derive from the same final score pairs. Each
histogram sums to draws. NBA ties resolve overtime; NFL ties stay explicit.
Forecasts with availability_hold=true remain diagnostic and are not captured.

Quotes repeat exact sport/event/start/home/away identity and include market
(moneyline/spread/total), line (null/home handicap/total threshold), sides
(home/away or over/under decimal payouts; null allowed), book, source,
observed_at, captured_at, period=full_game and includes_overtime=true. NFL
two-way moneylines require draw_rule=push. The source adapter must substantiate
overtime and draw settlement; three-way markets are not silently converted.
Whole and half thresholds, including pick'em, are supported.

Finals repeat exact identity and include status=final, integer nonnegative
home_score/away_score, source, observed_at and optional completed_at. Live,
future-observed, conflicting or changed-fixture scores do not grade. Void
records require status=void, void_verified=true and a source reason.

## Original evidence remains original

One first forecast is frozen per game/model revision. Refreshes neither replace
it nor inflate counts. First quotes and first two-sided priced quotes are
separate: later prices can supply a study benchmark without rewriting the
original price-less comparison. Later quotes intentionally use the first frozen
forecast; both clocks remain visible. The latest application forecast is separate.

New observations accept source prices at most two hours old for NBA or six for
NFL. Later pregame observations describe line movement and same-threshold price
change. They are labeled last saved pregame observation, not a certified close.
A changed threshold cannot generate price CLV; an initial observation is not a
later close. Historical quote snapshots are not relabeled as current prices.

Unquoted winner forecasts and score/margin/total MAE still grade. Spread/total
hit rates use the original source threshold. Pushes stay separate from win/loss
denominators. Paper ROI needs recorded payouts and never means real wagers.

The first forecast, quote and authoritative final remain unchanged. Confirmed
corrections are recorded separately and permanently invalidate affected trials.
Missing current final evidence withdraws authority; identical restoration can
restore an otherwise valid pass. Changed fixture identities never count twice.

## Pinned study for each sport × market × model revision

| Gate | Production requirement |
| --- | --- |
| Training | 200 paired settled non-push games across 20 UTC dates |
| Registration | Freeze training evidence and revision before future enrollment |
| Embargo | Future game starts at least 12 hours after registration |
| Fixed sample | First 60 eligible future games, maximum six per UTC date |
| Deadline | Enrollment within 90 days |
| Scoreable evidence | At least 50 non-push games across 10 UTC dates |
| Completeness | Every selected game resolved plus 24 hours after first verified final observation |
| Brier improvement | Greater than 0.001 versus no-vig benchmark |
| Uncertainty | Date-block bootstrap lower bound also greater than 0.001 |
| Multiplicity | One-sided alpha 0.05/6 for the six sport/market combinations |
| Log loss | No worse than no-vig benchmark |
| Aggregate calibration gap | At most 0.08 |

The deterministic 5,000-draw bootstrap resamples whole UTC date blocks. This is
a finite-sample check, not a guarantee of independence or persistent skill.
Aggregate calibration does not calibrate every probability bin, so calibrated=false
remains explicit even when a model study passes. Two-way scoring conditions on
non-push outcomes; payout arithmetic keeps the separate push probability.

Enrollment is pregame and independent of outcomes. A failed sample never grows
until favorable. Current evidence must reproduce a saved assessment to authorize
the active revision. Renaming an unchanged failed model is not valid research;
genuine changes need a documented revision and fresh future evidence.
The _requirements test seam marks test ledgers; production defaults reject them.

## Report shape

- counts: frozen versions and upcoming/settled/pending/corrected/void/conflicting
  or unavailable status counts, plus overdue finals.
- projection_accuracy[sport|model]: games, score_mae, margin_mae, total_mae,
  winner_wins, winner_losses, winner_pushes, winner_hit_rate.
- markets[sport|market|model]: first-line wins/losses/pushes, hit_rate and paper ROI.
- validation.cohorts[sport|market|model]: training/future counts, status/reason,
  fixed assessment and current promotion authority.
- current: ORIGINAL upcoming study snapshots, not latest refreshed forecasts.
- results: 100 most recent non-upcoming snapshots, actuals and original-line grades.

No automatic wagers are placed. Corrected/conflicting evidence remains visible
and cannot authorize a prediction method.
