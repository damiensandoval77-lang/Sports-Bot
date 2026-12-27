# Forecast research completion — 2026-12-26

Research only. No production forecasts, picks, live schedules, deployment, or paid data feeds changed. Main has not been merged.

## Reproduced results
- Historical NBA: prior archive replay reports paired MAE/RMSE and joint PRA intervals; minutes-based production-rate estimates improved the simple prior-game average, not yet established against the live production model.
- Full NFL calibration: 39,040 input records, 4,565 reconciled Standard outcomes, 2,696 exact independently timestamped final-stat receipt matches. Strict chronological experiment evaluated 1,326 outcomes. Raw Brier 0.2613472, hierarchical 0.2503384, flat 0.25. Receiving-yard logistic preliminary pass (362 observations/36 games), not promotion. No full promotion gate passed.
- NFL PFR snaps: official free release downloaded during isolated CI; 21,288 raw rows, 5,772 eligible skill-position observations, 2,965 paired forecasts across 149 games and 11 test weeks. Weighted 3/5/10-game workload MAE 8.34253 vs 8.55427 baseline, week-clustered 95% paired MAE difference interval [-0.31543,-0.09025]. Snap-share MAE 0.10944 vs 0.11253. Binary positive-snap participation Brier worsened, so no participation-probability promotion. Archive lacks historical original availability receipts.
- NBA independent prospective snapshot: 1,120 pregame forecasts, 13 games, 280 per market; 252 supported injury-adjustment observations; 280 paired PRA interval forecasts. Source observation 2026-12-27T01:19:27Z; verified immutable snapshot commit 802d6a0e1010f11d7646547e8f9414423866f82d at 2026-12-27T01:23:25Z precedes earliest start 2026-12-27T03:30:00Z. The published baseline is a no-line research model generated earlier; same-information live production comparison is not claimed. Await actual verified final outcomes; no postgame rewrite.

## Test evidence
GitHub Actions run 52037913611, job 160899601380, head 9186071759786b17de3170fc8f69af23148e3f8b: SUCCESS. 54 synthetic self-tests passed across five modules (19+7+9+10+9). The separate real NFL snap replay succeeded. Synthetic tests validate behavior and cannot establish forecast accuracy by themselves.

## Remaining scientific/data gates
- Independently observed prospective outcomes must arrive; first NBA freeze is a real independent cohort but not yet scored. Use PROSPECTIVE.md to grade immutable snapshot against a later verified final source.
- Authorized full-player route-count data is still unavailable; nflverse current-season participation is postseason-only and must not be confused with full receiver route counts. No routes inferred from snap/target counts, no HeatRadar scraping.
- Historical lineup records cannot establish complete active team rotations. Injury arm uses official OUT and explicit historical played/DNP matches; only supported cases evaluated.
- All new model arms remain research-only. For promotion require the predeclared sample sizes, paired loss improvement and uncertainty checks, timestamped original feature/settlement provenance, and a truly independent prospective comparison against the actual production model. No automatic approval.

## Evidence
- [CI run](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/52037913611)
- `initial_report.json`, `archive_replay_report.json`, `nfl_recalibration_report.json`, `snap_replay_report.json`
- `nba_shadow_20261226T201927_ET.json` and `PROSPECTIVE.md`
