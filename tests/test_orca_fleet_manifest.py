"""Check the configured fleet's identity, isolation and budget contracts offline."""
from __future__ import annotations

from collections import Counter
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "company/orca/generate_manifest.py"
MANIFEST = ROOT / "company/orca/manifest.json"
SPEC = ROOT / "company/orca/PREDICTION_EVIDENCE.md"


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


generator = load_module(GENERATOR, "orca_manifest_generator_under_test")


class OrcaFleetManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_bytes = MANIFEST.read_bytes()
        cls.manifest = json.loads(cls.saved_bytes)
        cls.roles = cls.manifest["roles"]

    def test_exact_department_and_role_counts(self):
        self.assertEqual(self.manifest["schema"], "DAMES_ORCA_FLEET_V1")
        self.assertEqual(self.manifest["repository"], "damiensandoval77-lang/Sports-Bot")
        self.assertEqual(self.manifest["configured_roles"], 200)
        self.assertEqual(len(self.roles), 200)
        expected = {
            "NBA Prediction Models": 40, "NFL Prediction Models": 35,
            "Statistical Research": 25, "Independent Validation": 25,
            "Data Quality": 25, "Production Automation": 20,
            "Website Experience": 10, "Infrastructure Security": 10,
            "Coordination": 10,
        }
        self.assertEqual(dict(Counter(r["department"] for r in self.roles)), expected)
        self.assertEqual(self.manifest["department_counts"], expected)

    def test_market_lenses_and_independent_reviewers_are_complete(self):
        nba = {"PTS", "REB", "AST", "PRA", "FANTASY", "3PM", "ML", "SPREAD", "TOTAL"}
        nfl = {"PASS_YDS", "RUSH_YDS", "REC_YDS", "RECEPTIONS", "LONGEST_REC", "KICKING_POINTS", "FANTASY", "ML", "SPREAD", "TOTAL"}
        actual = {r["id"]: r for r in self.roles}
        for sport, markets, lenses in (("NBA", nba, ("forecast", "calibration", "market", "errors")),
                                        ("NFL", nfl, ("forecast", "calibration", "market"))):
            for market in markets:
                slug = market.lower().replace("_", "-")
                for lens in lenses:
                    item = actual[f"{sport.lower()}-{slug}-{lens}"]
                    self.assertEqual(item["sport"], sport)
                    self.assertEqual(item["market"], market)
                    self.assertEqual(item["mode"], "research" if lens == "forecast" else "review")
                reviewer = actual[f"validation-{sport.lower()}-{slug}"]
                self.assertEqual(reviewer["department"], "Independent Validation")
                self.assertEqual(reviewer["mode"], "review")
                self.assertIn("Independently", reviewer["focus"])

    def test_unique_meaningful_role_identity_and_focus(self):
        for key in ("id", "name", "focus"):
            self.assertEqual(len({r[key] for r in self.roles}), 200, key)
        for item in self.roles:
            with self.subTest(role=item["id"]):
                self.assertRegex(item["id"], r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
                self.assertGreater(len(item["focus"].split()), 18)
                self.assertNotRegex(item["name"], r"\b(?:Agent|Worker)\s+\d+\b")
                self.assertIn(item["mode"], {"review", "research"})
                self.assertEqual(item["depends_on"], [])

    def test_scopes_are_unique_candidate_paths_and_never_source_paths(self):
        all_scopes = []
        for item in self.roles:
            role_id = item["id"]
            expected = [f"research/orca_candidates/{role_id}/", f"tests/orca_candidates/{role_id}/"]
            self.assertEqual(item["write_scope"], expected)
            for raw in item["write_scope"]:
                path = PurePosixPath(raw)
                self.assertFalse(path.is_absolute())
                self.assertNotIn("..", path.parts)
                self.assertEqual(path.parts[1], "orca_candidates")
                self.assertEqual(path.parts[2], role_id)
                self.assertEqual(len(path.parts), 3)
                self.assertTrue((ROOT / raw).resolve().is_relative_to(ROOT))
            all_scopes.extend(item["write_scope"])
        self.assertEqual(len(all_scopes), len(set(all_scopes)))

    def test_evidence_paths_and_requirement_ids_exist(self):
        requirements = set(re.findall(r"\bPRED-\d{2}\b", SPEC.read_text(encoding="utf-8")))
        self.assertEqual(requirements, {f"PRED-{n:02}" for n in range(1, 15)})
        used = set()
        for item in self.roles:
            with self.subTest(role=item["id"]):
                self.assertIn("company/orca/PREDICTION_EVIDENCE.md", item["evidence"])
                self.assertGreaterEqual(len(item["evidence"]), 2)
                for raw in item["evidence"]:
                    path = PurePosixPath(raw)
                    self.assertFalse(path.is_absolute())
                    self.assertNotIn("..", path.parts)
                    self.assertTrue((ROOT / raw).is_file(), raw)
                refs = set(item["evidence_requirements"])
                self.assertTrue(refs)
                self.assertTrue(refs <= requirements)
                used.update(refs)
        self.assertEqual(used, requirements)
        self.assertNotIn(b"libfile_", self.saved_bytes)
        self.assertNotIn(b"file_000", self.saved_bytes)

    def test_initial_priorities_resolve_without_launching(self):
        expected = [
            "data-no-vig", "data-capture", "data-dnp", "data-late-finals", "nba-ast-errors",
            "ops-nba-pilot", "ops-nfl-pilot", "research-fallback", "research-multiplicity",
            "validation-temporal", "validation-statistics", "ops-cohorts",
        ]
        self.assertEqual(self.manifest["initial_role_ids"], expected)
        role_ids = {r["id"] for r in self.roles}
        self.assertTrue(set(expected) <= role_ids)
        self.assertEqual(len(expected), len(set(expected)))
        self.assertNotIn("running_workers", self.manifest)
        self.assertNotIn("launched_agents", self.manifest)
        self.assertTrue(all("status" not in r for r in self.roles))

    def test_dispatch_and_promotion_guards(self):
        execution = self.manifest["execution"]
        for key, expected in (("max_active_workers", 4), ("max_active_challengers_per_market", 1),
                              ("max_tasks_per_session", 200), ("max_dispatches_per_run", 200),
                              ("review_batch_size", 12)):
            self.assertIs(type(execution[key]), int)
            self.assertEqual(execution[key], expected)
        self.assertEqual(execution["max_dispatches_per_run"], execution["max_tasks_per_session"])
        for key in ("auto_merge", "auto_promote_models", "allow_paid_api_keys"):
            self.assertIs(execution[key], False)
        self.assertIs(execution["independent_review_required"], True)
        self.assertEqual(execution["unknown_worker_state"], "halt_dispatch")
        self.assertEqual(self.manifest["runtime"], {
            "provider": "stablyai/orca", "tested_cli_version": "1.4.314", "agent": "codex",
            "coordinator_spec": "company/orca/COORDINATOR.md",
        })
        self.assertNotIn("tested_cli_version", self.manifest)

    def test_budget_and_source_boundaries(self):
        budget = self.manifest["data_budget"]
        self.assertEqual((budget["monthly_cap"], budget["daily_cap"], budget["provider_plan_credits"]), (450, 12, 500))
        self.assertIs(budget["worker_credit_spending_allowed"], False)
        self.assertEqual(budget["owner"], "existing central collector ledger")
        boundaries = self.manifest["boundaries"]
        self.assertEqual(boundaries["heatradar"], "manual_only_no_ui_or_api_scraping")
        self.assertIs(boundaries["candidate_changes_only"], True)
        self.assertIs(boundaries["preserve_frozen_trials"], True)
        self.assertIs(boundaries["real_money_execution"], False)
        for role_id in ("nfl-routes", "data-routes", "infra-network"):
            focus = next(r["focus"] for r in self.roles if r["id"] == role_id)
            self.assertIn("HeatRadar", focus)
            self.assertIn("manual-only", focus)

    def test_generation_is_byte_deterministic_and_saved_copy_matches(self):
        first = generator.serialize_manifest().encode("utf-8")
        second = generator.serialize_manifest().encode("utf-8")
        self.assertEqual(first, second)
        self.assertEqual(first, self.saved_bytes)
        mutated = generator.build_manifest()
        mutated["roles"][0]["depends_on"].append("external-mutation")
        mutated["initial_role_ids"].clear()
        self.assertEqual(generator.serialize_manifest().encode("utf-8"), first)

    def test_check_mode_rejects_drift_without_rewriting(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_bytes(self.saved_bytes)
            command = [sys.executable, str(GENERATOR), "--check", "--output", str(path)]
            good = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("starts no workers", good.stdout)
            drift = json.loads(self.saved_bytes)
            drift["execution"]["max_active_workers"] = 200
            drift_bytes = (json.dumps(drift) + "\n").encode()
            path.write_bytes(drift_bytes)
            failed = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(path.read_bytes(), drift_bytes)
            path.unlink()
            missing = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(path.exists())

    def test_real_adapter_accepts_all_roles_and_candidate_scopes(self):
        adapter = load_module(ROOT / "scripts/orca_fleet.py", "orca_manifest_adapter_under_test")
        parsed = adapter.read_manifest(MANIFEST)
        self.assertEqual(parsed, self.manifest)
        ordered = adapter.ordered_roles(parsed)
        self.assertEqual(len(ordered), 200)
        self.assertEqual({r["id"] for r in ordered}, {r["id"] for r in self.roles})


if __name__ == "__main__":
    unittest.main()
