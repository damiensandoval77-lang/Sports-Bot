"""Launch-boundary tests; no real accounts, provider calls or workers."""
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts import orca_fleet as fleet


def manifest(count=8):
    return {"runtime": {"tested_cli_version": "1.4.314"},
        "execution": {"max_active_workers": 4, "max_dispatches_per_run": 200},
        "roles": [{"id": f"role-{i}", "name": f"Role {i}", "department": "research",
                   "focus": "Check frozen future-game evidence", "mode": "review",
                   "write_scope": [f"research/orca/role-{i}"], "evidence": ["dated report"],
                   "depends_on": []} for i in range(count)]}


def worker(identifier, run="run-1", status="running", resource="active"):
    return {"dispatchId": identifier, "runId": run, "taskId": "task-" + identifier,
        "dispatchStatus": status, "workerState": "ready", "terminalState": resource,
        "projection": {"stage": {"activity": "working" if status == "running" else "idle"},
                       "liveness": {"verdict": "alive"}}}


class FakeClient:
    def __init__(self):
        self.calls, self.runs, self.rows, self.tasks, self.starts = [], [], [], [], []
        self.current_run = self.fail = None
        self.stale_inventory, self.connected = False, True

    def require_runtime(self):
        if not self.connected:
            raise fleet.FleetError("runtime is not reachable")

    def text(self, args):
        self.calls.append(tuple(args))
        return "1.4.314" if args == ["--version"] else "version matched guide"

    def rpc(self, args):
        self.calls.append(tuple(args))
        command = tuple(args[:2])
        if self.fail == command:
            raise fleet.FleetError("simulated timeout: receipt lost")
        if command == ("worktree", "show"):
            return {"worktree": {"id": "repo::workspace"}}
        if command == ("repo", "add"):
            return {"repo": {"id": "repo"}}
        if command == ("agent", "launch"):
            return {"outcome": {"kind": "structured", "handle": "orca_session_id:coordinator"},
                    "prompt": {"outcome": "journaled"}, "worktreeId": "repo::workspace"}
        if command == ("orchestration", "run-current"):
            return {"run": {"id": self.current_run} if self.current_run else None}
        if command == ("orchestration", "run-create"):
            self.current_run = "run-1"
            self.runs.append({"id": self.current_run})
            return {"run": {"id": self.current_run}}
        if command == ("orchestration", "run-list"):
            return {"runs": self.runs, "nextCursor": None}
        if command == ("orchestration", "task-create"):
            task = {"id": f"task-{len(self.tasks) + 1}", "status": "ready"}
            self.tasks.append(task)
            return {"task": task}
        if command == ("orchestration", "task-list"):
            return {"tasks": self.tasks}
        if command == ("orchestration", "worker-list"):
            run = args[args.index("--run") + 1]
            return {"workers": [row for row in self.rows if row["runId"] == run],
                    "page": {"hasMore": False, "nextCursor": None, "total": len(self.rows)}}
        if command == ("orchestration", "worker-start"):
            dispatch, task_id = f"dispatch-{len(self.starts) + 1}", args[args.index("--task") + 1]
            self.starts.append(dispatch)
            if not self.stale_inventory:
                row = worker(dispatch)
                row["taskId"] = task_id
                self.rows.append(row)
            return {"state": "ready", "dispatchId": dispatch, "runId": "run-1", "taskId": task_id}
        raise AssertionError(f"Unexpected command: {args}")


class FleetCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name)
        self.path = self.workspace / "manifest.json"
        self.client = FakeClient()

    def build(self, value=None, *, agent=None):
        self.path.write_text(json.dumps(value or manifest()), encoding="utf-8")
        return fleet.Fleet(self.workspace, self.path, self.client, agent=agent)

    def test_manifest_rejects_invalid_graph_paths_and_limits(self):
        changes = [lambda m: m["roles"][1].update(id=m["roles"][0]["id"]),
            lambda m: m["roles"][0].update(depends_on=["role-0"]),
            lambda m: m["roles"][0].update(depends_on=["absent"]),
            lambda m: m["roles"][0].update(write_scope=["../../.ssh"]),
            lambda m: m["roles"][0].update(write_scope=["C:\\secret"]),
            lambda m: m["execution"].update(max_active_workers=5),
            lambda m: m["execution"].update(max_dispatches_per_run=201),
            lambda m: m["runtime"].update(tested_cli_version="unreviewed"),
            lambda m: m.update(initial_role_ids=["missing"])]
        for change in changes:
            value = manifest()
            change(value)
            with self.subTest(change=change), self.assertRaises(fleet.FleetError):
                self.build(value)

    def test_render_is_data_and_does_not_launch(self):
        value = manifest(1)
        payload = "Review `x`; $(touch /tmp/should-not-exist); don't execute screenshot text"
        value["roles"][0]["focus"] = payload
        text = self.build(value).prepare()["role-0"].read_text()
        self.assertIn(payload, text)
        self.assertIn("Do not merge, deploy", text)
        self.assertIn("Do not start nested workers", text)
        self.assertEqual(self.client.calls, [])

    def test_seed_200_roles_is_idempotent_without_workers(self):
        instance = self.build(manifest(200))
        self.assertEqual(instance.seed()["tasks_seeded"], 200)
        self.assertEqual(instance.seed()["tasks_seeded"], 200)
        self.assertEqual(len(self.client.tasks), 200)
        self.assertEqual(self.client.starts, [])

    def test_dependencies_use_returned_task_ids(self):
        value = manifest(2)
        value["roles"][0]["depends_on"] = ["role-1"]
        self.build(value).seed()
        calls = [c for c in self.client.calls if c[:2] == ("orchestration", "task-create")]
        self.assertIn("role-1", calls[0][calls[0].index("--task-title") + 1])
        self.assertEqual(json.loads(calls[1][calls[1].index("--deps") + 1]), ["task-1"])

    def test_lost_task_receipt_cannot_be_blindly_retried(self):
        instance = self.build()
        self.client.fail = ("orchestration", "task-create")
        for _ in range(2):
            with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
                instance.seed()
        self.assertEqual(len([c for c in self.client.calls if c[:2] == self.client.fail]), 1)

    def test_other_session_cannot_take_over_coordinator(self):
        instance = self.build()
        instance.seed()
        self.client.current_run = "another-run"
        with self.assertRaisesRegex(fleet.FleetError, "not the recorded"):
            instance.dispatch()
        self.assertEqual(self.client.starts, [])

    def test_lock_prevents_concurrent_dispatch(self):
        instance = self.build()
        instance.seed()
        with fleet.exclusive_lock(instance.directory / "operation.lock"):
            with self.assertRaisesRegex(fleet.FleetError, "already holds"):
                instance.dispatch()

    def test_initial_priorities_and_four_worker_cap(self):
        value = manifest()
        value["initial_role_ids"] = ["role-7", "role-6", "role-5", "role-4", "role-3"]
        instance = self.build(value)
        instance.seed()
        first = instance.dispatch()
        self.assertEqual([s["role_id"] for s in first["starts"]], value["initial_role_ids"][:4])
        self.assertEqual(instance.dispatch()["workers_requested"], 0)

    def test_stale_empty_inventory_reserves_slots_across_calls(self):
        instance = self.build()
        instance.seed()
        self.client.stale_inventory = True
        self.assertEqual(instance.dispatch()["workers_requested"], 4)
        self.assertEqual(instance.dispatch()["workers_requested"], 0)
        self.assertEqual(len(self.client.starts), 4)
        receipt = instance.doctor()
        self.assertFalse(receipt["backend_verified"])
        self.assertFalse(receipt["worker_list_complete"])
        self.assertFalse(receipt["global_worker_list_complete"])
        self.assertEqual(receipt["unobserved_reserved_slots"], 4)

    def test_global_cap_includes_another_run(self):
        instance = self.build()
        instance.seed()
        self.client.runs.append({"id": "other-run"})
        self.client.rows = [worker(f"outside-{i}", run="other-run") for i in range(4)]
        result = instance.dispatch()
        self.assertEqual(result["active_before"], 4)
        self.assertEqual(result["workers_requested"], 0)

    def test_completed_task_with_live_process_consumes_slot(self):
        instance = self.build()
        instance.seed()
        self.client.rows = [worker(f"old-{i}", status="succeeded", resource="retained") for i in range(4)]
        self.assertEqual(instance.dispatch()["workers_requested"], 0)
        for row in self.client.rows:
            row["terminalState"] = "released"
        self.assertEqual(instance.dispatch()["workers_requested"], 4)

    def test_twelve_dispatch_limit_persists_across_batches(self):
        value = manifest(20)
        value["execution"]["max_dispatches_per_run"] = 12
        instance = self.build(value)
        instance.seed()
        for _ in range(3):
            instance = fleet.Fleet(self.workspace, self.path, self.client)
            self.assertEqual(instance.dispatch()["workers_requested"], 4)
            for row in self.client.rows:
                row.update(dispatchStatus="succeeded", terminalState="released")
        result = instance.dispatch()
        self.assertEqual(result["workers_requested"], 0)
        self.assertEqual(result["dispatches_remaining"], 0)
        self.assertEqual(len(self.client.starts), 12)

    def test_reviewed_first_twelve_can_continue_to_remaining_roles_in_same_run(self):
        value = manifest(16)
        value["initial_role_ids"] = [f"role-{i}" for i in range(12)]
        instance = self.build(value)
        instance.seed()
        for _ in range(3):
            self.assertEqual(instance.dispatch()["workers_requested"], 4)
            for row in self.client.rows:
                row.update(dispatchStatus="succeeded", terminalState="released")
        self.assertEqual(instance.dispatch()["workers_requested"], 0)
        self.assertEqual(instance.dispatch(["role-12", "role-13", "role-14", "role-15"])["workers_requested"], 4)
        self.assertEqual(len(self.client.runs), 1)
        self.assertEqual(len(self.client.tasks), 16)

    def test_finite_two_hundred_dispatch_ceiling(self):
        instance = self.build(manifest(201))
        instance.seed()
        for _ in range(50):
            self.assertEqual(instance.dispatch()["workers_requested"], 4)
            for row in self.client.rows:
                row.update(dispatchStatus="succeeded", terminalState="released")
        self.assertEqual(instance.dispatch()["workers_requested"], 0)
        self.assertEqual(len(self.client.starts), 200)

    def test_lost_start_stops_this_batch_and_future_batches(self):
        instance = self.build()
        instance.seed()
        self.client.fail = ("orchestration", "worker-start")
        for _ in range(2):
            with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
                instance.dispatch()
        self.assertEqual(len([c for c in self.client.calls if c[:2] == self.client.fail]), 1)

    def test_unknown_start_receipt_does_not_count_as_success(self):
        instance = self.build()
        instance.seed()
        normal = self.client.rpc
        def uncertain(args):
            if args[:2] == ["orchestration", "worker-start"]:
                return {"state": "outcome_unknown", "dispatchId": "maybe-running"}
            return normal(args)
        self.client.rpc = uncertain
        with self.assertRaisesRegex(fleet.FleetError, "did not prove ready"):
            instance.dispatch()
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            instance.dispatch()

    def test_wrong_task_receipt_is_unconfirmed(self):
        instance = self.build()
        instance.seed()
        normal = self.client.rpc
        def wrong_task(args):
            result = normal(args)
            if args[:2] == ["orchestration", "worker-start"]:
                result["taskId"] = "another-task"
            return result
        self.client.rpc = wrong_task
        with self.assertRaisesRegex(fleet.FleetError, "matching run/task/dispatch identity"):
            instance.dispatch()
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            instance.dispatch()

    def test_production_roles_are_blocked(self):
        value = manifest(2)
        value["roles"][0]["mode"], value["roles"][1]["mode"] = "promotion", "deployment"
        instance = self.build(value)
        instance.seed()
        self.assertEqual(instance.dispatch()["workers_requested"], 0)

    def test_role_selection_is_checked(self):
        instance = self.build()
        instance.seed()
        with self.assertRaisesRegex(fleet.FleetError, "distinct registered"):
            instance.dispatch(["role-1", "missing"])
        result = instance.dispatch(["role-7", "role-1"])
        self.assertEqual([r["role_id"] for r in result["starts"]], ["role-7", "role-1"])

    def test_bootstrap_does_not_duplicate_coordinator(self):
        instance = self.build()
        self.assertTrue(instance.bootstrap()["launched"])
        self.assertTrue(instance.bootstrap()["already_launched"])
        self.assertEqual(len([c for c in self.client.calls if c[:2] == ("agent", "launch")]), 1)

    def test_provider_choice_controls_coordinator_and_workers(self):
        cases = [(None, None, "codex"), ("opencode", None, "opencode"),
                 ("codex", "claude", "claude"), ("codex", "antigravity", "antigravity"),
                 ("claude", "opencode", "opencode"), ("antigravity", "codex", "codex")]
        for index, (configured, requested, expected) in enumerate(cases):
            with self.subTest(configured=configured, requested=requested):
                workspace = self.workspace / str(index)
                workspace.mkdir()
                path = workspace / "manifest.json"
                value = manifest(1)
                if configured is not None:
                    value["runtime"]["agent"] = configured
                path.write_text(json.dumps(value), encoding="utf-8")
                client = FakeClient()
                instance = fleet.Fleet(workspace, path, client, agent=requested)
                self.assertEqual(instance.bootstrap()["agent"], expected)
                self.assertEqual(instance.seed()["agent"], expected)
                self.assertEqual(instance.dispatch()["workers_requested"], 1)
                launches = [call for call in client.calls
                            if call[:2] in {("agent", "launch"), ("orchestration", "worker-start")}]
                self.assertEqual(len(launches), 2)
                self.assertEqual([call[call.index("--agent") + 1] for call in launches],
                                 [expected, expected])
                self.assertEqual(json.loads(instance.state_path.read_text())["agent"], expected)

    def test_provider_is_durable_before_first_runtime_mutation(self):
        instance = self.build(manifest(1), agent="antigravity")
        normal = self.client.rpc
        observed = []
        def inspect_first_mutation(args):
            if args[:2] == ["repo", "add"]:
                state = json.loads(instance.state_path.read_text())
                observed.append(state["agent"])
                self.assertEqual(state["mutations"]["repo-add"]["status"], "unconfirmed")
            return normal(args)
        self.client.rpc = inspect_first_mutation
        instance.bootstrap()
        self.assertEqual(observed, ["antigravity"])

    def test_reconstructed_fleet_resumes_pinned_provider(self):
        value = manifest(1)
        value["runtime"]["agent"] = "codex"
        instance = self.build(value, agent="antigravity")
        instance.bootstrap()
        resumed = fleet.Fleet(self.workspace, self.path, self.client)
        self.assertTrue(resumed.bootstrap()["already_launched"])
        self.assertEqual(resumed.seed()["agent"], "antigravity")
        resumed = fleet.Fleet(self.workspace, self.path, self.client, agent="antigravity")
        self.assertEqual(resumed.dispatch()["agent"], "antigravity")
        self.assertEqual(resumed.dispatch()["workers_requested"], 0)
        launches = [call for call in self.client.calls
                    if call[:2] in {("agent", "launch"), ("orchestration", "worker-start")}]
        self.assertEqual(len(launches), 2)
        self.assertTrue(all(call[call.index("--agent") + 1] == "antigravity" for call in launches))
        self.assertEqual(len(self.client.tasks), 1)

    def test_conflicting_provider_rejects_every_mutating_command(self):
        instance = self.build(manifest(1), agent="antigravity")
        instance.bootstrap()
        instance.seed()
        saved = instance.state_path.read_bytes()
        mutations = {("repo", "add"), ("agent", "launch"), ("orchestration", "run-create"),
                     ("orchestration", "task-create"), ("orchestration", "worker-start")}
        for command in ("bootstrap", "seed", "dispatch"):
            with self.subTest(command=command):
                before = len(self.client.calls)
                conflicting = fleet.Fleet(self.workspace, self.path, self.client, agent="opencode")
                with self.assertRaisesRegex(fleet.FleetError, "pinned to antigravity"):
                    getattr(conflicting, command)()
                self.assertEqual(instance.state_path.read_bytes(), saved)
                self.assertEqual([call for call in self.client.calls[before:] if call[:2] in mutations], [])
        self.assertEqual(self.client.starts, [])

    def test_legacy_state_remains_codex_despite_manifest_provider(self):
        value = manifest(1)
        value["runtime"]["agent"] = "opencode"
        instance = self.build(value, agent="codex")
        instance.bootstrap()
        instance.seed()
        legacy = json.loads(instance.state_path.read_text())
        del legacy["agent"]
        fleet.atomic_json(instance.state_path, legacy)
        with self.assertRaisesRegex(fleet.FleetError, "pinned to codex"):
            fleet.Fleet(self.workspace, self.path, self.client, agent="opencode").dispatch()
        self.assertEqual(self.client.starts, [])
        resumed = fleet.Fleet(self.workspace, self.path, self.client)
        self.assertTrue(resumed.bootstrap()["already_launched"])
        self.assertEqual(resumed.dispatch()["agent"], "codex")
        launches = [call for call in self.client.calls
                    if call[:2] in {("agent", "launch"), ("orchestration", "worker-start")}]
        self.assertEqual(len(launches), 2)
        self.assertTrue(all(call[call.index("--agent") + 1] == "codex" for call in launches))
        self.assertEqual(json.loads(instance.state_path.read_text())["agent"], "codex")

    def test_lost_coordinator_receipt_cannot_retry_or_switch_provider(self):
        instance = self.build(manifest(1), agent="antigravity")
        self.client.fail = ("agent", "launch")
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            instance.bootstrap()
        self.client.fail = None
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            fleet.Fleet(self.workspace, self.path, self.client).bootstrap()
        with self.assertRaisesRegex(fleet.FleetError, "pinned to antigravity"):
            fleet.Fleet(self.workspace, self.path, self.client, agent="claude").bootstrap()
        state = json.loads(instance.state_path.read_text())
        self.assertEqual(state["agent"], "antigravity")
        self.assertEqual(state["mutations"]["coordinator-launch"]["status"], "unconfirmed")
        self.assertEqual(len([call for call in self.client.calls if call[:2] == ("agent", "launch")]), 1)

    def test_lost_worker_receipt_cannot_retry_or_switch_provider(self):
        instance = self.build(manifest(1), agent="opencode")
        instance.seed()
        self.client.fail = ("orchestration", "worker-start")
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            instance.dispatch()
        self.client.fail = None
        with self.assertRaisesRegex(fleet.FleetError, "unconfirmed"):
            fleet.Fleet(self.workspace, self.path, self.client).dispatch()
        with self.assertRaisesRegex(fleet.FleetError, "pinned to opencode"):
            fleet.Fleet(self.workspace, self.path, self.client, agent="antigravity").dispatch()
        state = json.loads(instance.state_path.read_text())
        self.assertEqual(state["agent"], "opencode")
        self.assertEqual(state["mutations"]["dispatch:role-0"]["status"], "unconfirmed")
        self.assertEqual(len([call for call in self.client.calls
                              if call[:2] == ("orchestration", "worker-start")]), 1)

    def test_invalid_configured_provider_fails_without_runtime_calls(self):
        for invalid in ("gemini", "", [], None):
            with self.subTest(manifest_agent=invalid):
                value = manifest(1)
                value["runtime"]["agent"] = invalid
                with self.assertRaisesRegex(fleet.FleetError, "Agent must be one of"):
                    self.build(value)
        with self.assertRaisesRegex(fleet.FleetError, "Agent must be one of"):
            self.build(manifest(1), agent="unsupported")
        self.assertEqual(self.client.calls, [])
        self.assertFalse((self.workspace / ".orca-fleet").exists())

    def test_invalid_persisted_provider_cannot_launch_workers(self):
        instance = self.build(manifest(1))
        instance.seed()
        state = json.loads(instance.state_path.read_text())
        state["agent"] = "unsupported"
        fleet.atomic_json(instance.state_path, state)
        saved = instance.state_path.read_bytes()
        with self.assertRaisesRegex(fleet.FleetError, "Agent must be one of"):
            fleet.Fleet(self.workspace, self.path, self.client).dispatch()
        self.assertEqual(instance.state_path.read_bytes(), saved)
        self.assertEqual(self.client.starts, [])

    def test_cli_validate_selects_provider_without_runtime_or_state_mutation(self):
        instance = self.build(manifest(1))
        with patch.object(fleet, "OrcaClient") as client, patch("sys.stdout", new_callable=io.StringIO) as output:
            result = fleet.main(["validate", "--workspace", str(self.workspace),
                                 "--manifest", str(self.path), "--agent", "antigravity"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue())["configured_agent"], "antigravity")
        client.assert_not_called()
        self.assertFalse(instance.directory.exists())
        self.assertEqual(fleet.Fleet(self.workspace, self.path, agent="opencode").load_state()["agent"], "opencode")

    def test_cli_validate_reports_pinned_provider_and_rejects_conflict(self):
        instance = self.build(manifest(1), agent="antigravity")
        instance.bootstrap()
        saved = instance.state_path.read_bytes()
        for requested in (None, "antigravity", "opencode"):
            with self.subTest(requested=requested):
                args = ["validate", "--workspace", str(self.workspace), "--manifest", str(self.path)]
                if requested is not None:
                    args += ["--agent", requested]
                with patch.object(fleet, "OrcaClient") as client, \
                        patch("sys.stdout", new_callable=io.StringIO) as output, \
                        patch("sys.stderr", new_callable=io.StringIO) as error:
                    result = fleet.main(args)
                if requested == "opencode":
                    self.assertEqual(result, 1)
                    self.assertIn("pinned to antigravity", json.loads(error.getvalue())["error"])
                else:
                    self.assertEqual(result, 0)
                    self.assertEqual(json.loads(output.getvalue())["configured_agent"], "antigravity")
                client.assert_not_called()
                self.assertEqual(instance.state_path.read_bytes(), saved)

    def test_cli_rejects_unsupported_provider_before_runtime_initialization(self):
        with patch.object(fleet, "OrcaClient") as client, patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as error:
                fleet.main(["bootstrap", "--agent", "gemini"])
        self.assertEqual(error.exception.code, 2)
        client.assert_not_called()
        self.assertFalse((self.workspace / ".orca-fleet").exists())

    def test_disconnected_status_does_not_claim_verified_zero(self):
        instance = self.build(agent="opencode")
        self.client.connected = False
        result = instance.doctor()
        self.assertEqual(result["configured_agent"], "opencode")
        self.assertFalse(result["connected"])
        self.assertFalse(result["backend_verified"])
        self.assertFalse(result["worker_list_complete"])
        self.assertIsNone(result["global_worker_slots_occupied"])

    def test_doctor_uses_rpc_evidence_and_occupancy(self):
        instance = self.build()
        instance.seed()
        self.client.rows = [worker("observed")]
        result = instance.doctor()
        self.assertTrue(result["backend_verified"])
        self.assertEqual(result["workers"][0]["id"], "observed")
        self.assertTrue(result["workers"][0]["consumes_slot"])
        self.assertEqual(result["global_worker_slots_occupied"], 1)

    def test_changed_manifest_does_not_reuse_existing_run(self):
        instance = self.build()
        instance.seed()
        changed = manifest()
        changed["roles"][0]["focus"] = "different work"
        with self.assertRaisesRegex(fleet.FleetError, "another manifest"):
            self.build(changed).dispatch()


class BoundaryTests(unittest.TestCase):
    def test_pagination_reads_after_first_page(self):
        class Client:
            def rpc(self, args):
                if "--cursor" not in args:
                    return {"workers": [worker("one")], "page": {"hasMore": True, "nextCursor": "next"}}
                return {"workers": [worker("two")], "page": {"hasMore": False, "nextCursor": None}}
        self.assertEqual(len(fleet.worker_inventory(Client(), "run-1")), 2)

    def test_incomplete_and_duplicate_inventory_fail_closed(self):
        class Client:
            def __init__(self, response):
                self.response = response
            def rpc(self, args):
                return self.response
        for response in [{"workers": [], "page": {"hasMore": True, "nextCursor": None}},
                         {"workers": [worker("same"), worker("same")], "page": {"hasMore": False}},
                         {"workers": [], "page": {"hasMore": False}, "partialHostErrors": ["offline"]}]:
            with self.subTest(response=response), self.assertRaises(fleet.FleetError):
                fleet.worker_inventory(Client(response), "run-1")

    def test_unknown_worker_status_is_not_invented(self):
        row = worker("unknown")
        row["projection"]["stage"]["activity"] = row["dispatchStatus"] = "new-unknown-state"
        with self.assertRaisesRegex(fleet.FleetError, "Unrecognized"):
            fleet.normalized_worker(row)

    def test_exec_uses_argv_without_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            client = fleet.OrcaClient("/path with spaces/orca-ide", Path(directory))
            payload = "backticks `id`; $(false); quote'"
            result = subprocess.CompletedProcess([], 0, '{"ok":true,"result":{"value":1}}', "")
            with patch.object(subprocess, "run", return_value=result) as run:
                self.assertEqual(client.rpc(["fake", "--prompt", payload]), {"value": 1})
                self.assertEqual(run.call_args.args[0][0], "/path with spaces/orca-ide")
                self.assertIn(payload, run.call_args.args[0])
                self.assertFalse(run.call_args.kwargs["shell"])

    def test_unparseable_receipt_is_not_success(self):
        client = fleet.OrcaClient("orca-ide", Path.cwd())
        result = subprocess.CompletedProcess([], 0, "Starting...", "")
        with patch.object(subprocess, "run", return_value=result), self.assertRaises(fleet.FleetError):
            client.rpc(["status"])


if __name__ == "__main__":
    unittest.main()
