import copy
import hashlib
import json
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
import joblib
import numpy as np
import pandas as pd
import sklearn
from iphone_bot.nba_advanced_features import FEATURES, SCHEMA
from iphone_bot.nba_model_context import model_input
from iphone_bot.nba_model_training import fit_bundle, model_code_sha256
from iphone_bot.train_provisional import approved_markets,approved_conditioning,uncertainty_code_sha256
from iphone_bot.nba_pregame_features import FEATURES as BASE_FEATURES, SCHEMA as BASE_SCHEMA
from iphone_bot.daily_projection_fallback import build
from iphone_bot.tests.test_daily_projection_fallback import schedule, form, history


class EchoEstimator:
    def __init__(self, **kwargs):
        pass
    def fit(self, x, y):
        return self
    def predict(self, x):
        return x.iloc[:, 0].to_numpy()


class FeatureEstimator:
    def __init__(self, feature):
        self.feature = feature
    def predict(self, x):
        return x[self.feature].to_numpy()


class ConstantEstimator:
    def predict(self, x):
        return np.full(len(x),10.049)


class ModelTrainingTests(unittest.TestCase):
    def test_calibration_prediction_residual_alignment_and_earlier_only_fill(self):
        days = pd.date_range("1990-01-01", periods=10000)
        values = np.full(10000, 1000.)
        values[:2000] = 2
        values[2000:6000] = np.nan
        values[6000] = np.nan
        frame = pd.DataFrame({"PLAYER_ID": np.arange(10000), "GAME_DATE": days,
            "MIN": 27., "MIN_L10": 25., "PTS": np.arange(10000)%30, "x": values})
        with patch("iphone_bot.nba_model_training.HistGradientBoostingRegressor", EchoEstimator):
            bundle, records = fit_bundle(frame, ["x"], "PTS", days[6000], days[9000], "TEST", "a"*64)
        cal = records[records.split == "calibration"]
        self.assertEqual(len(bundle["calibration_predictions"]), 3000)
        self.assertEqual(bundle["calibration_predictions"][0], 2.)
        self.assertEqual(bundle["fill_values"]["x"], 1000.)
        np.testing.assert_allclose(cal.prediction, bundle["calibration_predictions"])
        np.testing.assert_allclose(cal.actual-cal.prediction, bundle["experimental_residuals"])
        self.assertEqual(bundle["residual_calibration"]["calibration_through"], str(days[8999].date()))

    def test_failed_market_source_or_stack_cannot_promote(self):
        report = {"status": "RETROSPECTIVE_CHRONOLOGICAL_ADVANCED_MODEL_VALIDATION",
            "historical_source_sha256": "a"*64, "candidate_schema": SCHEMA, "features": list(FEATURES),
            "model_code_sha256": model_code_sha256(),
            "versions": {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__, "joblib": joblib.__version__},
            "promoted_markets": ["PTS", "REB"], "metrics": {stat: {
                "accepted_by_predeclared_gate": True, "date_clustered_delta_ci95": [-.1, -.01],
                "by_pregame_minutes": {"24plus": {"date_clustered_delta_ci95": [-.1, -.01]}}} for stat in ("PTS", "REB")}}
        self.assertEqual(approved_markets(report, "a"*64), {"PTS", "REB"})
        report["metrics"]["REB"]["by_pregame_minutes"]["24plus"]["date_clustered_delta_ci95"] = [-.1, .01]
        self.assertEqual(approved_markets(report, "a"*64), {"PTS"})
        self.assertEqual(approved_markets(report, "b"*64), set())
        changed = copy.deepcopy(report); changed["versions"]["sklearn"] = "different"
        self.assertEqual(approved_markets(changed, "a"*64), set())
        changed = copy.deepcopy(report); changed["features"].pop()
        self.assertEqual(approved_markets(changed, "a"*64), set())
        changed = copy.deepcopy(report); changed["model_code_sha256"]["nba_advanced_features.py"] = "changed"
        self.assertEqual(approved_markets(changed, "a"*64), set())
        report["calibration_training_before"]="2024-01-01"
        report["production_training_before"]="2025-01-01"
        self.assertEqual(approved_markets(report,"a"*64,pd.Timestamp("2024-01-01"),pd.Timestamp("2025-01-01")),{"PTS"})
        self.assertEqual(approved_markets(report,"a"*64,pd.Timestamp("2024-02-01"),pd.Timestamp("2025-01-01")),set())

    def test_uncertainty_promotion_is_bound_to_selected_point_model_source_and_code(self):
        bundle={"feature_schema":SCHEMA,"training_source_sha256":"a"*64,
            "calibration_predictions":[1]*4000,"experimental_residuals":[0]*4000,"cutoff":"2025-01-01",
            "residual_calibration":{"calibration_from":"2024-01-01","calibration_through":"2024-12-31"}}
        report={"status":"RETROSPECTIVE_FIXED_CONDITIONAL_DISTRIBUTION_COMPARISON",
            "training_source_sha256":"a"*64,"point_validation_sha256":"b"*64,
            "point_model_code_sha256":model_code_sha256(),
            "versions":{"numpy":np.__version__,"pandas":pd.__version__,"sklearn":sklearn.__version__,"joblib":joblib.__version__},
            "uncertainty_code_sha256":uncertainty_code_sha256(),"model_variants":{"PTS":SCHEMA},
            "real_market_calibrated":False,
            "metrics":{"PTS":{"accepted":True,"calibration_rows":4000,"calibration_from":"2024-01-01",
                "calibration_through":"2024-12-31","holdout_from":"2025-01-01",
                "cohorts":{name:{"delta_ci95":[-.1,-.01]} for name in ("overall","prior_minutes_24plus")}}}}
        self.assertTrue(approved_conditioning(report,"PTS",bundle,"b"*64))
        for key,value in [("training_source_sha256","c"*64),("point_validation_sha256","c"*64),
                          ("versions",{}),("model_variants",{"PTS":BASE_SCHEMA}),
                          ("uncertainty_code_sha256",{}),("point_model_code_sha256",{}),("real_market_calibrated",True)]:
            changed=copy.deepcopy(report);changed[key]=value
            self.assertFalse(approved_conditioning(changed,"PTS",bundle,"b"*64))
        for key,value in [("calibration_rows",3999),("calibration_from","2024-02-01"),
                          ("holdout_from","2025-02-01"),("accepted",False)]:
            changed=copy.deepcopy(report);changed["metrics"]["PTS"][key]=value
            self.assertFalse(approved_conditioning(changed,"PTS",bundle,"b"*64))
        changed=copy.deepcopy(report)
        changed["metrics"]["PTS"]["cohorts"]["prior_minutes_24plus"]["delta_ci95"]=[-.1,.001]
        self.assertFalse(approved_conditioning(changed,"PTS",bundle,"b"*64))
        # Retained V2 markets must reject stale point-code evidence too.
        baseline_bundle=copy.deepcopy(bundle);baseline_bundle["feature_schema"]=BASE_SCHEMA
        baseline_report=copy.deepcopy(report);baseline_report["model_variants"]["PTS"]=BASE_SCHEMA
        self.assertTrue(approved_conditioning(baseline_report,"PTS",baseline_bundle,"b"*64))
        with patch("iphone_bot.train_provisional.model_code_sha256",return_value={"changed":"code"}):
            self.assertFalse(approved_conditioning(baseline_report,"PTS",baseline_bundle,"b"*64))

    def test_actual_model_input_uses_training_medians_and_identifies_proxies(self):
        model = {"feature_schema": SCHEMA, "features": ["MIN_L10", "OPP_PTS_ALLOWED_PER100_L10"],
            "fill_values": {"MIN_L10": 20, "OPP_PTS_ALLOWED_PER100_L10": 113}}
        x, evidence = model_input(model, {"MIN_L10": 31., "OPP_PTS_ALLOWED_PER100_L10": np.nan})
        self.assertEqual(x.iloc[0].to_dict(), {"MIN_L10": 31., "OPP_PTS_ALLOWED_PER100_L10": 113.})
        self.assertEqual(evidence["imputed_features"], ["OPP_PTS_ALLOWED_PER100_L10"])
        self.assertFalse(evidence["genuine_tracking_features_used"])
        self.assertIn("reciprocal_team_possession_proxy", evidence["feature_groups"])
        expected = hashlib.sha256(json.dumps(x.iloc[0].to_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(evidence["input_sha256"], expected)

    def test_publisher_uses_advanced_inputs_only_for_promoted_market(self):
        now = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)
        games = [{**row, "opponent": "MIA", "FGM": 8, "FG3M": 2, "FTM": 2,
            "FTA": 3, "OREB": 1, "DREB": 4} for row in history(now)]
        models = {"PTS": {"features": list(FEATURES), "feature_schema": SCHEMA,
                "fill_values": {}, "model": FeatureEstimator("PTS_OPPORTUNITY_BASE")},
            "REB": {"features": list(BASE_FEATURES), "feature_schema": BASE_SCHEMA,
                "fill_values": {}, "model": FeatureEstimator("REB_L10")}}
        report = build(schedule(now), form(now), games, models, now)
        rows = {row["stat"]: row for row in report["predictions"]}
        self.assertEqual(rows["PTS"]["projection"], 20.)
        self.assertEqual(rows["REB"]["projection"], 5.)
        self.assertEqual(rows["PTS"]["model_context"]["feature_count"], 76)
        self.assertEqual(rows["REB"]["model_context"]["feature_count"], 27)
        self.assertIsNone(rows["PTS"]["calibrated_probability"])

    def test_new_forecast_keeps_full_precision_for_distribution_boundaries(self):
        now=datetime(2026,11,8,20,tzinfo=timezone.utc)
        models={"PTS":{"features":list(BASE_FEATURES),"feature_schema":BASE_SCHEMA,
                       "fill_values":{},"model":ConstantEstimator()}}
        result=build(schedule(now),form(now),history(now),models,now)
        self.assertEqual(result["predictions"][0]["projection"],10.049)
        self.assertNotEqual(result["predictions"][0]["projection"],10.0)


if __name__ == "__main__":
    unittest.main()
