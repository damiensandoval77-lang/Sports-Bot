# NBA role-conditioned joint error distribution (shadow research only)

The existing joint simulator draws correlated PTS/REB/AST residual triplets
from one untagged 2024–25 validation pool. This draft tests a separate role
mixture without touching that simulator or the production site. It does not
guess role labels for the old residual pack; the benchmark uses its own
unchanged center in both arms: 65% last-three plus 35% last-eight average,
using only strictly earlier games on the current team. New teams and
ambiguous chronology reset history. Three prior games are required.

Reference roles are classified using those earlier games only: fewer than
eight prior appearances or a seven-minute shift in average minutes
(last three versus the preceding five) is new/shifted; a last-eight
minutes interquartile range of eight or more is volatile; at least 28
average minutes plus 7/8 confirmed starter flags is stable starter.
Without the starter flags, high minutes are labeled as such, **not** as a
confirmed starter. Role-specific weights need at least 250 complete joint
residuals from 50 distinct games, shrink by `n/(n+400)`, and cap at 65%.
Unsupported roles get the pooled distribution. Each simulated outcome
uses one complete PTS/REB/AST error triplet, sums those simulated counts
for PRA, and counts exact pushes separately on integer lines.
No role tag is read from the game being predicted.

## Real historical results

Pinned earlier 2024–25 reference: 24,222 player-games. Later, previously
inspected 2025–26 diagnostic: 24,696 player-games. Continuous Ranked
Probability Score (CRPS; smaller is better) tests the full outcome
distribution. Date-cluster uncertainty is paired on the same rows.

| Stat | Pooled CRPS | Role CRPS | Paired 95% delta |
|---|---:|---:|---:|
| Points | 3.396890 | 3.388992 | −0.010086 to −0.005767 |
| Rebounds | 1.407273 | 1.406988 | −0.000849 to +0.000301 |
| Assists | 0.991566 | 0.988963 | −0.003392 to −0.001878 |
| PRA | 4.433000 | 4.427012 | −0.008254 to −0.003719 |

The stable high-minutes group improved across markets (5,731 evaluations),
but the new/shifted group (6,098) worsened in every market. The volatile
group improved only on rebounds and PRA. These subgroup results are useful
for prioritizing a **future** independent test; no market is promoted.
Neither cached historical file records confirmed starter flags, so this
run did not evaluate a verified starter-specific pool. The near-center
Brier check uses mathematical half-integer thresholds only, never an
offered line, and has no official hit-rate meaning.

## Authentic frozen standard archive and repetition

All 2,338 existing rows marked verified two-sided standard were inspected.
None saved original pretip role attestation tied to a matching, role-tagged
residual reference for the exact same projection model. There was no
authentic line replay or claimed improvement in picks. Do not retrofit
starter labels or transplant these simple-center residuals to the existing
simulator. A later shadow capture must first store role data provenance
and timestamps, support counts, exact standard quote and identity,
frozen component projections and corresponding earlier point-model ID.
Then compare paired Brier (with pushes), distribution error, and coverage
on later slates, leaving all official grades and live picks unchanged.

```sh
python -m iphone_bot.nba_role_joint_error PINNED_PARQUET_DIRECTORY \
  --exact-archive docs/lagged_matchup_all_market_ledger.json
python -m unittest iphone_bot.tests.test_nba_role_joint_error
```

The pinned two files are identified by SHA-256 in the code and in the
diagnostic report. No downloads, provider requests, production changes,
or automatic promotion occur in the script.
