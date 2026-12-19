#!/usr/bin/env python3
"""Bounded Orca task launcher; configuration is not evidence of running workers.

Uses Orca 1.4.314's documented CLI, never its private database or credentials.
Seed and dispatch must run inside the coordinator's real Orca session. The lock
and durable journal prevent this adapter from racing or blindly replaying writes.
They are not an operating-system sandbox for agents started by other tools.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from typing import Any
import uuid

VERIFIED_VERSION = "1.4.314"
SUPPORTED_AGENTS = ("codex", "claude", "antigravity", "opencode")
REPOSITORY = "damiensandoval77-lang/Sports-Bot"
MAX_ACTIVE = 4
MAX_DISPATCHES = 200
PRODUCTION_MODES = {"production", "deploy", "deployment", "promotion", "release"}
ROLE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")


class FleetError(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def checked_agent(value: Any) -> str:
    if not isinstance(value, str) or value not in SUPPORTED_AGENTS:
        raise FleetError(f"Agent must be one of {', '.join(SUPPORTED_AGENTS)}.")
    return value


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def exclusive_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise FleetError(f"Fleet operation already holds {path}. Inspect its owner before removing a stale lock.") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "created_at": now()}, handle)
        yield
    finally:
        path.unlink(missing_ok=True)


def read_manifest(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("roles"), list) or not value["roles"]:
        raise FleetError("Manifest must contain a nonempty roles list.")
    execution = value.get("execution", {})
    limit = execution.get("max_active_workers")
    if type(limit) is not int or not 1 <= limit <= MAX_ACTIVE:
        raise FleetError(f"execution.max_active_workers must be an integer from 1 to {MAX_ACTIVE}.")
    run_limit = execution.get("max_dispatches_per_run", MAX_DISPATCHES)
    if type(run_limit) is not int or not 1 <= run_limit <= MAX_DISPATCHES:
        raise FleetError(f"execution.max_dispatches_per_run must be from 1 to {MAX_DISPATCHES}.")
    runtime = value.get("runtime", {})
    if not isinstance(runtime, dict):
        raise FleetError("Manifest runtime must be an object.")
    checked_agent(runtime.get("agent", "codex"))
    version = runtime.get("tested_cli_version", VERIFIED_VERSION)
    if version != VERIFIED_VERSION:
        raise FleetError(f"Manifest CLI version {version} is not verified by this adapter.")
    seen: set[str] = set()
    for role in value["roles"]:
        if not isinstance(role, dict) or not isinstance(role.get("id"), str) or not ROLE_ID.fullmatch(role["id"]):
            raise FleetError("Every role needs a safe, stable id.")
        if role["id"] in seen:
            raise FleetError(f"Duplicate role id: {role['id']}")
        seen.add(role["id"])
        for key in ("name", "department", "focus", "mode", "evidence"):
            if not role.get(key):
                raise FleetError(f"Role {role['id']} has no {key}.")
        scope = role.get("write_scope")
        if not isinstance(scope, list) or not all(isinstance(p, str) for p in scope):
            raise FleetError(f"Role {role['id']} write_scope must be a list of repository paths.")
        for raw in scope:
            p = PurePosixPath(raw.replace("\\", "/"))
            if p.is_absolute() or ".." in p.parts or re.match(r"^[A-Za-z]:", raw):
                raise FleetError(f"Role {role['id']} write_scope escapes the repository.")
        deps = role.get("depends_on", [])
        if not isinstance(deps, list) or any(not isinstance(dep, str) for dep in deps) or len(deps) != len(set(deps)):
            raise FleetError(f"Role {role['id']} depends_on must contain distinct role ids.")
    for role in value["roles"]:
        missing = set(role.get("depends_on", [])) - seen
        if missing:
            raise FleetError(f"Role {role['id']} has unknown dependencies: {sorted(missing)}")
    initial = value.get("initial_role_ids", [])
    if not isinstance(initial, list) or any(not isinstance(i, str) or i not in seen for i in initial) or len(initial) != len(set(initial)):
        raise FleetError("initial_role_ids must contain distinct registered role IDs.")
    ordered_roles(value)  # Cycle detection also checks self-dependencies.
    return value


def ordered_roles(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    pending = list(manifest["roles"])
    completed: set[str] = set()
    ordered = []
    while pending:
        ready = [role for role in pending if set(role.get("depends_on", [])) <= completed]
        if not ready:
            raise FleetError("Role dependency graph contains a cycle.")
        for role in ready:
            ordered.append(role)
            completed.add(role["id"])
            pending.remove(role)
    return ordered


def manifest_digest(manifest: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def render_specs(manifest: dict[str, Any], directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = {}
    for role in ordered_roles(manifest):
        spec = (
            f"# {role['id']}: {role['name']}\n\n"
            f"Repository: {REPOSITORY}\nDepartment: {role['department']}\n"
            f"Mode: {role['mode']}\nSport: {role.get('sport', 'cross-sport')}\n"
            f"Market: {role.get('market', 'cross-market')}\n\n"
            f"## Assignment\n\n{role['focus']}\n\n"
            f"## Allowed write scope\n\n{json.dumps(role['write_scope'])}\n\n"
            f"## Required evidence\n\n{json.dumps(role['evidence'], ensure_ascii=False)}\n\n"
            "Read company/orca/COORDINATOR.md and the repository's existing guidance. "
            "Use only the latest locally available evidence and authorized free data. "
            "Screenshot suggestions are hypotheses, never proof of accuracy. Record source, "
            "time cutoff, market, sample size and unresolved evidence. Preserve frozen forecasts, "
            "outcomes, exclusions and missing-data labels. Do not manufacture pregame evidence.\n\n"
            "Work only in this assigned isolated branch and scope. Do not merge, deploy, "
            "promote models, place bets, change data budgets, read or move credentials, "
            "or send external messages. Existing data limits are 450 credits/month and 12/day. "
            "Do not start nested workers or call worker-start directly; the coordinator's "
            "scripts/orca_fleet.py dispatch command owns all worker slots. "
            "No paid API keys or account switching to evade limits.\n\n"
            "Return a concise report with changed files, exact verification commands, "
            "results, limitations, and evidence paths. An independent reviewer must check "
            "a candidate on unseen future games before the existing promotion workflow may "
            "change production. A completed research task does not imply that its hypothesis passed. "
            "Report through Orca's injected task/dispatch completion protocol exactly once.\n"
        )
        path = directory / (role["id"] + ".md")
        path.write_text(spec, encoding="utf-8")
        paths[role["id"]] = path
    return paths


class OrcaClient:
    def __init__(self, executable: str | None, workspace: Path, timeout: int = 55):
        selected = executable or os.environ.get("ORCA_CLI_COMMAND")
        if not selected:
            selected = shutil.which("orca-ide" if sys.platform.startswith("linux") else "orca")
        if not selected:
            raise FleetError("Orca CLI is not installed. Install official Orca; Linux uses orca-ide.")
        self.executable = str(selected)
        self.workspace = workspace
        self.timeout = timeout

    def text(self, arguments: list[str]) -> str:
        try:
            result = subprocess.run(
                [self.executable, *arguments], cwd=self.workspace, shell=False,
                capture_output=True, text=True, timeout=self.timeout, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise FleetError(f"Orca command unavailable or timed out: {exc}") from exc
        if result.returncode:
            raise FleetError(f"Orca command failed ({result.returncode}): {(result.stderr or result.stdout).strip()[:1200]}")
        return result.stdout

    def rpc(self, arguments: list[str]) -> dict[str, Any]:
        output = self.text([*arguments, "--environment", "local", "--json"])
        try:
            envelope = json.loads(output)
        except json.JSONDecodeError as exc:
            raise FleetError("Orca returned unparseable JSON; outcome is unconfirmed.") from exc
        if not isinstance(envelope, dict) or envelope.get("ok") is not True or not isinstance(envelope.get("result"), dict):
            raise FleetError("Orca did not return a confirmed successful RPC receipt.")
        return envelope["result"]

    def require_runtime(self) -> dict[str, Any]:
        version = self.text(["--version"]).strip()
        if version != VERIFIED_VERSION:
            raise FleetError(f"Verified adapter version is {VERIFIED_VERSION}; installed version is {version}. Review its CLI before mutations.")
        status = self.rpc(["status"])
        if status.get("runtime", {}).get("reachable") is not True:
            raise FleetError("Orca runtime is not reachable. Start it on a host that permits its local sockets; no workers were requested.")
        return status


def worker_inventory(client: OrcaClient, run_id: str) -> list[dict[str, Any]]:
    workers: list[dict[str, Any]] = []
    cursors: set[str] = set()
    cursor = None
    for _ in range(100):
        args = ["orchestration", "worker-list", "--run", run_id, "--limit", "100", "--full"]
        if cursor:
            args += ["--cursor", cursor]
        result = client.rpc(args)
        page = result.get("page")
        rows = result.get("workers")
        if not isinstance(rows, list) or not isinstance(page, dict) or type(page.get("hasMore")) is not bool:
            raise FleetError("Worker inventory did not prove complete pagination.")
        if result.get("partialHostErrors") or result.get("warnings"):
            raise FleetError("Worker inventory has incomplete host observations.")
        if any(not isinstance(row, dict) or not row.get("dispatchId") or row.get("runId") != run_id for row in rows):
            raise FleetError("Worker inventory contains an unverified worker or the wrong Run.")
        workers.extend(rows)
        if not page["hasMore"]:
            if len({row["dispatchId"] for row in workers}) != len(workers):
                raise FleetError("Worker inventory returned duplicate dispatch IDs.")
            return workers
        cursor = page.get("nextCursor")
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise FleetError("Worker pagination did not advance.")
        cursors.add(cursor)
    raise FleetError("Worker inventory exceeded the bounded pagination limit.")


def global_worker_inventory(client: OrcaClient, expected_run: str) -> list[dict[str, Any]]:
    """Enumerate all local Runs; worker-list alone silently scopes to the caller."""
    run_ids: list[str] = []
    cursors: set[str] = set()
    cursor = None
    for _ in range(100):
        args = ["orchestration", "run-list", "--limit", "100", "--full"]
        if cursor:
            args += ["--cursor", cursor]
        result = client.rpc(args)
        if not isinstance(result.get("runs"), list) or "nextCursor" not in result:
            raise FleetError("Runtime did not prove complete Run enumeration for the worker cap.")
        if result.get("partialHostErrors") or result.get("warnings"):
            raise FleetError("Run enumeration has incomplete host observations.")
        for row in result["runs"]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise FleetError("Runtime returned an unverified Run.")
            if row["id"] in run_ids:
                raise FleetError("Run enumeration returned duplicates.")
            run_ids.append(row["id"])
        cursor = result["nextCursor"]
        if cursor is None:
            break
        if not isinstance(cursor, str) or not cursor or cursor in cursors:
            raise FleetError("Run enumeration did not advance.")
        cursors.add(cursor)
    else:
        raise FleetError("Run enumeration exceeded its bounded limit.")
    if expected_run not in run_ids:
        raise FleetError("Fleet Run is absent from global inventory; wait for a verified observation.")
    workers = [row for run_id in run_ids for row in worker_inventory(client, run_id)]
    if len({row["dispatchId"] for row in workers}) != len(workers):
        raise FleetError("Global worker inventory returned duplicate dispatch IDs.")
    return workers


def normalized_worker(row: dict[str, Any]) -> dict[str, Any]:
    activity = (row.get("projection") or {}).get("stage", {}).get("activity")
    mappings = {
        "working": "working", "running": "running", "busy": "busy", "in_progress": "in_progress",
        "idle": "idle", "completed": "completed", "succeeded": "completed", "done": "completed",
        "stopped": "stopped", "failed": "failed", "paused": "paused", "waiting": "waiting",
        "queued": "queued", "starting": "queued", "launching": "queued", "ready": "idle",
        "blocked": "waiting", "dispatched": "queued", "abandoned": "stopped", "cancelled": "stopped",
    }
    state = activity if activity in mappings else row.get("dispatchStatus")
    if state not in mappings:
        raise FleetError(f"Unrecognized worker state for {row['dispatchId']}.")
    return {"id": row["dispatchId"], "status": mappings[state], "task_id": str(row.get("taskId", "")),
            "consumes_slot": worker_consumes_slot(row)}


def worker_consumes_slot(row: dict[str, Any]) -> bool:
    # A completed task can still own processes; only proven released resources
    # or a proven exited agent in a settled dispatch free a slot.
    settled = row.get("dispatchStatus") in {"succeeded", "failed", "cancelled", "abandoned", "completed"}
    liveness = (row.get("projection") or {}).get("liveness", {}).get("verdict")
    return not (settled and (row.get("terminalState") == "released" or liveness in {"exited", "dead"}))


def reserved_slots(state: dict[str, Any], rows: list[dict[str, Any]]) -> int:
    """A confirmed-but-not-yet-observed start still occupies its durable slot."""
    visible = {row["dispatchId"] for row in rows}
    reserved = 0
    for key, mutation in state["mutations"].items():
        if not key.startswith("dispatch:"):
            continue
        dispatch_id = mutation.get("result", {}).get("dispatchId")
        if mutation.get("status") != "confirmed" or not dispatch_id:
            raise FleetError("A worker start lacks a confirmed dispatch identity; no more work may start.")
        if dispatch_id not in visible:
            reserved += 1
    return reserved


class Fleet:
    def __init__(self, workspace: Path, manifest_path: Path, client: OrcaClient | None = None,
                 *, agent: str | None = None):
        self.workspace = workspace.resolve()
        self.manifest_path = manifest_path.resolve()
        self.manifest = read_manifest(self.manifest_path)
        self.directory = self.workspace / ".orca-fleet"
        self.state_path = self.directory / "state.json"
        self.client = client
        self.requested_agent = checked_agent(agent) if agent is not None else None

    def load_state(self) -> dict[str, Any]:
        state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        digest = manifest_digest(self.manifest)
        if state and (state.get("manifest_sha256") != digest or state.get("workspace") != str(self.workspace)):
            raise FleetError("Fleet state belongs to another manifest/workspace. Reconcile existing tasks before starting a new fleet.")
        if state:
            # Older launchers always used Codex, even if the manifest named
            # another agent. Never reinterpret their journal as another provider.
            selected = checked_agent(state.get("agent", "codex"))
            if self.requested_agent is not None and self.requested_agent != selected:
                raise FleetError(f"Fleet provider is pinned to {selected}; cannot switch this Run to "
                                 f"{self.requested_agent}. Preserve its state and reconcile outstanding "
                                 "tasks before a separately scoped Run; do not reset or duplicate work.")
            state["agent"] = selected
            return state
        return {"schema": "DAMES_ORCA_FLEET_STATE_V1", "manifest_sha256": digest,
                "workspace": str(self.workspace), "tasks": {}, "mutations": {},
                "agent": self.requested_agent or self.manifest.get("runtime", {}).get("agent", "codex")}

    def mutate(self, state: dict[str, Any], key: str, args: list[str]) -> dict[str, Any]:
        previous = state["mutations"].get(key)
        signature = hashlib.sha256(json.dumps(args).encode()).hexdigest()
        if previous:
            if previous.get("arguments_sha256") != signature:
                raise FleetError(f"Mutation {key} changed since it was recorded; reconcile before retrying.")
            if previous.get("status") == "confirmed":
                return previous["result"]
            raise FleetError(f"Mutation {key} has an unconfirmed outcome. Inspect Orca's receipt and recover the same request; no blind retry.")
        entry = {"status": "unconfirmed", "arguments_sha256": signature, "started_at": now()}
        state["mutations"][key] = entry
        atomic_json(self.state_path, state)
        try:
            result = self.client.rpc(args)
            # A successful RPC can report an unknown/partial launch. Keep the
            # durable reservation until readiness and identity are both proven.
            if key.startswith("dispatch:"):
                expected_run, expected_task = args[args.index("--run") + 1], args[args.index("--task") + 1]
                if (result.get("state") != "ready" or not result.get("dispatchId")
                        or result.get("runId") != expected_run or result.get("taskId") != expected_task):
                    entry["result"] = result
                    raise FleetError("Worker start did not prove ready state and matching run/task/dispatch identity.")
            if key == "coordinator-launch":
                outcome = result.get("outcome", {})
                prompt = result.get("prompt", {})
                if (outcome.get("kind") not in {"structured", "terminal"} or not outcome.get("handle")
                        or prompt.get("outcome") not in {"journaled", "handed-to-terminal"}
                        or result.get("worktreeId") != state.get("workspace_id")):
                    entry["result"] = result
                    raise FleetError("Coordinator launch did not prove its handle and prompt delivery.")
        except FleetError as exc:
            entry["error"] = str(exc)
            atomic_json(self.state_path, state)
            raise FleetError(f"Mutation {key} outcome is unconfirmed; stopped without retry. {exc}") from exc
        entry.update(status="confirmed", result=result, confirmed_at=now())
        atomic_json(self.state_path, state)
        return result

    def prepare(self) -> dict[str, Path]:
        return render_specs(self.manifest, self.directory / "specs")

    def doctor(self, receipt_path: Path | None = None) -> dict[str, Any]:
        receipt = {"schema": "DAMES_ORCA_RUNTIME_RECEIPT_V1", "source": "orca_rpc", "observed_at": now(),
                   "repository": REPOSITORY, "workspace_id": "unresolved", "connected": False,
                   "backend_verified": False, "worker_list_complete": False, "workers": [], "errors": [],
                   "global_worker_list_complete": False, "global_worker_slots_occupied": None}
        try:
            state = self.load_state()
            receipt["configured_agent"] = state["agent"]
            if self.client is None:
                raise FleetError("Orca CLI is unavailable.")
            self.client.require_runtime()
            receipt["connected"] = True
            workspace = self.client.rpc(["worktree", "show", "--worktree", "path:" + str(self.workspace)])
            record = workspace.get("worktree", {})
            if not isinstance(record, dict) or not record.get("id"):
                raise FleetError("Runtime did not verify the selected workspace.")
            receipt["workspace_id"] = str(record["id"])
            if state.get("workspace_id") and state["workspace_id"] != receipt["workspace_id"]:
                raise FleetError("Runtime workspace identity changed since bootstrap.")
            run_id = state.get("run_id")
            if not run_id:
                raise FleetError("No verified fleet Run exists; task specifications have not been seeded into Orca.")
            all_rows = global_worker_inventory(self.client, run_id)
            rows = [row for row in all_rows if row["runId"] == run_id]
            receipt["workers"] = [normalized_worker(row) for row in rows]
            reservations = reserved_slots(state, all_rows)
            receipt["unobserved_reserved_slots"] = reservations
            receipt["global_worker_slots_occupied"] = sum(worker_consumes_slot(row) for row in all_rows) + reservations
            if reservations:
                raise FleetError("Confirmed starts are not yet visible in the runtime inventory; worker counts remain unverified.")
            receipt["global_worker_list_complete"] = True
            receipt.update(backend_verified=True, worker_list_complete=True, run_id=run_id)
        except (FleetError, OSError, ValueError) as exc:
            receipt["errors"].append(str(exc))
        receipt["observed_at"] = now()
        atomic_json(receipt_path or self.directory / "runtime-receipt.json", receipt)
        return receipt

    def bootstrap(self) -> dict[str, Any]:
        self.prepare()
        self.client.require_runtime()
        # Read the version-matched guide before any mutation, as Orca requires.
        self.client.text(["skills", "get", "orchestration", "--full"])
        with exclusive_lock(self.directory / "operation.lock"):
            state = self.load_state()
            if state.get("coordinator_launch"):
                return {"already_launched": True, "agent": state["agent"], "launch": state["coordinator_launch"]}
            # repo.add is journaled: a lost receipt cannot trigger a duplicate request.
            self.mutate(state, "repo-add", ["repo", "add", "--path", str(self.workspace)])
            workspace_record = self.client.rpc(["worktree", "show", "--worktree", "path:" + str(self.workspace)]).get("worktree", {})
            if not isinstance(workspace_record, dict) or not workspace_record.get("id"):
                raise FleetError("Runtime did not verify the coordinator workspace before launch.")
            state["workspace_id"] = workspace_record["id"]
            atomic_json(self.state_path, state)
            prompt = (
                "Coordinate the Dame's Picks Orca fleet in this workspace. "
                "Read company/orca/COORDINATOR.md and company/orca/manifest.json first. "
                "Use scripts/orca_fleet.py seed then scripts/orca_fleet.py dispatch from this "
                "real Orca session; pass the current workspace and this exact manifest if needed. "
                "Only the wrapper may start workers; keep at most four active, with no nested helpers. "
                "Seed creates role tasks, not running agents. On each worker wake, review its report "
                "and dispatch the next eligible batch. Do not poll or drain messages in a background script. "
                "Require independent review and future-game evidence before any production promotion; "
                "do not merge or deploy from this coordinator. Preserve free data budgets. "
                "Report actual runtime/task/dispatch IDs and unresolved blockers honestly. "
                "Do not start unrelated work, send external messages, transfer credentials or buy services."
            )
            result = self.mutate(state, "coordinator-launch", ["agent", "launch", "--agent", state["agent"],
                "--worktree", "path:" + str(self.workspace), "--prompt", prompt])
            state["coordinator_launch"] = result
            atomic_json(self.state_path, state)
            return {"launched": True, "agent": state["agent"], "launch": result, "role_specs": len(self.manifest["roles"])}

    def bound_run(self, state: dict[str, Any], *, create: bool = False) -> str:
        # No fabricated --from/session identity: the runtime must prove this caller.
        current = self.client.rpc(["orchestration", "run-current", "--full"])
        run = current.get("run")
        if state.get("run_id"):
            if not isinstance(run, dict) or run.get("id") != state["run_id"]:
                raise FleetError("This session is not the recorded fleet coordinator; do not take over another Run.")
            return state["run_id"]
        if run:
            raise FleetError("This coordinator already owns an unrelated Run; use a fresh coordinator session.")
        if not create:
            raise FleetError("No fleet Run exists. Seed tasks inside the coordinator first.")
        result = self.mutate(state, "run-create", ["orchestration", "run-create", "--objective",
            "Dame's Picks: independently test and improve predictions with source-linked evidence", "--full"])
        run_id = result.get("run", {}).get("id")
        if not isinstance(run_id, str) or not run_id:
            raise FleetError("Run creation receipt has no id; inspect it before continuing.")
        state["run_id"] = run_id
        atomic_json(self.state_path, state)
        return run_id

    def seed(self) -> dict[str, Any]:
        paths = self.prepare()
        self.client.require_runtime()
        self.client.text(["skills", "get", "orchestration", "--full"])
        with exclusive_lock(self.directory / "operation.lock"):
            state = self.load_state()
            run_id = self.bound_run(state, create=True)
            for role in ordered_roles(self.manifest):
                if role["id"] in state["tasks"]:
                    continue
                dependencies = [state["tasks"][dep] for dep in role.get("depends_on", [])]
                result = self.mutate(state, "task:" + role["id"], ["orchestration", "task-create",
                    "--run", run_id, "--spec-file", str(paths[role["id"]]), "--task-title", role["id"] + ": " + role["name"],
                    "--display-name", role["name"], "--deps", json.dumps(dependencies), "--full"])
                task_id = result.get("task", {}).get("id")
                if not isinstance(task_id, str) or not task_id:
                    raise FleetError("Task receipt has no id; inspect the confirmed receipt before continuing.")
                state["tasks"][role["id"]] = task_id
                atomic_json(self.state_path, state)
            return {"run_id": run_id, "agent": state["agent"], "tasks_seeded": len(state["tasks"]), "workers_started": 0}

    def dispatch(self, selected_roles: list[str] | None = None) -> dict[str, Any]:
        self.client.require_runtime()
        self.client.text(["skills", "get", "orchestration", "--full"])
        with exclusive_lock(self.directory / "operation.lock"):
            state = self.load_state()
            run_id = self.bound_run(state)
            if len(state["tasks"]) != len(self.manifest["roles"]):
                raise FleetError("Seed every role before dispatching workers.")
            # Any uncertain previous start blocks the entire batch, even if the
            # runtime's inventory has not caught up with that start yet.
            if any(k.startswith("dispatch:") and v.get("status") != "confirmed" for k, v in state["mutations"].items()):
                raise FleetError("An earlier worker start is unconfirmed; reconcile it before dispatching more.")
            role_lookup = {role["id"]: role for role in self.manifest["roles"]}
            selected = selected_roles or self.manifest.get("initial_role_ids") or list(role_lookup)
            if len(selected) != len(set(selected)) or any(role_id not in role_lookup for role_id in selected):
                raise FleetError("Dispatch selection must contain distinct registered roles.")
            rows = global_worker_inventory(self.client, run_id)
            active = sum(worker_consumes_slot(row) for row in rows) + reserved_slots(state, rows)
            limit = self.manifest["execution"]["max_active_workers"]
            run_limit = self.manifest["execution"].get("max_dispatches_per_run", MAX_DISPATCHES)
            previous_starts = sum(key.startswith("dispatch:") for key in state["mutations"])
            slots = max(0, min(limit - active, run_limit - previous_starts))
            ready = self.client.rpc(["orchestration", "task-list", "--run", run_id, "--ready", "--full"])
            tasks = ready.get("tasks")
            if not isinstance(tasks, list):
                raise FleetError("Runtime did not return a verified ready task list.")
            ready_ids = {t.get("id") for t in tasks if isinstance(t, dict) and t.get("status") == "ready"}
            started = []
            for role_id in selected:
                role = role_lookup[role_id]
                task_id = state["tasks"][role["id"]]
                if task_id not in ready_ids or "dispatch:" + role["id"] in state["mutations"]:
                    continue
                if str(role["mode"]).lower() in PRODUCTION_MODES:
                    continue  # Existing reviewed promotion workflow owns production.
                if not slots:
                    break
                # Refresh before each mutation; external manual starts are not
                # governed by this file lock, so never rely on the first count.
                current_rows = global_worker_inventory(self.client, run_id)
                active_now = sum(worker_consumes_slot(row) for row in current_rows) + reserved_slots(state, current_rows)
                if active_now >= limit:
                    break
                result = self.mutate(state, "dispatch:" + role["id"], ["orchestration", "worker-start",
                    "--run", run_id, "--task", task_id, "--worktree", "new-child", "--name", "dames-" + role["id"],
                    "--agent", state["agent"], "--setup", "run", "--timeout-ms", "45000", "--full"])
                started.append({"role_id": role["id"], "receipt": result})
                slots -= 1  # Reserve locally even before the runtime inventory catches up.
            return {"run_id": run_id, "agent": state["agent"], "active_before": active, "max_active_workers": limit,
                    "workers_requested": len(started), "starts": started, "max_dispatches_per_run": run_limit,
                    "dispatches_remaining": max(0, run_limit - previous_starts - len(started)),
                    "note": "Receipts prove requested dispatches; doctor verifies observed workers. Production is handled by the existing review gate."}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "render", "doctor", "bootstrap", "seed", "dispatch"))
    parser.add_argument("--workspace", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--orca", help="Exact official Orca executable; no shell command or wrapper string")
    parser.add_argument("--agent", choices=SUPPORTED_AGENTS,
                        help="Provider for a new fleet; persisted on first mutation. Omit to resume its pinned provider.")
    parser.add_argument("--receipt", type=Path, help="Doctor receipt path; default .orca-fleet/runtime-receipt.json")
    parser.add_argument("--role", action="append", help="Dispatch only these role IDs, in this order; repeatable")
    args = parser.parse_args(argv)
    workspace = args.workspace.resolve()
    manifest_path = args.manifest or workspace / "company/orca/manifest.json"
    try:
        client = None
        if args.command not in {"validate", "render"}:
            try:
                client = OrcaClient(args.orca, workspace)
            except FleetError:
                if args.command != "doctor":
                    raise
        fleet = Fleet(workspace, manifest_path, client, agent=args.agent)
        if args.command == "validate":
            result = {"valid": True, "roles": len(fleet.manifest["roles"]), "configured_agent": fleet.load_state()["agent"],
                      "manifest_sha256": manifest_digest(fleet.manifest)}
        elif args.command == "render":
            result = {"role_specs": len(fleet.prepare()), "directory": str(fleet.directory / "specs"), "workers_started": 0}
        elif args.command == "doctor":
            result = fleet.doctor(args.receipt)
        elif args.command == "dispatch":
            result = fleet.dispatch(args.role)
        else:
            result = getattr(fleet, args.command)()
        print(json.dumps(result, indent=2))
        return 0 if args.command != "doctor" or result["backend_verified"] else 2
    except (FleetError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
