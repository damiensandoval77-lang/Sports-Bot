# Dame's Picks on Cloudflare — safe migration, phase 1

## Independent clock for the existing GitHub collectors

The current handoff runs the NBA collector and private NFL capture on their
existing GitHub Actions runners, with the same Python versions, source code and
repository secrets used by manual runs. Cloudflare's existing 15-minute Cron
only asks GitHub to start those workflows. It does not access D1 or an odds
provider on this path. The Worker provider flags remain disabled; the NBA
collector retains the approved 450/month and 12/day application limits.

`GITHUB_ACTIONS_WAKE=enabled` is a configuration switch, not proof of a working
clock. Without the separate encrypted Worker secret `GITHUB_ACTIONS_WAKE_TOKEN`,
the Cron returns `secret_missing` before any request. `/healthz` reports only
configuration, including whether this secret binding is present. A real Cron
followed by a matching GitHub run named with `cloudflare-cron:<UTC ISO slot>`
must be observed before calling the external clock verified.

The dedicated fine-grained GitHub token needs **Actions: Read and write**, with
repository access restricted to **Sports-Bot** and **Nfl-Bot**. Metadata read is
implicit. It does not need Contents write or access to unrelated repositories.
Do not alter or reuse `NFL_PRIVATE_READ_T0KEN`, copy ChatGPT authorization, or
put token values in source, logs, URLs, chat, or ordinary Wrangler `vars`.
The owner enters the new token directly into Cloudflare's encrypted
**dames-picks-staging → Settings → Variables and Secrets** as
`GITHUB_ACTIONS_WAKE_TOKEN` and deploys that secret-bearing version. The new
token is a credential setup step; no paid service or billing upgrade is used.

The module allows only four main-branch workflows: the existing shared NBA
collector, private NFL logger, public NFL relay, and free NFL schedule publisher.
It uses the GitHub Actions API on `api.github.com`, disables redirects, pins the
API version, times out individual requests after six seconds, and permits at
most nine requests and one dispatch per target per Cron. Active or recently
started production runs and an exact previously seen wake-slot title suppress
duplicate wakes. This history check is not an atomic exactly-once guarantee:
existing GitHub concurrency, NBA durable claims and the private automatic
receiver's fresh-snapshot guard provide the downstream protections.

NBA eligibility and credit accounting stay in the existing collector. NFL
`mode=auto` requires a verified public 272-game schedule less than 36 hours old
and a kickoff in the next two hours; the private workflow repeats the check at
actual execution time. Manual `mode=capture` remains available. Outside pregame,
the clock can request existing `mode=grade` only at 05:00, 11:00, 17:00 and 23:00
UTC during the first fifteen minutes, subject to the same active/recent guard.
Automatic NFL capture, grade and schedule recovery retain the existing
January/February/September–December season-month restriction.
Private grading refreshes its free schedule. The relay waits for a successful
private completion newer than its last successful source read.

Public NFL schedule reads use unauthenticated raw content from main, so neither
Contents permission nor a fresh Pages deployment is required. A stale or invalid
schedule blocks automatic capture and can wake the existing free schedule
publisher at most once per hour. Its successful source verification renews an
unchanged schedule's receipt after 24 hours, preventing a permanent stale gate.
`Date.now()` controls eligibility; the original Cron slot is only a receipt.

Deployment order: merge the private workflow's guarded `mode=auto` contract,
then this public Worker change; confirm the deployed health configuration;
finally enter the new encrypted secret. Verify the next real Cron and matching
GitHub run, then distinguish an eligible fresh capture from a correct no-op.

Official setup references: [GitHub workflow dispatch permissions](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
and [Cloudflare encrypted Worker secrets](https://developers.cloudflare.com/workers/configuration/secrets/).

## Earlier staging setup notes

**Status (November 17, 2026):** The separate `dames-picks-staging` Worker is deployed and its public website verified. The owner created D1 database `dames-picks-staging-db` and connected it through the Cloudflare dashboard as `DB`. The database ID is versioned in `wrangler.jsonc` and the scheduled Worker will perform a one-time, idempotent staging-schema bootstrap. Actual table creation and Cron writes must be verified on the live Worker after this configuration deploys. The existing GitHub Pages sports website and Federal Briefing remain unchanged.

## Keep both sites in one Cloudflare account — without coupling them

| Project | Repository | Cloudflare Worker | Data/automation |
| --- | --- | --- | --- |
| Federal Briefing | `damiensandoval77-lang/federal-briefing-mvp` | `federal-briefing-mvp` (existing) | Congress.gov Worker/API + twice-daily GitHub catalog sync; don't alter it |
| Dame's Picks | `damiensandoval77-lang/Sports-Bot` | `dames-picks-staging` (new, staged only) | New independent Cron heartbeat; sports collectors and D1 binding still pending |

Use the **same Cloudflare account** to create the second Worker, but **different app names, databases, credentials, cron schedules and release gates**. Billing and account-wide Worker limits are shared; usage must be monitored by application. Creating a Worker on the wrong Cloudflare account won't make it share billing with Federal Briefing.

## What's already checked in

- `wrangler.jsonc`: one staged Worker; explicit `*/15 * * * *` Cloudflare cron, no paid calls, and original website static assets.
- `src/worker.js`: `/healthz`, `/api/v1/health` and `/api/v1/status`. Missing D1 returns 503 readiness instead of a fake healthy result. Cron writes an audit heartbeat only if DB binding/migration exists.
- `scripts/build-assets.mjs`: copies the **existing one unified** NBA/NFL/Tennis website and public snapshots to a staging asset bundle; never touches old production. Staging UI displays a warning and is noindexed. Large or missing required source files fail the build rather than silently publish incomplete forecasts.
- `migrations/0001_bootstrap.sql`: seven source-health rows initially `not_connected`; persistent scheduler runs.
- `tests/worker.test.mjs`, GitHub staging CI: prove isolation, no paid requests, real D1 schema and snapshot-build completeness.

**Nothing here makes game statistics, PrizePicks lines, or models automatically refresh yet.** Phase 1 only demonstrates deployable website assets, health checks and an independent scheduled heartbeat. The backend must still be connected to permitted sports/odds sources and inference compute.

## Cloudflare dashboard connection — owner's action

1. Open [Cloudflare Workers & Pages](https://dash.cloudflare.com/?to=/:account/workers-and-pages) using the **same account** that contains `federal-briefing-mvp`.
2. Select **Create application → GitHub**, and choose `damiensandoval77-lang/Sports-Bot`.
3. Worker name: **`dames-picks-staging`** (it must match the `name` in `wrangler.jsonc`).
4. **Root directory:** `cloudflare/dames-picks`; **production branch:** `main`.
5. **Build command:** `npm run build`; **deploy command:** `npx wrangler deploy`.
6. Leave runtime secrets blank for this phase. **Do not turn on paid APIs, billing, or a public custom domain.** The Worker will get its own `workers.dev` preview URL. It is not the final domain yet.
7. Check `/healthz` returns `stage: staging` and `provider_collection_active: false`. Check `/api/v1/status` returns HTTP 503 `setup_required` until D1 is provisioned. Confirm `/dames-picks/` visually matches the approved Concept #3 and Board/Live/Tracker/Saved/Tennis still navigate.

Cloudflare's Build configuration uses **Root directory**, **Build command** and **Deploy command**. GitHub remains the repository, but Cloudflare becomes the public application host after verified cutover.

## D1 / independent automation — bound database and one-time initialization

- Database name: `dames-picks-staging-db`; binding: `DB`; Cloudflare D1 database ID: `7ccf157d-aab6-4efd-afb8-d9dfb69d8af8`. The ID is a public configuration identifier, **not a secret**.
- This database is wholly separate from Federal Briefing and is tracked in `wrangler.jsonc` so future automated Worker deployments retain the binding.
- The first successful Cloudflare scheduled Cron with D1 attached will initialize *only the first bootstrap schema* using the checked-in versioned `0001_bootstrap.sql`, if the tables or seven source rows are missing. It then writes the first `staging-heartbeat` event. Subsequent Crons skip the bootstrap and write only new heartbeats every 15 minutes.
- This bootstrap runs only from Cloudflare's **internal scheduled handler**; there is no public migration or write endpoint. On failure, `/api/v1/status` reports `database_unavailable` and Cron records no false success.
- Verify the live `/healthz` endpoint changes to `database_binding_present: true` after the GitHub-triggered deployment.
- After the scheduled trigger runs, `/api/v1/status` must respond HTTP 200 with `database: connected`, exactly seven source records (initially `not_connected`), and a real `scheduled_heartbeat`. Do **not** mistake `collectors_not_ready` for failure: no game or paid-data collectors have been activated yet.
- A Cloudflare Cron trigger may take time to propagate; no claim of autonomous operation is made until a real scheduled heartbeat is observed and its timestamp is within the expected interval.
- If the internal first-Cron bootstrap fails, use the versioned remote migration in the Cloudflare account, from this directory: `npx wrangler d1 migrations apply dames-picks-staging-db --remote`. Applying the idempotent initial migration after Cron bootstrapping is safe and records it in `d1_migrations`.
- The staged Worker supports idempotent, internal-only bootstrapping of reviewed `0001` and `0002` migrations. Subsequent schema changes must use versioned D1 migrations with explicit review.
- Keep `PAID_PROVIDER_REQUESTS=disabled`. Do not add secrets or enable API polling during schema verification.

## The Odds API market expansion (staging / read-only until owner opt-in)

**What this adds:** a catalog of documented standard NBA/NFL player-prop markets, read-only Market Explorer at `/dames-picks/market-explorer.html`, budget/market API endpoints, and a future optional Cloudflare scheduled provider collector. The Odds API provides market quotes and team scores, NOT verified individual player box scores, minutes, usage, injuries, teammate on/off, defense ratings or AI projections.

- **NBA core markets:** player points, rebounds, assists, PRA. Additional documented keys displayed in the catalog include threes, steals, blocks, turnovers, combined PR/PA/RA, free throws and more.
- **NFL core markets:** receptions, receiving yards, rushing yards, passing yards, passing touchdowns. Catalog also lists pass attempts, completions, interceptions, combined yards, longest reception and other supported markets.
- **Standard-line only:** `_alternate` markets are not requested or stored; no goblin/demon or non-default-multiplier selections. A line must have exactly one matching Over and Under entry for the same player, event, market and threshold. Market timestamps must precede tipoff. The provider may not actually list every documented market for every event.
- **No fake model forecasts:** source player identities start unverified because a market quote does not include a trustworthy canonical player/team ID. Odds cannot grade an AI pick or replace a frozen pregame forecast without a separately verified exact player+team+event mapping. Bookmaker prices are not the model's hit estimates; DFS prices are indicative and suppressed from implied-probability charts.
- **Immutable saved observations:** `migrations/0002_odds_markets.sql` creates append-only quote history, a monthly/daily credit ledger and request receipts. Worker-internal Cron tries idempotent first-time 0002 schema setup; public requests never mutate tables.
- **Read-only endpoints:** `GET /api/v1/odds/catalog` (no D1 or provider cost), `GET /api/v1/odds/board?league=NBA|NFL` (latest pregame standard D1 quotes observed within 90 minutes, or an honest empty/unavailable status), `GET /api/v1/odds/budget` (recorded credit usage and caps). Reading the site spends ZERO The Odds API credits.
- **Explicit spend gate:** `PAID_PROVIDER_REQUESTS=enabled`, `ODDS_API_COLLECTION=enabled`, a stored Cloudflare **secret** `ODDS_API_KEY`, and owner-approved positive `ODDS_API_MONTHLY_CREDIT_CAP` / `ODDS_API_DAILY_CREDIT_CAP` must ALL exist. The current default has paid requests DISABLED. An accidental API key alone does not activate polling. Never put the secret in GitHub, a public URL or an HTML file.
- **Cost control:** Only `prizepicks,underdog,fanduel,draftkings` (four exact bookmaker keys, one billed group). The API's zero-credit event-list endpoint finds upcoming games, followed by at most ONE event-level paid player-prop request per scheduled run. Core NBA requests cover four markets; core NFL requests five. Expanded markets require explicit keys in `ODDS_API_EXTRA_MARKETS_NBA` and `ODDS_API_EXTRA_MARKETS_NFL`, up to two extras each. No automatic historical market requests. Skip games with a recent attempt; exclude tipped-off games. Atomic D1 reservation prevents a call when monthly/daily budgets cannot accommodate its *maximum* cost. Actual provider header `x-requests-last` settles credit usage; absent headers conservatively charge the maximum reserve.
- **Confirm coverage before canceling the old provider:** Compare genuine standard PrizePicks/Underdog market lines for at least several full NBA game nights and NFL slates, including missing games, provider quote freshness and cost. The current collector is not replaced merely because the new API lists support.
- **External sources:** [bookmakers / DFS alternates](https://the-odds-api.com/sports-odds-data/bookmaker-apis.html), [market keys](https://the-odds-api.com/sports-odds-data/betting-markets.html), [v4 credits and events](https://the-odds-api.com/liveapi/guides/v4/).

### Safe owner activation, *only after staged coverage tests and approval*

1. Use the shared GitHub collector for both scheduled and manual collection. It verifies disabled Worker configuration through `/healthz` and stores its observations and credit claims in GitHub, independently of D1 availability.
2. Keep the working **free** The Odds API key in the repository's Actions secret `ODDS_API_KEY`. Do not send the secret in ChatGPT or commit it.
3. Use the shared collector's authorized limits: `ODDS_API_MONTHLY_CREDIT_CAP=450` and `ODDS_API_DAILY_CREDIT_CAP=12`. Both Worker collection switches remain disabled; collection uses the GitHub job and its durable credit ledger.
4. After the approved limits and disabled Worker configuration are verified, run the shared GitHub workflow. Check its provider quota receipts, preserved legacy usage, unique event claims and actual public quote freshness. Keep the old Worker collector disabled.
5. Keep heavy Python model training and inference in appropriate compute, not Cloudflare's odds collector. Keep Federal Briefing untouched.

## Existing The Odds API key — verification without credit usage

The owner entered an existing API key into **Cloudflare → `dames-picks-staging` → Settings → Variables and Secrets**, using the encrypted secret name `ODDS_API_KEY`. The secret value must **never** be committed, displayed in browser JSON, pasted into chat, or copied into GitHub Actions.

The next Cloudflare scheduled run checks this key **using `GET https://api.the-odds-api.com/v4/sports/` only**. The Odds API v4 documentation identifies that endpoint as costing **zero usage credits**, with authentication via the `x-api-key` HTTP header. An authentic zero-credit response must contain `x-requests-last: 0`. A successful response reports NBA/NFL sport availability and the quota remaining from response headers; no raw response or key is stored.

- Only Cloudflare's **private 15-minute scheduled handler** makes the request. Opening or refreshing the website makes no Odds API request.
- Verification results are written to the existing D1 `scheduler_runs` table as job `odds-api-free-key-check` (safe status, provider HTTP code, last-call credits, remaining credits and NBA/NFL active flags; never the secret).
- After success, the free probe runs at most **once every six hours**. Failed checks can retry after 30 minutes; adding a new key after a missing-key result allows an immediate next-Cron retry. A status older than eight hours is marked stale and must not count as current authentication.
- `GET /api/v1/odds/connection` reads the saved receipt and reports `key_authentication_verified` without any upstream request. The endpoint is **read-only**.
- **This verifies only credentials and a free list-of-sports endpoint.** It does not confirm access to PrizePicks, Underdog, betting lines, paid prop markets, injuries, actual player performance or AI forecasts. The existing collector remains disabled.
- The staging `wrangler.jsonc` explicitly retains `PAID_PROVIDER_REQUESTS=disabled`; `ODDS_API_COLLECTION` remains unset. Do not authorize or enable paid odds requests until we separately set a small daily/monthly allowance and verify real standard-line coverage.
- To inspect the deployed key check after a Cron: `https://dames-picks-staging.damiensandoval77.workers.dev/api/v1/odds/connection`. `awaiting_free_check` means the deployed Worker hasn't completed its first verification yet; `secret_not_configured` means the Worker cannot see a valid secret under that name; `authentication_rejected` indicates an invalid/refused credential; `authenticated` + `last_call_credits: 0` confirms a live free check.
- Cloudflare's live Cron has independently authenticated the free sports endpoint (HTTP 200, `x-requests-last: 0`) while repeated HTTP fetches reported `secret_configured: false`. The read-only endpoint now reports these two facts separately: `scheduled_cron_authentication_verified` comes from a recent D1 receipt, while `http_handler_secret_visible` reports the current request's binding. When they disagree, the status is `authenticated_by_cron_http_binding_mismatch`; this is **not** proof that paid odds collection is stable. Never ask for or expose the key to resolve that mismatch.
- The live D1 schemas, periodic heartbeats and other services are independent from this credential validation. Federal Briefing and the GitHub Pages sports production site are not changed.

## Migration phases and launch gates

1. **Staging Worker and site:** Git-connected, public test at Workers URL, real phone+desktop screenshot comparison to Concept #3, existing sports dashboard still live on GitHub Pages.
2. **D1 + Cron:** Heartbeats independently written by Cloudflare, watchdog flags stale/missing feeds; test Cron retry and permission failures.
3. **Data collectors:** Contract-test standard PrizePicks/Underdog market coverage (The Odds API test), verified ESPN/boxscores, injuries, canonical ID mapping; cache provider responses and impose account/credit limits. Importing a stale GitHub JSON snapshot must never count as a fresh observation.
4. **Model / frozen forecasts:** Keep Python training/inference on compatible compute. Cloudflare schedules/coordinates jobs and persists immutable pregame projections, market snapshots and eventual confirmed grades.
5. **Reliability gate:** Seven reconciled NBA game nights + two NFL slates with complete capture, DNP handling, postgame grades and outage recovery; monitor full source lag, model gaps, spending and live phone view.
6. **Public cutover:** Move a cleared domain to the **single** Cloudflare Dame's Picks Worker and redirect GitHub Pages only after live evidence; keep a rollback path. Leave Federal Briefing unaffected.

## Cost and operational safeguards

- No subscription, extra Cloudflare paid tier, Odds API spend or player headshot license authorized by this patch.
- Default `PAID_PROVIDER_REQUESTS=disabled` is enforced by the staging Worker.
- Separate Cloudflare Workers operate independently, but **Cloudflare account-level usage limits and billing are shared**.
- No copied player portraits are needed; when images are unavailable, use source-licensed team logos or an abbreviation badge.
- Existing Federal Briefing catalog still uses GitHub-scheduled publishing; it is **not** automatically migrated by this sports change.
- New site launch requires independent staging deployment and user-visible phone confirmation. A GitHub PR/CI success is not a deployed Worker.

## Useful docs

- Cloudflare Workers Git builds: https://developers.cloudflare.com/workers/ci-cd/builds/configuration/
- Workers limits: https://developers.cloudflare.com/workers/platform/limits/
- D1 migrations: https://developers.cloudflare.com/d1/reference/migrations/
- Cron handler: https://developers.cloudflare.com/workers/runtime-apis/handlers/scheduled/

## Isolated branch Previews

The project pins Wrangler **4.173.1**. Worker Previews require at least 4.135.0;
the former 4.68.0 pin rejected the Dashboard's `wrangler preview` command before
deployment, even after the static build succeeded.

Keep the existing build command `npm run build`. The Preview deploy command is
`npm run preview`, equivalent to `npx wrangler preview --ignore-base-config`.
The flag prevents a new Preview from importing the Dashboard Previews Base,
which was observed to contain the staging database binding. Production deploys
continue to use the existing deploy command and top-level configuration.

The committed `previews` block uses `APP_STAGE=preview`, binds no D1 or Secrets
Store resources, and disables collection, paid calls, GitHub handoff and GitHub
wakes. Its zero budgets apply only to Previews; production remains 450/month
and 12/day. Do not copy production secrets into Preview settings. Wrangler
preserves secrets already assigned to an existing Preview, so the flag is not a
secret-removal command.

The Preview serves the branch's published static site and JSON files. Its
health route identifies a static snapshot; data APIs report
`preview_api_disabled`. HTTP handlers and scheduled callbacks cannot access a
database, provider or GitHub wake even if an unsafe binding or opt-in flag is
accidentally supplied. Main's existing 15-minute wake and database configuration
remain unchanged.

Primary references:

- Requirements: https://developers.cloudflare.com/workers/previews/get-started/
- Configuration: https://developers.cloudflare.com/workers/previews/configuration/
- Isolation: https://developers.cloudflare.com/workers/previews/resources/
- Command flag: https://developers.cloudflare.com/workers/wrangler/commands/workers/#preview
- Version: https://github.com/cloudflare/workers-sdk/blob/main/packages/wrangler/package.json

## Read-only coverage and research identity gate (2026-11-18)

Bookmaker presence in a provider response does not establish accepted quote
coverage. Inspect `/api/v1/odds/diagnostics` for accepted stored observations,
bookmaker/event breakdown and freshness before considering a replacement source.
Counts of history rows are not unique current selections or full-slate coverage.
Public GET endpoints never refresh a provider or spend credits.

`src/odds-identity.js` provides a pure, fail-closed NBA PrizePicks **research
identity** adapter. It requires an explicit authoritative schedule mapping
(provider event to canonical event, exact start and both teams) and an
unambiguous authoritative roster identity valid through that event. Missing,
conflicting, stale or ambiguous evidence rejects the quote. Evidence must be
acquired by a trusted source adapter; callers must not manufacture verification
flags or roster validity intervals. Existing app output does not currently
supply that entire evidence contract.

This module is deliberately not wired into capture or publication. Even a
successful identity result has `eligible_for_frozen_capture:false`: native
standard-tier equivalence, source rights, exact supported full-game stat mapping,
fresh pretip model inference and immutable capture provenance still require
separate validation and integration. It neither creates projections nor changes
previous frozen picks, and cannot turn yesterday's quotes into fresh lines.

### NBA PrizePicks Starter-only collection (off unless explicitly configured)

The authenticated provider returned seven fresh two-sided standard points lines in the December 13
Celtics–Nets proof. It advertised 20:10Z; the scheduled start was 20:00Z.
The optional staging setting `ODDS_API_NBA_PRIZEPICKS_STARTER_ONLY=enabled` selects a
points-only NBA lane, not the general NBA/NFL collector. It requires the existing opt-in
flags, Worker-local key, independent D1, and configured caps no higher than 12/day and
450/month. The shared GitHub collector uses those same 450/month and 12/day ceilings;
the existing legacy D1 usage and GitHub reservations count toward them. Its free event-list
response must prove zero call cost and an exact 500-credit allowance with headroom.
No extra prop requests are made outside the pregame window or for a used event claim.
Match both teams uniquely within 15 minutes and stop at the earlier schedule/provider
tip; do not permit ambiguous, started, stale, or alternate quotes. Failed requests
cannot overwrite or relabel earlier quotes and cannot retry the same claimed event.
This lane never modifies Top Picks, projections, historical picks, or grades.
The already-deployed site's NBA PrizePicks lines must be checked against actual UTC
observations with the first unattended run, not only a passing test or a successful
Cron invocation. Prevent paid top-ups or plan changes; do not activate if the Worker
key's plan or operating caps cannot be verified. Do not claim full slate or market coverage.
## December 18 company audit: build budget and staging publication

The live application is the NBA/NFL GitHub Pages site at
`https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/`.
Its compact destinations are Today, Players, Slip, Live and Results. The
Cloudflare website remains an explicitly labelled staging snapshot; its
independent runtime clock does not require rebuilding that snapshot whenever
a score, forecast, or health report is published.

On December 18, the dashboard reported all 3,000 included monthly Workers Build
minutes used. The existing watch path was `*`, so routine repository data
publications also triggered complete staging builds. The following dashboard
watch paths were saved during the audit:

| Setting | Paths |
| --- | --- |
| Include | `cloudflare/dames-picks/*`, `docs/dames-picks/*`, `docs/index.html`, `docs/nfl/index.html`, `docs/assets/*` |
| Exclude | `docs/dames-picks/*.json` |

The exclusions prevent frequent public JSON snapshots inside the app folder
from rebuilding the staging bundle. Other generated data directories are not
included. An app or Worker source release still builds a complete snapshot of
the then-current public data. Verify these settings in Cloudflare after a
repository reconnect; dashboard build settings are separate from Wrangler.

The build/deploy commands, existing credentials, runtime clock, provider
permissions and 450/month and 12/day credit caps were not changed. No paid plan
was enabled. This reduces future build waste; it does not restore minutes
already consumed. The dashboard displayed the next reset as December 31,
2026, 6:59 p.m. Eastern. The staging check must remain failed while its assets
are older than the release being verified. Its separate CI job keeps that
result distinct from actual production Pages browser verification.
# Direct deployment from GitHub Actions

The `Cloudflare Dame's Picks staging readiness` workflow now has a guarded
`deploy-staging` job. It builds in GitHub Actions and uploads with the pinned
Wrangler dependency, using Cloudflare's supported external CI route. It does
not use Cloudflare Workers Builds minutes or change the plan.

The job stays disabled until repository variable `DAMES_CF_DIRECT_DEPLOY` is
`enabled`. It requires repository secret `DAMES_CF_DEPLOY_TOKEN`, restricted to
deploying the existing `dames-picks-staging` Worker in the existing account.
Creating and storing this new access requires the owner's approval. Never
commit the credential, echo it, widen it to other projects, or copy an unrelated
project's build token. Use only the existing D1 binding; this workflow performs
no migrations.

Once enabled, source changes and the daily 11:17 UTC snapshot refresh pass the
existing staging checks before deploying. A missing secret fails visibly.
Post-deployment verification compares actual UI bytes and confirms the existing
database binding, disabled Worker-side paid collection, 450/month and 12/day
caps, and independent GitHub scheduler configuration. The separate production
readiness and statistical validation gates remain unchanged.

Reference: https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/
