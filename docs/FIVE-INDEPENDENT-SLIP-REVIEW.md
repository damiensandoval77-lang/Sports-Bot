# Five independent slip reviews (shadow, v1)

The existing Standard full-game paper-slip comparison producer now runs five
independent deterministic reviews on each already-selected comparison. No new
agents, scheduler, provider requests, odds credits, prediction selection,
recommendation logic, grading, publication of picks, or entries. Goblin
research remains a separate existing cohort; this reviewer does not relabel or
mix Goblin evidence into the exact Standard contract.

* **Source & contract:** exact original Standard identity and timestamps,
  known PrizePicks provenance, current verified exact quote and original
  pregame forecast reference. It checks recorded evidence, not a second
  independent provider fetch.
* **Prospective calibration:** exact same model, line, side and cohort;
  successful frozen prospective holdout with at least 200 training examples
  across 20 games and 50 tested examples across 8 different games, validated
  stability, evidence digests and assessment before review. A new method-
  selected probability is withheld by this shadow gate until its own evidence
  contract is explicitly supported.
* **Availability & role:** same player, same current team and pregame fixture,
  confirmed participation evidence and opportunity; estimated NBA lineups or
  availability/rotation flags are not proof. This gate needs an upstream
  verified availability receipt (an optional context.availability_receipt
  with sport, pid, team, game, start, observed_at, verified:true,
  status:"available", source and a SHA-256 source_reference) and official or
  confirmed lineup evidence. Existing upstream estimates are not receipts;
  this patch does not fabricate them or fetch additional sources.
* **Dependency & payout:** no repeated player, game, team or canonical fixture;
  the exact offered payout receipt must be current and bound to these legs.
  A conservative conditional sensitivity uses the union bound on all legs
  winning after a 2-percentage-point marginal decrease, assumes zero gross
  return on all other outcomes and subtracts one illustrative unit. This is
  not a confidence bound, a guarantee, or an estimated correlation matrix.
  It deliberately abstains if positive value is not robust even to unknown
  dependence. DNP/reboot risk is not forecast.
* **Skeptical contradictions:** upstream research/hold flags, conflicting
  projection directions, adverse line movement, game-script ranges crossing
  the line, and absent or contradictory same-line no-vig market witness.

Every reviewer returns its own findings. One abstention is enough to abstain
from the shadow gate. All-five-pass is a **research diagnostic only**, not a
new recommendation, and never changes selections or recommendations. New
original comparisons carry a five_review receipt inside the existing immutable
selection digest. Current review results are in docs/slip_value.json's new
five_review section. Existing records never receive reconstructed review
decisions. Future verified settlements compare all baseline records with
prospectively frozen gate receipts against the all-pass subset and abstained
subset; coverage, pending, outcomes and overlap are explicit. This is not
automatic calibration/model promotion. No additional paid data or providers.

## Exact read-only rehearsal

Local replay of the actual public Dec 26 22:26:16 UTC model learning and
paper-slip snapshots preserved the complete baseline coverage, all 8
comparisons, recommendations, and all 148 historical records, including 134
verified settlement revisions. The source reviewer passed all 8 current
comparisons (6 distinct exact source cards); the other reviewers abstained
for missing calibration/availability/payout evidence or contradictions.
Overall 0/8 passed; 8/8 abstained. No historical five-review receipts exist,
so there is no valid retrospective gate-vs-baseline uplift claim. A
prospective holdout must accumulate naturally.

64 focused slip learning, slip math and five-review tests passed including
adversarial future evidence, incorrect contract/team, stale payout,
dependence, contradictory market/model and frozen review tampering. This
rehearsal made zero provider requests and placed no entries.
