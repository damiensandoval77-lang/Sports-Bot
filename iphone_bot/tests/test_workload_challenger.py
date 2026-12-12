import unittest
from datetime import datetime
from iphone_bot.workload_challenger import candidate, evaluate, freeze

class WorkloadTests(unittest.TestCase):
    def test_stationary_role(self):
        self.assertAlmostEqual(candidate([{"MIN":30,"AST":6,"REB":9}]*8,"AST"),6)
        self.assertIsNone(candidate([{"MIN":30,"AST":6,"REB":9}]*7,"AST"))

    def test_strict_freeze_cutoff_and_exact_final(self):
        base={"player_id":"123","team":"BOS","game":"Test @ Boston","start":"2026-12-11T00:00:00Z",
              "captured_at":"2026-12-09T13:00:00Z","stat":"AST","projection":5,
              "line":None,"is_pregame_prediction":True}
        prior=[{"player":"Test","team":"BOS","opponent":"NYK","nba_person_id":"123","date":f"2026-12-{i:02}",
                "MIN":30,"PTS":12,"AST":6,"REB":4,"PRA":22,
                "source":"NBA_CDN_FINAL","final_confirmed":True,"source_game_id":str(i)} for i in range(1,9)]
        changed={**prior[0],"date":"2026-12-09","AST":19,"PRA":35,"source_game_id":"900"}
        result={**base,"start":"2026-12-10T19:00:00-05:00","actual":6,
                "status":"GRADED","final_source":"NBA_CDN_FINAL","source_game_id":"999"}
        bad={**result,"team":"LAL","actual":99}
        report=evaluate([base],[result,bad],[*prior,changed],{"2026-12-10"})
        m=report["markets"]["AST"]["all"]
        self.assertEqual((m["pairs"],m["frozen_mae"],m["workload_proxy_mae"]),(1,1.0,0.0))
        self.assertIsNone(report["hit_rate"])

    def test_freeze_never_marks_a_started_event(self):
        now=datetime.fromisoformat("2026-12-12T13:00:00+00:00")
        game={"game":"Test @ Boston","start":"2026-12-12T22:00:00+00:00",
              "date_eastern":"2026-12-12","id":"1"}
        row={**game,"player_id":"123","team":"BOS","stat":"AST","line":None,
             "projection":5,"is_pregame_prediction":True,"captured_at":"2026-12-12T12:00:00+00:00"}
        cache=[{"player":"Test","team":"BOS","opponent":"NYK","nba_person_id":"123","date":f"2026-12-{i:02}",
                "MIN":30,"PTS":12,"AST":6,"REB":4,"PRA":22,
                "source":"NBA_CDN_FINAL","final_confirmed":True,"source_game_id":str(i)} for i in range(1,9)]
        self.assertEqual(len(freeze([row],cache,[game],now)["rows"]),1)
        self.assertEqual(freeze([row],cache,[game],datetime.fromisoformat(game["start"]))["rows"],[])
        self.assertEqual(freeze([row],cache,[game,{**game,"id":"2"}],now)["rows"],[])

if __name__ == "__main__":
    unittest.main()
