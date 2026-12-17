import unittest
import datetime as dt
from learning import nba_sparse_shadow as s

class SparseShadowTests(unittest.TestCase):
    def test_previous_team_only_before_tip(self):
        start=dt.datetime(2026,10,1,tzinfo=dt.timezone.utc)
        games={}
        for i in range(10):
            team="A" if i<5 else "B"
            value=10 if i<5 else 30
            games[str(i)]={"start":(start+dt.timedelta(days=i)).isoformat(),
                "teams":{team:{"players":{"1":{"m":20,"PTS":value,"AST":2,"REB":3,"PRA":value+5}}}}}
        rows=s.observations(games,start+dt.timedelta(days=20))
        pts=rows["sparse_same_team|PTS"]
        self.assertEqual(len(pts),5)
        self.assertEqual(pts[0]["models"]["recent_all"],10)
        self.assertEqual(pts[0]["actual"],30)
        self.assertEqual(pts[0]["models"]["team_shrinkage"],10)
        self.assertEqual(pts[-1]["game"],"9")
        report=s.evaluate(games,start+dt.timedelta(days=20))
        self.assertFalse(report["applied_to_picks"])
        self.assertFalse(report["groups"]["sparse_same_team|PTS"]["candidate_passed"])
    def test_future_and_overlapping_games_not_used(self):
        now=dt.datetime(2026,10,10,tzinfo=dt.timezone.utc)
        self.assertEqual(s.observations({"future":{"start":now.isoformat(),"teams":{}}},now),{})
