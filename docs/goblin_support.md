# Goblin source and evidence contract

Run `python -m iphone_bot.publish_goblin_candidates --publish` after an existing
partner capture and after the existing official final cache refresh. The command
is offline: it reads local receipts, forecasts, the official injury report and
final rows. It writes only `docs/goblin_candidates.json` and
`data/goblin/frozen_evidence.json`. Include both paths in the same publication.

## Source capture

`nba_partner_board.collect` keeps an additional
`partner_coverage.goblin_scope_receipt` from the pages it already receives. It
does not change request count, provider caps, pagination, or cooldowns. The
existing raw standard receipt and standard quote ledger remain separate. A
row with explicit alternate side metadata cannot enter the standard contract.

The parser accepts a provider-labelled Goblin with an explicit available More
or Less side. A one-sided `odds_type=goblin` with `allowed_wager_types=over` or
`under` supplies this evidence. Explicit `selections` or `more_tier`/`less_tier`
and availability fields can identify the selected side on two-sided rows.
An ambiguous two-sided row-level Goblin is withheld. Line height and model
probability never establish provider designation. All retained offers require
the existing full-game, single-player, pregame, exact fixture and team checks.

This implementation covers NBA partner captures only. The NFL coverage status
is `no_verified_goblin_source` until an already authorized source supplies
verified side metadata. No native retry or paid alternate request is added.

## Current public candidates

The public schema is `DAME_GOBLIN_CANDIDATES_V1`. Each candidate retains its
provider IDs, literal tier/side evidence, observed and captured clocks, exact
line and side, canonical fixture, and the model's official player ID when a
unique match exists. `coverage.NBA` and `coverage.NFL` explain availability.
Missing first capture, provider failure, empty verified sides and stale
observations are distinct states. A report publication never refreshes the
source observation time.

Eligibility requires a source observation no older than 30 minutes, at least
two minutes before start, an exact player/team/fixture/stat forecast captured
before the quote, a valid original residual reference, a model probability
above 50% for the selected side, and current official availability that is
available, probable, or not listed. Out, doubtful, questionable, conflicting
and unavailable statuses are withheld. The official report must be no older
than 90 minutes and explicitly cover the player's team on the game's Eastern
date; an empty report cannot establish that an absent player is available.
This gate applies on every display. The forecast must precede the quote and
be no more than 12 hours old at publication. Current fixtures and reports must
also remain valid.

Probability is recomputed from the original model's empirical residuals at
the actual Goblin threshold. It is always labelled `calibrated: false` and
`conditional_on_playing: true`; push probability is retained separately.
Neither a standard-line probability nor a sportsbook percentage is reused.
`standard_line`, when available, is same-player, same-fixture context only.
Payout remains null because a Goblin designation does not establish the exact
lineup payout. No profitability or expected-return result is manufactured.

## Frozen evidence and results

The separate ledger saves the first eligible forecast for each actual provider
offer, threshold and side as its evaluation sample. Current cards use the
latest eligible prequote model. A newer model cannot replace the original
evaluation forecast or add an evaluation sample for the same offer.

Each displayed forecast version has its own immutable receipt, keyed by the
offer ID, model reference and original forecast capture clock. A current card
links to that receipt with `display_version_id`, to its first evaluation sample
with `evaluation_sample_id`, and to the receipt's original source observation
with `forecast_observation_id`. Fresh source observation clocks remain on the
current card. The receipt retains the exact original source observation,
forecast, probability reference and first display time.

Only observations referenced by an evaluation sample or a new display version
are added to the immutable ledger. Repeated source captures with an unchanged
offer/model version do not increase observation, version or sample counts.
Unmatched offers remain in the current source receipt and withheld report.
Older ledgers without display receipts remain readable; past displays are never
reconstructed. No version or evaluation forecast is added after the game begins.

Settlement scores only the first evaluation sample, using the existing
official final identity verifier against the saved player ID, fixture, stat,
line and side. Display version counts are reported separately and never enter
performance denominators. Wins, losses, pushes, verified
voids, pending, overdue and conflicting evidence have separate counts. A
missing player is not treated as zero or a DNP. An official correction or a
conflict updates the current result while preserving outcome history and the
original forecast. Win rate excludes pushes and voids. Selected-side and
multiclass Brier scores cover every played result, including pushes, with
explicit scoring counts. Verified voids are not scored. Reports include
distinct games because markets from the same game are not independent.

This ledger does not feed standard calibration trials or auto-promote a
market. Results remain unvalidated. Existing standard captures, historical
grades and learning gates are not rewritten.

## Tier-neutral paper trial

The Goblin browser is now opt-in (new preference key). A separate research selector compares actual standard and Goblin offers from the same current partner capture using the same forecast and residual reference. Exact ties prefer standard. An initial 65% **raw model estimate** threshold is a predeclared experimental filter, not a validated hit rate. An ambiguous standard quote or absent comparable evidence is withheld. The first observation in the final two hours (at least two minutes before tip) freezes one baseline and one selected contract or PASS per player/game/stat. Trials live in the existing Goblin evidence ledger; standard grading and original Goblin evaluation remain unchanged. The report exposes selected and baseline counts and a same-settled-sample comparison, including pushes, voids and incomplete grades separately. NFL is not enrolled without verified current alternate-side data. No extra provider requests, automatic wagers, payout claims, or promotion authority. Historical hypothetical thresholds are not live offers.

## Daily ranking paper trial

A separate daily snapshot freezes once, on the first valid nonempty comparable capture in the two hours before the earliest scheduled Eastern-date tip (minimum two minutes to lock). It requires a current complete fixture schedule, not proof of full provider offer coverage. Standard-only and combined arms use the same current returned pool and 65% raw research threshold. Each arm ranks by raw modeled win mass, chooses at most one market per player per day, and retains at most five exact records. No retrospective fill or forced picks. The full compact ranking pool, exact selected receipts and hash are preserved; later finals update grades only. Results report nested top-1/3/5 hit rates on full-size cohorts, short-list days separately, and same-family paired standard versus combined outcomes for the mixed arm. These overlapping groups are not independent wagers or validated probabilities. This module adds no provider requests and cannot promote the model. Existing rolling per-game trials remain unchanged.

## Outcome-trained ranking challenger

The learning publisher now builds separate exact-model-family profiles for standard and actual Goblin evidence, using the original frozen forecast and verified final. Each player/fixture/market contributes one sample per tier; duplicate thresholds never increase training size. At least 200 played records and 20 games per tier, plus 25 records across eight games in a probability bin, are required before a game-weighted, shrunk win-mass score exists. A 12-hour embargo excludes recent starts from training. Loss reports expose market, direction, confidence bin, and repeated player/stat results. The earlier/later historical replay is diagnostic, not proof of a live offer or historical as-of availability.

A separate immutable daily shadow compares raw ordering and learned ordering on the identical supported exact-offer pool, in the existing pre-first-tip two-hour window. Both use the existing raw 65% research floor and one player per day. It saves the fitted profile, selected exact quote/forecast receipts, compact ranking pool and hash. Unsupported families (including Goblin until enough actual Goblin grades exist) abstain. It never rewrites the original standard or combined daily trials. Full-size days enter comparison only when both arms resolve; pushes and voids remain separate. No ranking is automatically promoted, no payout or ROI is inferred, and no provider calls are added.


## Shared model council (NBA paper research)

The current learning publication carries the original source model reference and forecast timestamp on NBA cards. This is an explicit join to the same player, team, exact fixture, stat and original A projection; it does not rewrite frozen forecasts. The council reads fresh A (source), B (recent), C (matchup), D (opportunity/minutes), E (historical-error-adjusted blend) vectors. It checks agreement at each actual offered standard or Goblin threshold, including eligible Goblins without a standard comparator, and exposes the existing context, memory and availability flags. A-E are correlated. Four agreeing forecasts, no availability/rotation conflict and the raw research floor are required. The council's fixed experimental ordering score is agreement fraction times the minimum of original raw win mass and supported same-tier learned win mass and exact fresh same-side sportsbook probability when available. Missing learned or price evidence is shown as missing, never replaced with a different-tier probability or price from a different line. This score is not a calibrated chance. Historical hypothetical easier thresholds are not Goblin offers or a universal 74% probability.

A separate daily council trial freezes before the first tip on the identical verified vector-matched returned offer pool. It compares raw top 1/3/5 against council top 1/3/5, retains exact selected offer and vector receipts with hashes, grades only with the existing official final verifier, and reports short days without retrospectively filling them. Existing daily and learned trials remain intact. No additional provider calls, automatic promotion or wagering.


## Default NBA prediction view

The Today screen displays the combined model's current predictions above the optional Goblin browser. It uses the council's exact verified standard/Goblin offer universe and ordering score, while independent historical and daily comparison ledgers remain separate. Display only exact current offers with official availability, at least four agreeing A-E models, the predeclared raw floor, and no unresolved context conflict. No forced picks. Equal rounded A inputs from the same source model reference and exact fixture/player/stat can be joined even if their prequote publication clocks differ: retain both original timestamps, the exact original probability and the separately current vector. A changed projection, different reference, or postquote origin still fails closed. The ranking score is explicitly not a calibrated hit probability; raw estimates remain unvalidated. This is an owner-approved default prediction presentation, not statistical certification, payout inference, or an automatic wager. Older standard and paired paper results remain intact.


## Unified player offer board

Today and the selected NBA player's current lines use one shared player-card renderer and one set of day/game/player/stat filters. Standard and verified Goblin offers keep separate exact source receipts, with a compact tier label on each tile; the old Goblin preference and separate prediction/browser sections are removed. Eligible combined-model matches order the mixed player cards and offers; the original raw probability and forecast stay bound to their actual line, and the separately calculated combined projection is labeled. Projection-only rows are suppressed when an actual alternate exists for that exact player/fixture/stat. Standard readiness counts and alternate slip reconciliation remain separate underneath the unified UI. Unavailable or expired alternates disappear without clearing saved standard offers. NFL remains unchanged.


## Expanding historical learning evaluation

Retain the original fixed chronological holdout, even when its earlier sample cannot support a fit. In parallel, the learner now reports an expanding fixture-by-fixture diagnostic. Every eligible historical fixture is tested once against a profile built at its earliest original freeze using only earlier distinct games and the original 12-hour embargo. Training and bin thresholds are unchanged. Missing support is counted explicitly; no result is used from the fixture being tested and the ranking arms use the identical supported pool. Historical final availability at the old freeze is not independently attested, so the diagnostic cannot certify a model or rewrite historical picks. Prospective daily trials remain the promotion evidence.


## Bounded fresh prequote reobservations
The archive retains earliest genuine forecasts and earliest versions as before. A separate rolling recent-version field preserves real pretip publication timestamps for repeated identical model inputs, bounded to the preceding two hours, upcoming fixtures within twelve hours, and one earliest capture per half-hour bucket and model/reference/value. Existing archive generation times never renew a forecast. Exact quote-time joins include these original reobservations; postquote clocks, expired receipts, mismatched versions and absent model evidence still fail closed. No change to past grades or the twelve-hour model eligibility limit.


## NFL offered-side evaluation

The existing complete public NFL snapshot is independently verified. Only the original offered-side prediction, normalized frozen three-way distribution, supported training context and exact active roster receipt qualify; raw estimates below 65%, expired offers, point-only distributions and unsupported markets are withheld. The existing browser validators independently check the model evidence. The first qualifying exact contract per game/player/stat/threshold is stored separately in the immutable Goblin ledger. Exact verified finals are graded with the existing NFL final-stat calculations; absent players are not zeros and standard-only recovery evidence is not transferred. Reports show NFL exact-contract and deduplicated game/player/stat counts separately from NBA. No backdating, new provider requests, calibrated or payout claims. NFL unified-board integration remains separately gated.
