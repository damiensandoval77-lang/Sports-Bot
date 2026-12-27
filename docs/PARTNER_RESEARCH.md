# Private partner research — CourtAI, BestBook, SportsKing

The existing Dame's Picks five-view app remains unchanged in navigation. Today, Players and Live each have a visible three-source intelligence strip with one expandable research drawer. Today has a day-scoped exact game selector; Live has an exact live-game selector or the already selected fixture. All sources remain in the same five navigation destinations. Source and player filters, stale-data handling, and a collapsed Manage sources area replace separate provider dashboards. Imported observations remain in browser RAM; no localStorage, network upload, public data file, automatic pick, or score/grade override.

## Access and data rights

- CourtAI: https://www.courtai.app/ — use its official authorized personal connector/export path. Do not guess an MCP endpoint or scrape the site. The free beta does not itself grant redistribution rights.
- BestBook: https://bestbook.app/api/docs — documented v2 API, existing subscription only. Terms: https://bestbook.app/terms. No scraping, account creation, new subscription, key disclosure, or redistribution. The private collector makes at most two GETs on demand, only after explicit confirmation of an existing license.
- SportsKing: https://thesportsking.win/mcp/connect#chatgpt — server https://thesportsking.win/mcp, OAuth with Discord. Personal-only rules https://thesportsking.win/mcp/rules allow a private dashboard/model but prohibit bulk/continuous queries, sharing data or an app for others without written permission. Use an authorized small personal MCP response only. No scheduled requests, auto-renewal or public data publication. Free through December 31, 2026 per the connection page; recheck entitlement afterward.

Provider data and credentials do not belong in the public repository. The private folder partner-research-local/ is gitignored. The app includes no third-party tokens or public partner feed. Never load personal data on a shared/public device. A local import is not a verified live connection.

## Normalized import

One source per file, source courtai, bestbook, or sportsking. Top-level schema DAMES_PARTNER_RESEARCH_V1, authorized_local_use true (confirm actual permission), records array. Limit SportsKing to 20 on-demand observations, other sources to 100. Every row: league NBA/NFL, game_id (exact existing Dame's fixture id), player_id (exact canonical ID), player, team, away, home (canonical codes), start and observed_at (offset-aware ISO times). Optional official_game_id is the independently mapped NBA official final game ID used only for local evaluation. Do not guess any mapping.

CourtAI: NBA only, context object with projected_minutes, minutes_low, minutes_high, usage_percent, defense_rank, note (short injury/rotation/on-off/shot-profile context), and optional projections keyed by canonical stat. Record only actually supplied values.
SportsKing: stat, period "full", line, scenario "baseline" or "what_if", source_reference, optional projection, over_probability (0–1 for this exact line), draws, note. Conditional simulations are never pooled with baseline predictions.
BestBook: stat, period "full", line, provider_line_id, provider_event_id, provider_player_id, prices [{book, side:"yes"/"no", prob, fee?, size?}]. Use exact full-game lines; no quarter or alternate period substitutions. Same-book paired half-point sportsbook odds may be normalized for diagnostic no-vig comparisons. Exchange fees/liquidity are not sportsbook vig.

## Local collection and evaluation

Run with Node 22 from the repository. Existing licensed BestBook key in process environment BESTBOOK_KEY, never command-line or browser:
  node scripts/partner-research-local.cjs bestbook MAPPING.json dk,fd,mgm --confirm-existing-license
Mapping JSON: league, game_id, away, home, provider_away, provider_home, start, markets (1–20 rows): player_id, player, team, provider_player_id, provider_player_name, provider_team, stat, line, optional official_game_id. Exact start and team identity required; mismatch fails rather than silently attaching a quote. No retry, subscription or scheduler. Private compact observation file printed; load it through Manage sources. Pregame collection also freezes the observation.
  node scripts/partner-research-local.cjs freeze AUTHORIZED.json
  node scripts/partner-research-local.cjs evaluate

Freeze is local-only, requires receipt before kickoff, includes SHA-256 integrity receipt, and never rewrites historical model or grades. Evaluation reads existing NBA official CDN-final forecast ledger and NFL graded standard lines/schedule; exact identity and pre-observation baseline only. Reports paired MAE (projections) and half-point Brier (probabilities, with >=3 same-line two-sided books for BestBook). NBA probability baseline is not available from this ledger, so it is not invented. Local timestamps and imported claims are not independent attestation. Minimum 200 paired observations/20 games is diagnostic, not a promotion rule. Real prospective evaluation and game-level holdout calibration are required before any weight changes. The evaluator never promotes a source or overwrites model output.
 
## MCP handoff

Connect the official SportsKing custom MCP on desktop with OAuth and Discord; the user must complete consent. CourtAI's official authenticated connector should be configured through its own site. Request a small authorized personal response for the selected player/game only, then map the output to the normalized schema with the existing verified Dame's Picks identifiers. Do not ask the agent to manufacture missing IDs, data, observations or source timestamps. Neither a connector installed in ChatGPT nor a local import automatically authorizes a deployed server to fetch, republish, or schedule source queries.

Run tests: node --test tests/test_partner_research.cjs tests/test_partner_research_local.cjs. No credentials required for fixtures. Browser/production and live API access need separate verification.

Manage sources includes Copy CourtAI request and Copy SportsKing request for one exact selected player and at most four full-game lines. These buttons prepare the request, not execute the connector. Use authorized outputs and actual source timestamps only.

Visible intelligence release: the three sources are reachable immediately from the homepage. Source buttons open the shared research drawer and expose the existing private import and connector requests. Closed drawers do not scan fixtures or make requests. Browser CI checks visible touch targets, source actions, expanded content and no horizontal overflow at both desktop and phone sizes.

### Readability pass
The homepage presents a single compact Research row with all three names and honest connection status. Opening it reveals the individual controls. The same disclosure is used on Players and Live. The verified player identity precedes saved markets; duplicated identity and navigation are reduced only for an exact selected player. The Today card typography, Slip secondary text, native Live rows, and Results mobile reading order are simplified. The advanced classic tracker retains its independent release/pinned files. No odds, probabilities, ledger rows, or provider access rules change. Hosted browser tests assert the compact row, actual interaction, 44px targets and no horizontal overflow across all destinations.
