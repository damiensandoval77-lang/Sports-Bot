"""Scheduled-run progression across real persistence boundaries and evidence gaps."""
from copy import deepcopy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from learning import validation
from learning.pipeline import restore_validation
from test_model_learning_validation import COHORT, NOW, deadline, finals, future, history


class CalibrationLifecycleTests(unittest.TestCase):
    def test_incremental_qualification_and_daily_enrollment_survive_restarts(self):
        training = history(20)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calibration_trials.json"

            def run(rows, cards, outcomes, when):
                state, report, mappings = validation.advance(
                    {COHORT: rows}, cards, outcomes, when, restore_validation(path))
                path.write_text(json.dumps(state))
                return state, report["cohorts"][COHORT], mappings

            for games in (18, 19):
                when = NOW + dt.timedelta(minutes=games-18)
                state, row, mappings = run(training[:games*10], future(1, saved=when), {}, when)
                self.assertFalse(state["trials"])
                self.assertEqual(row["lifecycle"]["next_action"], "collect_training")
                self.assertEqual(row["requirements"]["train_games_needed"], 20-games)
                self.assertFalse(mappings)

            # A settlement run can complete training before a current board exists.
            state, row, _ = run(training, [], {}, NOW + dt.timedelta(minutes=2))
            self.assertFalse(state["trials"])
            self.assertEqual(row["lifecycle"]["next_action"], "await_current_cards")

            observed, frozen = [], None
            for game in range(8):
                when = NOW + dt.timedelta(days=game, minutes=3)
                current = future(1, first=game, saved=when)
                settled = [dict(card, win=int(int(card["pid"].split("-")[-1]) < 6))
                           for card in observed]
                state, row, mappings = run(training+settled, current, finals(observed), when)
                observed.extend(current)
                trial = state["trials"][COHORT]
                immutable = {key: trial[key] for key in ("trial_id", "training", "mapping", "frozen_at")}
                if frozen is None:
                    frozen = deepcopy(immutable)
                self.assertEqual(immutable, frozen)
                self.assertEqual((row["train"], row["train_games"]), (200, 20))
                self.assertEqual(row["holdout_games"], game+1)
                self.assertEqual(row["lifecycle"]["next_action"],
                                 "collect_future_decisions" if game < 7 else "await_selected_finals")
                self.assertFalse(mappings)

            self.assertEqual((trial["plan"]["samples"], trial["plan"]["game_count"]), (80, 8))
            self.assertEqual(row["pending"], 10)
            settled = [dict(card, win=int(int(card["pid"].split("-")[-1]) < 6))
                       for card in observed]
            cutoff = deadline(state)
            state, row, mappings = run(training+settled, [], finals(observed), cutoff-dt.timedelta(seconds=1))
            self.assertEqual(row["lifecycle"]["next_action"], "wait_final_grace")
            self.assertFalse(row["lifecycle"]["grace_complete"])
            self.assertIsNone(state["trials"][COHORT]["assessment"])
            self.assertFalse(mappings)
            state, row, mappings = run(training+settled, [], finals(observed), cutoff)
            self.assertEqual(row["status"], "passed")
            self.assertEqual(row["lifecycle"]["next_action"], "monitor_validated_mapping")
            self.assertTrue(row["lifecycle"]["grace_complete"])
            self.assertEqual(row["historical_samples"], 280)
            self.assertIn(COHORT, mappings)
            self.assertEqual(restore_validation(path), state)

    def test_overdue_malformed_final_recovers_without_replacing_the_sample(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        original_plan = deepcopy(state["trials"][COHORT]["plan"])
        complete = finals(cards)
        key = next(iter(complete))
        for bad in (None, True, "1", float("nan"), {"actual": 1}):
            incomplete = dict(complete)
            incomplete[key] = bad
            with self.subTest(final=bad):
                held, report, mappings = validation.advance(cohorts, [], incomplete, deadline(state), state)
                life = report["cohorts"][COHORT]["lifecycle"]
                self.assertEqual(life["next_action"], "recover_selected_finals")
                self.assertEqual(life["overdue_selected_finals"], 1)
                self.assertEqual(life["pending_final_games"], 1)
                self.assertEqual(life["blocking_games"], [dict(sport="NBA", fixture="future-0",
                                                             start=cards[0]["start"], stat="PTS", pending=1)])
                self.assertEqual(report["summary"]["overdue_selected_finals"], 1)
                self.assertEqual(held["trials"][COHORT]["plan"], original_plan)
                self.assertIsNone(held["trials"][COHORT]["assessment"])
                self.assertFalse(mappings)

        recovered, report, mappings = validation.advance(cohorts, [], complete, deadline(state), held)
        self.assertTrue(report["cohorts"][COHORT]["validated"])
        self.assertEqual(report["summary"]["overdue_selected_finals"], 0)
        self.assertEqual(recovered["trials"][COHORT]["plan"], original_plan)
        assessment = deepcopy(recovered["trials"][COHORT]["assessment"])
        corrected = dict(complete)
        corrected[key] = 1-corrected[key]
        invalid, report, mappings = validation.advance(cohorts, [], corrected, deadline(state), recovered)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "review_terminal_trial")
        self.assertEqual(invalid["trials"][COHORT]["status"], "invalidated")
        self.assertEqual(invalid["trials"][COHORT]["assessment"], assessment)
        self.assertFalse(mappings)

    def test_inactive_trials_settle_without_active_progress_or_overdue_alerts(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        held, report, _ = validation.advance(cohorts, [], {}, deadline(state), state, refresh_active=True)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["overdue_selected_finals"], 80)
        self.assertEqual(report["summary"]["overdue_selected_finals"], 0)
        self.assertEqual(report["summary"]["active_next_action_counts"], {})
        settled, report, _ = validation.advance(cohorts, [], finals(cards), deadline(state), held)
        self.assertEqual(settled["trials"][COHORT]["status"], "passed")
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "retain_verified_history")
        self.assertEqual(report["summary"]["validated"], 0)
        self.assertEqual(report["summary"]["verified_historical_passes"], 1)

        state, _, _ = validation.advance(cohorts, future(1), {}, NOW)
        _, report, _ = validation.advance(cohorts, [], {}, NOW, state, refresh_active=True)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "await_active_family")

    def test_failed_trial_diagnostic_cannot_offer_more_cases_to_retest_it(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        state, report, _ = validation.advance(cohorts, [], finals(cards, True), deadline(state), state)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "review_terminal_trial")
        original = deepcopy(state["trials"][COHORT])
        later = future(8, first=20, saved=deadline(state))
        state, report, mappings = validation.advance(cohorts, later, finals(cards, True), deadline(state), state)
        self.assertEqual(state["trials"][COHORT], original)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["trial_status"], "failed")
        self.assertFalse(mappings)

    def test_missing_training_and_unsupported_bins_have_specific_next_actions(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        _, report, mappings = validation.advance({}, [], finals(cards), deadline(state), state)
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "restore_training_evidence")
        self.assertFalse(mappings)
        rows = history(20)
        for row in rows:
            row["p"] = (int(row["pid"].split("-")[-1])+.5)/10
        state, report, _ = validation.advance({COHORT: rows}, future(1), {}, NOW)
        self.assertFalse(state["trials"])
        self.assertEqual(report["cohorts"][COHORT]["lifecycle"]["next_action"], "collect_probability_support")

    def test_blocking_game_diagnostic_is_bounded_and_preserves_total_counts(self):
        cohorts, cards = {COHORT: history()}, future(20, rows=3)
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        _, report, _ = validation.advance(cohorts, [], {}, deadline(state), state)
        life = report["cohorts"][COHORT]["lifecycle"]
        self.assertEqual(life["pending_final_games"], 17)
        self.assertEqual(len(life["blocking_games"]), 8)
        self.assertEqual(life["blocking_games_truncated"], 9)
        self.assertEqual(life["overdue_selected_finals"], 51)


if __name__ == "__main__":
    unittest.main()
