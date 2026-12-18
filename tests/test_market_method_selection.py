"""Promotion requires exact current prospective evidence; fixtures are synthetic."""

import copy
import datetime as dt
import json
import unittest

from learning import market_learning as market
from learning import method_selection as selection

UTC = dt.timezone.utc
START = dt.datetime(2026, 9, 1, 12, tzinfo=UTC)
COHORT = "v1|NBA PTS|A"


def card(now, game="current", player="1", **changes):
    value = dict(sport="NBA", game=game, team="BOS", pid=str(player), player="Player "+str(player),
        stat="PTS", line=20.5, side=1, is_standard=True, bookmaker="prizepicks",
        source="prizepicks_partner", quote_id=f"pp-{game}-{player}", period="full_game",
        observed=now.isoformat(), capture=now.isoformat(), saved=now.isoformat(), start=(now+dt.timedelta(hours=1)).isoformat(),
        chosen="A", models=dict(A=25.0, B=24.5, C=25.2, D=24.8, E=25.1), revision="memory_1", cohort=COHORT,
        probability_cohort=COHORT, probability_side=1, probability_line=20.5,
        probability_model="A", p=.9, calibrated=.8, push_probability=0.0,
        reasons=[], context={"flags": []})
    value.update(changes)
    return value


def report(now, cards, mapping="mapping-v1", verified=True):
    trial = dict(protocol="frozen_prospective_calibration_v1", active=True, validated=verified,
        status="passed" if verified else "awaiting_training_evidence", assessment_status="passed",
        training_evidence={"verified": verified}, pending=0, tested=80, tested_games=10,
        train=250, train_games=22, trial_id="calibration-trial-v1", mapping_digest=mapping,
        assessment_digest="calibration-assessment-v1", training_digest="calibration-training-v1",
        plan_digest="calibration-plan-v1")
    for key in ("trial_id", "mapping_digest", "assessment_digest", "training_digest", "plan_digest"):
        trial[key] = selection._digest({"fixture-proof": trial[key]})
    return dict(schema="DAMES_LEARNING_V1", generated=now.isoformat(), cards=cards,
        calibration={COHORT: copy.deepcopy(trial)}, prediction_validation=dict(
            schema="DAMES_PREDICTION_VALIDATION_V1", generated=now.isoformat(),
            protocol="frozen_prospective_calibration_v1", cohorts={COHORT: trial}))


def quotes(cards):
    result = []
    for q in cards:
        value = {k: q[k] for k in ("sport", "game", "start", "pid", "team", "stat", "line", "period")}
        value.update(bookmaker="fanduel", source="authorized_provider_receipt", quote_id="book-"+q["quote_id"],
            identity_verified=True, observed_at=q["observed"], captured_at=q["capture"],
            over_odds=-700/3, under_odds=700/3)
        result.append(value)
    return dict(schema="DAMES_MARKET_QUOTES_V1", quotes=result)


def final(q, actual):
    return {(q["sport"], q["game"], dt.datetime.fromisoformat(q["start"]), q["team"], q["pid"], q["stat"]): actual}


def fixture():
    """Return training, frozen, settled, finals, complete time, train/future cards."""
    state, finals, training_cards = None, {}, []
    for game in range(20):
        at = START+dt.timedelta(days=game//3, hours=4*(game % 3))
        cards = [card(at, f"train-{game}", f"t-{game}-{i}") for i in range(10)]
        state, _ = market.build(at, report(at, cards), state, finals=finals, market_quotes=quotes(cards))
        training_cards.extend(cards)
        for i, q in enumerate(cards):
            finals.update(final(q, 25 if i < 7 else 15))
        trained = at+dt.timedelta(hours=2)
        state, _ = market.build(trained, report(trained, []), state, finals=finals)
    training = copy.deepcopy(state)
    future_cards = []
    for game in range(30):
        at = trained+dt.timedelta(days=1+game//2, hours=4*(game % 2))
        cards = [card(at, f"future-{game}", f"f-{game}-{i}") for i in range(10)]
        state, _ = market.build(at, report(at, cards), state, finals=finals, market_quotes=quotes(cards))
        future_cards.extend(cards)
    frozen = copy.deepcopy(state)
    for q in future_cards:
        finals.update(final(q, 25 if int(q["pid"].rsplit("-", 1)[1]) < 7 else 15))
    complete = max(dt.datetime.fromisoformat(p["final_deadline"]) for p in state["evaluations"].values())+dt.timedelta(seconds=1)
    state, _ = market.build(complete, report(complete, []), state, finals=finals)
    return training, frozen, state, finals, complete, training_cards, future_cards


class MethodSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (cls.training, cls.frozen, cls.settled, cls.finals, cls.now,
         cls.training_cards, cls.future_cards) = fixture()
        cls.calibrated = next(k for k in cls.settled["models"] if k.endswith("|calibrated"))
        cls.raw = next(k for k in cls.settled["models"] if k.endswith("|raw"))
        cls.state, cls.assessment = selection.build(cls.now, report(cls.now, []), cls.settled, finals=cls.finals)

    def current(self, *, state=None, ledger=None, finals=None, mapping="mapping-v1", enabled=True, **changes):
        now = self.now+dt.timedelta(minutes=1)
        q = card(now, **changes)
        r, saved = report(now, [q], mapping=mapping), quotes([q])
        market_state, _ = market.build(now, r, copy.deepcopy(self.settled if state is None else state),
            finals=self.finals if finals is None else finals, market_quotes=saved)
        original = copy.deepcopy(r)
        selected, public = selection.build(now, r, market_state,
            finals=self.finals if finals is None else finals, market_quotes=saved,
            ledger=self.state if ledger is None else ledger, enabled=enabled)
        self.assertEqual(r, original)
        return q, r, selected, public, now

    def test_training_registers_one_challenger_before_future_cases(self):
        for model in self.training["models"].values():
            declaration = model["method_selection"]
            self.assertEqual(declaration["selected_method"], "market")
            self.assertEqual(declaration["minimum_future"], dict(samples=200, games=30, days=14))
            self.assertEqual(declaration["comparison_methods"], ["model"])
            self.assertTrue(declaration["outcome_independent"])
            self.assertFalse(declaration["reassess_failed_sample"])
            self.assertEqual(model, self.settled["models"][model["cohort"]])

    def test_completed_sample_selects_market_without_rewriting_original_probability(self):
        q, r, state, public, now = self.current()
        decision = selection.decision_for_card(q, r, now, public)
        self.assertIsNotNone(decision)
        self.assertEqual(decision["selected_method"], "market")
        self.assertAlmostEqual(decision["selected_probability"], .7)
        self.assertEqual(decision["selected_push_probability"], 0)
        self.assertEqual(q["p"], .9)
        self.assertEqual(q["calibrated"], .8)
        self.assertTrue(decision["promoted"])
        self.assertEqual(len(state["assessments"]), 2)
        self.assertEqual(public["summary"]["production_authorized_cohorts"], 1)
        json.dumps((state, public), allow_nan=False)

    def test_baseline_override_preserves_evidence_and_eligible_fallback(self):
        q, r, state, public, now = self.current(enabled=False)
        decision = selection.decision_for_card(q, r, now, public)
        self.assertIs(public["enabled"], False)
        self.assertEqual(public["override_reason"], "operator_baseline_only")
        self.assertEqual(public["summary"]["production_authorized_cohorts"], 0)
        self.assertEqual(public["summary"]["promoted_decisions"], 0)
        self.assertEqual(decision["selected_method"], "model")
        self.assertEqual(decision["selected_probability"], q["calibrated"])
        self.assertTrue(decision["fallback"])
        self.assertFalse(decision["promoted"])
        self.assertIn("operator_baseline_only", decision["reasons"])
        for key in ("assessments", "invalidations", "events", "authority"):
            self.assertEqual(state[key], self.state[key])
        restored_state, restored = selection.build(now, r, self.settled,
            finals=self.finals, market_quotes=quotes([q]), ledger=state, enabled=True)
        self.assertEqual(restored_state, state)
        self.assertEqual(selection.decision_for_card(q, r, now, restored)["selected_method"], "market")
        _, _, _, blocked, _ = self.current(enabled=False, research_only=True)
        self.assertEqual(next(iter(blocked["decisions"].values()))["selected_method"], "pass")

    def test_baseline_override_still_assesses_completed_future_evidence(self):
        state, public = selection.build(self.now, report(self.now, []), self.settled,
            finals=self.finals, enabled=False)
        self.assertEqual(state, self.state)
        self.assertEqual(len(state["assessments"]), 2)
        self.assertEqual(public["summary"]["validated_cohorts"], 2)
        self.assertEqual(public["summary"]["production_authorized_cohorts"], 0)

    def test_cached_promoted_decision_requires_explicit_enabled_policy(self):
        q, r, _, public, now = self.current()
        self.assertIsNotNone(selection.decision_for_card(q, r, now, public))
        for enabled in (False, None, "true"):
            with self.subTest(enabled=enabled):
                cached = copy.deepcopy(public)
                if enabled is None:
                    cached.pop("enabled")
                else:
                    cached["enabled"] = enabled
                self.assertIsNone(selection.decision_for_card(q, r, now, cached))

    def test_calibration_flag_without_prospective_receipt_is_not_authority(self):
        now = self.now+dt.timedelta(minutes=1)
        q, r = card(now), report(now, [])
        r["cards"] = [q]
        r.pop("prediction_validation")
        _, public = selection.build(now, r, self.settled, finals=self.finals, market_quotes=quotes([q]), ledger=self.state)
        self.assertEqual(next(iter(public["decisions"].values()))["selected_method"], "pass")
        self.assertIsNone(selection.decision_for_card(q, r, now, public))
        self.assertEqual(public["summary"]["production_authorized_cohorts"], 0)

    def test_raw_comparison_cannot_authorize_calibrated_incumbent(self):
        raw_state = copy.deepcopy(self.settled)
        raw_state["models"].pop(self.calibrated)
        raw_state["evaluations"].pop(self.calibrated)
        raw_state["records"] = [r for r in raw_state["records"] if r["cohort"] == self.raw]
        q, r, _, public, now = self.current(state=raw_state)
        decision = selection.decision_for_card(q, r, now, public)
        self.assertEqual(decision["selected_method"], "model")
        self.assertTrue(decision["fallback"])

    def test_new_mapping_and_new_model_revision_require_their_own_evidence(self):
        for kwargs in (dict(mapping="mapping-v2"), dict(revision="memory_2")):
            with self.subTest(kwargs=kwargs):
                q, r, _, public, now = self.current(**kwargs)
                decision = selection.decision_for_card(q, r, now, public)
                self.assertEqual(decision["selected_method"], "model")
                self.assertFalse(decision["promoted"])
                if "mapping" in kwargs:
                    self.assertEqual(public["summary"]["production_authorized_cohorts"], 0)

    def test_missing_current_finals_withhold_authority_despite_saved_settlement(self):
        for q in (self.training_cards[0], self.future_cards[0]):
            with self.subTest(game=q["game"]):
                incomplete = dict(self.finals)
                incomplete.pop(next(iter(final(q, 25))))
                current, r, state, public, now = self.current(finals=incomplete)
                decision = selection.decision_for_card(current, r, now, public)
                self.assertEqual(decision["selected_method"], "model")
                self.assertEqual(public["cohorts"][self.calibrated]["status"], "evidence_unavailable")
                self.assertEqual(state["assessments"], self.state["assessments"])
                _, restored_report = selection.build(now, r, self.settled,
                    finals=self.finals, market_quotes=quotes([current]), ledger=state)
                self.assertEqual(selection.decision_for_card(current, r, now, restored_report)["selected_method"], "market")

    def test_corrected_final_invalidates_completed_authority_permanently(self):
        for q in (self.training_cards[0], self.future_cards[0]):
            with self.subTest(game=q["game"]):
                changed = dict(self.finals)
                changed.update(final(q, 15))
                current, r, state, public, now = self.current(finals=changed)
                self.assertEqual(public["cohorts"][self.calibrated]["status"], "invalidated")
                self.assertEqual(selection.decision_for_card(current, r, now, public)["selected_method"], "model")
                _, replay = selection.build(now, r, self.settled, finals=self.finals,
                    market_quotes=quotes([current]), ledger=state)
                self.assertEqual(replay["cohorts"][self.calibrated]["status"], "invalidated")

    def test_no_assessment_before_final_grace_or_with_any_missing_selected_final(self):
        plan = self.frozen["evaluations"][self.calibrated]
        early = dt.datetime.fromisoformat(plan["final_deadline"])-dt.timedelta(seconds=1)
        state, _ = market.build(early, report(early, []), self.frozen, finals=self.finals)
        ledger, public = selection.build(early, report(early, []), state, finals=self.finals)
        self.assertFalse(ledger["assessments"])
        self.assertEqual(public["cohorts"][self.calibrated]["status"], "awaiting_final_grace")
        missing = dict(self.finals)
        missing.pop(next(iter(final(self.future_cards[-1], 15))))
        ledger, public = selection.build(self.now, report(self.now, []), self.settled, finals=missing)
        self.assertFalse(ledger["assessments"])
        self.assertFalse(public["cohorts"][self.calibrated]["validated"])

    def test_failed_sample_cannot_be_retried_on_corrected_favorable_outcomes(self):
        negative = dict(self.finals)
        for q in self.future_cards:
            negative.update(final(q, 25))
        market_state, _ = market.build(self.now, report(self.now, []), self.frozen, finals=negative)
        ledger, public = selection.build(self.now, report(self.now, []), market_state, finals=negative)
        self.assertEqual(public["cohorts"][self.calibrated]["status"], "failed")
        _, replay = selection.build(self.now, report(self.now, []), self.settled, finals=self.finals, ledger=ledger)
        self.assertEqual(replay["cohorts"][self.calibrated]["status"], "invalidated")
        self.assertFalse(replay["cohorts"][self.calibrated]["validated"])

    def test_current_quote_loss_falls_back_to_calibrated_model(self):
        q, r, _, _, now = self.current()
        _, public = selection.build(now, r, self.settled, finals=self.finals, ledger=self.state)
        decision = selection.decision_for_card(q, r, now, public)
        self.assertEqual(decision["selected_method"], "model")
        self.assertTrue(decision["fallback"])
        self.assertIn("current_exact_market_reference_unavailable", decision["reasons"])

    def test_source_research_flag_and_upstream_hold_never_become_picks(self):
        for changes in (dict(research_only=True), dict(reasons=["model disagreement"]), dict(calibrated=.55)):
            with self.subTest(changes=changes):
                q, r, _, public, now = self.current(**changes)
                self.assertEqual(next(iter(public["decisions"].values()))["selected_method"], "pass")
                self.assertIsNone(selection.decision_for_card(q, r, now, public))

    def test_compact_pass_preserves_audit_identity_and_cannot_authorize(self):
        q, r, state, public, now = self.current(research_only=True)
        decision = next(iter(public["decisions"].values()))
        self.assertEqual(decision["schema"], "DAMES_METHOD_DECISION_V1")
        self.assertEqual(decision["version"], selection.VERSION)
        self.assertEqual(decision["generated"], now.isoformat())
        self.assertEqual(decision["contract"], selection.slip_learning._identity(q))
        self.assertEqual(decision["leg_id"], selection._digest(decision["contract"]))
        self.assertEqual(decision["binding_digest"], selection._binding(q, r))
        self.assertEqual(decision["selected_method"], "pass")
        self.assertTrue(decision["reasons"])
        for flag in ("eligible", "promoted", "fallback"):
            self.assertIs(decision[flag], False)
        for omitted in ("input", "calibration_proof", "selected_probability", "incumbent_probability",
                        "market_probability", "market_push_probability", "selected_push_probability",
                        "blend_weight", "reference_observed_at", "reference_quote_ids"):
            self.assertNotIn(omitted, decision)
        self.assertTrue(selection._valid_digest(decision))
        self.assertEqual(state["assessments"], self.state["assessments"])
        self.assertEqual(public["summary"]["selected_methods"], {"pass": 1})
        self.assertEqual(public["summary"]["promoted_decisions"], 0)
        self.assertIsNone(selection.decision_for_card(q, r, now, public))
        # Restoring pick-like flags and rehashing cannot replace omitted proof.
        decision.update(eligible=True, selected_method="model", selected_probability=q["calibrated"],
                        selected_push_probability=q["push_probability"])
        selection._signed(decision)
        self.assertIsNone(selection.decision_for_card(q, r, now, public))

    def test_consumer_rejects_changed_contract_probability_model_and_report(self):
        q, r, _, public, now = self.current()
        for changed in (dict(line=21.5), dict(side=-1), dict(calibrated=.81), dict(p=.91),
                        dict(revision="new"), dict(push_probability=.3), dict(research_only=True),
                        dict(scoring_rules="different_scoring_contract")):
            with self.subTest(changed=changed):
                self.assertIsNone(selection.decision_for_card(dict(q, **changed), r, now, public))
        self.assertIsNone(selection.decision_for_card(q, r, now+dt.timedelta(minutes=31), public))
        later_report = dict(r, generated=(now+dt.timedelta(seconds=1)).isoformat())
        self.assertIsNone(selection.decision_for_card(q, later_report, now+dt.timedelta(seconds=1), public))

    def test_even_rehashed_probability_tampering_cannot_break_selected_arithmetic(self):
        q, r, _, public, now = self.current()
        changed = copy.deepcopy(public)
        decision = next(iter(changed["decisions"].values()))
        decision["selected_probability"] = .99
        selection._signed(decision)
        self.assertIsNone(selection.decision_for_card(q, r, now, changed))

    def test_state_mutation_and_future_state_are_rejected(self):
        for mutation in ("status", "clock"):
            bad = copy.deepcopy(self.state)
            if mutation == "status":
                next(iter(bad["assessments"].values()))["validated"] = False
            else:
                bad["updated_at"] = (self.now+dt.timedelta(days=1)).isoformat()
                selection._signed(bad)
            with self.assertRaises(ValueError):
                selection.build(self.now, report(self.now, []), self.settled, finals=self.finals, ledger=bad)

    def test_rehashed_assessment_cannot_invent_a_terminal_result(self):
        bad = copy.deepcopy(self.state)
        assessment = next(iter(bad["assessments"].values()))
        assessment["scores"]["market"]["brier"] = 0.0
        selection._signed(assessment)
        selection._signed(bad)
        with self.assertRaises(ValueError):
            selection.build(self.now, report(self.now, []), self.settled, finals=self.finals, ledger=bad)

    def test_selected_market_push_uses_market_evidence_not_model_push(self):
        now = self.now+dt.timedelta(minutes=1)
        q = card(now, line=20, probability_line=20, p=.8, push_probability=.15)
        r, saved = report(now, [q]), quotes([q])
        saved["quotes"][0]["push_probability"] = .1
        _, public = selection.build(now, r, self.settled, finals=self.finals, market_quotes=saved, ledger=self.state)
        decision = selection.decision_for_card(q, r, now, public)
        self.assertEqual(decision["selected_method"], "market")
        self.assertAlmostEqual(decision["selected_probability"], .63)
        self.assertAlmostEqual(decision["selected_push_probability"], .1)
        self.assertEqual(q["push_probability"], .15)

    def test_stale_prospective_calibration_report_cannot_authorize(self):
        now = self.now+dt.timedelta(minutes=1)
        q, r = card(now), report(now, [])
        r["cards"] = [q]
        r["prediction_validation"]["generated"] = (now-dt.timedelta(minutes=1)).isoformat()
        _, public = selection.build(now, r, self.settled, finals=self.finals, market_quotes=quotes([q]), ledger=self.state)
        self.assertEqual(next(iter(public["decisions"].values()))["selected_method"], "pass")
        self.assertIsNone(selection.decision_for_card(q, r, now, public))

    def test_empty_production_data_stays_unpromoted(self):
        q, r = card(START), report(START, [], verified=False)
        r["cards"] = [q]
        market_state, _ = market.build(START, r, market_quotes=quotes([q]))
        state, public = selection.build(START, r, market_state, finals={}, market_quotes=quotes([q]))
        self.assertFalse(state["assessments"])
        self.assertEqual(public["summary"]["promoted_decisions"], 0)
        self.assertEqual(next(iter(public["decisions"].values()))["selected_method"], "pass")

    def test_missing_or_future_saved_forecast_cannot_receive_a_method(self):
        for saved in (None, (self.now+dt.timedelta(days=1)).isoformat()):
            with self.subTest(saved=saved):
                q, r, _, public, now = self.current(saved=saved)
                self.assertEqual(next(iter(public["decisions"].values()))["selected_method"], "pass")
                self.assertIsNone(selection.decision_for_card(q, r, now, public))

    def test_registered_blend_must_beat_both_distinct_alternatives(self):
        rows = []
        for game in range(30):
            for player in range(10):
                rows.append(dict(id=f"{game}-{player}", cohort="synthetic", y=int(player < 7),
                    model_probability=.9, market_probability=.5, blend_probability=.7,
                    leg=dict(sport="NBA", game=str(game), start=(START+dt.timedelta(days=game//2)).isoformat())))
        model = dict(cohort="synthetic", model_weight=.5, trained_at=START.isoformat(), training_digest="training")
        model["method_selection"] = selection.register(model, rows)
        model["digest"] = selection._digest(model)
        plan = dict(digest="fixed-plan", selected_case_ids=[r["id"] for r in rows])
        result = selection._assessment(model, plan, dict(rows=rows, digest="fixed-outcomes"), self.now)
        self.assertEqual(result["selected_method"], "blend")
        self.assertTrue(result["validated"])
        self.assertEqual(result["comparison_passed"], dict(model=True, market=True))


if __name__ == "__main__":
    unittest.main()
