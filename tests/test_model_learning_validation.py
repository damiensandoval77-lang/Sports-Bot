"""Actual frozen-trial lifecycle, with hand-calculated probability outcomes."""
from copy import deepcopy
import datetime as dt
import json
import unittest

from learning import validation
from learning.feeds import stamp

NOW = dt.datetime(2026, 12, 18, 12, tzinfo=dt.timezone.utc)
COHORT = "v1|NBA PTS|A"


def card(game, player, start, saved=NOW, probability=.8, **changes):
    r = dict(sport="NBA", game=game, fixture=game, pid=player, player=player,
             team="BOS", stat="PTS", line=.5, side=1, p=probability,
             push_probability=0., chosen="A", probability_model="A",
             probability_side=1, probability_line=.5, probability_cohort=COHORT,
             probability_revision=None, cohort=COHORT, source_model=None,
             capture=(saved-dt.timedelta(hours=1)).isoformat(),
             observed=(saved-dt.timedelta(hours=1)).isoformat(), saved=saved.isoformat(),
             start=start.isoformat(), reasons=["research only", "calibration pending"])
    r.update(changes)
    return r


def history(games=32, rows=10):
    result = []
    for g in range(games):
        start = NOW-dt.timedelta(days=games-g+2)
        for p in range(rows):
            result.append(dict(card(f"past-{g}", f"p-{p}", start,
                                    saved=start-dt.timedelta(minutes=30)), win=int(p < 6)))
    return result


def future(games=8, rows=10, first=0, saved=NOW):
    return [card(f"future-{g}", f"p-{p}", NOW+dt.timedelta(days=g+1), saved=saved)
            for g in range(first, first+games) for p in range(rows)]


def finals(cards, all_wins=False):
    return {(r["sport"], r["fixture"], stamp(r["start"]), r["team"], r["pid"], r["stat"]):
            1 if all_wins or int(r["pid"].split("-")[-1]) < 6 else 0 for r in cards}


def deadline(state):
    return stamp(state["trials"][COHORT]["plan"]["final_deadline"])


class ProspectiveValidationTests(unittest.TestCase):
    def test_active_empty_history_and_retired_models_are_distinct(self):
        old = "NFL REC|NFL_XGB_LGBM_V1"
        legacy = [dict(r, market="REC", stat="REC", cohort=old,
                       model="NFL_XGB_LGBM_V1") for r in history()]
        state, report, mappings = validation.advance({old: legacy}, future(), {}, NOW)
        self.assertFalse(state["trials"])
        self.assertEqual(report["summary"]["active_cohorts"], 1)
        self.assertEqual(report["summary"]["historical_only"], 1)
        self.assertEqual(report["cohorts"][COHORT]["train"], 0)
        self.assertFalse(report["cohorts"][old]["active"])
        self.assertEqual(report["cohorts"][old]["status"], "historical_only")
        self.assertFalse(mappings)

    def test_two_phase_freeze_has_no_early_pass_and_exact_hand_math(self):
        cohorts, cards = {COHORT: history()}, future()
        before = deepcopy((cohorts, cards))
        empty, _, f = validation.advance(cohorts, [], {}, NOW)
        self.assertFalse(empty["trials"])
        state, report, f = validation.advance(cohorts, cards, {}, NOW, empty)
        self.assertEqual((cohorts, cards), before)
        trial = state["trials"][COHORT]
        self.assertEqual(trial["training"]["samples"], 320)
        self.assertEqual(trial["training"]["games"], 32)
        self.assertEqual(trial["plan"]["samples"], 80)  # complete eighth game, not the 50th row
        self.assertEqual(trial["plan"]["game_count"], 8)
        expected = (192+30*.8)/(320+30)
        self.assertAlmostEqual(next(iter(trial["decisions"].values()))["calibrated_probability"], expected)
        self.assertFalse(report["cohorts"][COHORT]["validated"])
        self.assertFalse(f)
        state, waiting, f = validation.advance(cohorts, [], finals(cards), deadline(state)-dt.timedelta(seconds=1), state)
        self.assertIsNone(state["trials"][COHORT]["assessment"])
        self.assertFalse(f)
        state, report, f = validation.advance(cohorts, [], finals(cards), deadline(state), state)
        result = report["cohorts"][COHORT]
        self.assertTrue(result["validated"])
        self.assertEqual(result["status"], "passed")
        self.assertAlmostEqual(result["raw_brier"], .28)
        self.assertAlmostEqual(result["adjusted_brier"], .6*(1-expected)**2+.4*expected**2)
        self.assertAlmostEqual(f[COHORT](.8), expected)
        self.assertIsNone(f[COHORT](.6))
        self.assertEqual(result["tested"], 80)
        self.assertEqual(result["tested_games"], 8)
        self.assertEqual(json.loads(json.dumps(state)), state)

    def test_fixed_sample_ignores_outcomes_and_failures_never_expand(self):
        cohorts, cards = {COHORT: history()}, future()
        a, _, _ = validation.advance(cohorts, cards, {}, NOW)
        b, _, _ = validation.advance(cohorts, cards[::-1], finals(cards, True), NOW)
        self.assertEqual(a["trials"][COHORT]["plan"], b["trials"][COHORT]["plan"])
        state, report, f = validation.advance(cohorts, [], finals(cards, True), deadline(a), a)
        self.assertEqual(report["cohorts"][COHORT]["status"], "failed")
        self.assertFalse(f)
        original = deepcopy(state["trials"][COHORT])
        later = future(8, first=20, saved=deadline(a))
        advanced, _, f = validation.advance(cohorts, later, finals(cards, True), deadline(a), state)
        self.assertEqual(advanced["trials"][COHORT], original)
        self.assertFalse(f)

    def test_voids_are_explicit_and_never_replaced_to_meet_minimum(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        resolved = finals(cards)
        for key in list(resolved)[-10:]:
            resolved[key] = "excluded"
        state, report, f = validation.advance(cohorts, [], resolved, deadline(state), state)
        row = report["cohorts"][COHORT]
        self.assertEqual((row["tested"], row["tested_games"], row["excluded"]), (70, 7, 10))
        self.assertEqual(row["status"], "insufficient_final_sample")
        self.assertFalse(f)
        self.assertEqual(row["requirements"]["holdout_games_needed"], 1)

    def test_missing_or_mismatched_finals_cannot_be_inferred(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        resolved = finals(cards)
        key, actual = next(iter(resolved.items()))
        del resolved[key]
        resolved[(*key[:3], "NYK", *key[4:])] = actual
        held, report, f = validation.advance(cohorts, [], resolved, deadline(state), state)
        self.assertEqual(report["cohorts"][COHORT]["pending"], 1)
        self.assertIsNone(held["trials"][COHORT]["assessment"])
        self.assertFalse(f)
        for invalid in (None, "0", True, float("nan")):
            resolved[key] = invalid
            _, report, f = validation.advance(cohorts, [], resolved, deadline(state), state)
            self.assertEqual(report["cohorts"][COHORT]["pending"], 1)
            self.assertFalse(f)

    def test_final_correction_invalidates_pass_without_refit(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        state, _, _ = validation.advance(cohorts, [], finals(cards), deadline(state), state)
        original = deepcopy(state["trials"][COHORT]["assessment"])
        missing = finals(cards);missing.pop(next(iter(missing)))
        waiting, report, f = validation.advance(cohorts, [], missing, deadline(state), state)
        self.assertEqual(waiting["trials"][COHORT]["status"], "passed")
        self.assertFalse(report["cohorts"][COHORT]["validated"])
        self.assertFalse(f)
        corrected = finals(cards); key = next(iter(corrected)); corrected[key] = 1-corrected[key]
        invalid, report, f = validation.advance(cohorts, [], corrected, deadline(state), state)
        self.assertEqual(report["cohorts"][COHORT]["status"], "invalidated")
        self.assertFalse(f)
        self.assertEqual(invalid["trials"][COHORT]["assessment"], original)
        restored, _, f = validation.advance(cohorts, [], finals(cards), deadline(state), invalid)
        self.assertEqual(restored["trials"][COHORT]["status"], "invalidated")
        self.assertFalse(f)

    def test_training_correction_is_not_a_new_training_attempt(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        original = deepcopy(state["trials"][COHORT]["mapping"])
        changed = deepcopy(cohorts);changed[COHORT][0]["win"] = 1-changed[COHORT][0]["win"]
        state, report, f = validation.advance(changed, [], finals(cards), deadline(state), state)
        self.assertEqual(report["cohorts"][COHORT]["status"], "invalidated")
        self.assertEqual(state["trials"][COHORT]["mapping"], original)
        self.assertIsNone(state["trials"][COHORT]["assessment"])
        self.assertFalse(f)

    def test_missing_training_receipt_withholds_and_contract_change_invalidates(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        state, _, _ = validation.advance(cohorts, [], finals(cards), deadline(state), state)
        original = deepcopy(state["trials"][COHORT]["assessment"])
        for absent in ({}, {COHORT: cohorts[COHORT][1:]}):
            waiting, report, f = validation.advance(absent, [], finals(cards), deadline(state), state)
            row = report["cohorts"][COHORT]
            self.assertEqual(row["status"], "evidence_unavailable")
            self.assertFalse(row["validated"])
            self.assertFalse(f)
            self.assertEqual(waiting["trials"][COHORT]["assessment"], original)
            _, restored, f = validation.advance(cohorts, [], finals(cards), deadline(state), waiting)
            self.assertTrue(restored["cohorts"][COHORT]["validated"])
            self.assertIn(COHORT, f)
        for change in (dict(line=1.5, probability_line=1.5), dict(side=-1, probability_side=-1), dict(artifact="changed-original-artifact")):
            changed = deepcopy(cohorts); changed[COHORT][0].update(change)
            _, report, f = validation.advance(changed, [], finals(cards), deadline(state), state)
            self.assertEqual(report["cohorts"][COHORT]["status"], "invalidated")
            self.assertFalse(f)

    def test_restore_rejects_future_or_corrupt_training_plan_and_outcomes(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        with self.assertRaises(ValueError):
            validation.advance(cohorts, [], {}, NOW-dt.timedelta(seconds=1), state)
        for part in ("mapping", "training", "plan", "decisions"):
            bad = deepcopy(state);trial = bad["trials"][COHORT]
            if part == "mapping":trial[part]["bins"]["8"]["wins"] += 1
            if part == "training":trial[part]["rows"][0]["win"] = 1-trial[part]["rows"][0]["win"]
            if part == "plan":trial[part]["case_ids"].pop()
            if part == "decisions":next(iter(trial[part].values()))["raw_probability"] = .99
            with self.subTest(part=part), self.assertRaises(ValueError):
                validation.advance(cohorts, [], {}, NOW, bad)
        settled, _, _ = validation.advance(cohorts, [], finals(cards), deadline(state), state)
        bad = deepcopy(settled);bad["trials"][COHORT]["assessment"]["raw_brier"] = 0
        with self.assertRaises(ValueError):
            validation.advance(cohorts, [], finals(cards), deadline(state), bad)

    def test_retired_verified_pass_is_not_counted_as_active_validation(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        state, _, _ = validation.advance(cohorts, [], finals(cards), deadline(state), state)
        _, report, mappings = validation.advance(cohorts, [], finals(cards), deadline(state), state, refresh_active=True)
        self.assertEqual(report["summary"]["validated"], 0)
        self.assertEqual(report["summary"]["verified_historical_passes"], 1)
        self.assertFalse(report["cohorts"][COHORT]["active"])
        self.assertIn(COHORT, mappings)

    def test_empty_restore_preserves_inventory_but_final_empty_board_clears_it(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        restored, report, _ = validation.advance(cohorts, [], {}, NOW, state)
        self.assertTrue(report["cohorts"][COHORT]["active"])
        cleared, report, _ = validation.advance(cohorts, [], {}, NOW, restored, refresh_active=True)
        self.assertFalse(report["cohorts"][COHORT]["active"])
        self.assertEqual(cleared["trials"], state["trials"])
        self.assertEqual(report["summary"]["active_cohorts"], 0)

    def test_one_fixture_cannot_be_restored_as_eight_independent_games(self):
        cards = future(games=1, rows=80)
        state, report, _ = validation.advance({COHORT: history()}, cards, {}, NOW)
        self.assertEqual(report["cohorts"][COHORT]["holdout_games"], 1)
        self.assertIsNone(state["trials"][COHORT]["plan"])
        for n, case in enumerate(state["trials"][COHORT]["decisions"].values()):
            case["game_key"] = "fabricated-cluster-"+str(n//10)
            case["id"] = validation._digest({k:v for k,v in case.items() if k != "id"})
        with self.assertRaisesRegex(ValueError, "canonical identity"):
            validation.advance({COHORT: history()}, [], {}, NOW, state)

    def test_missed_plan_window_invalidates_only_its_trial(self):
        state, _, _ = validation.advance({COHORT: history()}, future(), {}, NOW)
        when = deadline(state)
        trial = state["trials"][COHORT]
        trial["plan"], trial["status"] = None, "collecting_future_decisions"
        other = "v1|NBA AST|A"
        state, report, f = validation.advance({COHORT: history(), other: []}, [], {}, when, state)
        self.assertEqual(report["cohorts"][COHORT]["status"], "invalidated")
        self.assertEqual(report["cohorts"][COHORT]["reason"], "prospective selection window missed")
        self.assertIn(other, report["cohorts"])
        self.assertFalse(f)

    def test_invalid_clock_binding_revision_and_stale_source_never_enroll(self):
        base = future(games=1, rows=1)[0]
        bad_changes = [dict(p=None), dict(p=True), dict(p=float("nan")),
                       dict(push_probability=None), dict(push_probability=.3),
                       dict(probability_line=1.5), dict(probability_side=-1),
                       dict(probability_model="B"), dict(probability_revision="new-unverified-grid"),
                       dict(reasons=["old line"]), dict(start=NOW.isoformat()),
                       dict(saved=(NOW-dt.timedelta(seconds=1)).isoformat()),
                       dict(capture=(NOW+dt.timedelta(seconds=1)).isoformat()),
                       dict(observed=(NOW+dt.timedelta(seconds=1)).isoformat())]
        for change in bad_changes:
            with self.subTest(change=change):
                state, _, f = validation.advance({COHORT: history()}, [dict(base, **change)], {}, NOW)
                self.assertTrue(all(not t["decisions"] for t in state["trials"].values()))
                self.assertFalse(f)
        state, _, _ = validation.advance({COHORT: history()}, [base], {}, NOW)
        saved = next(iter(state["trials"][COHORT]["decisions"].values()))
        self.assertEqual(saved["capture"], base["capture"])  # old raw receipt remains old
        self.assertEqual(saved["enrolled_at"], NOW.isoformat())

    def test_first_unsupported_or_ambiguous_decision_is_not_replaced(self):
        cohorts = {COHORT: history()}
        first = future(games=1, rows=1)[0]
        unsupported = dict(first, p=.6)
        state, _, _ = validation.advance(cohorts, [unsupported], {}, NOW)
        later = dict(first, capture=(NOW+dt.timedelta(minutes=1)).isoformat(),
                     observed=(NOW+dt.timedelta(minutes=1)).isoformat(),
                     saved=(NOW+dt.timedelta(minutes=1)).isoformat())
        state, report, _ = validation.advance(cohorts, [later], {}, NOW+dt.timedelta(minutes=1), state)
        self.assertEqual(report["cohorts"][COHORT]["holdout"], 0)
        self.assertEqual(next(iter(state["trials"][COHORT]["decisions"].values()))["raw_probability"], .6)
        conflict = dict(first, line=1.5, probability_line=1.5)
        state, report, _ = validation.advance(cohorts, [first, conflict], {}, NOW)
        self.assertEqual(report["cohorts"][COHORT]["enrollment_exclusions"], {"ambiguous_first_decision":1})
        restored, _, _ = validation.advance(cohorts, [], {}, NOW, state)
        self.assertEqual(restored["trials"], state["trials"])

    def test_training_minima_and_twelve_hour_embargo_are_unchanged(self):
        for rows, permitted in ((history(20)[:-1], False), (history(19, 20), False), (history(20), True)):
            state, _, _ = validation.advance({COHORT: rows}, future(1, 1), {}, NOW)
            self.assertEqual(bool(state["trials"]), permitted)
        rows = history(); last = NOW-dt.timedelta(hours=6)
        for r in rows[-10:]:
            r.update(start=last.isoformat(), capture=(last-dt.timedelta(hours=1)).isoformat(),
                     observed=(last-dt.timedelta(hours=1)).isoformat(), saved=(last-dt.timedelta(minutes=30)).isoformat())
        near = card("near", "p", NOW+dt.timedelta(hours=5))
        boundary = card("eligible", "p", NOW+dt.timedelta(hours=6))
        state, _, _ = validation.advance({COHORT: rows}, [near, boundary], {}, NOW)
        self.assertEqual([r["fixture"] for r in state["trials"][COHORT]["decisions"].values()], ["eligible"])

    def test_empty_probability_support_waits_before_freezing_a_trial(self):
        rows = history(20)
        for row in rows:row["p"] = (int(row["pid"].split("-")[-1])+.5)/10
        state, report, f = validation.advance({COHORT: rows}, future(1, 1), {}, NOW)
        self.assertFalse(state["trials"])
        self.assertEqual(report["cohorts"][COHORT]["status"], "awaiting_probability_support")
        self.assertEqual(report["cohorts"][COHORT]["requirements"]["examples_needed_for_first_supported_bin"], 5)
        self.assertFalse(f)
        added = [dict(r, game="extra-"+r["game"], fixture="extra-"+r["fixture"]) for r in rows[:50]]
        when = NOW+dt.timedelta(minutes=1)
        state, report, _ = validation.advance({COHORT: rows+added}, future(1, 1, saved=when), {}, when, state)
        self.assertEqual(state["trials"][COHORT]["training"]["samples"], 250)
        self.assertTrue(state["trials"][COHORT]["mapping"]["bins"])
        self.assertEqual(report["cohorts"][COHORT]["holdout"], 1)

    def test_positive_pooled_gain_does_not_bypass_game_stability(self):
        cohorts, cards = {COHORT: history()}, future()
        state, _, _ = validation.advance(cohorts, cards, {}, NOW)
        results = finals(cards)
        for key in results:
            if key[1] == "future-7":results[key] = 1
        _, report, f = validation.advance(cohorts, [], results, deadline(state), state)
        row = report["cohorts"][COHORT]
        self.assertGreater(row["improvement"], .001)
        self.assertFalse(row["stability_guard_passed"])
        self.assertLessEqual(row["game_mean_gain"], 2.6*row["game_standard_error"])
        self.assertEqual(row["status"], "failed")
        self.assertFalse(f)

    def test_pushes_are_scored_as_nonwins_not_removed(self):
        cards = [dict(r, line=1., probability_line=1., push_probability=.05) for r in future()]
        state, _, _ = validation.advance({COHORT: history()}, cards, {}, NOW)
        outcomes = {}
        for r in cards:
            p = int(r["pid"].split("-")[-1])
            outcomes[(r["sport"], r["fixture"], stamp(r["start"]), r["team"], r["pid"], r["stat"])] = 2 if p<6 else 1 if p==9 else 0
        _, report, _ = validation.advance({COHORT: history()}, [], outcomes, deadline(state), state)
        row = report["cohorts"][COHORT]
        self.assertEqual((row["tested"], row["pushes"], row["excluded"]), (80, 8, 0))
        self.assertAlmostEqual(row["raw_brier"], .28)


if __name__ == "__main__":
    unittest.main()
