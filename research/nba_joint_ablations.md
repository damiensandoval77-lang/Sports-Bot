# Keep what works: frozen common-row NBA ablation

Future research freezes save the original unchanged baseline, minutes-only (supported injury context), opportunity-only, and both changes together. Two diagnostic controls separate recomposed PRA from the original PRA forecast and separate traditional recent workload from the added opportunity features. The older joint freeze did not save all of the independent component forecasts. No missing historical arm is reconstructed, and the original forecast artifact is unchanged.

December 12 first new cohort: 147 players across eight games, frozen at 10:38:03 a.m. ET, before tip. All 147 player-event keys and each original full-candidate value match #547 exactly; **never count these as independent additional games**. The standalone minutes shift changes 19 players’ expected values in this cohort. Independent opportunity arms cover all 147, with no new lines, calibrated probabilities, or model promotion. The forecast-only settle command reports zero verified played pairs before the games; do not claim improvement from that.

Use only the frozen arm estimates and verified same-event PTS/REB/AST/PRA outcomes. All markets and arms use the same fully verified player-event set. Report MAE, paired error deltas vs the original archived projection, comparison against the PRA recomposition and workload controls, and matched/missing counts. The recomposed PRA control avoids claiming a feature improved PRA solely by changing how component projections are added. Treat later direction/hit-rate testing as separate and require authentic frozen standard lines; this artifact has none.

`python -m iphone_bot.nba_joint_opportunity INPUT_DIR --settle-ablations research/nba_joint_ablations_2026-12-12_pretip.json`

Future pretip capture uses `--freeze-ablations` with the usual timestamped sources and writes a **new** artifact. For the original #547 cohort use `--settle`; that compares the original and full candidate only. Never select a winner or alter a previous freeze based on observed outcomes.
