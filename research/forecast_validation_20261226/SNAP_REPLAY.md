# Snap participation replay

Uses the same free nflverse PFR snap-count source already configured in Nfl-Bot. Exact game and PFR player ID, reciprocal team identity, verified final schedule, 2026 REG, QB/RB/WR/TE, and prior completed calendar weeks. No names-only joins, missing-to-zero filling or derived routes.

`node research/forecast_validation_20261226/snap_replay.cjs --selftest`

`node research/forecast_validation_20261226/snap_replay.cjs /path/to/authorized/snap_counts.csv docs/nfl/data/schedule_2026.json > /tmp/snap_replay_report.json`

The branch-specific read-only CI uses the public official release, not HeatRadar or any paid provider. It logs aggregate metrics only, keeps downloaded source bytes in temporary runner storage, uses no credentials for publishing, and cannot change production. Source hash and observation time accompany the report. Historical archive revisions are not pregame availability receipts: promotion still requires independent prospective evidence.

Route participation remains unavailable until an authorized explicit full-player route-count source is obtained. nflverse FTN participation from 2023 onward is released after the postseason and does not establish every receiver's route count. Do not scrape HeatRadar or infer actual routes from offensive snaps/targets.
