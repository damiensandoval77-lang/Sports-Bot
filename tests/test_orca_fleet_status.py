"""Fleet status must distinguish setup, live workers and prediction evidence."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from research import orca_fleet_status as fleet


class FleetStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = datetime(2026, 12, 19, 0, 40, tzinfo=timezone.utc)
        self.time = self.now.isoformat()
        departments = ["Independent Validation", "Data Quality", "Production Automation", "Coordination"]
        self.manifest = {"roles": [{"id": f"role-{i:03d}", "department": departments[i % 4]}
                                   for i in range(200)], "execution": {"max_active_workers": 4}}
        methods = {"generated": self.time, "summary": {"production_authorized_cohorts": 0}}
        self.sources = {
            "learning": {"schema": "DAMES_LEARNING_V1", "generated": self.time,
                         "counts": {"settled": 120, "unresolved": 4},
                         "evidence_audit": {"status": "reconciled", "alerts": []},
                         "method_selection": methods,
                         "prediction_validation": {"summary": {"active_cohorts": 1, "validated": 0},
                             "cohorts": {"v1|NBA AST|A": {"active": True, "validated": False,
                                 "status": "awaiting_training_evidence",
                                 "requirements": {"train_examples_needed": 91, "train_games_needed": 2},
                                 "lifecycle": {"next_action": "collect_training", "next_action_detail": "Need 91 cases and two games."}},
                                 "v1|NBA PTS|old": {"active": False, "validated": True}}}},
            "markets": {"schema": "DAMES_MARKET_INTELLIGENCE_V1", "generated": self.time,
                        "method_selection": deepcopy(methods),
                        "sports": {"NBA": {"coverage": {"paired_frozen": 12, "paired_settled": 0}},
                                   "NFL": {"coverage": {"paired_frozen": 0, "paired_settled": 0}}}},
            "collection": {"schema": "DAMES_MARKET_QUOTE_COLLECTION_V1", "generated_at": self.time,
                           "NBA": {"pilot_market": "PTS"},
                           "NFL": {"pilot_market": "REC_YDS", "status": "skipped", "reason": "reference_not_due"}},
            "games": {"schema": "DAMES_GAME_PREDICTIONS_V1", "generated_at": self.time, "errors": [],
                      "evidence": {"counts": {"frozen_forecasts": 39, "pending_final": 3, "overdue": 0},
                         "validation": {"registered": 0, "validated": 0, "promotion_authorized": 0,
                             "cohorts": {"NBA|moneyline|NBA_GAME_V1": {"active": True, "validated": False,
                                  "sport": "NBA", "market": "moneyline", "model": "NBA_GAME_V1",
                                  "status": "collecting_training", "training_games_needed": 200},
                                  "NFL|moneyline|OLD": {"active": False, "validated": False}}}}},
        }
        self.write_sources()

    def write_sources(self):
        for name, obj in self.sources.items():
            path = self.root / fleet.SOURCES[name][0]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(obj))

    def build(self, **kw):
        return fleet.build_status(self.root, self.manifest, now=self.now, **kw)

    def receipt(self, **kw):
        return {"schema": fleet.RUNTIME_SCHEMA, "source": "orca_rpc", "observed_at": self.time,
                "repository": fleet.REPOSITORY, "workspace_id": "sports-workspace",
                "connected": True, "backend_verified": True, "worker_list_complete": True,
                "global_worker_list_complete": True, "global_worker_slots_occupied": 2,
                "workers": [{"id": "w1", "status": "running", "consumes_slot": True},
                            {"id": "w2", "status": "idle", "consumes_slot": True}], **kw}

    def test_configured_roles_do_not_become_running_workers_or_model_certification(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        report = self.build()
        self.assertEqual(report["configured_roles"], 200)
        self.assertEqual(report["runtime"]["status"], "unknown")
        self.assertIsNone(report["runtime"]["workers_running"])
        self.assertEqual(report["readiness"]["prediction_improvement"], "not_certified_by_fleet_configuration")
        self.assertFalse(report["production_predictions_changed"])
        self.assertFalse(report["automatic_dispatch"])
        self.assertEqual(report["provider_requests"], 0)
        self.assertTrue(all(not t["production_promotion_authorized"] for t in report["queue"]))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.json")})

    def test_unfinished_games_and_training_are_waits_not_faults(self):
        queue = {t["key"]: t for t in self.build()["queue"]}
        for key in ("calibration:v1|NBA AST|A", "market_finals:NBA", "game_validation:NBA|moneyline|NBA_GAME_V1"):
            self.assertEqual(queue[key]["state"], "waiting_for_evidence")
        self.assertNotIn("games:finals_or_inputs", queue)
        self.assertNotIn("calibration:v1|NBA PTS|old", queue)
        self.assertNotIn("game_validation:NFL|moneyline|OLD", queue)
        self.assertEqual(queue["market_capture:NFL"]["state"], "waiting_for_evidence")
        self.assertEqual(queue["market_capture:NFL"]["priority"], "P2")
        self.assertEqual(queue["market_capture:NFL"]["market"], "REC_YDS")

    def test_selected_overdue_finals_are_actionable_without_replacing_sample(self):
        row = self.sources["learning"]["prediction_validation"]["cohorts"]["v1|NBA AST|A"]
        row["lifecycle"] = {"next_action": "recover_selected_finals", "next_action_detail": "Recover 2 selected finals; keep fixed sample.",
                            "blocking_games": [{"fixture": "game1", "pending": 2}]}
        self.write_sources()
        task = next(t for t in self.build()["queue"] if t["key"] == "calibration:v1|NBA AST|A")
        self.assertEqual((task["priority"], task["state"]), ("P1", "ready"))
        self.assertEqual(task["details"]["blocking_games"][0]["fixture"], "game1")
        self.assertFalse(task["production_promotion_authorized"])

    def test_stale_invalid_and_future_sources_cannot_report_current_validation(self):
        self.sources["learning"]["generated"] = (self.now - timedelta(hours=2)).isoformat()
        self.sources["learning"]["prediction_validation"]["summary"]["validated"] = 25
        self.sources["games"]["generated_at"] = (self.now + timedelta(minutes=6)).isoformat()
        self.write_sources()
        (self.root / fleet.SOURCES["markets"][0]).write_text("bad json")
        report = self.build()
        self.assertIsNone(report["prediction_summary"]["prop_validation"])
        self.assertEqual(report["evidence"]["learning"]["status"], "stale")
        self.assertEqual(report["evidence"]["games"]["status"], "future")
        self.assertEqual(report["evidence"]["markets"]["status"], "invalid")
        self.assertEqual(report["evidence"]["markets"]["reason"], "malformed_json")
        repairs = {t["key"] for t in report["queue"]}
        self.assertTrue({"source:learning", "source:markets", "source:games"} <= repairs)

    def test_policy_must_match_across_atomic_report_pair(self):
        self.sources["markets"]["method_selection"]["summary"]["production_authorized_cohorts"] = 1
        self.write_sources()
        report = self.build()
        self.assertIn("methods:publication_consistency", {t["key"] for t in report["queue"]})

    def test_valid_timestamp_with_missing_report_contract_is_not_current_evidence(self):
        self.sources["learning"] = {"schema": "DAMES_LEARNING_V1", "generated": self.time}
        self.write_sources()
        report = self.build()
        self.assertEqual(report["evidence"]["learning"]["reason"], "missing_report_contract")
        self.assertFalse(report["evidence"]["learning"]["usable"])
        self.assertIsNone(report["prediction_summary"]["prop_validation"])

    def test_malformed_lifecycle_requires_review_instead_of_crashing_or_approving(self):
        row = self.sources["learning"]["prediction_validation"]["cohorts"]["v1|NBA AST|A"]
        row["lifecycle"] = {"next_action": [], "next_action_detail": {"bad": "shape"}}
        self.write_sources()
        report = self.build()
        task = next(t for t in report["queue"] if t["key"] == "calibration:v1|NBA AST|A")
        self.assertEqual(task["state"], "ready")
        self.assertEqual(task["details"]["next_action"], "inspect_invalid_lifecycle")
        self.assertIsInstance(task["action"], str)
        self.assertFalse(task["production_promotion_authorized"])

    def test_runtime_requires_fresh_complete_repository_scoped_observation(self):
        good = self.build(runtime_receipt=self.receipt())["runtime"]
        self.assertEqual((good["status"], good["workers_running"], good["workers_observed"]), ("connected", 1, 2))
        for change in ({"worker_list_complete": False}, {"backend_verified": False},
                       {"repository": "someone/else"}, {"observed_at": (self.now - timedelta(minutes=6)).isoformat()},
                       {"workers": [{"id": "w1", "status": "running"}, {"id": "w1", "status": "running"}]},
                       {"workers": [{"id": "w1", "status": "unrecognized"}]}):
            with self.subTest(change=change):
                observed = self.build(runtime_receipt=self.receipt(**change))["runtime"]
                self.assertEqual(observed["status"], "unknown")
                self.assertIsNone(observed["workers_running"])

    def test_disconnected_is_not_an_observation_of_zero_workers(self):
        runtime = self.build(runtime_receipt=self.receipt(connected=False, backend_verified=False))["runtime"]
        self.assertEqual(runtime["status"], "disconnected")
        self.assertIsNone(runtime["workers_running"])
        actual_empty = self.build(runtime_receipt=self.receipt(workers=[]))["runtime"]
        self.assertEqual(actual_empty["workers_running"], 0)

    def test_observed_over_capacity_creates_p0_without_changing_worker_state(self):
        receipt = self.receipt(workers=[{"id": f"w{i}", "status": "running", "consumes_slot": True} for i in range(5)],
                               global_worker_slots_occupied=5)
        report = self.build(runtime_receipt=receipt)
        self.assertTrue(report["runtime"]["concurrency_exceeded"])
        task = next(t for t in report["queue"] if t["key"] == "runtime:concurrency")
        self.assertEqual(task["priority"], "P0")
        self.assertFalse(report["automatic_dispatch"])
        self.assertEqual(len(receipt["workers"]), 5)

    def test_idle_live_processes_still_occupy_slots_and_missing_global_proof_is_unknown(self):
        receipt = self.receipt(workers=[{"id": f"w{i}", "status": "idle", "consumes_slot": True} for i in range(5)],
                               global_worker_slots_occupied=5)
        runtime = self.build(runtime_receipt=receipt)["runtime"]
        self.assertEqual(runtime["workers_running"], 0)
        self.assertEqual(runtime["worker_slots_occupied"], 5)
        self.assertTrue(runtime["concurrency_exceeded"])
        missing = self.build(runtime_receipt=self.receipt(global_worker_list_complete=False))["runtime"]
        self.assertIsNone(missing["global_worker_slots_occupied"])
        self.assertIsNone(missing["concurrency_exceeded"])
        other_runs = self.build(runtime_receipt=self.receipt(global_worker_slots_occupied=5))["runtime"]
        self.assertEqual(other_runs["worker_slots_occupied"], 2)
        self.assertTrue(other_runs["concurrency_exceeded"])

    def test_repeated_incidents_and_repeated_reads_do_not_multiply_work(self):
        path = self.root / "latest.json"
        task = {"task_id": "capture:game1", "state": "OPEN", "priority": "P0", "owner": "line_collector"}
        path.write_text(json.dumps({"checked_at": self.time, "management": {"assignments": [task, task]}}))
        first = self.build(intelligence_path=path)
        second = self.build(intelligence_path=path)
        self.assertEqual(first["queue"], second["queue"])
        self.assertEqual(sum(t["key"] == "incident:capture:game1" for t in first["queue"]), 1)

    def test_due_nfl_reference_skip_remains_actionable_without_extra_requests(self):
        pilot = self.sources["collection"]["NFL"]
        pilot.update(status="skipped", reason="Core NBA PrizePicks capture has priority")
        self.write_sources()
        first = self.build()
        first_task = next(t for t in first["queue"] if t["key"] == "market_capture:NFL")
        # A distinct later receipt with another due priority skip stays a
        # single actionable review, not a second worker or a paid request.
        self.now += timedelta(minutes=15)
        self.sources["collection"]["generated_at"] = self.now.isoformat()
        pilot["checked_at"] = self.now.isoformat()
        self.write_sources()
        later = self.build()
        later_task = next(t for t in later["queue"] if t["key"] == "market_capture:NFL")
        self.assertEqual((later_task["priority"], later_task["state"]), ("P1", "ready"))
        self.assertEqual(first_task["id"], later_task["id"])
        self.assertEqual(later["provider_requests"], 0)
        self.assertFalse(later["automatic_dispatch"])

    def test_unverified_incidents_require_closure_evidence_not_repair(self):
        path = self.root / "latest.json"
        open_task = {"task_id": "browser", "state": "OPEN", "priority": "P1"}
        unknown_task = {"task_id": "comparison:game1", "state": "UNVERIFIED", "priority": "P0",
                        "next_action": "Repair the projection feed."}
        closed_task = {"task_id": "closed", "state": "CLOSED", "priority": "P0"}
        path.write_text(json.dumps({"checked_at": self.time,
            "management": {"assignments": [open_task, unknown_task, closed_task]}}))
        tasks = {t["key"]: t for t in self.build(intelligence_path=path)["queue"]}
        self.assertEqual(tasks["incident:browser"]["state"], "ready")
        self.assertEqual(tasks["incident:browser"]["details"]["incident_state"], "OPEN")
        held = tasks["incident:comparison:game1"]
        self.assertEqual((held["priority"], held["state"]), ("P2", "waiting_for_evidence"))
        self.assertEqual(held["details"]["incident_state"], "UNVERIFIED")
        self.assertIn("closure evidence", held["action"])
        self.assertNotIn("Repair the projection feed", held["action"])
        self.assertNotIn("incident:closed", tasks)

    def test_manifest_and_workspace_identity_fail_closed(self):
        self.manifest["orca"] = {"workspace_id": "expected"}
        self.assertEqual(self.build(runtime_receipt=self.receipt())["runtime"]["status"], "unknown")
        self.manifest["roles"][1]["id"] = self.manifest["roles"][0]["id"]
        with self.assertRaises(ValueError):
            self.build()
        self.manifest["roles"][1]["id"] = "restored-role-1"
        self.manifest["execution"]["max_active_workers"] = 5
        with self.assertRaises(ValueError):
            self.build()


if __name__ == "__main__":
    unittest.main()
