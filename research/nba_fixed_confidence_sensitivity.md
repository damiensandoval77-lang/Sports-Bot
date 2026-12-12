# Fixed NBA confidence shrink sensitivity

```sh
python scripts/audit_nba_fixed_confidence.py > /tmp/nba-fixed-confidence.json
python -m unittest discover -s scripts -p 'test_audit_nba_*.py'
```

The script takes only the original exact pregame two-sided standard NBA
archive. It uses November 9–12 Eastern as separate context and scores
November 13–15 only. Nothing is fitted using either period: the original
ledger does not identify when final evidence became available, so a learned
point-in-time recalibrator is not supported. The later archive dates have
appeared in prior analyses; this is not a new independent replication.

Keep the original side and push mass. Benchmark the unchanged probability,
three fixed retentions of the original distance from neutral (25%, 50%,
75%), and the neutral control `(1 - P(push)) / 2`. The model, line, side,
and grades never change. Date then game clusters get equal weight. Brier
compares the exact same 1,130 resolved rows (1,114 W/L, 16 pushes; 98 voids
out of the denominator). A push is a non-win for unconditional Brier, not
a hit-rate loss. Hit rates are separate and give retained/eligible counts.

## Results

| Market | Resolved | Original Brier | Neutral | 25% retention | 50% retention | 75% retention |
|---|---:|---:|---:|---:|---:|---:|
| All | 1130 | .261758 | .249475 | .249819 | .251981 | .255960 |
| AST | 122 | .247826 | .253795 | .248738 | .246057 | .245753 |
| PTS | 393 | .265890 | .249324 | .251094 | .254445 | .259377 |
| REB | 203 | .282885 | .248031 | .253702 | .261401 | .271129 |
| PRA | 412 | .256332 | .249520 | .248589 | .249414 | .251995 |

Lower Brier is better. All shrinkage settings improved overall probability
error over the raw numbers, **but none beat the neutral control overall**.
Assists showed a relatively better result with light shrinkage. PRA showed
a small advantage over neutral with hard shrinkage. Integer-line assists
(only 25 resolutions) favored the original over all three shrink settings.
Three dates cannot establish that any treatment generalizes.

With a fixed 60% floor, the raw confidence kept 38.5% of original
candidates and hit 217/426 = 50.94%. The 75% retention arm kept 25.9% and
hit 140/284 = 49.30%. The changed sample is not an equal-coverage accuracy
win; it demonstrates why more Pass can also lose useful picks. The 25%
arm retained zero rows at that floor, despite improving Brier. No
production threshold, probability display, or ranking change is justified.
