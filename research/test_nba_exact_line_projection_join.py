import unittest
from research.nba_exact_line_projection_join import join_game

class ExactJoin(unittest.TestCase):
    def setUp(self):
        self.tip="2026-12-13T22:00:00Z"
        self.before="2026-12-13T21:40:00Z"
        self.game={"canonical_game_id":"401","official_game_id":"002","start":self.tip,
          "game":"Away @ Home","away_code":"AWY","home_code":"HME",
          "official_fixture_verified":True,"official_schedule_observed_at":self.before,"official_schedule_sha256":"a"*64}
        self.roster={"official_game_id":"002","start":self.tip,"observed_at":self.before,
          "identity_source_verified":True,"source_authorized":True,"complete_two_team_roster":True,
          "snapshot_sha256":"b"*64,
          "players":[{"player":"Exact Jr.","player_id":"1","team":"AWY"},
                     {"player":"Other Name","player_id":"2","team":"HME"}]}
        self.quote={"canonical_game_id":"401","league":"NBA","source":"the_odds_api",
          "bookmaker":"prizepicks","matchup":"Away @ Home","is_standard":True,"player":"Exact Jr.",
          "market_key":"player_assists","line":4.5,"observed_at":self.before,"captured_at":self.before,
          "event_start":self.tip}
        self.forecast={"game":"Away @ Home","start":self.tip,"stat":"AST","projection":4.9,
          "player_id":"1","player":"Exact Jr.","team":"AWY","captured_at":self.before,
          "is_pregame_prediction":True,"line":None,"direction":None,"calibrated_probability":None}
    def run_join(self):
        return join_game(self.game,self.roster,[self.quote],[self.forecast],as_of=self.before)
    def test_exact_result_does_not_become_a_pick(self):
        row=self.run_join()["rows"][0]
        self.assertEqual((row["line"],row["projection"]),(4.5,4.9))
        self.assertIsNone(row["hit_estimate"])
        self.assertIsNone(row["direction"])
        self.assertFalse(row["top_five_eligible"])
        self.assertEqual(row["comparison_side"],"Pass")
    def test_distinct_nickname_and_colliding_names_fail(self):
        self.quote["player"]="Exact"
        self.assertEqual(self.run_join()["reasons"],{"ambiguous_or_missing_roster_name":1})
        self.quote["player"]="Exact Jr."
        self.roster["players"][1]["player"]="Exact Jr."
        self.assertEqual(self.run_join()["reasons"],{"ambiguous_or_missing_roster_name":1})
    def test_wrong_fixture_and_market_fail(self):
        self.forecast["game"]="Wrong Game"
        self.assertFalse(self.run_join()["rows"])
        self.forecast["game"]="Away @ Home"
        self.forecast["stat"]="PRA"
        self.assertFalse(self.run_join()["rows"])
    def test_reject_retro_and_unlicensed(self):
        self.forecast["captured_at"]=self.tip
        self.assertFalse(self.run_join()["rows"])
        self.roster["source_authorized"]=False
        self.assertEqual(self.run_join()["status"],"missing_authorized_official_roster_receipt")
    def test_conflicting_prediction_at_same_timestamp_fails(self):
        rows=[self.forecast,{**self.forecast,"projection":8}]
        result=join_game(self.game,self.roster,[self.quote],rows,as_of=self.before)
        self.assertEqual(result["reasons"],{"conflicting_same_time_projection":1})

    def test_stale_projection_and_expired_as_of_fail(self):
        self.forecast["captured_at"]="2026-12-12T21:40:00Z"
        self.assertFalse(self.run_join()["rows"])
        self.forecast["captured_at"]=self.before
        self.assertEqual(join_game(self.game,self.roster,[self.quote],[self.forecast],as_of=self.tip)["rows"],[])

    def test_unknown_fixture_receipt_and_recent_comparison_are_separate(self):
        self.forecast["projection"]=5
        self.assertEqual(self.run_join()["rows"][0]["comparison_side"],"Over")
        self.forecast["projection"]=4
        self.assertEqual(self.run_join()["rows"][0]["comparison_side"],"Under")
        self.roster["snapshot_sha256"]=None
        self.assertFalse(self.run_join()["rows"])
