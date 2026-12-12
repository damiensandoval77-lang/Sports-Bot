# NBA rotation veto diagnostic (research, not production)

This is a separate experiment stacked on the immutable joint-opportunity ablation
in #553. It does not revise the original #547/#553 forecasts, their history,
or any published picks/grades. It uses conditional-on-playing minutes scenarios
only. A missing quote, ambiguous athlete, stale quote, mismatched opposing team,
or unmatched scenario is not considered stable evidence.

The comparison holds the displayed backup forecast and exact standard line
fixed. It adds each of the six available frozen scenario deviations from the
confirmed-context typical projection (three minutes lanes, with a second
questionable/doubtful-teammate scenario only when supported). For PRA, each
scenario deviation comes from its coherent PTS+REB+AST sum, but the archived
standalone baseline PRA remains the center. The main rule preserves the baseline
side or vetoes it; it never swaps sides. Existing 0.25 thin decisions remain
Pass, and rounding-boundary uncertainty is treated conservatively. These are
plausible scenario lanes, not calibrated prediction intervals, guarantees, or
inferences about injury-related causation. The original #553 alternative
scenario jointly toggles qualified uncertain teammates; intermediate teammate
combinations, unsupported statuses and undocumented minutes restrictions are
not inferred.

## December 12 pre-tip result

25 of 31 exactly joined backup sample rows had a baseline direction. The
rotation-only rule vetoed 12 of those (4 PTS, 2 REB, 0 AST, 6 PRA), keeping 13.
Six were already Pass, and 1 of the original 32 sample rows lacked a matching
scenario. These are deliberately limited representative backup comparisons,
not the full board and not an official selection or hit-rate sample. At lock
there were zero verifiable final outcomes (25 pending/not played among
directional comparisons); the settlement CLI correctly reported null hit rates.

Nine displayed backup forecasts differ from #553's original forecast. We
therefore keep the anchored result as the primary rotation-only diagnostic.
On the strict 22-row identical-baseline subset, 4 were already Pass, 8 were
newly vetoed, and 10 retained (in both forms). Applying raw #553 projections
instead, without holding the center fixed, would remove 15 of 25 directional
rows; that version mixes opportunity/model revisions with rotation and is
secondary only. Keep the coverage cost visible on all subsequent reports.

## Reproduction and follow-up

The read-only comparison used the exact committed input hashes shown in
the snapshot. The identity crosswalk is the canonical `docs/ai_projection_fallback.json`
at `24321b05c3053c5150f691b36c3bdad136abcbca` (name normalization only for case,
accents and punctuation; unique player ID, team, complete matchup, start time),
and the published backup sample source is Git blob
`8d81f3f835616e97bde2c18f07b6d10cbbf3cd4c`. No provider calls.

```sh
python -m iphone_bot.nba_rotation_veto freeze SCENARIOS.json BACKUP.json CROSSWALK.json NEW_FREEZE.json
python -m iphone_bot.nba_rotation_veto settle research/nba_rotation_veto_2026-12-12_pretip.json \
  research/nba_joint_ablations_2026-12-12_pretip.json \
  INPUT_DIR/full_schedule.json INPUT_DIR/full_cache.json INPUT_DIR/full_actual.json
```

Report exact W/L/push/pending across unchanged, retained, and vetoed cohorts.
This diagnostic cannot support promotion. A subsequent promotion study must
lock a complete eligible standard-line capture, control for the same unchanged
center, and compare later predeclared holds by market with game/date
clustering and coverage, not overwrite tonight's snapshot or reuse it for tuning.
