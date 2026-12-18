import datetime as dt
import math
import unittest

from learning import market_reference, policy
from scripts.publish_sports_snapshot import OUTPUTS, EXTRA, matches


class SlipIntegration(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 18, 3, 0, tzinfo=dt.timezone.utc)

    def test_residual_push_mass_uses_the_same_prediction_distribution(self):
        q = dict(line=10, stat="PTS", sport="NBA", capture=self.now.isoformat())
        result = policy.assess(q, self.now, dict(flags=[]), dict.fromkeys("ABCDE", 12),
                               "A", [-2, 0] * 50, 1, None)
        self.assertAlmostEqual(result["p"], 0.5)
        self.assertAlmostEqual(result["push_probability"], 0.5)
        self.assertIsNone(result["calibrated"])

    def test_nfl_fantasy_preserves_twentieth_yard_scoring_pushes(self):
        q = dict(line=20.04, stat="FPTS", sport="NFL", capture=self.now.isoformat())
        result = policy.assess(q, self.now, dict(flags=[]), dict.fromkeys("ABCDE", 20.14),
                               "B", [-0.10] * 100, 1, None)
        self.assertEqual(result["p"], 0)
        self.assertEqual(result["push_probability"], 1)

    def test_raw_probability_preserves_its_original_push_mass(self):
        q = dict(line=4, stat="REC", sport="NFL", capture=self.now.isoformat(),
                 direction=1, raw=.55, raw_push=.12)
        result = policy.assess(q, self.now, dict(flags=[]), dict.fromkeys("ABCDE", 5),
                               "A", [0] * 100, 1, lambda p: p)
        self.assertEqual(result["p"], .55)
        self.assertEqual(result["push_probability"], .12)

    def test_probability_diagnostics_do_not_claim_validation(self):
        rows = [dict(p=.6, win=1, game="a"), dict(p=.6, win=0, game="a"),
                dict(p=.6, win=1, game="b"), dict(p=.6, win=0, game="b")]
        result = policy.probability_diagnostics(rows)
        self.assertEqual(result["samples"], 4)
        self.assertEqual(result["games"], 2)
        self.assertEqual(result["observed_hit_rate"], .5)
        self.assertAlmostEqual(result["brier"], .26)
        self.assertAlmostEqual(result["log_loss"], -(math.log(.6) + math.log(.4)) / 2, places=6)
        self.assertTrue(result["diagnostic_only"])
        self.assertEqual(result["bins"][0]["gap"], -.1)

    def test_new_generated_files_and_input_receipts_are_in_publication_scope(self):
        for path in ("docs/slip_value.json", "data/model_lab/slips.json"):
            self.assertTrue(matches(path, OUTPUTS["learning"]))
        for path in ("data/model_lab/payout_quotes.json", "data/model_lab/market_quotes.json"):
            self.assertTrue(matches(path, EXTRA["learning"]))
        self.assertFalse(matches("docs/unrelated.json", OUTPUTS["learning"]))

    def test_nfl_fantasy_market_odds_require_push_evidence_at_point_zero_four(self):
        seen = self.now.isoformat()
        start = (self.now + dt.timedelta(hours=4)).isoformat()
        card = dict(sport="NFL", game="g", pid="p", team="SEA", stat="FPTS", line=20.04,
                    side=1, period="full_game", scoring_rules="PRIZEPICKS_NFL_OFFENSIVE_PPR_V1",
                    observed=seen, capture=seen, start=start)
        quote = dict(card, bookmaker="fanduel", source="saved-authorized-receipt", quote_id="q",
                     identity_verified=True, observed_at=seen, captured_at=seen,
                     over_odds=-110, under_odds=-110)
        result = market_reference.match(card, dict(schema=market_reference.SCHEMA, quotes=[quote]), self.now)
        self.assertEqual(result["status"], "unavailable")
        self.assertIn("push", result["reason"])
        quote["push_probability"] = .1
        result = market_reference.match(card, dict(schema=market_reference.SCHEMA, quotes=[quote]), self.now)
        self.assertEqual(result["status"], "matched")
        self.assertAlmostEqual(result["probability"], .45)


if __name__ == "__main__":
    unittest.main()
