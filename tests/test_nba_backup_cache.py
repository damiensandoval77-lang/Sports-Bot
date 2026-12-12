import unittest
from datetime import datetime, timezone
from scripts.audit_nba_backup_cache import audit


class CacheGuard(unittest.TestCase):
    now=datetime(2026,12,12,15,20,tzinfo=timezone.utc)
    def fixture(self):
        start="2026-12-12T22:00:00+00:00"
        row=dict(gameId="401910090",away="MIL",home="MEM",start=start,player="Test",
                 team="MIL",stat="PTS",line=18.5,projection=18.6,observed="2026-12-12T15:00:00+00:00")
        board=dict(status="VERIFIED_BACKUP_COMPARISONS",calibrated=False,date="2026-12-12",
                   publishedAt="2026-12-12T15:15:00+00:00",rows=[row])
        schedule={"games":[dict(id="401910090",start=start,away_abbreviation="MIL",home_abbreviation="MEM")]}
        return board,schedule,dict(status="PUBLISHED_SAMPLE")
    def test_never_lets_sample_become_top5_even_when_fresh(self):
        r=audit(*self.fixture(),self.now)
        self.assertEqual(r["fresh_sample_rows"],1)
        self.assertTrue(r["never_ranked_top_5"])
        self.assertFalse(r["data_endpoint_allowed"])
    def test_304_does_not_rejuvenate_old_quotes(self):
        b,s,x=self.fixture()
        b["rows"][0]["observed"]="2026-12-12T14:49:59+00:00"
        for status in (None,200,304,403,429,503):
            r=audit(b,s,x,self.now,status)
            self.assertFalse(r["data_endpoint_allowed"])
            self.assertEqual(r["state"],"NO_FRESH_VERIFIED_BACKUP_QUOTES")
            self.assertEqual(r["rejected"],{"STALE_SOURCE_OBSERVATION":1})
    def test_newer_publication_time_does_not_reset_source_age(self):
        b,s,x=self.fixture()
        b["publishedAt"]=self.now.isoformat()
        b["rows"][0]["observed"]="2026-12-12T14:30:00+00:00"
        self.assertEqual(audit(b,s,x,self.now)["fresh_coverage_games"],0)
    def test_same_game_team_or_kickoff_mismatch_fail_closed(self):
        for k,v in (("team","NYK"),("start","2026-12-12T22:30:00+00:00")):
            b,s,x=self.fixture()
            b["rows"][0][k]=v
            self.assertEqual(audit(b,s,x,self.now)["fresh_coverage_games"],0)
    def test_future_observation_is_not_current(self):
        b,s,x=self.fixture()
        b["rows"][0]["observed"]="2026-12-12T15:21:00+00:00"
        self.assertEqual(audit(b,s,x,self.now)["fresh_sample_rows"],0)
    def test_duplicate_market_withholds_all_rows_for_it(self):
        b,s,x=self.fixture()
        b["rows"].append({**b["rows"][0],"line":15.5})
        self.assertEqual(audit(b,s,x,self.now)["fresh_sample_rows"],0)


if __name__=="__main__":
    unittest.main()
