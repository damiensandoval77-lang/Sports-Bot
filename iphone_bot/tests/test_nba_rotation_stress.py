import json
from pathlib import Path
import unittest

from iphone_bot.nba_rotation_stress import evaluate, evaluate_ledger


class TestRotationStress(unittest.TestCase):
    root = Path(__file__).resolve().parents[2]

    def test_fixed_width_and_gap_control_actual_locked_sample(self):
        payload = json.loads((self.root / "research/nba_rotation_veto_2026-12-12_pretip.json").read_bytes())
        report = evaluate(payload)
        for cohort, expected in (("all_joined", [4, 10, 12, 15, 16]),
                                 ("same_baseline_only", [1, 6, 8, 10, 10])):
            rows = report["cohorts"][cohort]
            self.assertEqual([r["extra_pass"] for r in rows["ALL"]["levels"].values()], expected)
            market_results = [v["levels"]["1.0"] for m, v in rows.items() if m != "ALL"]
            self.assertEqual(sum(v["each_control_only_passes"] for v in market_results), 1)

    def test_dont_accept_outcome_control_as_locked_freeze(self):
        with self.assertRaises(ValueError):
            evaluate({"policy": "NBA_ROTATION_VETO_V1", "promotion_eligible": True})

    def test_older_ledger_has_no_promotional_scope(self):
        ledger = json.loads((self.root / "docs/injury_minutes_ledger.json").read_bytes())
        report = evaluate_ledger(ledger)
        self.assertEqual(report["rows"]["settled_played"], 70)
        self.assertEqual(report["matched_game_count"], 9)
        self.assertTrue(all(v["delta_minutes_mae"] > 0 for k, v in report["scales"].items() if k != "0"))
        self.assertFalse(report["promotion_eligible"])

    def test_posttip_and_wrong_source_cannot_be_minutes_input(self):
        ledger = json.loads((self.root / "docs/injury_minutes_ledger.json").read_bytes())
        late = {**ledger["records"][0], "captured_at": "2026-11-08T23:00:00Z"}
        wrong = {**ledger["records"][1], "injury_source_pdf": "https://example.com/report"}
        report = evaluate_ledger({"version": 1, "records": [late, wrong]})
        self.assertEqual(report["rows"], {"invalid_or_not_pregame": 2})
        self.assertEqual(report["matched_game_count"], 0)


if __name__ == "__main__":
    unittest.main()
