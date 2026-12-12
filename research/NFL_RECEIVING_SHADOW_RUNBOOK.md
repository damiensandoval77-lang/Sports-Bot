# Before-kickoff NFL receiving shadow capture

This is not a production model or a fresh-lines feed. It records private challenger predictions before kickoff on already-frozen standard archive thresholds. The current public active-games artifact only contains underway games; this runner instead reads the current append-only, Git-tracked compressed `frozen_pick_history_2026.csv.gz` together with the schedule from the same Git commit. It never requests odds, never rewrites old picks, and does not deploy rankings, grades or forecasts.

## Local use

Run in a Dot workspace owner-only folder outside any Git checkout. An independent existing source collector may put its four already saved team/player archives in an owner-only inbox. No credentials belong in the receipt. No default polling is installed.

    python research/nfl_receiving_prospective_shadow.py --repo /path/to/Sports-Bot preflight
    python research/nfl_receiving_prospective_shadow.py --repo /path/to/Sports-Bot seal --source-dir /private/inbox --private-dir /private/receipts
    python research/nfl_receiving_prospective_shadow.py --repo /path/to/Sports-Bot capture --receipt-dir /private/receipts/<new-receipt>

The required source files are `players.csv`, `snap_counts_2026.csv`, `stats_player_week_2026.csv`, and `stats_team_week_2026.csv`. Prefer publisher artifacts whose provenance has already been independently checked. A receipt records when these local bytes were sealed, not the publisher's separate first-publication timestamp. It pins six complete byte sequences and the data commit; model bundle SHA independently identifies the code that actually ran.

The two-hour seal validity, 48-hour schedule freshness horizon, 36-hour forward slate, and five-minute kickoff safety budget keep this capture prospective; an older original quote is labeled as an archived threshold, not fresh/current odds. Only scheduled games with exact 2026 game/player/team/opponent/market and frozen prior quote pass. Bad hashes, changed or future timestamps, duplicate conflicting quote receipts, malformed data, and unsafe output paths block. Absence of lines or matching features writes no forecast file. Missing player data is not filled with zeros. Private output is a one-time owner-only record, not an Action artifact. Public CI validates the code and can run a manual redacted preflight only; it has no schedule/secrets, upload, or default production activation.

## Actual verification

Executed read-only preflight and successful protected seal/capture on Dec. 12 at about 17:02 UTC. Exact stored thresholds available: 178 across 13 upcoming games; private shadow kept 165 (114 receiving yards, 36 receptions and 15 targets). Thirteen were withheld because opportunity history was incomplete or insufficient. Original quote ages were about 88–109 hours at capture, so none are represented as fresh/current prices. Verified row uniqueness, all six locked arms, 1,500 draws per arm with More/Less/Push total preserved, exact checksum after a protected copy, and the earliest selected kickoff was Dec. 13 at 18:00 UTC. No games were final yet; this is capture readiness, not measured accuracy or improved hit rate. Eight new gate tests and six chain tests passed in the local check.

After final, use verified exact event/player/team/market actuals and each saved original line, score pushes, voids and pending separately, and compare each arm against the frozen original side/forecast for identical rows. A later line/projection is never a substitute. The first slate cannot qualify for model promotion.
