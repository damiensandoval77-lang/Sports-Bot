"""An observed unchanged offer may refresh availability, never frozen evidence."""

import copy
import datetime as dt
import unittest
from unittest.mock import patch

from iphone_bot import nba_market_projection_join as join, nba_partner_board as partner
from iphone_bot.tests import test_nba_partner_board as partner_fixture
from learning import pipeline, policy, market_reference, market_learning, slip_learning, quote_currentness


class LearningQuoteCurrentness(unittest.TestCase):
    def setUp(self):
        self.fixture = p = partner_fixture.Partner()
        p.setUp()
        self.now = p.now
        p.now -= dt.timedelta(minutes=40)
        p.row["attributes"]["updated_at"] = p.now.isoformat()
        p.model.prediction["projection"] = 11
        original, = p.capture()
        self.original, = join.attach_rows([original], p.model.schedule, [p.model.report], p.model.injuries, p.now)
        p.model.game["game"] = self.original["matchup"]
        self.board = self.make_board()
        self.card = self.offer(self.board)
        self.card.update(models=dict.fromkeys("ABCDE", 11), chosen="A", revision="memory_1",
                         side=1, p=.6, push_probability=.1, calibrated=None,
                         cohort="v1|NBA PTS|A", probability_cohort="v1|NBA PTS|A",
                         probability_model="A", probability_side=1, probability_line=10,
                         context={"flags": []}, reasons=["research only", "calibration pending"])
        self.report = dict(schema="DAMES_LEARNING_V1", generated=self.now.isoformat(),
                           cards=[self.card], calibration={},
                           quote_currentness=quote_currentness.snapshot(self.board, self.now))

    def make_board(self):
        p = self.fixture
        _, receipt = partner.collect(p.games, lambda page: p.body, lambda: self.now)
        receipt["last_success"] = receipt["checked_at"]
        return dict(quotes=[self.original], partner_coverage=receipt)

    def offer(self, board):
        sources = {"nba_schedule.json": self.fixture.model.schedule,
                   "ai_projection_fallback.json": {"predictions": []}}
        with patch.object(pipeline, "read", side_effect=lambda path: sources[path.name]):
            rows = list(pipeline.nba_offers(self.now, board))
        self.assertEqual(len(rows), 1)
        return rows[0][0]

    def current(self, report=None, now=None):
        return quote_currentness.index((report or self.report).get("quote_currentness"), now or self.now)

    def prices(self, when=None):
        seen = (when or self.now).isoformat()
        q = {k: self.card[k] for k in ("sport", "game", "start", "pid", "team", "stat", "line", "period")}
        q.update(bookmaker="book-a", source="authorized_saved_feed", quote_id="receipt-a",
                 identity_verified=True, observed_at=seen, captured_at=seen,
                 over_odds=-130, under_odds=105, push_probability=.1)
        return dict(schema=market_reference.SCHEMA, quotes=[q])

    def test_exact_current_response_restores_offer_without_changing_prediction(self):
        before = copy.deepcopy(self.card)
        current = self.current()
        self.assertEqual(quote_currentness.observation(self.card, self.now, current)["status"], "current")
        self.assertEqual(quote_currentness.observed_at(self.card, self.now, current), self.now)
        self.assertEqual(quote_currentness.observed_at(self.card, self.now), self.fixture.now)
        args = (self.card, self.now, {"flags": []}, self.card["models"], "A", [-2]*40+[2]*60, 1, None)
        old, new = policy.assess(*args), policy.assess(*args, current)
        self.assertIn("old line", old["reasons"])
        self.assertNotIn("old line", new["reasons"])
        self.assertEqual((old["p"], old["push_probability"]), (new["p"], new["push_probability"]))
        self.assertIsNone(new["calibrated"])
        self.assertIn("research only", new["reasons"])
        leg, audit = slip_learning._candidate(self.card, self.report, self.now)
        self.assertTrue(audit["eligible"])
        self.assertFalse(audit["qualified"])
        self.assertEqual(leg["observed"], self.card["observed"])
        self.assertEqual(leg["capture"], self.card["capture"])
        self.assertEqual(leg["p"], .6)
        self.assertEqual(self.card, before)

    def test_bare_summary_or_invalid_receipt_cannot_renew_the_quote(self):
        for mode in ("bare_summary", "missing_receipt", "bad_page_ids", "future", "wrong_count"):
            with self.subTest(mode=mode):
                report = copy.deepcopy(self.report)
                if mode == "bare_summary":
                    report.pop("quote_currentness")
                    report["cards"][0]["line_currentness"] = dict(status="current", observed_at=self.now.isoformat())
                else:
                    receipt = report["quote_currentness"]["partner_coverage"]
                    if mode == "missing_receipt": receipt.pop("raw_scope_receipt")
                    elif mode == "bad_page_ids": receipt["raw_scope_receipt"]["page_observations"][0]["returned_projection_ids"] = ["9999"]
                    elif mode == "future": receipt["raw_scope_receipt"]["checked_at"] = (self.now+dt.timedelta(seconds=1)).isoformat()
                    elif mode == "wrong_count": receipt["accepted"] += 1
                leg, audit = slip_learning._candidate(report["cards"][0], report, self.now)
                self.assertIsNone(leg)
                self.assertIn("stale_quote", audit["reasons"])

    def test_explicit_omission_and_changed_threshold_are_not_current(self):
        for field, value in (("line_score", 11), ("stat_type", "Assists")):
            with self.subTest(field=field):
                self.fixture.row["attributes"][field] = value
                board = self.make_board()
                report = dict(self.report, quote_currentness=quote_currentness.snapshot(board, self.now))
                leg, audit = slip_learning._candidate(self.card, report, self.now)
                self.assertIsNone(leg)
                self.assertIn("line_absent_from_latest_verified_response", audit["reasons"])
                self.fixture.row["attributes"].update(line_score=10, stat_type="Points")

    def test_exact_identity_original_clock_and_live_game_guards_remain(self):
        for change in (dict(game="401910104"), dict(provider_player_id="123"),
                       dict(provider_event_id="pp:other"), dict(provider_player="Other Player"),
                       dict(team="SAC"), dict(provider_opponent="DEN"), dict(line=10.5),
                       dict(capture=(self.now+dt.timedelta(seconds=1)).isoformat()),
                       dict(observed=(self.now+dt.timedelta(seconds=1)).isoformat()),
                       dict(provider_start=(self.now+dt.timedelta(hours=1)).isoformat())):
            with self.subTest(change=change):
                card = dict(self.card, **change)
                self.assertNotEqual(quote_currentness.observation(card, self.now, self.current())["status"], "current")
                self.assertIsNone(slip_learning._candidate(card, self.report, self.now)[0])
        start = dt.datetime.fromisoformat(self.card["start"])
        self.assertIsNone(slip_learning._candidate(self.card, self.report, start)[0])
        self.assertIsNone(slip_learning._candidate(self.card, self.report, self.now+dt.timedelta(minutes=30))[0])

    def test_current_offer_only_matches_current_contemporaneous_sportsbook_prices(self):
        fresh = market_reference.match(self.card, self.prices(), self.now, self.current())
        self.assertEqual(fresh["status"], "matched")
        self.assertAlmostEqual(fresh["probability"], (533/993)*.9, places=14)
        self.assertEqual(market_reference.match(self.card, self.prices(), self.now)["status"], "unavailable")
        for age in (16, 40):
            result = market_reference.match(self.card, self.prices(self.now-dt.timedelta(minutes=age)), self.now, self.current())
            self.assertEqual(result["status"], "unavailable")
            self.assertIn("stale or misaligned price", result["reason"])

    def test_freshness_does_not_create_a_new_frozen_forecast_or_candidate(self):
        old = dict(self.card, saved=self.fixture.now.isoformat())
        store = {}
        pipeline.record(store, copy.deepcopy(old))
        before = copy.deepcopy(store)
        current = dict(self.card, saved=self.now.isoformat(), line_currentness=quote_currentness.observation(self.card, self.now, self.current()))
        pipeline.record(store, current)
        self.assertEqual(store, before)
        state, result = slip_learning.build(self.now, self.report)
        later = self.now+dt.timedelta(minutes=5)
        state2, result2 = slip_learning.build(later, dict(self.report, generated=later.isoformat()), state)
        self.assertEqual(state2["candidate_records"], state["candidate_records"])
        self.assertEqual(len(state["candidate_records"]), 1)
        self.assertIsNone(result["recommendation"]["NBA"])
        self.assertIsNone(result2["recommendation"]["NBA"])
        candidates, _, matched, _, _, _ = market_learning._candidates(self.now, self.report, self.prices())
        self.assertEqual(len(candidates), 1)
        self.assertEqual(matched["NBA"], 1)

    def test_normalized_forecast_name_does_not_replace_exact_provider_label(self):
        # The existing exact-name identity validator permits diacritic normalization.
        p = self.fixture
        p.model.prediction["player"] = "Zión Williamson"
        original, = p.capture()
        self.original, = join.attach_rows([original], p.model.schedule, [p.model.report], p.model.injuries, p.now)
        self.assertTrue(pipeline.valid_comparison(self.original, self.now))
        card = self.offer(self.make_board())
        self.assertEqual(card["player"], "Zión Williamson")
        self.assertEqual(card["provider_player"], "Zion Williamson")
        before = copy.deepcopy(card)
        current = quote_currentness.index(quote_currentness.snapshot(self.make_board(), self.now), self.now)
        self.assertEqual(quote_currentness.observation(card, self.now, current)["status"], "current")
        self.assertEqual(card, before)


if __name__ == "__main__":
    unittest.main()
