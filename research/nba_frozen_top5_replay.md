# NBA pre-slate Top 5 archive replay

Run from a full-history checkout (or point to one with `--form-git-repo`):

```sh
python scripts/audit_nba_frozen_top5.py > /tmp/nba-top5-replay.json
python -m unittest discover -s scripts -p 'test_audit_nba_*.py'
```

Research only. This is a reconstruction, not a screenshot or a record of which
five cards were actually published live. It uses exact timestamp-verified
native standard lines, the original uncalibrated model direction and
probability, and exact ordered fixture evidence from the league season
schedule (both teams and scheduled kickoff). The earliest frozen threshold
for each game/player/market is fixed before ranking; later threshold changes
are never used to repair it. The scheduled first league game, not merely
the first game with available odds, is the cutoff for a pre-slate deck.

The simple form control uses eight pinned timestamped Git publications of
the project's independent CSV-based `current_form.json` input. The Git
publication and file generation must both precede the original quote
timestamp; the snapshot must contain only earlier Eastern game dates.
An exact player ID and team must supply a non-conflicting L5 average.
It ranks original sides by the signed L5 distance from the exact line,
divided by max(1, line) so raw point totals do not swamp other markets.
It does not assert that the CSV data were independently official or
that the snapshot had completed a Pages deployment. It uses no grades,
today's overwritten form file, quotes from other books, or mined weights.
Missing historic Git objects are listed and the control becomes empty
rather than substitute another source. All input hashes and selected
picks' line/capture/settlement receipts appear in the JSON.

## Strict first-tip results

November 9–15, 2026 Eastern; **seven slates, 35 slots, 30 actual cards**
per arm. The November 15 slate opened at 18:00 UTC but every archived
freeze for that date arrived at 21:56 UTC. All five slots were left empty.
Across all seven days, the strict pool represented 38 of 51 scheduled
fixtures and contained 1,396 earliest-per-market candidates; all 1,396
matched the pinned prequote L5 control universe. The full strict pool
graded 674W/631L (51.65%), with 11 pushes and 80 voids. Keeping only
the highest-confidence card per player and slate without a Top 5 limit
cut that universe to 477 candidates, 246W/201L (**55.03%**), 4 pushes
and 26 voids. The +3.39 pp corresponds to just 34.25% of the original
decisions retained; it is not an equal-coverage improvement.

| Arm | Wins | Losses | Void | Empty | Hit rate on W/L |
|---|---:|---:|---:|---:|---:|
| Original confidence | 14 | 11 | 5 | 5 | 56.00% |
| Original confidence, at most one card per player per slate | 18 | 8 | 4 | 5 | 69.23% |
| Original confidence on exact form subset | 14 | 11 | 5 | 5 | 56.00% |
| Simple L5 rank on same form subset | 15 | 15 | 0 | 5 | 50.00% |

When using a common 35-slot denominator, the same arms produced 14, 18,
14 and 15 wins respectively. The one-card constraint increased wins on
three of the six populated slates and tied on three. That is a candidate
for a future shadow test, not validation or a production change. The L5
ranker's lower nominal hit rate versus the incumbent came with one more
win and fewer voids; the counts matter.

The separate rolling pre-own-tip diagnostic allows cards arriving after
another game tipped, so its 21/31 Top 5 (67.74%, four voids) and overall
844/1,611 (52.39%, 17 pushes and 96 voids) **are not proper pre-slate
results**. This replay does not recreate today's separate 90-minute
provider freshness or verified-confidence availability gates.
