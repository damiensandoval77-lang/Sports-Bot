# Resumed Sports-Bot repairs — December 14, 2026

## Scope and recovered checkpoint

This change resumes the interrupted December 14 repair pass following the full workflow audit. The saved local work included frontend verification, the current saved-source NBA comparison publisher, scheduler monitoring, exact NFL fantasy scoring and reviewed inactive evidence. These changes were not yet on production main when the continuation began.

The public app remains the unified [Dame's Picks dashboard](https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/). The authorized provider limits remain **12 credits per UTC day and 450 per UTC month**. No paid plan, provider limit, credential or account setting changes are part of this repair.

## Changes

- Current NBA publishers and automatic recovery use the shared saved standard-line source. They preserve original quote and forecast timestamps and make no additional provider request.
- Current capture and lifecycle gates separate future capture windows, actual due capture gaps, original forecast evidence, and historical missed captures. Research comparisons remain explicitly uncalibrated and uncertified for primary-pick promotion.
- Scheduler audits validate the active Cloudflare clock and GitHub collection path rather than expecting retired D1 collectors to be active.
- Frontend checks inspect real Today cards, exact published source records, quote-only cards, player details, and the live-game ordering. Public verification waits for matching deployed assets.
- NFL Fantasy Score grading uses complete final source components and the published PrizePicks scoring rules, including the offensive-snap **or return-touchdown** eligibility exception. Missing components remain pending.
- Actual complete zero-stat rows require independently verified offensive participation. Missing player-stat rows are never manufactured.
- Reviewed no-offense DNPs have an explicit status distinct from roster-inactive voids and are excluded from win/loss percentages.

## NFL replay before publication

The replay used 165,539 original frozen observations and 28,928 closing final-game picks. It verified 206 final games and found no invalid boxscores.

| Measure | Before | After |
|---|---:|---:|
| Pending standard props | 654 | 100 |
| Newly scored standard props | — | 488 |
| Newly voided verified inactive props | — | 62 |
| Newly voided reviewed no-offense props | — | 4 |
| Previously published grade rows changed | — | 0 of 25,305 |

The 488 newly scored props comprise 474 Fantasy Score props and 14 other supported markets. All 27,911 grade/void rows from the earlier repair replay also remain unchanged by the final four-DNP addition.

The remaining 100 standard props are evidence gaps: 32 have positive offensive snaps but no complete final-stat row; 68 lack exact participation evidence. These were not guessed as zero, losses or DNPs. Production must rerun its grading/export workflow against its latest immutable archive before the replay figures can be described as published results.

## Validation before production

The resumed candidate passed the targeted recovery, source validation, capture/lifecycle, grading and public-results tests. The frontend passed 125 JavaScript tests and 19 Chromium acceptance groups across desktop and 390-pixel phone widths. Separate brand-to-home, player-detail and unmatched-search checks passed without JavaScript errors. The release manifest's six pinned runtime assets match the candidate files.

A repository-wide static scan inspected all 200 workflow definitions, 675 Python sources, 96 JavaScript sources and 529 JSON files with zero syntax or dependency errors. Its 45 warnings concern unit-test steps that run in production workflows; these are not proof of failing execution. Static validation and local browser tests do not establish deployment or future collection success.

## Conditions deliberately left visible

- Toronto–Oklahoma City and Houston–Chicago historical pretip capture gaps cannot be repaired by creating retrospective predictions.
- Current NBA research comparisons are not calibrated winning probabilities or certified primary picks.
- Unsupported quote-only markets display their actual saved line and an unavailable model estimate.
- At the early-morning check, the next NBA capture window opens December 14 at 1:00 p.m. Eastern. Waiting for that window is not complete line coverage.
- Desktop and phone-width Chromium checks do not establish physical iPhone/Safari acceptance.

## Production verification

Pending at preparation: publish the reviewed branch, pass its applicable CI checks, merge, verify the actual deployed UI bytes, run fresh production workflow checks, and confirm the new NFL grades on the live site. A later dated addendum should record observed production results rather than replacing this prepublication evidence.

## Production observations — December 14, 2026, 5:05 a.m. Eastern

[PR 642](https://github.com/damiensandoval77-lang/Sports-Bot/pull/642) merged as `d7deb795e69368508035a4fb2ecaf0fe5b37c02b` after all **45 applicable pull-request workflows** and the exact-head Cloudflare build passed. This does not mean every production data-readiness gate is green.

### Published frontend

The public byte gate verified all **25 declared app/Live runtime files plus the folder-root HTML** against the reviewed checkout. The published runtime is `dp-nba-nfl-only-20261214-r56`. An initial HTML propagation mismatch cleared on the second observation.

Actual production browser checks at 1560×1000 and 390×844 passed brand-to-home navigation, NBA/NFL switching, game drawers, player details, stat changes, and scheduled/final fixture ordering, with no horizontal overflow or application JavaScript errors. The separate interactive walkthrough also loaded Results and the Live view. There were no active games during this check; it is not a game-night live-feed acceptance result or a physical iPhone/Safari test.

### Published NFL recovery

The free final-stat refresh added one completed BUF–GB game, bringing the verified final-game set to **207**. All 206 prior game records and 5,156 player rows were preserved.

[NFL grading run 49259431281](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49259431281) published commit `8ddb8d18`, and [Pages deployment 49259903600](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49259903600) completed successfully. A five-file public-data verification then confirmed:

- All **554** recoveries from the original 654 pending standard props are published: 488 scored, 62 verified inactive voids, and four reviewed no-offense voids.
- All **25,789** previously published grade rows remain present and unchanged, including the newer production grades received during integration.
- Original forecast and quote fields for all 654 reviewed pending props are unchanged.
- The remaining standard pending count is **101**: the original 100 evidence gaps plus one player-stat gap from the newly completed game.
- The public Results summary's four source hashes match the downloaded source files. Its 3,482 win/loss decisions exclude 77 pushes and 104 verified voids.

The first merge-triggered NFL grading and relay jobs exhausted safe publication retries during concurrent repository updates. Their data checks passed. The relay retry and subsequent grading publication succeeded without weakening conflict handling or inferring outcomes.

### NBA operation and further recovery

The shared saved-source publisher ran successfully with **zero provider requests** and `WAITING_FOR_CAPTURE`; the next capture window was 1:00 p.m. Eastern. The current slate had 11 games and 1,072 original forecasts. The first production recovery coordinator completed without restarting retired feeds.

Production audits correctly remained degraded for the two historical pretip capture gaps, unresolved original-forecast grades, stale downstream settlement receipts, and uncertified research comparisons. These conditions were not relabeled as a successful launch certification.

A further investigation found that the recovery coordinator ignored the former "today" grading receipt after Eastern midnight. The free-source grader was rerun through its current-main checkout in [run 49207596387, attempt 2](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49207596387). It published **72 additional verified actuals and four explicit DNP exclusions**, preserving the original forecasts. Further rollover recovery and reviewed roster-departure handling are recorded in the follow-up section below once deployed and verified.
