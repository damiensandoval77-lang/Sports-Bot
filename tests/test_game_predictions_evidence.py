from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest

from game_predictions import evidence, markets

BASE = datetime(2026, 12, 1, tzinfo=timezone.utc)
TEST_POLICY = dict(train_games=2, train_dates=2, future_games=3, future_scoreable_games=3,
                   future_dates=3, max_per_date=1, bootstrap_draws=100)


def game(game_id, day, captured, model="NBA_GAME_V1"):
    return dict(sport="NBA", game_id=game_id, start=(BASE + timedelta(days=day)).isoformat(),
                home="BOS", away="MIA", captured_at=captured.isoformat(), status="ready", model=model,
                projection=dict(home_score=105, away_score=100, total=205, home_margin=5),
                distribution=dict(draws=100, margin_counts={"5": 100}, total_counts={"205": 100}))


def price(forecast, market="moneyline", line=None):
    row = {key: forecast[key] for key in ("sport", "game_id", "start", "home", "away")}
    row.update(market=market, line=line, book="Test Book", source="https://example.test/odds",
               observed_at=forecast["captured_at"], captured_at=forecast["captured_at"],
               period="full_game", includes_overtime=True, draw_rule="push",
               sides={"over": 2, "under": 2} if market == "total" else {"home": 2, "away": 2})
    return row


def final(forecast, home=110, away=100):
    row = {key: forecast[key] for key in ("sport", "game_id", "start", "home", "away")}
    observed = markets.moment(forecast["start"]) + timedelta(hours=4)
    row.update(status="final", home_score=home, away_score=away,
               observed_at=observed.isoformat(), completed_at=observed.isoformat(), source="https://example.test/final")
    return row


def run(state, forecasts, quotes, finals, clock, testing=False):
    return evidence.advance(state, forecasts, quotes, finals, clock,
                            _requirements=TEST_POLICY if testing else None)


def study(future_wins=True):
    training = [game("train1", 1, BASE), game("train2", 2, BASE)]
    state, _ = run(None, training, [price(f) for f in training], [], BASE, True)
    training_finals = [final(f) for f in training]
    registered = BASE + timedelta(days=3)
    state, report = run(state, [], [], training_finals, registered, True)
    capture = registered + timedelta(hours=1)
    future = [game("future" + str(i), i + 4, capture) for i in range(3)]
    state, report = run(state, future, [price(f) for f in future], training_finals, capture, True)
    future_finals = [final(f, home=110 if future_wins else 90) for f in future]
    all_finals = training_finals + future_finals
    first_seen = BASE + timedelta(days=7)
    state, report = run(state, [], [], all_finals, first_seen, True)
    return state, report, all_finals


class ImmutableGameEvidence(unittest.TestCase):
    def test_freeze_restart_and_refresh_do_not_rewrite_or_double_count(self):
        f = game("one", 1, BASE)
        state, first = run(None, [f], [price(f)], [], BASE)
        original = deepcopy(next(iter(state["entries"].values()))["forecast"])
        later = deepcopy(f)
        later["captured_at"] = (BASE + timedelta(hours=1)).isoformat()
        later["projection"] = dict(home_score=120, away_score=100, total=220, home_margin=20)
        state, report = run(state, [later], [price(later)], [], BASE + timedelta(hours=1))
        self.assertEqual(report["counts"]["frozen_forecasts"], 1)
        self.assertEqual(next(iter(state["entries"].values()))["forecast"], original)
        self.assertEqual(report["current"][0]["projection"]["home_score"], 105)
        same, same_report = run(state, [later], [price(later)], [], BASE + timedelta(hours=1))
        self.assertEqual(same, state)
        self.assertEqual(same_report, report)
        self.assertEqual(f, original)

    def test_postgame_cannot_backfill_forecast_or_market(self):
        f = game("past", 1, BASE)
        state, report = run(None, [f], [price(f)], [final(f)], BASE + timedelta(days=2))
        self.assertEqual(report["counts"]["frozen_forecasts"], 0)
        self.assertIn("forecast must be observed before game start", report["rejected_inputs"])

    def test_live_missing_and_future_observed_finals_never_grade(self):
        f = game("one", 1, BASE)
        state, _ = run(None, [f], [price(f)], [], BASE)
        clock = BASE + timedelta(days=2)
        for change in [dict(status="live"), dict(observed_at=(clock + timedelta(hours=1)).isoformat()), dict(source=""), dict(home_score=-1)]:
            with self.subTest(change=change):
                _, report = run(state, [], [], [{**final(f), **change}], clock)
                self.assertEqual(report["results"][0]["status"], "pending_final")
                self.assertEqual(report["counts"]["overdue"], 1)
                self.assertEqual(report["markets"], {})

    def test_verified_final_grades_original_line_and_projection(self):
        f = game("one", 1, BASE)
        q = price(f, "spread", -4.5)
        state, _ = run(None, [f], [q], [], BASE)
        late = {**q, "line": -10.5, "observed_at": (BASE + timedelta(hours=1)).isoformat(), "captured_at": (BASE + timedelta(hours=1)).isoformat()}
        state, _ = run(state, [], [late], [], BASE + timedelta(hours=1))
        state, report = run(state, [], [], [final(f, home=105)], BASE + timedelta(days=2))
        grade = report["results"][0]["grades"]["spread"]["first"]
        self.assertEqual(grade["line"], -4.5)
        self.assertEqual(grade["outcome"], "win")
        self.assertEqual(report["projection_accuracy"]["NBA|NBA_GAME_V1"]["score_mae"], 0)
        self.assertEqual(report["results"][0]["markets"]["spread"]["closing_observation"]["line_movement"], 6)
        self.assertIsNone(report["results"][0]["markets"]["spread"]["closing_observation"]["price_clv"])

    def test_quote_only_can_later_acquire_separate_first_priced_evidence(self):
        f = game("one", 1, BASE)
        q = price(f, "total", 210)
        q["sides"] = None
        state, _ = run(None, [f], [q], [], BASE)
        original = deepcopy(next(iter(state["entries"].values()))["markets"]["total"]["first"])
        later = price(f, "total", 211.5)
        later.update(observed_at=(BASE + timedelta(hours=1)).isoformat(), captured_at=(BASE + timedelta(hours=1)).isoformat())
        state, report = run(state, [], [later], [], BASE + timedelta(hours=1))
        bundle = next(iter(state["entries"].values()))["markets"]["total"]
        self.assertEqual(bundle["first"], original)
        self.assertEqual(bundle["paired"]["line"], 211.5)
        self.assertEqual(report["counts"]["frozen_forecasts"], 1)

    def test_source_conflict_and_reschedule_cannot_count_twice(self):
        f = game("one", 1, BASE)
        state, _ = run(None, [f], [price(f)], [], BASE)
        changed = {**f, "start": (BASE + timedelta(days=2)).isoformat()}
        state, report = run(state, [changed], [price(changed)], [], BASE + timedelta(hours=1))
        self.assertEqual(report["counts"]["frozen_forecasts"], 1)
        self.assertTrue(next(iter(state["entries"].values()))["invalidated"])
        _, report = run(state, [], [], [final(f), final(f, home=111)], BASE + timedelta(days=3))
        self.assertEqual(report["results"][0]["status"], "conflicting_final")

    def test_same_time_ambiguous_forecast_and_quote_are_not_selected(self):
        f = game("one", 1, BASE)
        conflict = deepcopy(f)
        conflict["projection"].update(home_score=110, total=210, home_margin=10)
        state, report = run(None, [f, conflict], [price(f)], [], BASE)
        self.assertEqual(report["counts"]["frozen_forecasts"], 0)
        q = price(f, "total", 205)
        state, report = run(None, [f], [q, {**q, "line": 210}], [], BASE)
        self.assertEqual(report["current"][0]["markets"], {})

    def test_recorded_comparison_tampering_is_rejected(self):
        f = game("one", 1, BASE)
        state, _ = run(None, [f], [price(f)], [], BASE)
        next(iter(state["entries"].values()))["markets"]["moneyline"]["first"]["outcomes"]["home"]["win_probability"] = .5
        with self.assertRaisesRegex(ValueError, "integrity"):
            run(state, [], [], [], BASE + timedelta(hours=1))

    def test_unquoted_winner_forecast_still_grades_without_inventing_prices(self):
        f = game("one", 1, BASE)
        state, _ = run(None, [f], [], [], BASE)
        _, report = run(state, [], [], [final(f)], BASE + timedelta(days=2))
        self.assertEqual(report["results"][0]["winner_grade"]["outcome"], "win")
        self.assertEqual(report["projection_accuracy"]["NBA|NBA_GAME_V1"]["winner_hit_rate"], 1)
        self.assertEqual(report["markets"], {})
        self.assertEqual(report["validation"]["registered"], 0)

    def test_availability_hold_remains_diagnostic_not_validation_evidence(self):
        f = {**game("one", 1, BASE), "availability_hold": True}
        _, report = run(None, [f], [price(f)], [], BASE)
        self.assertEqual(report["counts"]["frozen_forecasts"], 0)
        self.assertIn("forecast availability hold; diagnostic only", report["rejected_inputs"])

    def test_same_source_timestamp_correction_cannot_silently_change_quote(self):
        f = game("one", 1, BASE)
        q = price(f, "spread", -4.5)
        state, _ = run(None, [f], [q], [], BASE)
        state, report = run(state, [], [{**q, "line": -5.5}], [], BASE + timedelta(hours=1))
        entry = next(iter(state["entries"].values()))
        self.assertTrue(entry["invalidated"])
        self.assertEqual(entry["markets"]["spread"]["first"]["line"], -4.5)

    def test_void_requires_explicit_verified_source_record(self):
        f = game("one", 1, BASE)
        state, _ = run(None, [f], [price(f)], [], BASE)
        void = {**final(f), "status": "void", "home_score": None, "away_score": None, "reason": "verified cancellation"}
        _, report = run(state, [], [], [void], BASE + timedelta(days=2))
        self.assertEqual(report["results"][0]["status"], "pending_final")
        void["void_verified"] = True
        _, report = run(state, [], [], [void], BASE + timedelta(days=2))
        self.assertEqual(report["results"][0]["status"], "void")
        self.assertEqual(report["markets"], {})


class ProspectiveGameValidation(unittest.TestCase):
    def test_registration_and_fixed_future_sample_wait_for_grace_then_pass(self):
        state, report, finals = study()
        key = "NBA|moneyline|NBA_GAME_V1"
        row = report["validation"]["cohorts"][key]
        self.assertEqual(row["status"], "collecting_future")
        self.assertTrue(row["selection_complete"])
        self.assertEqual(row["future_games"], 3)
        self.assertEqual(row["future_resolved"], 3)
        self.assertFalse(row["validated"])
        clock = BASE + timedelta(days=8)
        next_game = game("next", 10, clock)
        state, report = run(state, [next_game], [price(next_game)], finals, clock, True)
        row = report["validation"]["cohorts"][key]
        self.assertEqual(row["status"], "passed")
        self.assertTrue(row["promotion_authorized"])
        self.assertFalse(row["calibrated"])
        self.assertTrue(row["assessment"]["checks"]["date_block_lower_bound"])
        self.assertFalse(report["automatic_wagers"])
        self.assertEqual(len(state["trials"][key]["selected"]), 3)

    def test_missing_final_withdraws_and_identical_restoration_recovers(self):
        state, _, finals = study()
        clock = BASE + timedelta(days=8)
        next_game = game("next", 10, clock)
        state, _ = run(state, [next_game], [], finals, clock, True)
        key = "NBA|moneyline|NBA_GAME_V1"
        state, report = run(state, [next_game], [], finals[:-1], clock + timedelta(hours=1), True)
        self.assertEqual(report["validation"]["cohorts"][key]["status"], "authority_withdrawn")
        self.assertFalse(report["validation"]["cohorts"][key]["promotion_authorized"])
        state, report = run(state, [next_game], [], finals, clock + timedelta(hours=2), True)
        self.assertTrue(report["validation"]["cohorts"][key]["promotion_authorized"])

    def test_corrected_final_permanently_invalidates_trial_preserving_original(self):
        state, _, finals = study()
        clock = BASE + timedelta(days=8)
        next_game = game("next", 10, clock)
        state, _ = run(state, [next_game], [], finals, clock, True)
        original = deepcopy(state)
        revised = deepcopy(finals)
        revised[-1]["home_score"] = 90
        state, report = run(state, [next_game], [], revised, clock + timedelta(hours=1), True)
        key = "NBA|moneyline|NBA_GAME_V1"
        self.assertEqual(report["validation"]["cohorts"][key]["status"], "invalidated")
        for uid, entry in original["entries"].items():
            self.assertEqual(state["entries"][uid]["forecast"], entry["forecast"])
            self.assertEqual(state["entries"][uid]["final_original"], entry["final_original"])
        _, report = run(state, [next_game], [], finals, clock + timedelta(hours=2), True)
        self.assertFalse(report["validation"]["cohorts"][key]["validated"])

    def test_failed_trial_cannot_grow_until_it_passes(self):
        state, _, finals = study(False)
        clock = BASE + timedelta(days=8)
        state, report = run(state, [], [], finals, clock, True)
        key = "NBA|moneyline|NBA_GAME_V1"
        original = deepcopy(state["trials"][key])
        self.assertEqual(original["status"], "failed")
        more = [game("later" + str(i), 10 + i, clock) for i in range(5)]
        state, _ = run(state, more, [price(f) for f in more], finals, clock, True)
        state, report = run(state, [], [], finals + [final(f) for f in more], BASE + timedelta(days=16), True)
        self.assertEqual(state["trials"][key], original)
        self.assertEqual(report["validation"]["cohorts"][key]["future_games"], 3)

    def test_new_revision_and_other_markets_do_not_inherit_pass(self):
        state, _, finals = study()
        clock = BASE + timedelta(days=8)
        new = game("next", 10, clock, "NBA_GAME_V2")
        state, report = run(state, [new], [price(new)], finals, clock, True)
        old = report["validation"]["cohorts"]["NBA|moneyline|NBA_GAME_V1"]
        new_cohort = report["validation"]["cohorts"]["NBA|moneyline|NBA_GAME_V2"]
        self.assertTrue(old["validated"])
        self.assertFalse(old["promotion_authorized"])
        self.assertFalse(new_cohort["validated"])
        self.assertEqual(new_cohort["train_games"], 0)
        self.assertEqual(report["validation"]["promotion_authorized"], 0)

    def test_test_threshold_state_cannot_be_loaded_in_production(self):
        state, _, _ = study()
        with self.assertRaisesRegex(ValueError, "immutable policy"):
            run(state, [], [], [], BASE + timedelta(days=8))

    def test_explicit_engine_version_keeps_authority_without_new_fixtures(self):
        state, _, finals = study()
        clock = BASE + timedelta(days=8)
        state, report = evidence.advance(state, [], [], finals, clock,
            active_models={"NBA": "NBA_GAME_V1"}, _requirements=TEST_POLICY)
        key = "NBA|moneyline|NBA_GAME_V1"
        self.assertTrue(report["validation"]["cohorts"][key]["promotion_authorized"])
        _, report = evidence.advance(state, [], [], finals, clock,
            active_models={"NBA": "NBA_GAME_V2"}, _requirements=TEST_POLICY)
        self.assertFalse(report["validation"]["cohorts"][key]["promotion_authorized"])
        self.assertFalse(report["validation"]["cohorts"]["NBA|moneyline|NBA_GAME_V2"]["validated"])

    def test_no_future_result_backfill_into_selected_sample(self):
        training = [game("train1", 1, BASE), game("train2", 2, BASE)]
        state, _ = run(None, training, [price(f) for f in training], [], BASE, True)
        finals = [final(f) for f in training]
        state, _ = run(state, [], [], finals, BASE + timedelta(days=3), True)
        retrospective = game("missed", 4, BASE + timedelta(days=3))
        state, report = run(state, [retrospective], [price(retrospective)], finals + [final(retrospective)], BASE + timedelta(days=5), True)
        self.assertEqual(report["validation"]["cohorts"]["NBA|moneyline|NBA_GAME_V1"]["future_games"], 0)

    def test_enrollment_caps_and_embargo_are_independent_of_outcomes(self):
        training = [game("train1", 1, BASE), game("train2", 2, BASE)]
        state, _ = run(None, training, [price(f) for f in training], [], BASE, True)
        finals = [final(f) for f in training]
        registered = BASE + timedelta(days=3)
        state, _ = run(state, [], [], finals, registered, True)
        future = [game("same" + str(i), 4, registered) for i in range(3)]
        early = game("embargo", 3.25, registered)
        state, report = run(state, future + [early], [price(f) for f in future + [early]], finals, registered, True)
        self.assertEqual(report["validation"]["cohorts"]["NBA|moneyline|NBA_GAME_V1"]["future_games"], 1)

    def test_saved_duplicate_enrollment_receipt_is_rejected(self):
        state, _, finals = study()
        trial = state["trials"]["NBA|moneyline|NBA_GAME_V1"]
        trial["selected"][1] = trial["selected"][0]
        with self.assertRaisesRegex(ValueError, "selection integrity"):
            run(state, [], [], finals, BASE + timedelta(days=8), True)


if __name__ == "__main__":
    unittest.main()
