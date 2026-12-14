import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import check_dames_d1_activation as activation
from scripts import check_dames_postfix_d1 as watchdog
from scripts.dames_scheduler_evidence import scheduler_evidence

NOW = dt.datetime(2026, 12, 14, 9, 10, tzinfo=dt.timezone.utc)


def fixtures():
    health = {"service": "dames-picks-staging", "stage": "staging",
        "database_binding_present": True, "provider_collection_configured": False,
        "paid_provider_calls": "disabled", "github_handoff": {"enabled": True},
        "scheduler_mode": "cloudflare_cron_github_actions",
        "github_actions_wake": {"enabled": True, "configured": True,
            "collection_runtime": "github_actions", "provider_calls": "disabled"}}
    status = {"service": "dames-picks-staging", "database": "connected",
        "status": "collectors_not_ready", "automatic_collectors": "not_connected",
        "sources": [{"source": source} for source in activation.EXPECTED],
        "scheduled_heartbeat": {"job": "staging-heartbeat", "outcome": "success",
            "scheduled_at": "2026-12-13T15:45:00Z"}}
    runs = {"workflow_runs": [{"id": 1234,
        "path": ".github/workflows/nba-odds-github-collector.yml", "head_branch": "main",
        "head_sha": "a" * 40, "event": "workflow_dispatch", "status": "completed",
        "conclusion": "success", "display_title": "NBA cloudflare-cron:2026-12-14T09:00:00.000Z",
        "created_at": "2026-12-14T09:00:47Z", "updated_at": "2026-12-14T09:01:20Z"}]}
    return health, status, runs


class SchedulerEvidenceTests(unittest.TestCase):
    def test_actual_clock_run_verifies_without_retired_d1_heartbeat(self):
        health, status, runs = fixtures()
        proof = scheduler_evidence(health, status, now=NOW, runs=runs)
        self.assertTrue(proof["verified"])
        self.assertFalse(proof["legacy_heartbeat_required"])
        self.assertEqual(proof["run_id"], 1234)
        self.assertIn("2026-12-13", proof["legacy_d1_heartbeat"]["scheduled_at"])

    def test_wrong_source_manual_push_future_stale_and_malformed_runs_rejected(self):
        mutations = [
            {"path": ".github/workflows/not-the-collector.yml"},
            {"head_branch": "feature"}, {"event": "push"}, {"display_title": "Manual run"},
            {"head_sha": "not-a-sha"}, {"id": True},
            {"display_title": "cloudflare-cron:2026-12-14T09:01:00.000Z"},
            {"display_title": "cloudflare-cron:2026-12-14T08:00:00.000Z"},
            {"updated_at": "2026-12-14T09:11:00Z"},
            {"created_at": "2026-12-14T08:59:00Z"},
            {"created_at": "2026-12-14T09:00:47"}]
        for change in mutations:
            with self.subTest(change=change):
                health, status, runs = fixtures()
                runs["workflow_runs"][0].update(change)
                self.assertFalse(scheduler_evidence(health, status, now=NOW, runs=runs)["verified"])

    def test_newer_failure_is_not_hidden_by_older_success(self):
        health, status, runs = fixtures()
        old = copy.deepcopy(runs["workflow_runs"][0])
        old.update(id=1233, display_title="cloudflare-cron:2026-12-14T08:45:00.000Z",
                   created_at="2026-12-14T08:45:47Z", updated_at="2026-12-14T08:46:20Z")
        runs["workflow_runs"].append(old)
        runs["workflow_runs"][0]["conclusion"] = "failure"
        proof = scheduler_evidence(health, status, now=NOW, runs=runs)
        self.assertFalse(proof["verified"])
        self.assertEqual(proof["run_id"], 1234)

    def test_configuration_alone_does_not_verify_clock(self):
        health, status, _ = fixtures()
        self.assertFalse(scheduler_evidence(health, status, now=NOW, runs={"workflow_runs": []})["verified"])
        with patch("scripts.dames_scheduler_evidence.fetch_clock_runs", side_effect=OSError("secret detail")):
            proof = scheduler_evidence(health, status, now=NOW)
        self.assertEqual(proof["errors"], ["GITHUB_CLOCK_RUN_EVIDENCE_UNAVAILABLE"])
        self.assertNotIn("secret detail", str(proof))

    def test_legacy_scheduler_still_requires_real_fresh_heartbeat(self):
        health, status, runs = fixtures()
        health["scheduler_mode"] = "cloudflare_cron_d1_heartbeat"
        self.assertFalse(scheduler_evidence(health, status, now=NOW, runs=runs)["verified"])
        status["scheduled_heartbeat"]["scheduled_at"] = "2026-12-14T09:00:00Z"
        self.assertTrue(scheduler_evidence(health, status, now=NOW, runs=runs)["verified"])

    def test_unknown_mode_or_disabled_wake_cannot_pass(self):
        for mode, configured in [("unknown", True), ("cloudflare_cron_github_actions", False)]:
            health, status, runs = fixtures()
            health["scheduler_mode"] = mode
            health["github_actions_wake"]["configured"] = configured
            self.assertFalse(scheduler_evidence(health, status, now=NOW, runs=runs)["verified"])

    def test_both_live_probes_consume_active_evidence_and_keep_database_gate(self):
        health, status, _ = fixtures()
        budget = {"status": "ok", "config": {"collection_enabled": False, "daily_cap": 12, "monthly_cap": 450}}
        def fetch(path):
            return 200, {"/healthz": health, "/api/v1/status": status, "/api/v1/odds/budget": budget}[path]
        proof = {"verified": True, "errors": [], "mode": "cloudflare_cron_github_actions"}
        with patch.object(activation, "fetch", fetch), patch.object(activation, "scheduler_evidence", return_value=proof):
            self.assertEqual(activation.scan(), "schema_and_active_scheduler_verified")
            status["database"] = "unavailable"
            with self.assertRaises(AssertionError):
                activation.scan()
            status["database"] = "connected"
        with tempfile.TemporaryDirectory() as tmp, patch.object(watchdog, "OUT", Path(tmp) / "proof.json"), \
                patch.object(watchdog, "fetch", fetch), patch.object(watchdog, "scheduler_evidence", return_value=proof):
            self.assertEqual(watchdog.verify(), 0)
            budget["config"]["daily_cap"] = 99
            self.assertEqual(watchdog.verify(), 1)


if __name__ == "__main__":
    unittest.main()
