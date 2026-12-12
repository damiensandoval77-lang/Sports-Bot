# Frozen standard-line calibration

From the repository root:

```sh
python scripts/audit_frozen_standard_cluster_calibration.py > /tmp/frozen-standard-calibration.json
python -m unittest discover -s tests -p test_frozen_standard_cluster_calibration.py
```

This offline diagnostic reads the NBA standard ledger and immutable NBA matchup-shadow archive, plus the NFL graded and pending ledgers and official schedule snapshot. It never fetches lines, updates grades, fits a model or changes a published pick. Input hashes make each report reproducible. Read columns by sport, market and version; never sum counts across models covering the same pick.

The report separately counts wins, losses, pushes, verified voids and unresolved rows. The settled hit rate is wins / (wins + losses), including settlements lacking a usable probability. Brier and reliability use only an evidenced, pregame **unconditional selected-side win probability**; a push has win indicator zero in those metrics, but is neither a loss nor a hit-rate decision. Confidence scores, scores conditioned on not pushing, missing probabilities, alternate lines and no-line projection errors are not substituted. Each probability bin shows eligible rows, games, dates, its share of evaluated probabilities and of all resolved non-void rows, and the weighted predicted and observed rates.

Date/game-weighted means give dates equal weight and then games within each date equal weight. An exploratory percentile interval resamples whole Eastern dates only when at least seven dates are present; it is not a precision claim for correlated players across dates. Small samples, thin probability coverage and empty comparison cohorts are not evidence of promotion readiness.

Version comparison uses only the intersection of identical event, player, market, line and selected side with the same verified actual. Later refreshes of a version do not replace its earliest frozen probability. The chronological walk-forward slices keep an Eastern date together as a test fold and report the number of preceding paired dates. The harness compares fixed archived forecasts; it does not retrain, tune thresholds or infer a model version's training cutoff from fold ordering. Unknown method/version or non-overlapping versions receive no comparative score. The second-minus-first Brier difference is descriptive, not a promotion decision.

Additional immutable archives can be specified by repeating `--nba-ledger` or `--nfl-ledger`; specifying these paths replaces that sport's default ledger paths. Set `--nba-shadow ''` to omit the shadow. A new probability producer needs its semantics and pregame provenance explicitly verified before adding an adapter.
