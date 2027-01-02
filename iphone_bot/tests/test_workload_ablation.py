import datetime as dt
import unittest
from iphone_bot.workload_ablation import factors, identity, verified_outcome, freeze_v2, settle_v2

class AblationTests(unittest.TestCase):
    def test_constant_history_does_not_change_component_rate(self):
        x=factors([{"MIN":30,"REB":9}]*10,"REB",8)
        self.assertAlmostEqual(x["combined"],9)
        self.assertAlmostEqual(x["frozen_blend"],(16+9)/3)
        self.assertIsNone(factors([{"MIN":30,"REB":9}]*7,"REB",8))

    def test_scheduled_event_and_final_source_are_both_required(self):
        g={"id":"4011","game":"New York Knicks @ Boston Celtics","date_eastern":"2026-12-12",
           "start":"2026-12-12T22:00:00Z","away_abbreviation":"NYK","home_abbreviation":"BOS"}
        baseline={"game":g["game"],"team":"BOS","player_id":"1","start":g["start"],"stat":"REB",
                  "line":None,"projection":9,"is_pregame_prediction":True,"captured_at":"2026-12-12T11:00:00Z"}
        final={**baseline,"status":"GRADED","actual":8,"final_source":"NBA_CDN_FINAL","source_game_id":"0022600001"}
        cache=[{"player":f"Player {n}","team":team,"opponent":opp,"nba_person_id":str(n),
                "date":"2026-12-12","MIN":30,"PTS":10,"REB":8,"AST":4,"PRA":22,
                "source":"NBA_CDN_FINAL","source_game_id":"0022600001","final_confirmed":True}
               for team,opp,nums in (("BOS","NYK",range(1,8)),("NYK","BOS",range(8,15))) for n in nums]
        cache += [{**cache[0],"date":f"2026-12-{i:02d}","source_game_id":str(i)} for i in range(1,9)]
        before=dt.datetime.fromisoformat("2026-12-12T13:00:00+00:00")
        snap=freeze_v2([baseline],cache,[g],before)
        self.assertEqual(len(snap["rows"]),1)
        all_snap=freeze_v2([{**baseline,"stat":stat} for stat in ("PTS","REB","AST","PRA")],cache,[g],before,
                           ("PTS","REB","AST","PRA"))
        self.assertEqual({r["stat"] for r in all_snap["rows"]},{"PTS","REB","AST","PRA"})
        by_market={r["stat"]:r["forecast"]["combined"] for r in all_snap["rows"]}
        self.assertEqual(by_market["PRA"],sum(by_market[m] for m in ("PTS","REB","AST")))
        self.assertEqual(settle_v2(snap,[final],cache,[g])["regular"]["REB"]["paired"],1)
        bad={**snap,"rows":[{**snap["rows"][0],"event_id":"4012"}]}
        self.assertEqual(settle_v2(bad,[final],cache,[g])["regular"]["REB"]["paired"],0)
        wrong={**final,"source_game_id":"0022600002"}
        self.assertEqual(settle_v2(snap,[wrong],cache,[g])["regular"]["REB"]["paired"],0)
        self.assertEqual(freeze_v2([baseline],cache,[g],dt.datetime.fromisoformat("2026-12-12T22:01:00+00:00"))["rows"],[])
