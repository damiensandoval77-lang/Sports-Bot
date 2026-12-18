"""Synthetic future evidence drives real consumers; no production evidence is written."""

import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning import market_learning as market, method_selection as selection, slip_learning as slips
from test_market_method_selection import card, report, quotes, final, fixture


def consumer_case(parts, *, origin=None, finals=None, ledger=None, cards=None, at=None, changes=None, integer=False):
    training, frozen, settled, known, complete, training_cards, future_cards = parts
    now = at or complete + dt.timedelta(minutes=1)
    cards = copy.deepcopy(cards) if cards is not None else [
        card(now, game="current-one", player="current-one", team="BOS", **(changes or {})),
        card(now, game="current-two", player="current-two", team="NYK", **(changes or {}))]
    if integer:
        cards[0].update(line=20.0, probability_line=20.0, push_probability=.1)
    model_report, saved = report(now, cards), quotes(cards)
    model_report.update(markets={}, counts={}, issues=[])
    if integer:
        saved["quotes"][0]["push_probability"] = .05
    original = copy.deepcopy(model_report)
    finals = known if finals is None else finals
    market_state, market_report = market.build(now, model_report, copy.deepcopy(settled if origin is None else origin),
        finals=finals, market_quotes=saved)
    method_state, method_report = selection.build(now, model_report, market_state,
        finals=finals, market_quotes=saved, ledger=ledger)
    model_report["method_selection"] = method_report
    market_report["method_selection"] = method_report
    _, preview = slips.build(now, model_report, finals=finals)
    two = next((row for row in preview["comparisons"] if row["format"] == "2_power"), None)
    offered = None if two is None or integer else dict(id="synthetic-offered-payout", source="Synthetic exact offered payout",
        verified=True, offered=True, format="2_power", observed_at=now.isoformat(),
        leg_ids=[leg["leg_id"] for leg in two["legs"]], payout_vector=[0, 0, 3])
    slip_state, slip_report = slips.build(now, model_report, finals=finals, payout_quotes=[offered] if offered else None)
    if {k: v for k, v in model_report.items() if k != "method_selection"} != original:
        raise AssertionError("A consumer changed original forecast evidence")
    records = [dict(game=dict(id=q["game"], start=q["start"], state="scheduled"), player=q["player"],
        playerId=q["pid"], team=q["team"], stat=q["stat"], market="Points", line=q["line"],
        seen=int(slips.moment(q["observed"]).timestamp()*1000), capturedAt=q["capture"], forecastCapturedAt=q["saved"], projection=q["models"][q["chosen"]],
        estimate=q["p"], kind="quote", sourceVerified=True, sourceCurrent=True, rawQuote={"fixture": "synthetic"}) for q in cards]
    return dict(now=now.isoformat(), model_report=model_report, market_report=market_report, slip_report=slip_report,
        records=records, method_state=method_state, slip_state=slip_state)


def export_cases():
    parts = fixture()
    passed = consumer_case(parts)
    current = dt.datetime.fromisoformat(passed["now"])
    incomplete = dict(parts[3])
    incomplete.pop(next(iter(final(parts[5][0], 25))))
    missing = consumer_case(parts, finals=incomplete, ledger=passed["method_state"],
        cards=passed["model_report"]["cards"], at=current+dt.timedelta(minutes=5))
    negative = dict(parts[3])
    for q in parts[6]:
        negative.update(final(q, 25))
    failed = consumer_case(parts, origin=parts[1], finals=negative)
    pending = consumer_case(parts, origin=parts[0])
    research = consumer_case(parts, changes={"research_only": True})
    revised = consumer_case(parts, changes={"revision": "memory_2"})
    integer = consumer_case(parts, integer=True)
    return dict(passed=passed, missing=missing, failed=failed, pending=pending, research=research, revised=revised, integer=integer)


class MethodConsumerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = export_cases()

    def test_completed_future_evidence_changes_slip_math_and_preserves_originals(self):
        value = self.cases["passed"]
        row = value["slip_report"]["recommendation"]["NBA"]
        self.assertIsNotNone(row)
        self.assertEqual(row["strategy"], "selected_method_probability_offered_payout")
        self.assertTrue(row["method_selection_verified"])
        self.assertAlmostEqual(row["expected_return"], .7*.7*3-1)
        for leg in row["legs"]:
            self.assertEqual(leg["probability_kind"], "method_selected")
            self.assertAlmostEqual(leg["p"], .7)
            self.assertEqual(leg["raw_probability"], .9)
            self.assertEqual(leg["calibrated_probability"], .8)
            self.assertEqual(leg["original_push_probability"], 0)
            self.assertTrue(leg["method_decision"]["promoted"])
        self.assertEqual({q["p"] for q in value["model_report"]["cards"]}, {.9})
        self.assertEqual({q["calibrated"] for q in value["model_report"]["cards"]}, {.8})
        self.assertEqual({r["leg"]["probability_kind"] for r in value["slip_state"]["candidate_records"]}, {"raw", "calibrated"})

    def test_pending_failed_missing_and_revised_authority_keep_calibrated_incumbent(self):
        for name in ("missing", "failed", "pending", "revised"):
            with self.subTest(name=name):
                value = self.cases[name]
                for row in value["slip_report"]["comparisons"]:
                    self.assertFalse(row["method_selection_verified"])
                    self.assertTrue(all(leg["probability_kind"] == "calibrated" and leg["p"] == .8 for leg in row["legs"]))
                self.assertEqual(value["model_report"]["method_selection"]["summary"]["promoted_decisions"], 0)

    def test_research_only_source_never_qualifies_or_promotes(self):
        value = self.cases["research"]
        self.assertIsNone(value["slip_report"]["recommendation"]["NBA"])
        self.assertEqual(value["model_report"]["method_selection"]["summary"]["promoted_decisions"], 0)
        for row in value["slip_report"]["comparisons"]:
            self.assertTrue(row["research_only"])
            self.assertTrue(all(leg["probability_kind"] == "raw" for leg in row["legs"]))

    def test_market_push_mass_is_used_without_rewriting_model_push_mass(self):
        value = self.cases["integer"]
        row = next(x for x in value["slip_report"]["comparisons"] if x["format"] == "2_power")
        leg = next(x for x in row["legs"] if x["line"] == 20.0)
        self.assertEqual(leg["probability_kind"], "method_selected")
        self.assertAlmostEqual(leg["p"], .7*.95)
        self.assertEqual(leg["push_probability"], .05)
        self.assertEqual(leg["original_push_probability"], .1)
        self.assertEqual(value["model_report"]["cards"][0]["push_probability"], .1)


if __name__ == "__main__":
    if "--fixture" in sys.argv:
        print(json.dumps(export_cases(), allow_nan=False, separators=(",", ":")))
    else:
        unittest.main()
