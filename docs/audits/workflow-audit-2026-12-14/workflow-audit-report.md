# Sports-Bot automatic workflow audit

## Production verification addendum — 2026-12-14 05:58 UTC

[PR 640](https://github.com/damiensandoval77-lang/Sports-Bot/pull/640) merged as `4a0fa413eb631b17c4f6c04e47cd0b09eb496658` after all **26 PR workflows and the external Preview check passed**. The original inventory timestamps and baseline findings below remain unchanged; this dated addendum records the subsequent production results and supersedes their pending-publication wording.

| Production check | Observed result |
|---|---|
| Controlled Pages publication | [Run 49222745484](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745484) succeeded through GitHub Actions mode. Pages reported `succeed` for the merged SHA at **05:53:49 UTC**. |
| Actual public release | [Run 49222745294](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745294) passed the actual public HTTP byte comparison. A separate 25-file public HTTP check also returned `DEPLOYED_BYTES_VERIFIED` on attempt 2 with `reasons: []`. |
| Automatic NFL relay and both live hosts | [Run 49222745231](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745231) succeeded. Both live hosts served the matching **05:35 UTC NFL capture: 70 modeled plus 69 quote-only offers, 139 individual-player lines across 36 players**. The capture contains **106 PIT–JAX lines and 33 SF–LAC lines**. Quote-only lines still have no invented model estimate. |
| NBA paper grading | [Run 49222745299](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745299) passed the repaired UI validation, fetched completed logs, performed settlement, checked the original invariants, and published its result: **2,892 settled paper records, zero pending**. |
| Current automatic line coverage | [Run 49222745277](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745277) passed all 17 coverage tests, published and uploaded its receipt, then correctly failed the final coverage gate: **31 scheduled games, 18 with capture proof, two due capture gaps, zero invalid inputs**. The December 13 TOR–OKC and HOU–CHI gaps remain explicit. |

The zero-pending paper ledger is separate from the four unresolved AI-only forecasts for **Lawson Lovering, MEM versus MIL on December 12**. The verified final cache contains the game's played and explicit-DNP rows, but no exact name or NBA-player-ID row for him and no reviewed gamebook exclusion. Those four PTS/REB/AST/PRA forecasts remain ungraded until explicit final participation or inactive evidence is available. No missing player was assigned zero or an inferred DNP.

### Preview canary publication race and bounded correction

The preview browser in [run 49222745173](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49222745173) sampled at **05:53:41 UTC**, eight seconds before Pages publication completed. It reached the real shell/frame with 2,911 NBA rows and no JavaScript errors, but correctly reported the then-served old r2/r54 versions plus zero eligible research previews. That run is not evidence that the new release's preview check passed.

The follow-up changes only the existing production run block: it first uses the existing strict 25-file public-release checker with a **240-second wait**, then opens the unchanged browser canary. The workflow keeps its nine-minute job limit, PR-only offline checks, original assertions, and real missing-preview failures. The focused preview/release suites passed **18 tests**, and the current local manifest passed validation. The current-release production browser outcome will be recorded after this follow-up merges; absent eligible research must continue to be reported as blocked.

## Scope and result

Every one of the **199 workflow files** in Sports-Bot was inventoried, including its triggers, schedule, permissions, concurrency, jobs, steps, local scripts, publication commands, dependencies, secret names (never values), and observed runtime state. The baseline is main commit `1f3b2bb14229eb43b60167091fc001ce77e6ef7f`. Proposed repairs were checked again in the shared audit worktree at **2026-12-14 05:03 UTC**. These are source and local-validation results; a new successful production run after merge is still required.

The baseline contains **217 jobs and 1,333 steps**. The proposed repaired set has the same **199 files and 217 jobs**, with **1,340 steps**. It has **88 scheduled workflows, 18 workflow-run subscribers, 171 dispatchable workflows, 155 push-triggered workflows, and 123 PR-triggered workflows**. Trigger groups overlap. The baseline had 17 workflow-run subscribers and 121 PR-triggered workflows; the additional paths make existing monitors respond to their real sources and make their regressions reviewable.

The GitHub registry contains **209 active registrations**. Of the ten without a current file, nine are deleted historical workflow registrations and one is GitHub's native dynamic Pages deployment. This discrepancy does not mean ten collectors are missing from the checked-in repository.

The latest runtime snapshot supplied by the main audit covers **3,727 retrieved runs** and **112 workflow paths**, captured at **2026-12-14 04:59:53 UTC**. For current files, the most recent observed outcomes are **88 success, 22 failure, two skipped, and 87 without an observed run in the retrieved window**. Path-restricted research and PR workflows can legitimately have no run in that window. A successful workflow may also have intentionally skipped its actual collector outside a capture window. None of these counts establishes complete line coverage.

## Complete machine-readable inventory

`workflow_inventory.json.gz` contains every current file, baseline extracted metadata, the proposed current YAML configuration, registered workflow ID and state, latest observed run, available failure evidence, source-change flag, and review confidence/limitations. `workflow_inventory.csv` is the sortable per-file table. `current_workflow_graph.json` records the proposed workflow-run graph. `workflow_writer_overlaps.json` records the 38 artifacts with multiple declarative writers.

The current structure scan found **no duplicate YAML keys, missing job dependencies, or dangling workflow-run references**. Baseline checks resolved all local script/module references, including commands executed from a step-specific working directory. The latest syntax pass checked **863 shell steps and 114 embedded Python heredocs**, with no syntax failures. These checks do not prove secret validity, provider access, external service availability, or the semantic correctness of every research model.

## Confirmed failures repaired in this audit scope

| Issue | Evidence and effect | Repair and verification |
|---|---|---|
| NBA results grader stopped before settlement on retired UI markup | `nba-real-results.yml` required `NBA + NFL` and inline tracker controls in the new simple homepage. Failed run [49208945106](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49208945106), job 151383836786, stopped in this validation block. | Validate the current simple shell and its external scripts; read classic controls and inline JavaScript from `classic.html`. All original 11 validation suites remain; **86 tests and the exact step's JS syntax checks passed**. No grading or provider call was run during local verification. |
| Public layout checker always required a retired title | `verify-dames-picks-public.yml` asserted `<title>DS5 Sports Media` although the published app is Dame's Picks. It also did not verify all current homepage scripts/styles. | Use the existing manifest/byte-match public release checker. Extend it to all 20 actual local JS/CSS dependencies and 25 release files. **13 public-release tests passed**, including missing/stale assets. |
| Public matchup preview canary inspected the wrong document | The homepage is now the simple shell; the real NBA state and board are inside the lazy classic frame. | Enter the real live frame, use current navigation, and verify actual displayed hit-estimate uncertainty, source identity, and unchanged frozen values. **Five focused tests passed**. A real local 390px browser loaded 2,911 NBA source rows with no JS errors. The research preview result remains **BLOCKED** because the source contains no eligible previews. |
| Public dashboard probe checked classic inline markup in the new shell | Failed run [49180447955](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49180447955) mixed three false HTML failures with real missing/stale provider failures. | Fetch and check the current shell and `classic.html` separately. All source freshness, completeness, and comparison checks remain strict. **12 tests passed**, including a regression proving new markup cannot hide stale or incomplete data. |
| Pages referenced a deleted collector name | `pages-controlled.yml` subscribed to both the retired `Shared NBA standard points collector` and its real replacement `Shared NBA standard prop collector`. | Remove only the retired reference. **15 existing legacy Pages release tests passed**. |
| The source coverage monitor ignored the actual new NBA board and NFL quote-only lines | `nba-slate-coverage-health.yml` read the old compact sportsbook feed and did not observe the new shared board/archive or NFL raw quote-only relay. Its PR test condition was unreachable because there was no PR trigger. | Extend the existing workflow to publish `docs/automatic_line_coverage.json`, subscribe to completed current NBA/NFL source workflows, retain the old output, and add PR validation. Recompute against latest main on publication retries. Keep absent/invalid due captures visibly failed after publishing evidence. **Ten new focused tests plus six unchanged legacy coverage tests passed**. |

## What the new coverage receipt actually proves

The receipt reads published independent schedules, current shared NBA quotes, future append-only daily NBA archives, the explicit original-Git recovery receipt, validated NFL modeled chunks, the permanent NFL frozen archive, and current/saved NFL quote-only records. It distinguishes:

- Distinct observed source offers and source player labels, with raw market counts for each game.
- Fresh current pregame observations versus originally saved pretip evidence.
- Quote-only lines versus quotes with a valid existing NBA model attachment or a numeric published NFL projection.
- Game capture evidence versus completeness of the provider's offer list.
- Future or late observations, exact fixture mismatches, unavailable inputs, and missing pretip archives.

No provider requests, new model predictions, hit estimates, grades, player identities, or historical capture times are created. Recovered NBA observations preserve their original commit and source timestamps; recovery time remains a separate fact. NFL V2 raw unsupported stat labels with `target: null` count as source quotes without acquiring a model prediction. The receipt never declares that every possible player or line exists.

The actual checked-in-data receipt generated around **2026-12-14 05:02 UTC** reports **31 games** in the explicitly bounded published schedule window, **18 with capture proof**, and **two already-due games missing capture proof**. No input failed validation. The two gaps are **Toronto Raptors at Oklahoma City Thunder** and **Houston Rockets at Chicago Bulls** on December 13. The restored NBA games contain **13 Boston/Brooklyn, 28 Detroit/Indiana, 39 Clippers/San Antonio, and 27 New Orleans/Sacramento quotes**, totaling **107 original quotes**. All 13 December 13 NFL games have saved standard-line evidence. Future December 14 games without quotes are listed individually and are not treated as late before the documented 30-minute due threshold.

These counts measure source observations, including different line values seen over time. They are not current provider roster denominators. Only **21 of the restored NBA source quotes** have existing model attachments; the other **86 remain quote-only**. The initial NFL V1 receipt accounted for **66 standard offers in the supported-stat receipt: 47 modeled and 19 quote-only**, and correctly declared `provider_board_complete: false`. The later genuine V2 source capture and matching public artifact are documented below; the source's raw response completeness does not establish full-roster coverage.

## NBA capture and site visibility repairs

The manual and automatic NBA paths already execute the same GitHub script, transport, secret, and credit safeguards. The observed misses came from timing and retained data, not a separate manual environment. The old collector allowed only 10–40 minutes before tip. Toronto/Oklahoma City was reached about four minutes before tip; Houston/Chicago entered a legitimate 20-minute Worker-handoff observation after a long dispatch gap. Neither omission was caused by exhausted daily credits at that time.

The repaired collector accepts games six hours through two minutes before tip, still rechecks the deadline before the paid request, and reserves first-market capacity across the Eastern slate before adding more categories. A verified empty response billed at zero may receive at most two later retries; positive or uncertain charges are not repurchased. All originally observed standard quotes now enter append-only daily archives, and the shared board retains current and previous Eastern days. The 450/month and 12/day caps and pre-request durable reservations are unchanged. An offline eleven-game simulation captured a points offer for every game while remaining inside both caps. Provider availability and early paid partial captures remain separate limitations.

The recovery restored 80 earlier quotes alongside the 27 already retained, using original pretip Git blobs and separate recovery time. All 107 passed the current Today adapter; 21 original model attachments remain, while 86 stay quote-only. Live also reads all 107 original source quotes. Its game summary now counts saved lines even when a model is absent. No postgame model, price, grade, or historical timestamp was invented.

## NFL source audit and quote-only visibility

All eight private Nfl-Bot workflow files were reviewed in addition to the 199 public workflows: NFL CI, dashboard export, opportunity research, player opportunity research, PrizePicks line logger, real-usage QA, research, and usage CI. Their definitions remain active. Real automatic capture is proven by the Cloudflare-dispatched source run, while several green runs correctly skip collection outside the scheduled window. Authentication and the public relay were already working.

The existing V1 source capture had 66 standard offers in the model-supported stat families. Only 47, covering 14 players, survived model eligibility. The public quote-only relay preserves the remaining 19 offers with exact provider/game/capture evidence and no projection, probability, or inferred model player ID. The combined capture therefore reaches 66 offers across 19 players. Mason Rudolph, Travis Hunter, Cam Little, Chris Boswell, and LeQuint Allen Jr. were entirely missing from the modeled capture; these five now have source quotes. Quote-only records cannot enter model settlement or acquire a prediction through a display-name match. A later modeled record supersedes only the exact same game and provider projection ID.

The paired private [PR 42](https://github.com/damiensandoval77-lang/Nfl-Bot/pull/42) adds bounded, same-host pagination completeness evidence, captures unsupported raw stat types before model filtering, and preserves their explicit provider identity and pregame status. Default model target support remains unchanged. The concurrent-publish receipt restore helper accepts and validates V2. Full private CI passed 203 tests before merge, with independent usage checks. The subsequent real V2 capture and automatic public modeled-data relay are documented below. The earlier V1 receipt was not relabelled complete.

Remaining source contract boundaries are explicit: the checked-in NFL schedule is the 2026 regular season (272 games), and the modeled snapshot relay retains its minimum-row contract. A future provider board containing only unsupported quotes without a valid modeled capture requires a separate quote-first publication contract. Current unsupported offers are preserved alongside a valid modeled capture. NFL final boxscores covered 206/206 finalized games at audit time; 654 standard settlement rows remained pending, including 473 with unsupported exact fantasy scoring and 181 without verified player boxscore participation. Missing evidence was not converted to a zero or a DNP.

## Local end-user verification

The real checked-in app passed browser checks at 390, 768, and 1448 pixels through Today, Players, Live, Results, history navigation, and synchronized sport controls. An additional 393-pixel check loaded all 19 quote-only NFL offers, opened Mason Rudolph's six actual lines, selected Pass Yards, and showed the original 182.5 line with projection and hit estimate unavailable. No JavaScript exception or horizontal overflow occurred. Original saved NFL lines remain usable across Eastern midnight. Source and game adapters reject future/post-tip, wrong-fixture, promotional, malformed, or contradictory offers. These are local acceptance results, separate from the required deployed-site check.

## Scheduling and dependency findings

Three of the 88 scheduled workflows lacked a native GitHub `schedule` event in the original retrieved run window:

| Workflow | Observed evidence | Interpretation |
|---|---|---|
| `nba-odds-github-collector.yml` | 24 dispatch runs, including successful run [49212817453](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49212817453), titled `cloudflare-cron:2026-12-14T04:30:00.000Z`. | The independent automatic clock dispatch is functioning. `workflow_dispatch` alone does not mean a human clicked Run. Native GitHub schedule delivery is separately unverified. |
| `nba-prospective-comparison-audit.yml` | Six successful workflow-run executions, including [49212929550](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49212929550). | The normal automatic dependency path is observed; scheduled fallback is unverified. |
| `nba-historical-minutes.yml` | No observed execution; weekly Monday 10:11 UTC cron. | Research refresh, not a current player-line collector. Check its next weekly opportunity rather than inferring it is disabled. |

No other dangling workflow-run or locally dispatched workflow target was confirmed. There are 18 dispatch-only baseline workflows; those include explicit probes, setup/recovery, and research. They should not all be converted to collectors or enabled indiscriminately.

## Cross-workflow writers and success masking

The overlap table identifies **38 shared staged artifacts** for review. Multiple writers alone do not prove corruption. Reviewed NFL publishers protect their shared data: schedule and boxscore jobs share a concurrency group, generic publication uses non-force push plus fail-closed rebase, and the one-line results summary fingerprints its grading/schedule inputs. NFL sync and pick grading recompute after concurrent publication. No confirmed lost-update corruption was found in these paths.

Two half-hour coverage audit workflows plus the app release gate recompute the same NBA forecast coverage output. Their latest-main recomputation protects evidence, but the duplication adds runner load and should be consolidated separately after preserving all trigger responsibilities. The half-hour frozen-baseline join is explicitly tied to the historical November 9 source; it is research/historical maintenance, not current source collection. No such workload was silently disabled.

The scan examined explicit `continue-on-error`, `set +e`, and success exits. Most are used to publish evidence before a later failure gate, preserve a verified fallback, or stop when no data changed. The optional matchup research feed in `nba-new-ai-all-markets.yml` can fail without failing its parent job, so its workflow success must not be used as proof that research previews exist. The separate repaired preview canary retains that missing-source failure.

## Remaining verification and limitations

The proposed changes have local evidence and strict tests but still require merge, controlled Pages publication, and fresh production runs. Existing stale PrizePicks research joins, absent research preview records, overdue grading, source-specific denials, and incomplete provider offer coverage must remain visible until their actual evidence improves. The new coverage receipt and repaired monitors do not turn those conditions green.

The authorized **12 credits/day and 450/month** application caps remain unchanged, and no paid upgrade was made. The collector's bounded budget cannot establish that every provider offers every player or every stat. Current missing or unsupported source markets should be shown honestly while automatic collection and original capture retention continue.


## PR 640 CI follow-up

The exact PR checks exposed one additional retired markup assertion in `nba-odds-budget-coverage-tests.yml`: it required the classic board's coverage container and inline runtime inside the new simple homepage. The repair validates those controls in `classic.html`, and separately requires the current shell assets and its classic-frame mount. Its existing checks that legacy comparison workflows consume published quotes without repurchasing odds remain intact. The step description now states that exact scope rather than claiming it inventories every paid collector.

The vE regression assertion was also updated to include genuine quote-only saved records in selected-game details, matching the reviewed display change. It does not create projections or treat line-only records as modeled picks.

A bounded review of the other direct `index.html` readers in workflow validation found no further blocking retired-markup assertion. `dashboard-ui-check.yml` already reads the correct classic renderer for its coverage/navigation assertions; all six offline run steps passed unchanged, so no repair was applied to it. Four legacy syntax-only steps still inspect the shell or redirect's inline scripts, while the current simple app and classic renderer have separate syntax gates in the repaired release/results workflows. These checks were left unchanged rather than removing useful assertions or expanding the follow-up beyond the demonstrated failure.

This follow-up changes no workflow count, schedule, permissions, provider requests, or credit limits. Runtime inventory timestamps remain the stated pre-merge evidence snapshot; CI success and deployment must be assessed for the final PR head.

## Observed private-source deployment result

The normal post-merge private source run [49216946748](https://github.com/damiensandoval77-lang/Nfl-Bot/actions/runs/49216946748) completed real collection, reconciliation, validated export and publication. Its immutable source commit is `b22651c6a74f9687a42449270a8518a6dd34f215`, with original capture time **2026-12-14 05:12:07 UTC**. The V2 pagination receipt records **934 unique NFL projections on one declared page**, of which **153 are standard-priced offers**. Exact public-source validation yields **138 individual-player lines across 36 players**: 69 modeled and 69 quote-only. The remaining 15 are explicitly multi-player Combo offers, excluded from individual-player cards as `multi_player_combo_offer`.

| Upcoming game | Modeled standard offers | Quote-only offers | Individual-player lines | Players |
|---|---:|---:|---:|---:|
| Pittsburgh at Jacksonville | 46 | 60 | 106 | 25 |
| San Francisco at LA Chargers | 23 | 9 | 32 | 11 |
| Total | 69 | 69 | 138 | 36 |

This proves the real source/parser/V2 publication path. The public relay must publish the matching manifest, CSV chunks and quote-only receipt together; it must not attach this quote receipt to the earlier modeled capture. The source-level figures above are separate from deployed public-site verification.

The automatic Cloudflare 05:15 UTC wake subsequently ran public relay [49218068576](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49218068576), which succeeded and published the matching 525-row modeled snapshot in public main `5d6efc631a10f994a688b288f9287da0e2491b00`. All three public CSV chunks match the pinned private source byte for byte. That main was merged into the audit branch before final publication, and the quote-only receipt was rebuilt from the same capture while retaining all 19 prior frozen identities. Its 69 quote-only records and the 69 current modeled standard offers pass the actual frontend adapters: 138 individual-player offers across 36 players. Of the quote-only records, 48 have unsupported raw-stat targets and retain null prediction, probability, and direction. The strict pregame gate reports 69/69 verified with zero problems. Relevant relay, quote, adapter, and freshness tests passed. Deployed-site verification remains a distinct final step.

Collection continued automatically during final verification. Scheduled private run [49219392426](https://github.com/damiensandoval77-lang/Nfl-Bot/actions/runs/49219392426) published source `0ad2b5ea8f98b8c69cd0cb36e4f90848c4471c60`, captured at **2026-12-14 05:35:23 UTC**. Public relay [49221862774](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/49221862774), dispatched by the 05:45 UTC clock, successfully adopted its 525-row modeled snapshot. The final audit branch incorporates that latest main publication and a matching rebuilt quote receipt. The new response contains **154 standard offers: 70 modeled individual-player lines, 69 quote-only individual-player lines, and 15 explicit combo exclusions**. The actual adapters retain **139 individual-player lines across 36 players: 106 Pittsburgh/Jacksonville and 33 San Francisco/LA Chargers**. All 69 prior quote identities remain retained; strict modeled pregame validation passes 70/70. These are a later observation, not a correction of the earlier 138-line snapshot.

The public Today view counts independently verified player cards. A player can have a modeled card and a separate quote-only card when no verified cross-provider player identity is available; its status now explicitly says "player cards" rather than overstating the number of unique players. The model and hit-estimate fields remain unavailable on those quote-only cards. Actual deployed Preview navigation opened Cameron Johnston's previously omitted Punts market, displayed its saved 5.0 line, and correctly left projection and hit estimate unavailable.

## Cloudflare branch-build failure and repair

All 25 GitHub Actions PR workflows passed audit head `3ff1eae853441ccda40c05f8bf0f315b4b17e5ab`. The separate `Workers Builds: dames-picks-staging` check failed. Main builds passed, and the automatic 05:00 and 05:15 UTC collector wakes also succeeded; the latter correctly returned `no_eligible_pregame_event`.

Cloudflare build `5c79d875-7abf-4115-b75b-e7ff78a4943b` built 323 static assets successfully, then ran `npx wrangler preview` with the repository's pinned Wrangler 4.68.0. Its exact error was `Unknown argument: preview`. Current [Cloudflare Preview documentation](https://developers.cloudflare.com/workers/previews/get-started/) requires Wrangler 4.135.0 or later. This was a concrete branch-preview configuration failure, not a source-data failure or a passing production deployment.

The repair pins Wrangler 4.173.1, supplies an explicit Preview configuration, and adds `npm run preview` using `wrangler preview --ignore-base-config`. The Dashboard's Preview Base command and the existing audit branch's separate Preview command were both saved as `npm run preview`; the production deploy command remains unchanged. The existing Preview Base and audit Preview contained the production D1 binding. Those two Preview bindings were removed, with both pages confirming no connected bindings; the production D1 and version-metadata bindings were separately verified intact. Preview creation now ignores the base, explicitly omits database and secret-store bindings, disables provider collection and workflow wakes, and serves only published static snapshots. Runtime guards also prevent preview API or scheduled database/provider operations if an unsafe binding is accidentally supplied. Production collection settings retain their authorized 12/day and 450/month limits.

The updated external Preview build `d5111c58-50b5-49b5-a34c-f7e8ecaf8a74` successfully installed Wrangler 4.173.1, built and uploaded the new source artifacts, and deployed audit head `bec3cfdfc16942a316bad65fb7dc9e817abb9fac`. All 25 original PR workflows passed that head. The newly triggered Cloudflare staging CI exposed a test-only compatibility issue: the newer bundled Miniflare no longer accepts its old single-worker constructor directly. Applying Miniflare's official `convertV4MiniflareOptions` adapter preserves every existing assertion and intercepted request. All nine actual workerd clock scenarios and the actual local Wrangler/D1 smoke passed after that adjustment, including both migrations, persisted heartbeat, seven disconnected sources and zero external or paid calls. The workspace required an in-memory `--inspector-port 0` launch to avoid its unavailable network-interface enumeration; that host workaround is not a repository change. Final PR CI and production publication remain independently verified steps.

### Exact overdue NBA evidence check

The four overdue Dec.12 MIL/MEM forecasts are Lawson Lovering's PTS, REB, AST and PRA in the separate frozen AI forecast ledger. The published official-game cache contains 36 verified player rows (25 played and 11 explicit DNP), but no exact Lawson name/NBA-ID row or reviewed Dec.12 gamebook entry. Re-running the pure settlement logic with existing verified rows and exclusions produces no grade or exclusion for these four. The frozen grader already tries explicit ESPN DNP evidence and reports no fetch error. This is an unresolved participation-evidence requirement, not something the repaired paper-results UI gate can legitimately settle. Missing rows must not become zeroes or inferred DNPs.
