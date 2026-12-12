# Private NBA daily opportunity / minutes shadow lock

This manual/automated private runner freezes the same six separated arms
from the joint research PR: unchanged baseline, recomposed-PRA control,
minutes only, recent workload only, opportunity only, combined. It is
a usable pre-tip capture, not a post-game replay. It does not take a price,
choose a side, touch predictions or grades, or write any public file.

## Runner contract

A **private** runner starts only while the entire official East Coast
slate is still upcoming, based on the verified season slate with exact
fixture ID, team identity and tip. It also checks again after scoring.
The baseline must come from a fresh immutable, no-line publication.
Its bytes must equal both the separately cached pin and the raw Git
object, and its original publication time must be present in the
observer's receipts. Do not backdate those receipts or replace them
with filesystem timestamps. This CLI does not refresh any source or
request provider credits.

The input bundle is owner-controlled: `full_schedule.json`,
`full_cache.json`, `espn_player_box_2027.csv`, `refs_times.json`,
`current_pinned.json`, the exact `BASELINE_REF.json` plus optional
established historical form snapshots. Use the raw Git bytes for
the two baseline files, not copies normalized by JSON serializers.
The optional official injury context additionally requires
`official_injury_receipt.json` with the independently observed
`published_at`, full `source_ref`, and SHA-256; the context's
bytes must equal the Git object. The existing engine rejects stale
or out-of-scope injury reports and never treats unlisted players as
confirmed healthy. Only use later official reports if the private
collector has independently captured their immutable version and time.

```sh
mkdir -p "${HOME}/.local/state/dames-picks/nba-shadow"
chmod 700 "${HOME}/.local/state/dames-picks/nba-shadow"
git -C "$READ_ONLY_UPSTREAM" show "$BASELINE_REF:docs/ai_no_line_pregame_archive.json" \
  > "$PRIVATE_BUNDLE/$BASELINE_REF.json"
cp "$PRIVATE_BUNDLE/$BASELINE_REF.json" "$PRIVATE_BUNDLE/current_pinned.json"
python -m iphone_bot.nba_shadow_run "$PRIVATE_BUNDLE" \
  --baseline-ref "$BASELINE_REF" --source-repo "$READ_ONLY_UPSTREAM" \
  --private-dir "${HOME}/.local/state/dames-picks/nba-shadow"
```

Append `--include-attested-injuries` only when the attested source is
available. Without it, unsupported injury and starter information
are not fabricated. #559 real role-conditioning requires a matching
point-model residual reference and actual pre-tip role evidence; the
runner records that as unavailable and does not adjust any role
probabilities. Raw output must be outside **all** Git checkouts, in an
owner-only directory (0700), and the per-slate file is 0600, sealed
atomically with no overwrites. The public Actions runner cannot run
this raw-capture command.

The separate read-only public workflow runs only automated privacy
and projection contract checks on relevant PRs and after successful
daily no-line publication. It grants no write permissions, uploads
nothing and does not create a production lock. A private scheduled
worker must run the capture command above from audited, already-cached
data. Only aggregate counts and hashes leave the raw private lock.
In case of failure, the CLI returns 2 with a redacted reason; it
never attempts odds/paid fallbacks. For verified final settlement, use
`python -m iphone_bot.nba_joint_opportunity INPUT_DIR --settle-ablations PRIVATE_LOCK`.
Comparable same-day existing test locks are the same candidate cohort
and must never be counted as independent evidence or selectively swapped.

## Dec. 12 actual cache-only smoke

The private pre-tip path ran before the 5 p.m. Eastern first tip:
147 candidate player-games across all eight scheduled games, 19 supported
minutes shifts, 147 opportunity changes versus the workload control,
and 31 supported alternate-teammate scenarios. No odds or prices were
used, and it did not modify public picks. The result is the same
underlying Dec. 12 cohort as #553; this verifies operations and isolation,
not a second independent evaluation. No result, source data or player-level
artifact is included in this integration.
