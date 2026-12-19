# Dame's Picks Orca prediction fleet

This package defines **200 specialized roles** for one Dame's Picks coordinator.
It stores real role briefs, a supported Orca CLI adapter, independent verification
rules and a source-driven evidence queue. Configured roles are not a count of
running agents. The adapter initially admits **four worker slots** and a maximum
of **200 distinct dispatches per run**, using the installed Codex subscription.

| Department | Roles |
|---|---:|
| NBA prediction models | 40 |
| NFL prediction models | 35 |
| Statistical research | 25 |
| Independent validation | 25 |
| Data quality | 25 |
| Production automation | 20 |
| Website experience | 10 |
| Infrastructure and security | 10 |
| Coordination | 10 |
| **Total** | **200** |

The first 150 roles concentrate on prediction, evidence and independent review.
The manifest identifies twelve initial priorities for the first review, including assists, exclusions,
pending finals, NBA/NFL sportsbook pilots, fallback policy, no-vig arithmetic and
prospective trial integrity. More roles do not expand a subscription quota or
replace future-game evidence.

## Repository integration

- [manifest.json](manifest.json) is the deterministic role catalog, rebuilt by
  [generate_manifest.py](generate_manifest.py).
- [PREDICTION_EVIDENCE.md](PREDICTION_EVIDENCE.md) maps the actual sports screenshots
  to fourteen requirements, preserves promotion gates and corrects assumptions.
- [COORDINATOR.md](COORDINATOR.md) governs assignment, review and stopping.
- [scripts/orca_fleet.py](../../scripts/orca_fleet.py) validates/renders roles,
  checks the runtime, launches a coordinator and registers/dispatches tasks.
- [research/orca_fleet_status.py](../../research/orca_fleet_status.py) builds an
  advisory queue from saved reports. It makes no provider requests, starts no
  agents and changes no predictions. The coordinator selects the corresponding
  role work; report generation alone does not dispatch it.
- The existing intelligence supervisor persists `orca_fleet.json` on the
  `intelligence-memory` branch. Its schedule, repair allowlist, cooldowns and
  spending controls remain unchanged. Actions cannot assert a local Orca
  connection without a fresh runtime receipt.
- [Orca prediction fleet acceptance](../../.github/workflows/orca-fleet.yml)
  verifies the adapter, catalog and evidence-report behavior on changes.

## Offline preparation

From the repository root with Python 3.11 or newer:

```sh
python scripts/orca_fleet.py validate
python scripts/orca_fleet.py render
python -m unittest discover -s tests -p 'test_orca_fleet*.py' -v
python -m research.orca_fleet_status --output .orca-fleet/evidence-status.json
```

Rendering writes 200 task briefs into ignored `.orca-fleet/specs`. It does not
register tasks in Orca, launch models or spend provider credits. Keep runtime
state and credentials out of Git.

## Connect the runtime

The adapter was checked against official **Orca 1.4.314**. Use Orca desktop or a
persistent host permitted to run its local sockets, with Git, Python and Codex
installed. Authenticate Codex normally on that host. This package does not
transfer ChatGPT credentials or add a paid API key.

1. Open Orca and a clean checkout containing this package.
2. Confirm Codex is available and authenticated. Preserve normal approval and
   trust settings.
3. Run bootstrap from the checkout. Linux uses `orca-ide`; other platforms use
   `orca`. Pass `--orca` for an exact executable path if needed.

```sh
python scripts/orca_fleet.py bootstrap
```

```sh
python scripts/orca_fleet.py bootstrap --orca /absolute/path/to/orca-ide
```

Bootstrap verifies the version/runtime, registers the repository and launches
one real Codex coordinator. Its journal prevents repeating a confirmed launch.
Inside that Orca session, the coordinator follows the included instructions,
seeds the 200 tasks and dispatches bounded batches. `seed` and `dispatch` require
the actual bound coordinator; they do not impersonate it from another shell.

An iPhone chat alone is not a worker host. Orca mobile can be paired with the
desktop/server using normal authenticated pairing. Orca does not supply free
managed hosting. This repository integration does not connect native ChatGPT
messages directly to Orca or install a computer-access connector.

### Verify connectivity

```sh
python scripts/orca_fleet.py doctor
python -m research.orca_fleet_status --runtime-receipt .orca-fleet/runtime-receipt.json --output .orca-fleet/evidence-status.json
```

Doctor exits with status 2 when it cannot verify the backend. The report then
withholds worker counts. Only fresh, complete, correctly scoped RPC evidence can
support live counts. A role count, launch request or offline test cannot.

If a host blocks local sockets, use an authorized Orca-capable host; do not
weaken sandbox or approval controls. For another installed version, review its
CLI and update the adapter with compatibility evidence before enabling writes.

## Operating boundaries

All worker starts use the adapter. It journals mutations before sending them,
stops on uncertain results, checks global worker inventory and preserves
reservations for confirmed starts not yet visible. It never silently retries an
unknown start or treats unknown liveness as exit. Its cap governs its own
admissions, not an OS sandbox; manual launches must honor the same limit.

Workers write isolated candidate/test directories. They cannot merge, deploy,
place wagers, change quotas or promote models through this launcher. Independent
review and the existing market-specific future-evidence gates still govern
acceptance. Keep one active challenger per sport/market and record failed
variants. A completed task may report a rejected hypothesis.

The current 450-credit monthly and 12-credit daily limits remain centralized.
Workers use saved evidence without separate paid quote pulls. Waiting for games,
training samples or source authority remains explicit. After the first twelve
tasks the coordinator reviews outcomes and selects subsequent roles with the
repeatable `--role` dispatch option. The same durable run can process all 200
roles without resetting its history. It stops when the finite queue is exhausted,
no work is eligible, usage limits are reached or runtime evidence is uncertain.

## Primary upstream references

- [Orca source](https://github.com/stablyai/orca)
- [Orca 1.4.314 release](https://github.com/stablyai/orca/releases/tag/v1.4.314)
- [Orchestration CLI](https://orca.dev/docs/cli/orchestration)
- [Ways to run Orca](https://orca.dev/docs/ways-to-run)

Orchestration is experimental. The obsolete `orchestration run` command does
not start workers. Use the supported run/task/worker flow in the installed
guide. Named Orca Bot profiles are a separate feature: this package does not
claim to have created 200 Bot profiles or started 200 processes.
