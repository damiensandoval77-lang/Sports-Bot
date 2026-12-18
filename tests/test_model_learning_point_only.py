"""Source point forecasts and integer pushes must keep their evidence limits."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from learning import nfl, pipeline, policy
from learning.feeds import stamp
from scripts.recent_catch_rate_receipt import METHOD

FIXTURE = json.loads((Path(__file__).parent / "fixtures/nfl_recent_catch_rate_point_only.json").read_text())
NOW = stamp("2026-12-14T20:01:00Z")


def row():
    return dict(FIXTURE["row"], injury="", season_game_log="[]")


def write_csv(path, item):
    with path.open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(item))
        writer.writeheader()
        writer.writerow(item)


class PointOnlyLearningTests(unittest.TestCase):
    def test_pooled_other_model_errors_cannot_invent_point_only_probability(self):
        q = dict(sport="NFL", stat="REC_YDS", line=65.5, capture=NOW.isoformat(),
                 direction=1, raw=None, source_model=METHOD)
        result = policy.assess(q, NOW, {"flags": []}, dict.fromkeys("ABCDE", 74.74),
                               "A", [0] * 120, 1, lambda p: .95)
        self.assertEqual(result["side"], 1)
        self.assertIsNone(result["p"])
        self.assertIsNone(result["push_probability"])
        self.assertIsNone(result["calibrated"])
        self.assertIn("point estimate only", result["reasons"])

    def test_integer_push_mass_can_block_but_never_clip_a_calibration_map(self):
        q = dict(sport="NFL", stat="REC", line=5., capture=NOW.isoformat(),
                 direction=1, raw=.4, raw_push=.5)
        for mapped in (.8, -1., 1.01, float("nan"), float("inf"), True):
            result = policy.assess(q, NOW, {"flags": []}, dict.fromkeys("ABCDE", 6.),
                                   "A", [0] * 120, 1, lambda p: mapped)
            self.assertEqual((result["p"], result["push_probability"]), (.4, .5))
            self.assertIsNone(result["calibrated"])
            self.assertIn("calibration distribution invalid", result["reasons"])
        valid = policy.assess(q, NOW, {"flags": []}, dict.fromkeys("ABCDE", 6.),
                              "A", [0] * 120, 1, lambda p: .45)
        self.assertEqual(valid["calibrated"], .45)
        self.assertNotIn("calibration distribution invalid", valid["reasons"])

    def test_forecast_loader_requires_the_pinned_point_only_receipt(self):
        original = row()
        game = FIXTURE["schedule"]["games"][0]
        def offers(candidate):
            with TemporaryDirectory() as folder:
                base = Path(folder)
                (base / "latest_2026.json").write_text(json.dumps({"files": ["latest_2026_00.csv"]}))
                (base / "standard_quote_only_2026.json").write_text('{"records": []}')
                write_csv(base / "latest_2026_00.csv", candidate)
                with patch.object(nfl, "NFLDIR", base):
                    return list(nfl.offers({game["game_id"]: game}, NOW,
                                          {(candidate["team"], candidate["player_id"]): []}, {}))
        accepted = offers(original)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["base"], float(original["proj"]))
        self.assertEqual(accepted[0]["source_model"], METHOD)
        self.assertIsNone(accepted[0]["raw"])
        for changes in ({"proj": "90"}, {"p_more": ".9"}, {"pick": "Less"}):
            self.assertEqual(offers(dict(original, **changes)), [])
        bad = json.loads(original["matchup_evidence"])
        bad["recent_catch_rate_only"]["source_received_at"] = "2026-12-14T21:00:00Z"
        self.assertEqual(offers(dict(original, matchup_evidence=json.dumps(bad))), [])

    def test_point_only_training_requires_intact_receipt_and_consistent_grade(self):
        original = dict(row(), actual="80", result="More", won="1", grade_status="graded")
        game = dict(FIXTURE["schedule"]["games"][0], status="final")
        def labels(candidate):
            with TemporaryDirectory() as folder:
                base = Path(folder)
                write_csv(base / "pp_graded_2026.csv", candidate)
                with patch.object(nfl, "NFLDIR", base), patch.object(pipeline, "read", return_value={"records": []}):
                    return pipeline.labels({game["game_id"]: game}, {}, stamp("2026-12-15T08:00:00Z"))
        final, prior, _, cohorts = labels(original)
        self.assertEqual(list(final.values()), [80.])
        self.assertAlmostEqual(prior["NFL REC_YDS"][0], 80-float(original["proj"]))
        self.assertEqual(dict(cohorts), {}, "a point forecast does not train probability calibration")
        for changes in ({"proj": "90"}, {"result": "Less"}, {"won": "0"}, {"p_more": ".9"}):
            final, prior, _, cohorts = labels(dict(original, **changes))
            self.assertEqual(final, {})
            self.assertEqual(dict(prior), {})
            self.assertEqual(dict(cohorts), {})
