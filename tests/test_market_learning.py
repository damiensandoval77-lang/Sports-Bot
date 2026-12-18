"""Prospective market evidence, temporal leakage, closing and exposure gates."""

import copy
import datetime as dt
import json
import unittest

from learning import market_learning as market
from learning import slip_learning
from scripts.publish_sports_snapshot import OUTPUTS, EXTRA, matches

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 18, 12, tzinfo=UTC)


def card(now=NOW, player=1, game="game-1", **changes):
    value = dict(sport="NBA", game=game, team="BOS", pid=str(player), player="Player " + str(player),
                 stat="PTS", line=20.5, side=1, is_standard=True, bookmaker="prizepicks",
                 source="prizepicks_partner", quote_id=f"pp-{game}-{player}", period="full_game",
                 observed=now.isoformat(), capture=now.isoformat(), start=(now+dt.timedelta(hours=1)).isoformat(),
                 chosen="A", models={"A": 25.0}, revision="memory_1", cohort="v1|NBA PTS|A",
                 probability_cohort="v1|NBA PTS|A", probability_side=1, probability_line=20.5,
                 probability_model="A", p=0.7, push_probability=0.0, calibrated=None,
                 reasons=["calibration pending"], context={"flags": []})
    value.update(changes)
    return value


def report(cards, now=NOW, **changes):
    value = dict(schema="DAMES_LEARNING_V1", generated=now.isoformat(), cards=cards, calibration={})
    value.update(changes)
    return value


def quote(q, **changes):
    value = {k: q[k] for k in ("sport", "game", "start", "pid", "team", "stat", "line", "period")}
    value.update(bookmaker="fanduel", source="authorized_provider_receipt", quote_id="book-"+q["quote_id"],
                 identity_verified=True, observed_at=q["observed"], captured_at=q["capture"],
                 over_odds=-110, under_odds=-110)
    value.update(changes)
    return value


def quotes(values):
    return dict(schema="DAMES_MARKET_QUOTES_V1", quotes=values)


def final(q, value):
    return {(q["sport"], q.get("fixture", q["game"]), dt.datetime.fromisoformat(q["start"]),
             q["team"], q["pid"], q["stat"]): value}


def history(sport="NBA", p=.7, over_odds=-110, under_odds=-110):
    state = None
    for game in range(20):
        now = NOW + dt.timedelta(days=game // 3, hours=(game % 3)*4)
        changes = dict(p=p)
        if sport == "NFL":
            changes.update(sport="NFL", stat="REC_YDS", cohort="v1|NFL REC_YDS|A",
                           probability_cohort="v1|NFL REC_YDS|A")
        cards = [card(now, i, "history-"+str(game), **changes) for i in range(5)]
        state, _ = market.build(now, report(cards, now), state,
                                market_quotes=quotes([quote(c, over_odds=over_odds, under_odds=under_odds) for c in cards]))
        actual = {}
        for i, c in enumerate(cards):
            actual.update(final(c, 25 if (game * 5 + i) % 2 == 0 else 15))
        settled = now+dt.timedelta(hours=2)
        state, _ = market.build(settled, report([], settled), state, finals=actual)
    return state, settled


class MarketLearningTests(unittest.TestCase):
    def test_empty_inputs_are_unavailable_and_do_not_fabricate_a_blend(self):
        state, public = market.build(NOW, report([card()]))
        self.assertEqual(state["records"], [])
        self.assertEqual(state["models"], {})
        nba = public["sports"]["NBA"]
        self.assertEqual(nba["coverage"]["reference_matched"], 0)
        self.assertIsNone(nba["experiment"]["metrics"]["market"]["brier"])
        self.assertEqual(nba["portfolio"]["allocated_units"], 0)
        self.assertFalse(public["safeguards"]["execution_enabled"])
        json.dumps((state, public), allow_nan=False)

    def test_invalid_report_cannot_freeze_even_when_quote_is_fresh(self):
        q = card()
        for invalid in (dict(schema="wrong"), dict(generated=(NOW+dt.timedelta(seconds=1)).isoformat()),
                        dict(generated=(NOW-dt.timedelta(minutes=91)).isoformat())):
            state, public = market.build(NOW, report([q], **invalid), market_quotes=quotes([quote(q)]))
            self.assertFalse(state["records"])
            self.assertIn("stale_or_invalid_model_report", public["sports"]["NBA"]["diagnostics"]["rejection_counts"])

    def test_first_matched_observation_is_frozen_and_later_probabilities_do_not_replace_it(self):
        q = card()
        state, public = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        original = copy.deepcopy(state["records"])
        later = NOW+dt.timedelta(minutes=3)
        q.update(p=.95, observed=later.isoformat(), capture=later.isoformat())
        state, public = market.build(later, report([q], later), state, market_quotes=quotes([quote(q, over_odds=-160, under_odds=130)]))
        self.assertEqual(state["records"], original)
        self.assertEqual(public["sports"]["NBA"]["candidates"][0]["model_probability"], .95)
        self.assertIsNone(public["sports"]["NBA"]["candidates"][0]["blend_probability"])

    def test_no_retrospective_market_reference_for_a_started_game(self):
        q = card()
        state, _ = market.build(NOW, report([q]))
        after = NOW+dt.timedelta(hours=2)
        state, public = market.build(after, report([q], after), state,
                                     finals=final(q, 25), market_quotes=quotes([quote(q)]))
        self.assertFalse(state["records"])
        self.assertEqual(public["sports"]["NBA"]["coverage"]["paired_settled"], 0)

    def test_repeated_game_player_market_does_not_multiply_after_line_changes(self):
        q = card()
        state, _ = market.build(NOW, report([q, copy.deepcopy(q)]), market_quotes=quotes([quote(q)]))
        self.assertEqual(len(state["records"]), 1)
        later = NOW+dt.timedelta(minutes=4)
        q.update(line=21.5, probability_line=21.5, observed=later.isoformat(), capture=later.isoformat())
        state, _ = market.build(later, report([q], later), state, market_quotes=quotes([quote(q)]))
        self.assertEqual(len(state["records"]), 1)
        self.assertEqual(state["records"][0]["leg"]["line"], 20.5)

    def test_ambiguous_same_time_cards_are_not_counted_as_matches(self):
        q = card()
        q2 = dict(q, p=.99)
        state, public = market.build(NOW, report([q, q2]), market_quotes=quotes([quote(q)]))
        self.assertFalse(state["records"])
        self.assertEqual(public["conflicts"], 2)

    def test_mutating_frozen_probability_is_rejected(self):
        q = card()
        state, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        state["records"][0]["model_probability"] = .99
        with self.assertRaises(ValueError):
            market.build(NOW, report([]), state)

    def test_verified_final_and_correction_append_without_rewriting_prediction(self):
        q = card()
        state, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        frozen = copy.deepcopy(market._selection(state["records"][0]))
        later = NOW+dt.timedelta(hours=2)
        state, public = market.build(later, report([], later), state, final(q, 25))
        self.assertEqual(public["sports"]["NBA"]["experiment"]["metrics"]["model"]["brier"], (.7-1)**2)
        state, public = market.build(later+dt.timedelta(minutes=1), report([], later), state, final(q, 15))
        self.assertEqual(len(state["records"][0]["settlement_history"]), 2)
        self.assertEqual(market._selection(state["records"][0]), frozen)
        self.assertAlmostEqual(public["sports"]["NBA"]["experiment"]["metrics"]["model"]["brier"], .7**2)

    def test_dnp_is_excluded_and_push_is_nonwin_for_unconditional_scoring(self):
        q = card()
        state, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        later = NOW+dt.timedelta(hours=2)
        state, public = market.build(later, report([], later), state, final(q, "excluded"))
        self.assertEqual(public["sports"]["NBA"]["coverage"]["paired_settled"], 0)
        integer = card(line=20, probability_line=20, push_probability=.1)
        state, _ = market.build(NOW, report([integer]), market_quotes=quotes([quote(integer, push_probability=.1)]))
        state, public = market.build(later, report([], later), state, final(integer, 20))
        self.assertEqual(public["sports"]["NBA"]["experiment"]["metrics"]["model"]["win_rate"], 0)

    def test_integer_market_without_push_evidence_cannot_train(self):
        q = card(line=20, probability_line=20, push_probability=.1)
        state, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        self.assertFalse(state["records"])

    def test_close_uses_original_threshold_and_a_receipt_captured_before_start(self):
        q = card()
        start = dt.datetime.fromisoformat(q["start"])
        state, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        good = quote(q, observed_at=(start-dt.timedelta(minutes=5)).isoformat(),
                     captured_at=(start-dt.timedelta(minutes=4)).isoformat(), over_odds=-150, under_odds=120)
        changed_line = dict(good, quote_id="other-threshold", line=24.5, over_odds=-300, under_odds=250)
        after = start+dt.timedelta(minutes=1)
        state, public = market.build(after, report([], after), state, market_quotes=quotes([good, changed_line]))
        closing = state["records"][0]["closing"]
        self.assertTrue(closing["exact_original_contract"])
        self.assertGreater(closing["probability_shift"], 0)
        self.assertAlmostEqual(closing["reference"]["probability"], .6/(.6+100/220))
        self.assertEqual(public["sports"]["NBA"]["closing"]["samples"], 1)
        self.assertNotIn("closing", market._selection(state["records"][0]))

    def test_old_last_available_or_poststart_capture_is_not_a_close(self):
        q = card()
        start = dt.datetime.fromisoformat(q["start"])
        initial, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        for late in (quote(q), quote(q, observed_at=(start-dt.timedelta(minutes=5)).isoformat(),
                                     captured_at=(start+dt.timedelta(seconds=1)).isoformat())):
            after = start+dt.timedelta(minutes=2)
            state, public = market.build(after, report([], after), initial, market_quotes=quotes([late]))
            self.assertIsNone(state["records"][0]["closing"])
            self.assertEqual(public["sports"]["NBA"]["closing"]["samples"], 0)

    def test_wrong_or_future_receipt_envelope_cannot_establish_a_close(self):
        q = card()
        start = dt.datetime.fromisoformat(q["start"])
        initial, _ = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        good = quote(q, observed_at=(start-dt.timedelta(minutes=5)).isoformat(),
                     captured_at=(start-dt.timedelta(minutes=4)).isoformat())
        after = start+dt.timedelta(minutes=2)
        for bad in (dict(schema="WRONG", quotes=[good]),
                    dict(quotes([good]), generated=(after+dt.timedelta(seconds=1)).isoformat())):
            state, public = market.build(after, report([], after), initial, market_quotes=bad)
            self.assertIsNone(state["records"][0]["closing"])

    def test_training_and_future_evaluation_are_different_frozen_cases(self):
        state, last = history()
        self.assertEqual(len(state["models"]), 1)
        model = next(iter(state["models"].values()))
        self.assertGreaterEqual(model["counts"]["samples"], 100)
        self.assertLess(model["model_weight"], .1)
        self.assertNotIn("evaluation_end", model)
        self.assertEqual(model["evaluation_policy"]["targets"], dict(samples=250, games=30, days=14))
        self.assertEqual(model["evaluation_policy"]["selection_method"], "chronological_whole_games")
        now = last+dt.timedelta(days=1)
        q = card(now, 999, "held-out", p=.9)
        state, public = market.build(now, report([q], now), state, market_quotes=quotes([quote(q)]))
        row = next(r for r in state["records"] if r["leg"]["pid"] == "999")
        self.assertIsNotNone(row["blend_probability"])
        self.assertNotIn(row["id"], model["training_ids"])
        frozen_blend = row["blend_probability"]
        later = now+dt.timedelta(hours=2)
        state, public = market.build(later, report([], later), state, final(q, 25))
        self.assertEqual(next(iter(state["models"].values())), model)
        self.assertEqual(next(r for r in state["records"] if r["id"] == row["id"])["blend_probability"], frozen_blend)
        exp = public["sports"]["NBA"]["experiment"]
        self.assertEqual(exp["holdout_samples"], 1)
        self.assertFalse(exp["validated"])
        self.assertTrue(exp["metrics_descriptive_only"])
        self.assertEqual(exp["cohorts"][0]["status"], "collecting_prospective_sample")
        self.assertEqual(exp["metrics"]["model"]["samples"], exp["metrics"]["blend"]["samples"])

    def test_many_props_from_one_game_do_not_satisfy_independent_evidence_gates(self):
        cards = [card(player=i) for i in range(120)]
        state, _ = market.build(NOW, report(cards), market_quotes=quotes([quote(q) for q in cards]))
        later = NOW+dt.timedelta(hours=2)
        actual = {}
        for q in cards:
            actual.update(final(q, 25))
        state, public = market.build(later, report([], later), state, actual)
        self.assertFalse(state["models"])
        self.assertEqual(public["sports"]["NBA"]["coverage"]["games"], 1)
        self.assertFalse(public["sports"]["NBA"]["experiment"]["validated"])

    def test_unknown_uncertainty_does_not_become_a_two_point_confidence_interval(self):
        q = card()
        _, public = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]))
        c = public["sports"]["NBA"]["candidates"][0]
        self.assertIsNone(c["robust_probability_floor"])
        self.assertFalse(c["uncertainty"]["is_individual_confidence_interval"])

    def test_paper_growth_requires_validated_odds_and_measured_uncertainty(self):
        q = card()
        _, slip_report = slip_learning.build(NOW, report([q, card(player=2, game="game-2")]))
        _, public = market.build(NOW, report([q]), market_quotes=quotes([quote(q)]), slip_report=slip_report)
        self.assertEqual(public["portfolio"]["positions"], [])
        self.assertEqual(public["portfolio"]["allocated_units"], 0)

    def offered_portfolio(self):
        cards = [card(player=i+1, game=f"game-{i+1}", team=f"T{i+1}", calibrated=.7, reasons=[]) for i in range(2)]
        r = report(cards, calibration={"v1|NBA PTS|A": {"validated": True}})
        _, public = slip_learning.build(NOW, r)
        base = next(x for x in public["comparisons"] if x["format"] == "2_power" and x["calibration_verified"])
        offer = dict(id="actual-offer", source="verified-offer-receipt", observed_at=NOW.isoformat(),
                     verified=True, offered=True, format="2_power", leg_ids=[l["leg_id"] for l in base["legs"]],
                     payout_vector=[0, 0, 4.7])
        _, public = slip_learning.build(NOW, r, payout_quotes=[offer])
        actual = next(x for x in public["comparisons"] if x["payout_verified"])
        candidates = [dict(id=market._id(l), leg_id=l["leg_id"], probability_kind=l["probability_kind"],
                           qualified=True, robust_probability_floor=.65) for l in actual["legs"]]
        plan = market._portfolio_plan(candidates, public, NOW)
        return cards, public, candidates, plan

    def test_offered_payout_survives_freeze_and_paper_settlement(self):
        cards, _, _, plan = self.offered_portfolio()
        self.assertEqual(len(plan["positions"]), 1)
        self.assertLessEqual(plan["allocated_units"], .25)
        self.assertEqual(plan["positions"][0]["payout_vector"], [0, 0, 4.7])
        state = market._restore(None, NOW)
        market._portfolio(state, plan, {}, NOW)
        later = NOW+dt.timedelta(hours=2)
        state = market._restore(state, later)
        actual = {}
        for q in cards:
            actual.update(final(q, 25))
        performance = market._portfolio(state, dict(plan, positions=[]), actual, later)["performance"]
        self.assertAlmostEqual(performance["growth_net_units"], .25*3.7)
        self.assertAlmostEqual(performance["fixed_net_units"], performance["growth_net_units"])
        market._restore(state, later)

    def test_replayed_payout_flags_do_not_bypass_expiry(self):
        _, public, candidates, _ = self.offered_portfolio()
        later = NOW+dt.timedelta(minutes=31)
        plan = market._portfolio_plan(candidates, public, later)
        self.assertFalse(plan["positions"])
        self.assertEqual(plan["allocated_units"], 0)

    def test_portfolio_settlement_tampering_and_future_receipts_fail(self):
        _, _, _, plan = self.offered_portfolio()
        state = market._restore(None, NOW)
        market._portfolio(state, plan, {}, NOW)
        future = copy.deepcopy(state)
        future["portfolios"][0]["settlement_history"][0]["observed_at"] = (NOW+dt.timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            market._restore(future, NOW)
        corrupt = copy.deepcopy(state)
        corrupt["portfolios"][0]["settlement_history"][0]["positions"][0]["net_return"] = 999
        with self.assertRaises(ValueError):
            market._restore(corrupt, NOW)

    def test_cross_format_overlap_does_not_multiply_the_daily_paper_exposure(self):
        _, public, candidates, original = self.offered_portfolio()
        copied = copy.deepcopy(next(s for s in public["comparisons"] if s["payout_verified"]))
        copied["payout_quote"]["id"] = "another-receipt"
        public["comparisons"].append(copied)
        plan = market._portfolio_plan(candidates, public, NOW)
        self.assertEqual(plan["allocated_units"], original["allocated_units"])
        self.assertEqual(len(plan["positions"]), 1)

    def test_publication_recomputes_after_reference_or_collector_changes(self):
        for path in ("docs/market_intelligence.json", "data/model_lab/market_learning.json"):
            self.assertTrue(matches(path, OUTPUTS["learning"]))
        for path in ("data/model_lab/market_quotes.json", "docs/market_quote_collection.json"):
            self.assertTrue(matches(path, EXTRA["learning"]))


class PreregisteredSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.training, cls.trained = history(p=.9, over_odds=900, under_odds=-900)
        cls.cohort = next(iter(cls.training["models"]))
        cls.frozen, cls.freeze_time, cls.cards, cls.collecting = cls.collect_sample(cls.training, cls.trained)

    @staticmethod
    def collect_sample(training, trained, sport="NBA", spacing_days=1):
        state, all_cards, collecting = copy.deepcopy(training), [], None
        for game in range(30):
            now = trained+dt.timedelta(days=(game+1)*spacing_days)
            changes = dict(p=.9)
            if sport == "NFL":
                changes.update(sport="NFL", stat="REC_YDS", cohort="v1|NFL REC_YDS|A",
                               probability_cohort="v1|NFL REC_YDS|A")
            # 29*8 + 20 = 252: the last game must be kept whole, not cut at 250.
            cards = [card(now, f"future-{game}-{i}", f"future-game-{game}", **changes)
                     for i in range(8 if game < 29 else 20)]
            state, public = market.build(now, report(cards, now), state,
                market_quotes=quotes([quote(c, over_odds=900, under_odds=-900) for c in cards]))
            all_cards.extend(cards)
            if game == 28:
                collecting = copy.deepcopy((state, public, now))
        return state, now, all_cards, collecting

    def result(self, state, now, finals=None):
        state, public = market.build(now, report([], now), state, finals=finals)
        cohort = next(c for c in public["sports"]["NBA"]["experiment"]["cohorts"] if c["cohort"] == self.cohort)
        return state, public, cohort

    def balanced_finals(self):
        values = {}
        for q in self.cards:
            values.update(final(q, 25 if int(q["pid"].rsplit("-", 1)[1]) % 2 == 0 else 15))
        return values

    def test_one_game_per_day_reaches_a_whole_game_sample_without_calendar_expiry(self):
        plan = self.frozen["evaluations"][self.cohort]
        self.assertEqual(plan["selected_counts"], dict(samples=252, games=30, days=30))
        self.assertEqual(len(plan["game_clusters"][-1]["case_ids"]), 20)
        self.assertLess(dt.datetime.fromisoformat(plan["frozen_at"]), dt.datetime.fromisoformat(plan["latest_selected_start"]))
        self.assertGreater(self.freeze_time-self.trained, dt.timedelta(days=28))
        self.assertEqual(dt.datetime.fromisoformat(plan["final_deadline"])-dt.datetime.fromisoformat(plan["latest_selected_start"]), dt.timedelta(hours=24))
        state, public, now = self.collecting
        self.assertFalse(state["evaluations"])
        cohort = public["sports"]["NBA"]["experiment"]["cohorts"][0]
        self.assertEqual(cohort["status"], "collecting_prospective_sample")
        self.assertEqual(cohort["sample_plan"]["progress"], dict(samples=232, games=29, days=29))
        self.assertEqual(cohort["sample_plan"]["selected_counts"], dict(samples=0, games=0, days=0))
        self.assertEqual(cohort["sample_plan"]["selected_case_ids"], [])
        self.assertIsNone(cohort["sample_plan"]["plan_digest"])
        self.assertFalse(cohort["validated"])
        self.assertTrue(cohort["metrics_descriptive_only"])

    def test_sparse_nfl_collection_can_reach_targets_after_the_old_42_day_limit(self):
        training, trained = history("NFL", p=.9, over_odds=900, under_odds=-900)
        state, now, _, _ = self.collect_sample(training, trained, "NFL", spacing_days=3)
        plan = next(iter(state["evaluations"].values()))
        self.assertEqual(plan["selected_counts"], dict(samples=252, games=30, days=30))
        self.assertGreater(now-trained, dt.timedelta(days=42))
        market._restore(state, now)

    def test_selection_ignores_results_scores_and_verified_exclusions(self):
        baseline = self.frozen["evaluations"][self.cohort]
        model = self.frozen["models"][self.cohort]
        for value in (25, 15, "excluded", {"verified": True, "source": "official", "outcome": "reboot"}):
            with self.subTest(value=value):
                state = copy.deepcopy(self.frozen)
                finals = {}
                for q in self.cards:
                    finals.update(final(q, value))
                market._settle(state["records"], finals, self.freeze_time)
                # Scores differ drastically; metadata-only selection is byte-identical.
                self.assertEqual(market._draft_evaluation(model, state["records"], self.freeze_time), baseline)

    def test_plan_does_not_expand_for_late_players_in_a_selected_game(self):
        state = copy.deepcopy(self.frozen)
        plan = copy.deepcopy(state["evaluations"][self.cohort])
        now = self.freeze_time+dt.timedelta(minutes=1)
        late = dict(self.cards[-1], pid="late-player", player="Late Player", quote_id="late-pp",
                    observed=now.isoformat(), capture=now.isoformat())
        state, _ = market.build(now, report([late], now), state,
                                market_quotes=quotes([quote(late, over_odds=900, under_odds=-900)]))
        self.assertEqual(state["evaluations"][self.cohort], plan)
        self.assertEqual(len(state["records"]), len(self.frozen["records"])+1)
        market._restore(state, now)

    def test_failed_complete_sample_is_not_replaced_or_expanded_by_later_games(self):
        state = copy.deepcopy(self.frozen)
        plan = copy.deepcopy(state["evaluations"][self.cohort])
        now = dt.datetime.fromisoformat(plan["final_deadline"])+dt.timedelta(seconds=1)
        negative = {}
        for q in self.cards:
            negative.update(final(q, 15))
        state, _, cohort = self.result(state, now, negative)
        self.assertEqual(cohort["status"], "no_proven_improvement")
        self.assertFalse(cohort["validated"])
        self.assertFalse(cohort["metrics_descriptive_only"])
        original_scores = copy.deepcopy(cohort["metrics"])
        extra = [card(now, f"extra-{i}", "later-game", p=.9) for i in range(20)]
        state, _ = market.build(now, report(extra, now), state,
            market_quotes=quotes([quote(q, over_odds=900, under_odds=-900) for q in extra]))
        extra_finals = {}
        for i, q in enumerate(extra):
            extra_finals.update(final(q, 25 if i % 2 == 0 else 15))
        state, _, cohort = self.result(state, now+dt.timedelta(hours=2), extra_finals)
        self.assertEqual(state["evaluations"][self.cohort], plan)
        self.assertEqual(cohort["metrics"], original_scores)
        self.assertEqual(cohort["holdout_samples"], 252)
        self.assertFalse(cohort["validated"])

    def test_positive_scores_cannot_validate_before_all_outcomes_and_final_grace(self):
        plan = self.frozen["evaluations"][self.cohort]
        shortly_after = dt.datetime.fromisoformat(plan["latest_selected_start"])+dt.timedelta(hours=1)
        state, _, early = self.result(copy.deepcopy(self.frozen), shortly_after, self.balanced_finals())
        self.assertTrue(early["sample_plan"]["all_outcomes_verified"])
        self.assertFalse(early["sample_plan"]["final_grace_complete"])
        self.assertFalse(early["validated"])
        self.assertIsNone(early["improvement_intervals"])
        self.assertEqual(early["status"], "awaiting_final_grace")
        complete_at = dt.datetime.fromisoformat(plan["final_deadline"])+dt.timedelta(seconds=1)
        missing = self.balanced_finals()
        missing.pop(next(iter(final(self.cards[-1], 15))))
        _, _, pending = self.result(copy.deepcopy(self.frozen), complete_at, missing)
        self.assertEqual(pending["holdout_samples"], 251)
        self.assertEqual(pending["sample_plan"]["pending_count"], 1)
        self.assertFalse(pending["validated"])
        self.assertIsNone(pending["improvement_intervals"])
        _, public, completed = self.result(state, complete_at)
        self.assertTrue(completed["validated"])
        self.assertTrue(completed["sample_plan"]["all_outcomes_verified"])
        self.assertEqual(completed["sample_plan"]["resolved_count"], 252)
        self.assertFalse(completed["metrics_descriptive_only"])
        self.assertFalse(public["sports"]["NBA"]["experiment"]["metrics_descriptive_only"])

    def test_dnp_and_reboot_are_resolved_exclusions_not_replacement_or_synthetic_scores(self):
        state = copy.deepcopy(self.frozen)
        plan = copy.deepcopy(state["evaluations"][self.cohort])
        values = self.balanced_finals()
        excluded = 0
        for q in self.cards:
            player_index = int(q["pid"].rsplit("-", 1)[1])
            if player_index < 2 and excluded < 53:
                outcome = "excluded" if excluded % 2 == 0 else dict(verified=True, source="official", outcome="reboot")
                values.update(final(q, outcome))
                excluded += 1
        now = dt.datetime.fromisoformat(plan["final_deadline"])+dt.timedelta(seconds=1)
        state, _, cohort = self.result(state, now, values)
        self.assertEqual(cohort["status"], "insufficient_frozen_sample")
        self.assertEqual(cohort["holdout_samples"], 199)
        self.assertEqual(cohort["holdout_games"], 30)
        self.assertEqual(cohort["sample_plan"]["excluded_count"], 53)
        self.assertTrue(cohort["sample_plan"]["all_outcomes_verified"])
        self.assertFalse(cohort["validated"])
        self.assertIsNone(cohort["improvement_intervals"])
        self.assertEqual(state["evaluations"][self.cohort], plan)

    def test_future_and_mutated_plans_are_rejected_even_with_a_recomputed_hash(self):
        state = copy.deepcopy(self.frozen)
        state["evaluations"][self.cohort] = market._draft_evaluation(
            state["models"][self.cohort], state["records"], self.freeze_time+dt.timedelta(minutes=1))
        with self.assertRaises(ValueError):
            market._restore(state, self.freeze_time)
        for field, change in (("selected_case_ids", lambda p: list(reversed(p["selected_case_ids"]))),
                              ("selected_counts", lambda p: dict(p["selected_counts"], samples=251)),
                              ("model_version", lambda p: "another-model")):
            with self.subTest(field=field):
                state = copy.deepcopy(self.frozen)
                plan = state["evaluations"][self.cohort]
                plan[field] = change(plan)
                plan["digest"] = market._digest({k: v for k, v in plan.items() if k != "digest"})
                with self.assertRaises(ValueError):
                    market._restore(state, self.freeze_time)

    def test_missed_prospective_selection_cannot_be_repaired_after_results(self):
        state = copy.deepcopy(self.frozen)
        state["evaluations"] = {}
        now = dt.datetime.fromisoformat(self.frozen["evaluations"][self.cohort]["final_deadline"])+dt.timedelta(seconds=1)
        state, _, cohort = self.result(state, now, self.balanced_finals())
        self.assertEqual(cohort["status"], "selection_window_missed")
        self.assertFalse(state["evaluations"])
        self.assertFalse(cohort["validated"])
        self.assertTrue(cohort["metrics_descriptive_only"])
        self.assertIsNone(cohort["improvement_intervals"])

    def test_calendar_models_cannot_acquire_a_retrospective_sample_policy(self):
        state = copy.deepcopy(self.training)
        model = state["models"][self.cohort]
        model.pop("evaluation_policy")
        model["evaluation_end"] = (self.trained+dt.timedelta(days=28)).isoformat()
        model["digest"] = market._digest({k: v for k, v in model.items() if k != "digest"})
        with self.assertRaises(ValueError):
            market._restore(state, self.trained)
        empty = market._restore(None, NOW)
        empty.pop("evaluations")
        self.assertEqual(market._restore(empty, NOW)["evaluations"], {})


if __name__ == "__main__":
    unittest.main()
