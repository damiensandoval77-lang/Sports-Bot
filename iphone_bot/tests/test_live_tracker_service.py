import copy
import unittest
from datetime import datetime,timezone,timedelta
from iphone_bot.live_tracker_service import collect,health,POLL_SECONDS

NOW=datetime(2026,11,9,1,10,tzinfo=timezone.utc)
MATCHUP="Brooklyn Nets @ Dallas Mavericks"
EVENT_ID="401999123"
def event():
    return {"id":EVENT_ID,"date":"2026-11-09T01:00:00Z","status":{"type":{"state":"in","shortDetail":"Q2 9:10"},
             "period":2,"displayClock":"9:10","clock":550},
            "competitions":[{"competitors":[
                {"homeAway":"away","team":{"displayName":"Brooklyn Nets"}},
                {"homeAway":"home","team":{"displayName":"Dallas Mavericks"}}]}]}
def summary():
    return {"header":{"id":EVENT_ID,"competitions":[{"id":EVENT_ID,
        "status":{"type":{"state":"in","shortDetail":"Q2 8:00"},"period":2,"displayClock":"8:00"},
        "competitors":[
        {"homeAway":"away","team":{"displayName":"Brooklyn Nets"}},
        {"homeAway":"home","team":{"displayName":"Dallas Mavericks"}}]}]},
        "boxscore":{"players":[{"team":{"abbreviation":"DAL"},
            "statistics":[{"labels":["PTS","REB","AST"],
                "athletes":[{"athlete":{"id":"5041939","displayName":"Cooper Flagg"},
                              "stats":["9","3","1"]}]}]}]}}

class AlwaysOnLiveDataTests(unittest.TestCase):
    def test_exact_dallas_player_observation_and_coverage(self):
        def request(path):
            return {"events":[event()]} if "scoreboard" in path else summary()
        report=collect(None,request,NOW)
        self.assertEqual(report["coverage_status"],"COMPLETE")
        self.assertEqual(report["games"][0]["game"],MATCHUP)
        self.assertEqual(report["games"][0]["player_rows"][0]["PRA"],13)
        self.assertEqual(report["games"][0]["observed_at"],NOW.isoformat())
        self.assertFalse(report["games"][0]["stale"])
        self.assertEqual(report["games"][0]["clock"],480) # summary, not older scoreboard550
    def test_errored_boxscore_is_explicit_missing(self):
        def request(path):
            if "summary" in path:raise OSError("blocked")
            return {"events":[event()]}
        report=collect(None,request,NOW)
        self.assertEqual(report["coverage_status"],"PARTIAL_LIVE_DATA")
        self.assertEqual(report["coverage"]["missing_fresh_matchups"],[MATCHUP])
        self.assertEqual(report["games"],[])
        self.assertIn("OSError",[e["reason"] for e in report["errors"]])
    def test_older_actuals_retained_with_original_timestamp(self):
        older=NOW.replace(minute=0)
        previous=collect(None,lambda p:{"events":[event()]} if "scoreboard" in p else summary(),older)
        def request(path):
            if "summary" in path:raise OSError("offline")
            return {"events":[event()]}
        report=collect(previous,request,NOW)
        self.assertEqual(report["games"][0]["observed_at"],older.isoformat())
        self.assertTrue(report["games"][0]["stale"])
        self.assertFalse(report["coverage"]["complete"])
    def test_overnight_service_keeps_original_game_date_and_queries_bounded_days(self):
        now=datetime(2026,11,9,5,10,tzinfo=timezone.utc)
        calls=[]
        def request(path):
            calls.append(path)
            if "summary" in path:return summary()
            return {"events":[event()] if "dates=20261108" in path else []}
        report=collect(None,request,now)
        self.assertEqual(report["dates_eastern"],["2026-11-08","2026-11-09"])
        self.assertEqual(report["games"][0]["date_eastern"],"2026-11-08")
        self.assertEqual(report["games"][0]["start"],"2026-11-09T01:00:00+00:00")
        self.assertEqual(sum("scoreboard" in path for path in calls),2)
    def test_missing_scoreboard_does_not_become_successful_empty_feed(self):
        with self.assertRaisesRegex(ValueError,"SCOREBOARD_EVENTS_MISSING"):
            collect(None,lambda path:{},NOW)
    def test_health_requires_fresh_complete_current_source_observation(self):
        report=collect(None,lambda path:{"events":[event()]} if "scoreboard" in path else summary(),NOW)
        self.assertEqual(health(report,now=NOW)["status"],"HEALTHY")
        incomplete=copy.deepcopy(report);incomplete["coverage"]["complete"]=False
        bad=copy.deepcopy(report);bad["errors"]=[{"reason":"MISSING_SOURCE"}]
        future=copy.deepcopy(report);future["captured_at"]=(NOW+timedelta(seconds=1)).isoformat()
        malformed=copy.deepcopy(report);malformed["captured_at"]="bad"
        for candidate in (incomplete,bad,future,malformed,None):
            with self.subTest(candidate=candidate):
                self.assertEqual(health(candidate,now=NOW)["status"],"DEGRADED")
        self.assertEqual(health(report,error="OSError",now=NOW)["status"],"DEGRADED")
        self.assertEqual(health(report,now=NOW+timedelta(seconds=2*POLL_SECONDS+30))["status"],"DEGRADED")
if __name__=="__main__":unittest.main()
