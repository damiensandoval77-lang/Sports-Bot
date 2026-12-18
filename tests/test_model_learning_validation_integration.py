"""A completed historical diagnostic cannot authorize a current prediction."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from learning.pipeline import calibration_reports, approved_calibrators, restore_validation


class CalibrationAuthorityTests(unittest.TestCase):
    def test_first_run_can_start_but_existing_ledger_errors_are_not_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calibration_trials.json"
            self.assertIsNone(restore_validation(path))
            saved = {"schema": "DAMES_PREDICTION_VALIDATION_STATE_V1", "trials": {}}
            path.write_text(json.dumps(saved))
            self.assertEqual(restore_validation(path), saved)
            path.write_text("{invalid")
            with self.assertRaises(json.JSONDecodeError):
                restore_validation(path)

    def test_historical_success_remains_diagnostic_and_retired_groups_stay_out(self):
        diagnostics = {"active": {"validated": True, "raw_brier": .28},
                       "retired": {"validated": True}}
        prospective = {"cohorts": {
            "active": {"active": True, "validated": False, "status": "collecting_training",
                       "reason": "collecting independent games"},
            "retired": {"active": False, "validated": True, "status": "passed"}}}
        original = copy.deepcopy((diagnostics, prospective))
        report = calibration_reports(diagnostics, prospective, {"retired": lambda p: .6})
        self.assertEqual(set(report), {"active"})
        self.assertFalse(report["active"]["validated"])
        self.assertTrue(report["active"]["retrospective"]["validated"])
        self.assertEqual((diagnostics, prospective), original)

    def test_completed_trial_needs_its_exact_restored_mapping(self):
        prospective = {"cohorts": {"NBA PTS|model1": {
            "active": True, "validated": True, "status": "passed", "trial_id": "fixed"}}}
        for mappings in ({}, {"NBA PTS|model2": lambda p: .6}, {"NBA PTS|model1": None}):
            report = calibration_reports({}, prospective, mappings)
            self.assertFalse(report["NBA PTS|model1"]["validated"])
            self.assertEqual(report["NBA PTS|model1"]["reason"], "validated mapping unavailable")
        report = calibration_reports({}, prospective, {"NBA PTS|model1": lambda p: .6})
        self.assertTrue(report["NBA PTS|model1"]["validated"])
        self.assertEqual(report["NBA PTS|model1"]["trial_id"], "fixed")

    def test_new_active_family_without_old_results_remains_visible_and_unvalidated(self):
        report = calibration_reports({}, {"cohorts": {"new": {
            "active": True, "validated": False, "train": 0, "train_games": 0}}}, {})
        self.assertEqual(report["new"]["train"], 0)
        self.assertFalse(report["new"]["validated"])
        self.assertNotIn("retrospective", report["new"])

    def test_failed_or_inconsistent_trial_cannot_supply_a_forecast_function(self):
        apply = lambda p: .6
        for group in ({"status": "failed", "validated": True},
                      {"status": "passed", "validated": False},
                      {"status": "collecting_training", "validated": False}):
            self.assertEqual(approved_calibrators({"cohorts": {"model": group}},
                                                 {"model": apply}), {})
        self.assertEqual(approved_calibrators({"cohorts": {"model": {
            "status": "passed", "validated": True}}}, {"model": apply}), {"model": apply})
