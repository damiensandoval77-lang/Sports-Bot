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
