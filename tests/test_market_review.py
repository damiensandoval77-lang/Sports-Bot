"""Independent regressions for verified offered-payout binding."""

import copy
import datetime as dt
import unittest

from learning import market_learning as market
from learning import slip_learning


NOW = dt.datetime(2026, 12, 18, 12, tzinfo=dt.timezone.utc)


def model_inputs():
    cards = []
    for index in range(2):
        cards.append(dict(
            sport="NBA", game=f"game-{index}", team=f"T{index}", pid=str(index),
            player=f"Player {index}", stat="PTS", line=20.5, side=1,
            is_standard=True, bookmaker="prizepicks", source="prizepicks_partner",
            quote_id=f"pp-{index}", period="full_game", observed=NOW.isoformat(),
            capture=NOW.isoformat(), start=(NOW+dt.timedelta(hours=1)).isoformat(),
            chosen="A", models={"A": 25.0}, revision="memory_1", cohort="v1|NBA PTS|A",
            probability_cohort="v1|NBA PTS|A", probability_side=1,
            probability_line=20.5, probability_model="A", p=.7, push_probability=0.,
            calibrated=.7, reasons=[], context={"flags": []}))
    report = dict(schema="DAMES_LEARNING_V1", generated=NOW.isoformat(), cards=cards,
                  calibration={"v1|NBA PTS|A": {"validated": True}})
    return cards, report


def offered_inputs():
    _, report = model_inputs()
    _, base = slip_learning.build(NOW, report)
    comparison = next(row for row in base["comparisons"]
                      if row["format"] == "2_power" and row["calibration_verified"])
    offer = dict(id="actual-offer", source="verified-offer-receipt",
                 observed_at=NOW.isoformat(), verified=True, offered=True,
                 format="2_power", leg_ids=[leg["leg_id"] for leg in comparison["legs"]],
                 payout_vector=[0., 0., 4.7])
    _, public = slip_learning.build(NOW, report, payout_quotes=[offer])
    actual = next(row for row in public["comparisons"] if row["payout_verified"])
    candidates = [dict(id=market._id(leg), leg_id=leg["leg_id"],
                       probability_kind=leg["probability_kind"], qualified=True,
                       robust_probability_floor=.65) for leg in actual["legs"]]
    # Isolate the offered comparison from published-base research scenarios.
    public["comparisons"] = [copy.deepcopy(actual)]
    return candidates, public, offer


class MarketReviewTests(unittest.TestCase):
    def test_portfolio_independently_rejects_dependence_inside_one_entry(self):
        for duplicate in ("game", "fixture", "pid"):
            candidates, public, _ = offered_inputs()
            row = public["comparisons"][0]
            if duplicate == "fixture":
                for leg in row["legs"]:
                    leg["fixture"] = "same-canonical-game"
            else:
                row["legs"][1][duplicate] = row["legs"][0][duplicate]
                if duplicate == "game":
                    row["legs"][1]["fixture"] = row["legs"][0]["fixture"]
            # Give the allocator coherent identities and a bound offer; it
            # must enforce dependence itself even if an upstream summary errs.
            for leg, candidate in zip(row["legs"], candidates):
                leg["leg_id"] = slip_learning.digest(slip_learning._identity(leg))
                candidate.update(leg_id=leg["leg_id"], id=market._id(leg))
            row["payout_quote"]["leg_ids"] = [leg["leg_id"] for leg in row["legs"]]
            with self.subTest(duplicate=duplicate):
                plan = market._portfolio_plan(candidates, public, NOW)
                self.assertEqual(plan["positions"], [])
                self.assertEqual(plan["allocated_units"], 0)

    def test_paper_payoff_comes_from_receipt_not_an_inconsistent_summary(self):
        candidates, public, offer = offered_inputs()
        public["comparisons"][0]["payout_vector"] = [0., 0., 100.]
        plan = market._portfolio_plan(candidates, public, NOW)
        # Refusal is also safe; any retained allocation must use its actual offer.
        for position in plan["positions"]:
            self.assertEqual(position["payout_vector"], offer["payout_vector"])
            self.assertAlmostEqual(position["conservative_expected_return"], .65**2*4.7-1)

    def test_frozen_leg_order_follows_verified_receipt(self):
        candidates, public, offer = offered_inputs()
        public["comparisons"][0]["legs"].reverse()
        plan = market._portfolio_plan(candidates, public, NOW)
        self.assertEqual(len(plan["positions"]), 1)
        self.assertEqual([leg["leg_id"] for leg in plan["positions"][0]["legs"]], offer["leg_ids"])

    def test_valid_closing_ledger_cannot_be_replayed_before_processing_time(self):
        cards, model = model_inputs()
        card = cards[0]
        model["cards"] = [card]
        receipt = {name: card[name] for name in ("sport", "game", "start", "pid", "team", "stat", "line", "period")}
        receipt.update(bookmaker="fanduel", source="authorized_provider_receipt", quote_id="book-entry",
                       identity_verified=True, observed_at=card["observed"], captured_at=card["capture"],
                       over_odds=-110, under_odds=-110)
        quotes = dict(schema="DAMES_MARKET_QUOTES_V1", quotes=[receipt])
        state, _ = market.build(NOW, model, market_quotes=quotes)
        start = dt.datetime.fromisoformat(card["start"])
        seen = start-dt.timedelta(minutes=2)
        closing = dict(receipt, quote_id="book-close", observed_at=seen.isoformat(),
                       captured_at=(seen+dt.timedelta(seconds=5)).isoformat())
        after = start+dt.timedelta(minutes=1)
        state, _ = market.build(after, dict(model, generated=after.isoformat(), cards=[]), state,
                                market_quotes=dict(quotes, quotes=[closing]))
        self.assertIsNotNone(state["records"][0]["closing"])
        with self.assertRaises(ValueError):
            market._restore(state, NOW+dt.timedelta(minutes=30))


if __name__ == "__main__":
    unittest.main()
