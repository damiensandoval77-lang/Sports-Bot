"""Regression: batch settlement must not rescan unrelated dates per forecast."""
import datetime as dt
import unittest
from unittest.mock import patch

from iphone_bot import publish_goblin_candidates as pub
from iphone_bot.tests import test_goblin_candidates as fixtures


class SettlementIndexTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.GoblinTests()
        self.fx.setUp()
        _, self.ledger = self.fx.build()
        self.now = self.fx.now + dt.timedelta(hours=4)
        self.ids = [dict(date="2026-12-13", away="NOP", home="SAC", game_id="0022600413")]

    def test_real_builder_filters_only_other_days_for_each_resolution(self):
        day = self.fx.final()
        other = dict(day, date="2026-12-12")
        reverse = dict(day, team="SAC", opponent="NOP")
        rows = [other, reverse, day, dict(day)]
        with patch.object(pub, "resolve_final", wraps=pub.resolve_final) as resolve:
            report, _ = self.fx.build(previous=self.ledger, now=self.now, finals=rows)
        self.assertEqual(report["results"]["wins"], 1)
        self.assertTrue(resolve.called)
        for call in resolve.call_args_list:
            self.assertEqual(call.args[1], rows[1:])  # keep both teams, order and duplicates

    def test_full_builder_matches_unindexed_including_corrections(self):
        day = self.fx.final()
        noise = dict(day, date="2026-12-12", PTS=0)
        for finals in ([], [noise], [day, noise], [day, self.fx.final(8)],
                       [day, dict(day, nba_person_id="99999")],
                       [dict(day, source_game_id="0022600999")]):
            with self.subTest(finals=len(finals)):
                before = self.fx.build(previous=self.ledger, now=self.now, finals=finals)
                with patch.object(pub, "_batch_settler", return_value=pub.settle):
                    expected = self.fx.build(previous=self.ledger, now=self.now, finals=finals)
                self.assertEqual(before, expected)

    def test_conflicting_official_ids_and_fresh_calls(self):
        rec = self.ledger["predictions"][0]
        rows = [self.fx.final()]
        ids = [dict(self.ids[0], date="2026-12-14"), *self.ids,
               dict(self.ids[0], game_id="0022600999")]
        for source, expected in ((ids, "pending"), (self.ids, "win")):
            fn = pub._batch_settler(rows, source)
            got = fn(rec, rows, source, self.now, {})
            self.assertEqual(got, pub.settle(rec, rows, source, self.now, {}))
            self.assertEqual(got["status"], expected)
