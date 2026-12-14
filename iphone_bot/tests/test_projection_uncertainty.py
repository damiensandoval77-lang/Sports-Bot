import copy
import unittest
from datetime import datetime, timedelta, timezone

from iphone_bot.projection_uncertainty import METHOD,build_reference,valid_reference
from iphone_bot.preserve_no_line_forecasts import merge


class Estimator:
    def predict(self, frame):
        return [12.5] * len(frame)


def model():
    return {"model":Estimator(),"features":["PTS_L5"],"fill_values":{"PTS_L5":10},
        "feature_schema":"NBA_PRIOR_PLAYER_TEAM_SEASON_FEATURES_V2",
        "training_source_sha256":"1"*64,
        "training_cohort":"PRIOR_PLAYER_TEAM_SEASON_PLAYED_GAMES_MIN1",
        "target":"PTS","cutoff":"2025-01-01",
        "experimental_residuals":[(x-500)/100 for x in range(1000)],
        "residual_calibration":{"method":METHOD,"real_market_calibrated":False,
            "train_before":"2024-01-01","calibration_from":"2024-01-01",
            "calibration_through":"2024-12-31","calibration_rows":1000}}


class ProjectionUncertaintyTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,13,22,0,tzinfo=timezone.utc)

    def test_reference_contains_actual_sorted_errors_and_stable_model_identity(self):
        source=model()
        reference=build_reference(source,"PTS",self.now)
        later=build_reference(source,"PTS",self.now+timedelta(minutes=1))
        self.assertTrue(valid_reference(reference))
        self.assertEqual(reference["sorted_residuals"],source["experimental_residuals"])
        self.assertEqual(reference["sample_size"],1000)
        self.assertEqual(reference["model_version"],"NBA_PRIOR_PLAYER_TEAM_SEASON_FEATURES_V2")
        self.assertEqual(reference["training_source_sha256"],source["training_source_sha256"])
        self.assertEqual(reference["training_cohort"],source["training_cohort"])
        self.assertEqual(reference["reference_id"],later["reference_id"])
        self.assertEqual(reference["model_reference"],later["model_reference"])
        self.assertFalse(reference["calibrated"])
        self.assertEqual(reference["support"],"nonnegative_integer")
        altered=copy.deepcopy(reference)
        altered["sorted_residuals"][-1]+=1
        self.assertFalse(valid_reference(altered))

    def test_missing_nonfinite_or_leaky_residuals_never_become_an_estimate_reference(self):
        for mutation in [
            {"experimental_residuals":[0]*999},
            {"experimental_residuals":[0]*999+[float("nan")]},
            {"experimental_residuals":[0]*999+[True]},
            {"cutoff":"2024-12-30"},
            {"cutoff":"2027-01-01"},
            {"target":"AST"},
        ]:
            self.assertIsNone(build_reference({**model(),**mutation},"PTS",self.now))
        bad=model();bad["residual_calibration"]["calibration_train_before"]="unused"
        bad["residual_calibration"]["train_before"]="2024-06-01"
        self.assertIsNone(build_reference(bad,"PTS",self.now))

    def test_new_pretip_versions_preserve_original_forecast_without_retrofitting_it(self):
        tip=self.now+timedelta(hours=2)
        old={"player":"A Player","player_id":"1","team":"BOS",
            "game":"Boston Celtics @ New York Knicks","start":tip.isoformat(),
            "stat":"PTS","projection":10.0,"is_pregame_prediction":True,
            "line":None,"direction":None,"calibrated_probability":None,
            "captured_at":(self.now-timedelta(hours=1)).isoformat()}
        existing={"status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE","predictions":[old]}
        reference=build_reference(model(),"PTS",self.now)
        new={**old,"projection":12.5,"captured_at":self.now.isoformat(),
             "model_reference":reference["model_reference"],"error_reference_id":reference["reference_id"]}
        feed={"status":"PREGAME_PROJECTIONS_NO_LINES","generated_at":self.now.isoformat(),
              "predictions":[new],"error_references":{reference["reference_id"]:reference}}
        result=merge(existing,feed,self.now)
        self.assertEqual(result["predictions"],[old])
        self.assertEqual(result["prediction_versions"],[new])
        self.assertEqual(list(result["error_references"]),[reference["reference_id"]])
        self.assertNotIn("error_reference_id",result["predictions"][0])
        for alteration in [{"captured_at":tip.isoformat()},
                           {"model_reference":"0"*64},{"stat":"REB"},
                           {"captured_at":(self.now-timedelta(minutes=1)).isoformat()}]:
            changed=copy.deepcopy(feed);changed["predictions"]=[{**new,**alteration}]
            rejected=merge(existing,changed,tip+timedelta(minutes=1))
            self.assertEqual(rejected["prediction_versions"],[])


if __name__=="__main__":
    unittest.main()
