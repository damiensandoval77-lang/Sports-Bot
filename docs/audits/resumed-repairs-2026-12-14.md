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

## Follow-up production verification — December 14, 2026

[PR 643](https://github.com/damiensandoval77-lang/Sports-Bot/pull/643) merged as `3e01cfb5a0f2320d42ef6d3791604cefb7d04510` after all four applicable Actions checks and its exact-head Cloudflare build passed. The recovery coordinator now reads both rolling grading receipts by their actual Eastern game dates, retains the newest valid receipt per date, and treats equal-time conflicts conservatively. Its existing free-workflow allowlist and cooldowns remain in force. The same trusted collector clock can wake recovery even when the independent GitHub schedule is delayed.

The grader now uses the already reviewed official pretip departure evidence only for the exact original player, former team, game and tip. It requires an independently verified final matchup and rejects contradictory participation or transaction evidence. Exclusions never replace another team's results or invent an actual score.

The fresh [NBA grading run 49263416877](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49263416877) published the sixteen reviewed exclusions. Its normal completion successfully started the free multimarket grader, nightly audit, published-pick settlement and prospective comparison audit. All six production runs succeeded. The updated nightly receipt accounts for all 576 saved December 13 forecasts; the separate published-standard-pick settlement receipt is READY.

### Public NBA preservation check at 5:26:41 a.m. Eastern

[PR 644](https://github.com/damiensandoval77-lang/Sports-Bot/pull/644) merged as `3714113351494ba602a50e6bb9d6eff7d56374df` after both applicable Actions checks and its Cloudflare build passed. It connects both NBA graders and the NFL final-stat and grading writers directly to the controlled Pages deployment, retaining the successful, same-repository, main-branch guards. This closes the gap in which committed grades could wait for an unrelated collector to refresh the public website.

After [Pages run 49264752437](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49264752437) succeeded, the public ledger/archive comparison passed:

| Live verification | Result |
|---|---:|
| Prior ledger records present and unchanged | 22,740 of 22,740 |
| Original archived forecast dictionaries unchanged | 2,532 of 2,532 |
| Original frozen versions unchanged | 2,300 of 2,300 |
| Original error-reference receipts unchanged | 20 of 20 |
| Additional reviewed nonparticipant exclusions | 16 |
| New numerical grades or DNPs from the departure adapter | 0 |
| Unsupported Lawson Lovering forecasts still pending | 4 |

Every new exclusion has null actual, error, absolute error, minutes, line and betting grade. The public ledger contains 22,756 records and its verified SHA-256 is `3dae6653205d8359738e185c0859c883073431416f12051fc997867a5e030110`. The December 13 public receipt reports **576 = 452 graded + 108 verified DNP exclusions + 16 verified pretip-transfer exclusions**, with zero unresolved saved forecasts for that date.

Across the originally reviewed December 12–13 backlog, **92 of 96** forecasts are now accounted for: 72 numerical grades, four explicit DNP exclusions and sixteen verified former-team nonparticipant exclusions. The four unsupported December 12 forecasts remain pending. Today's fallback already withholds the sixteen former-team projection rows; the historical player logs and frozen forecasts are preserved.

### Current readiness limits

The refreshed combined audit removed the old stale/browser/settlement problems. Public-browser and published-standard-pick settlement checks are READY. The app remains **DEGRADED**, with launch certification false, because the two historical pretip capture gaps, December 12's four unresolved forecasts, 101 pending NFL standard props and uncertified research status remain real limitations. Current NBA source and comparison checks are waiting for the 1:00 p.m. Eastern capture window, rather than overdue.

Provider limits remain **12 credits per UTC day and 450 per UTC month**. The recovery, grading and verification work used saved observations and free final-stat sources.

### Observed automatic handoffs

After the publication change, NBA grader run 49263416877 attempt 2 completed successfully at 5:27:34 a.m. Eastern. Its completion started [controlled Pages run 49265125249](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49265125249) two seconds later; deployment completed successfully at 5:28 a.m. The same completion refreshed both nightly and published-pick settlement receipts. This is an observed grading-to-website handoff, separate from the deployment initially triggered by the code merge.

The natural **5:30 a.m. Eastern Cloudflare wake** created [collector run 49265697227](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49265697227) at 5:30:47 a.m. without a manual trigger. It completed successfully with `no_eligible_pregame_event` at 5:31:23 a.m. Its new [recovery child 49265821988](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49265821988) started from `workflow_run` at 5:31:29 a.m. and passed. The plan selected `nba_odds_github_board.json`, reported `credit_spending_allowed: false`, and correctly dispatched no additional work because the dated rolling receipts were current. Its `grades_unresolved: 0` refers to those rolling receipts; it does not erase the four December 12 evidence gaps in the historical coverage audit.

That same scheduled completion also ran the current comparison publisher and controlled Pages deployment successfully. The grading-to-publication path, live mobile browser check, and independent clock-to-recovery path were therefore observed in production. The remaining limitations above are preserved rather than reported as complete data coverage or calibrated prediction accuracy.
