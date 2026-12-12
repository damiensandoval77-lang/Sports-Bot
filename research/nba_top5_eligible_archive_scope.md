# NBA Top 5 eligible archive scope

Run from a checkout containing the pinned public archive commit:

```sh
python scripts/audit_nba_top5_source_scope.py > /tmp/nba-top5-scope.json
python -m unittest discover -s scripts -p 'test_audit_nba_*.py'
```

The audit pins the inspected main revision `e88b398ed0ab2b280d8b78a94beaa843e66db6c8`
and reports input SHA-256 hashes. It reuses the exact standard lines and
first-league-tip cut from the Top 5 audit. Each alternative ranks only the
same earliest exact frozen original sides it can prove were received before
first tip. Results stay separate by version, and the matched original
controls use the same slate coverage and same number of selected cards.
Pending, pushes, voids and unused slots are separate. This is an audit and
cannot update predictions, grades, live rankings or confidence.

## What was eligible

The original source still has 2,338 archive rows and 1,396 eligible strict
earliest-market candidates over 7 dates (6 populated). Neither compatible
alternative adds an independent date.

| Version | Raw receipts | Matched strict candidates | Populated matched dates | Original Top 5 | Original one per player | Version Top 5 | Version one per player |
|---|---:|---:|---:|---:|---:|---:|---:|
| Position/opponent research | 30,355 | 1,035 | 4 | 11/17 | 12/18 | 9/19 | 11/18 |
| Pooled-logit confidence correction | 225 | 136 | 1 | 2/5 | 2/5 | 1/5 | 1/5 |

All position/opponent arms selected 20 cards; the different decision counts
reflect 3, 2, 1 and 2 voids. Of 30,355 raw position/opponent receipts,
4,836 reached archive at/after slate start, 8,432 did not pair with the
original earliest frozen threshold, and 16,052 repeated a compatible
model and line already observed. Highest-confidence one per player
without a Top 5 cap: original matched 176/319 (340 cards), shadow 164/315
(340 cards), versus the full shared 488/968 (1,035 cards).

The pooled correction accepts only receipts whose original source and
specification hashes, exact quote timestamp and model output all match.
31 were after first league tip and 58 did not match the first eligible
frozen line. All 136 matches were November 14. The uncapped original
matched one-player arm had 25/44 wins versus 26/44 for the correction
(both 51 cards); the full shared pool hit 58/116. One day cannot validate it.

## Why other data stayed separate

The report inventories 12 other NBA artifacts and row counts. In particular,
the 2,624 standard quote/AI records and 1,696 frozen baseline line records
cannot supply versioned unconditional confidence; projection-gap research
is a different control. Model-only forecasts have no native price, and
mixed-book, settlement-only and isolated depth/role data cannot stand in
for native standard-line confidence.

NFL inventory found 2,436 standard rows in the graded file, including
2,280 with a verified probability and final. Of these 1,232 were before
the first kickoff that Eastern date, split over 208 date/model/artifact/
attestation partitions. There were also 479 standard pending. Ranking
from the grade-dependent probability checker would condition candidate
selection on final/pending and exclude verified inactive voids; this
program explicitly withholds NFL ranks. A future NFL run needs independent
verification of the pregame forecast payload for all statuses and
separate exact assignment of final outcomes.
