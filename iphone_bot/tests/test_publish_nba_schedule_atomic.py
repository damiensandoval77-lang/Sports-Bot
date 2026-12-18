import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from iphone_bot import publish_nba_schedule_atomic as publisher
from iphone_bot.publish_nba_schedule_atomic import stage
from iphone_bot.tests.test_season_schedule_baseline import baseline, NOW
from iphone_bot.season_schedule_baseline import ET

class AtomicSchedulePublishTests(unittest.TestCase):
    def test_stale_zero_game_refresh_never_erases_published_season(self):
        master=baseline()
        current={"generated_at":"2026-11-10T18:20:00+00:00","status":"THIRD_PARTY_NBA_SCHEDULE_ONLY",
                 "coverage_complete":True,"games":[],"total_games":0}
        candidate={"generated_at":"2026-11-10T18:30:00+00:00","status":"SCHEDULE_UNAVAILABLE",
                   "coverage_complete":False,"games":[],"total_games":0}
        result,persisted=stage(candidate,master,current,master,now=NOW)
        expected=sum(g["date_eastern"] in {"2026-11-10","2026-11-11"} for g in master["games"])
        self.assertEqual(result["total_games"],expected)
        self.assertTrue(result["coverage_complete"])
        self.assertEqual(persisted["total_games"],1050)
        self.assertGreater(result["baseline_recovered"],0)

    def test_newer_trusted_score_is_retained_for_matching_game(self):
        master=baseline()
        today=NOW.astimezone(ET).date().isoformat()
        original=next(g for g in master["games"] if g["date_eastern"]==today)
        observed={**original,"game_state":"in","home_score":86,"away_score":79}
        current={"generated_at":"2026-11-10T18:30:00+00:00",
                 "coverage_complete":True,"games":[observed]}
        old_candidate={"generated_at":"2026-11-10T17:30:00+00:00",
                       "status":"SCHEDULE_UNAVAILABLE","games":[]}
        result,_=stage(old_candidate,master,current,master,now=NOW)
        found=next(g for g in result["games"] if g["id"]==original["id"])
        self.assertEqual(found["home_score"],86)
        self.assertEqual(found["game_state"],"in")

    def test_unknown_or_corrupt_season_cannot_replace_verifiable_master(self):
        master=baseline()
        corrupt={"status":"INVALID","games":[]}
        result,persisted=stage({},corrupt,{},master,now=NOW)
        self.assertEqual(persisted["status"],master["status"])
        self.assertTrue(result["coverage_complete"])

    def test_two_invalid_season_sources_refuse_to_publish(self):
        with self.assertRaises(ValueError):
            stage({},{"status":"UNKNOWN"},{},{"status":"UNKNOWN"},now=NOW)

    def test_midnight_publish_keeps_schedule_and_horizon_on_the_same_day(self):
        master=baseline()
        before=dt.datetime(2026,11,11,4,59,tzinfo=dt.timezone.utc)
        after=dt.datetime(2026,11,11,5,1,tzinfo=dt.timezone.utc)
        daily,_=stage({},master,{},master,now=before)

        class Clock(dt.datetime):
            @classmethod
            def now(cls,tz=None):
                return after if tz is None else after.astimezone(tz)

        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name,data in [("nba_schedule.json",daily),("new-day.json",daily),
                              ("nba_season_schedule_2026_27.json",master),("new-season.json",master)]:
                (root/name).write_text(json.dumps(data))
            with patch.object(publisher,"DOCS",root),patch.dict("os.environ",{"RUNNER_TEMP":folder}),patch.object(publisher.dt,"datetime",Clock):
                publisher.main()
            published=json.loads((root/"nba_schedule.json").read_text())
            horizon=json.loads((root/"nba_schedule_horizon_audit.json").read_text())
        self.assertEqual(published["dates_eastern"],["2026-11-11","2026-11-12"])
        self.assertEqual(horizon["next_14_days"][0]["date_eastern"],"2026-11-11")
        self.assertEqual(set(horizon["next_two_days_reconciliation"]),set(published["dates_eastern"]))
        self.assertEqual(horizon["checked_at"],published["generated_at"])
        self.assertEqual(horizon["status"],"READY")
        self.assertFalse(published["has_sportsbook_props"])

    def test_pull_request_cannot_collect_or_publish_schedule(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/nba-schedule.yml").read_text()
        self.assertIn("  pull_request:",workflow)
        for name in ("Refresh verified full season fixture schedule", "Publish daily and full-season fixtures"):
            step=workflow.split("- name: "+name,1)[1].split("      - name:",1)[0]
            self.assertIn("if: github.event_name != 'pull_request'",step)
        staging=next(line for line in workflow.splitlines() if "git add docs/nba_schedule.json" in line)
        self.assertIn("docs/nba_schedule_horizon_audit.json",staging)

if __name__=="__main__":
    unittest.main()
