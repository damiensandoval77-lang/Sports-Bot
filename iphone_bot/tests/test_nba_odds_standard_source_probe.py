import copy
import datetime as dt
import unittest
from iphone_bot.nba_odds_standard_source_probe import evaluate, probe

class SourceProof(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,13,19,0,tzinfo=dt.timezone.utc)
        self.event={"id":"a"*32,"home_team":"Home","away_team":"Away",
                    "commence_time":(self.now+dt.timedelta(hours=1)).isoformat()}
        self.market={"key":"player_points","last_update":self.now.isoformat(),"outcomes":[
                {"description":"Player A","point":15.5,"name":"Over"},
                {"description":"Player A","point":15.5,"name":"Under"},
                {"description":"Promo B","point":6.5,"name":"Over","multiplier":1.25},
                {"description":"Promo B","point":6.5,"name":"Under","multiplier":1.25}]}
        self.data={**self.event,"sport_key":"basketball_nba",
            "bookmakers":[{"key":"prizepicks","markets":[self.market]}]}
    def get(self,path,params,key):
        self.calls.append((path,params))
        if path=="/events":
            return [self.event],{"x-requests-last":"0","x-requests-used":str(500-self.remaining),
                                 "x-requests-remaining":str(self.remaining)}
        return self.data,{"x-requests-last":"1"}
    def test_cost_and_scope(self):
        self.calls=[];self.remaining=500
        result=probe("fixture",self.get,lambda:self.now)
        self.assertEqual(result["fresh_standard_pairs"],1)
        self.assertEqual(result["free_credits_used"],1)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[1][1],{"bookmakers":"prizepicks","markets":"player_points"})
        self.assertNotIn("Player A",str(result))
    def test_strict_quota_and_no_key(self):
        self.calls=[];self.remaining=1
        self.assertEqual(probe("fixture",self.get,lambda:self.now)["prop_calls"],0)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(probe("",self.get,lambda:self.now)["prop_calls"],0)
        self.assertEqual(len(self.calls),1)
    def test_alternate_wrong_book_stale_duplicate_or_event(self):
        for variant in ("alternate","wrong_book","stale","duplicate","wrong_event"):
            with self.subTest(variant=variant):
                d=copy.deepcopy(self.data)
                m=d["bookmakers"][0]["markets"][0]
                if variant=="alternate": m["key"]="player_points_alternate"
                if variant=="wrong_book": d["bookmakers"][0]["key"]="fanduel"
                if variant=="stale": m["last_update"]=(self.now-dt.timedelta(minutes=31)).isoformat()
                if variant=="duplicate": m["outcomes"].append(m["outcomes"][0])
                if variant=="wrong_event": d["away_team"]="Other"
                self.assertEqual(evaluate(d,self.event,self.now)["fresh_standard_pairs"],0)
