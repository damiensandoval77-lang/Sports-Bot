"""Real pipeline orchestration must persist only its final method-aware result."""
import copy
import datetime as dt
import unittest

from learning import slip_learning
from learning.pipeline import comparison_reports
from test_market_method_selection import fixture, card, report, quotes, final


class ComparisonPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, _, cls.market_ledger, cls.finals, cls.complete, _, cls.future = fixture()

    def test_one_snapshot_promotes_then_withholds_without_rewriting_originals(self):
        now = self.complete + dt.timedelta(minutes=1)
        cards = [card(now, "current-a", "1", team="BOS"), card(now, "current-b", "2", team="NYK")]
        result, saved = report(now, cards), quotes(cards)
        original_cards = copy.deepcopy(cards)
        original_market = copy.deepcopy(self.market_ledger)
        slip_state, slip_report, market_state, market_report = comparison_reports(
            now, result, slip_ledger=None, market_ledger=self.market_ledger,
            finals=self.finals, market_quotes=saved, payout_quotes=[])

        self.assertEqual(cards, original_cards)
        self.assertEqual(self.market_ledger, original_market)
        self.assertEqual(result["method_selection"], market_report["method_selection"])
        self.assertEqual(result["method_selection"]["summary"]["promoted_decisions"], 2)
        self.assertEqual(market_state["method_selection"]["updated_at"], result["generated"])
        self.assertTrue(slip_state["records"])
        self.assertEqual({r["strategy"] for r in slip_state["records"]}, {"selected_method_probability"})
        self.assertEqual({r["leg"]["probability_kind"] for r in slip_state["candidate_records"]},
                         {"raw", "calibrated"})
        expected_state, expected_report = slip_learning.build(
            now, result, ledger=None, finals=self.finals, payout_quotes=[])
        self.assertEqual((slip_state, slip_report), (expected_state, expected_report))

        baseline = report(now, cards)
        _, baseline_slips, baseline_state, baseline_market = comparison_reports(
            now, baseline, slip_ledger=None, market_ledger=market_state,
            finals=self.finals, market_quotes=saved, payout_quotes=[], enabled=False)
        self.assertFalse(baseline["method_selection"]["enabled"])
        self.assertEqual(baseline["method_selection"]["summary"]["promoted_decisions"], 0)
        self.assertEqual(baseline["method_selection"]["summary"]["production_authorized_cohorts"], 0)
        self.assertFalse(baseline_market["safeguards"]["controlled_method_selection_enabled"])
        self.assertTrue(all(row["strategy"] == "calibrated_probability"
                            for row in baseline_slips["comparisons"]))
        self.assertEqual(baseline_state["method_selection"]["assessments"],
                         market_state["method_selection"]["assessments"])
        self.assertEqual(cards, original_cards)

        # A saved winning assessment is insufficient when a selected final
        # disappears from the next authoritative source snapshot.
        incomplete = dict(self.finals)
        incomplete.pop(next(iter(final(self.future[0], 25))))
        later = now + dt.timedelta(minutes=1)
        result = report(later, cards)
        persisted_slips, persisted_market = copy.deepcopy(slip_state), copy.deepcopy(market_state)
        next_slips, next_report, next_market, public = comparison_reports(
            later, result, slip_ledger=slip_state, market_ledger=market_state,
            finals=incomplete, market_quotes=saved, payout_quotes=[])
        self.assertEqual(slip_state, persisted_slips)
        self.assertEqual(market_state, persisted_market)
        self.assertEqual(cards, original_cards)
        self.assertEqual(public["method_selection"]["summary"]["promoted_decisions"], 0)
        self.assertTrue(all(d["selected_method"] == "model" and d["fallback"]
                            for d in result["method_selection"]["decisions"].values()))
        self.assertTrue(all(r["strategy"] == "calibrated_probability"
                            for r in next_report["comparisons"]))
        self.assertEqual(next_market["method_selection"]["assessments"],
                         persisted_market["method_selection"]["assessments"])
        self.assertTrue(all(r in next_slips["records"] for r in persisted_slips["records"]))


if __name__ == "__main__":
    unittest.main()
