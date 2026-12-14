# Chronological NBA and NFL PASS thresholds by stat

**Decision: zero of 18 markets cleared the historical validation gate. Leave the current thresholds and original frozen records alone; nothing in this draft is deployed.** This is a replay of a display/abstention policy, not a change to point projections, a calibrated win chance, or manufactured improvement from dropping selections.

Inputs pinned to [Sports-Bot d1d0fbf43](https://github.com/damiensandoval77-lang/Sports-Bot/tree/d1d0fbf43330145a48eba28b473b996f16de51ce/docs). NBA uses the independently settled published all-market frozen standard ledger (final actuals from NBA CDN), one exact game/start/team/player/stat record after ordering by capture and quote observation. The analysis discards 614 earlier or repeated NBA snapshots, not 614 independent graded decisions. NFL uses the exact frozen closing standard tier with published final scores, final actuals and separately published pending rows. Alternate tiers, DNP/voids, pushes and pending records never enter a win denominator. They stay in coverage counts and unchanged in the underlying archive.

## Frozen procedure

- Compare a predeclared grid 0.5, 1.0, 1.5, 2.0 times the normalization floor `max(0.25 stat units, 4% of absolute line)`. If the absolute gap is at or below the threshold, pass without changing either original direction or grade. Baseline is no additional screen; the tests assess whether learning a threshold adds value, not whether a UI near-tie label is already in use.
- NBA candidates use Nov 9–12 ET and test Nov 13–15. NFL candidates use Weeks 9–11 and test Weeks 12–14. All training tips must be strictly more than eight hours before the first original test capture across the whole sport. This conservative proxy removes training games that could still be unresolved, but is not an authenticated grade-publication timestamp. It removed 197 older NBA rows and 633 older NFL rows. No results, features or selectivity from the holdout determine a threshold.
- Pick the best observed training delta only if it is at least one percentage point and keeps at least 70% of decisions, passing at least 10 settled decisions. Minimum 60 decisions and seven game clusters in each split; validate the unchanged choice against the same coverage and improvement rules and a positive lower paired game-cluster interval bound adjusted for the family of 18 markets. A pass would only qualify for a prospective shadow, never immediate model promotion.

| Market selected by training | Threshold | Training all → retained | Holdout all → retained | Holdout passed | Holdout retention | Paired delta and 95% CI |
|---|---:|---:|---:|---:|---:|---:|
| NBA assists | 0.5× | 40/78 → 36/67 | 48/97 → 42/77 | 6/20 | 79.38% | +5.06 pp (−0.04 to +11.44) |
| NBA points | 1× | 112/239 → 84/175 | 121/251 → 81/176 | 40/75 | 70.12% | −2.18 pp (−5.53 to +1.25) |
| NFL receiving targets | 0.5× | 84/148 → 70/120 | 64/135 → 57/116 | 7/19 | 85.93% | +1.73 pp (−2.05 to +4.77) |

The family-adjusted lower bounds are −2.23, −7.15, and −4.64 percentage points respectively. NBA rebounds/PRA and adequately populated non-selected NFL markets had no qualifying training threshold. NFL quarterback markets and several special markets are underpowered; **NFL fantasy score has zero holdout decisions**, not zero picks, so no conclusion there. An apparent increase among survivors is an abstention tradeoff rather than evidence of improving underlying forecasts.

| Untouched cohort | Frozen finals | W–L | Pushes | Verified exclusions | Pending | Games |
|---|---:|---:|---:|---:|---:|---:|
| NBA test | 821 | 370–371 (49.93%) | 15 | 65 | 0 | 20 |
| NFL test | 1,162 | 452–414 (52.19%) | 27 | 0 | 269 | 21 |

Only three NBA test slates and an incomplete Week 14; props within a game are correlated, and missing NFL outcomes are concentrated in fantasy. We reported game clusters, not independent prop confidence. For any later candidate, choose policy before a new timestamped slate, then evaluate freshness, exact eligibility and coverage without post-hoc selection.

## Reproduction

Put `lagged_matchup_all_market_ledger.json` and the corresponding `docs/nfl/data/{pp_graded_2026.csv,pp_grading_pending_2026.csv,schedule_2026.json}` from the pinned commit in one input directory, then run:

```sh
python research/chronological_pass_replay.py /path/to/pinned/input
python -m unittest discover -s research -p 'test_chronological_pass_replay.py'
```

The runner emits complete by-market partitions, reasons, SHA-256s, and paired intervals to stdout. It does not contact a provider or change any file. Three regression tests verify that changing holdout outcomes cannot choose a threshold, late training labels are blocked, and PASS leaves pushes, voids, pending rows and saved observations intact.
