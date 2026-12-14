import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from iphone_bot.check_models import report


class ReadinessTests(unittest.TestCase):
    def test_published_forecasts_are_not_missing_because_a_fresh_checkout_lacks_joblib(self):
        now=datetime(2026,12,13,22,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/"docs").mkdir()
            row={"player_id":"1","team":"BOS","game":"BOS @ NYK","stat":"PTS","projection":20,
                 "start":(now+timedelta(hours=2)).isoformat(),"is_pregame_prediction":True,
                 "line":None,"direction":None}
            feed={"status":"PREGAME_PROJECTIONS_NO_LINES","generated_at":now.isoformat(),"predictions":[row]}
            path=root/"docs/ai_projection_fallback.json";path.write_text(json.dumps(feed))
            result=report(root,now)
            self.assertTrue(result["published_forecasts_available"])
            self.assertFalse(result["ready_for_inference"])
            self.assertEqual(result["published_upcoming_rows"],1)
            feed["generated_at"]=(now-timedelta(days=3)).isoformat();path.write_text(json.dumps(feed))
            self.assertFalse(report(root,now)["published_forecasts_available"])
            feed["generated_at"]=(now+timedelta(minutes=1)).isoformat();path.write_text(json.dumps(feed))
            self.assertFalse(report(root,now)["published_forecasts_available"])


if __name__=="__main__":unittest.main()
