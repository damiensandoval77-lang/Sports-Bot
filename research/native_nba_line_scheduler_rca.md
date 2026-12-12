# Native NBA standard-lines scheduler postmortem

No provider was contacted for this repair. Current source checkout:
`5d6b7abdb669606f9282e28602d4d11394abb501`.

- [Scheduled native run 48951594995](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/48951594995)
  passed source/provenance tests; its existing free endpoint returned HTTP 403
  at 08:19:34 UTC on December 12. [Manual 48991963764](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/48991963764)
  also got HTTP 403 at 15:32:20 UTC. Both saved failure evidence only and
  did not ingest quotes, call a paid fallback, or dispatch a fresh publish.
- [Scheduled site publish 48951114066](https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/48951114066)
  separately rebuilt from the old canonical provider snapshot and correctly
  rejected the stale handoff. Its inputs logged `STALE_PROVIDER_BOARD`
  and zero eligible rows. A false second `MODEL_SOURCE_MISREPRESENTED` code
  came from the early stale return omitting its explicit no-American-odds
  field. Offline replay after correcting that field still rejects stale
  input, now with the genuine source age error only. The archived raw provider snapshot was still
  generated November 15; a December failure timestamp is not a quote.
- GitHub's workflow state is active, but its public API shows sparse or
  late observed scheduled executions on December 7–12. The latest observed
  schedule run was 08:19 UTC, outside the configured run windows. Cron
  expresses an opportunity, not an execution SLA. This patch does not
  claim to repair GitHub scheduling or restore provider access.

The scheduler now validates the complete current schedule against the
season fixture snapshot and requires an actual pregame within six hours.
It honors a six-hour hold after a verified 401/403, even on manual
dispatch; it cannot retry faster, bypass the refusal, or call any paid
provider. A skip prints a sanitized reason and retains the real failure
receipt. A code-only push runs no collector. Only a real successful
fetch can archive, change the canonical board, or dispatch the site
publisher. Existing successful dispatch and failure-evidence code paths
remain intact.

At 17:23 UTC December 12, the cache-only check detected the recorded 403,
one fixture in the next six hours, next tip 22:00 UTC, and no request
allowed. This is an actionable safety and observability repair, **not a
line recovery**. An approved working source still has to provide fresh,
verified standard quotes before the site can show them.
