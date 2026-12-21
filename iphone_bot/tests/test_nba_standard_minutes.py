from copy import deepcopy
from unittest import TestCase

from iphone_bot import nba_standard_minutes as model


def games():
    return [{"date": f"2026-12-{i:02}", "source_game_id": str(i),
             "final_confirmed": True, "source":"NBA_CDN_FINAL",
             "team":"NOP","opponent":"SAC","player":"Fixture","nba_person_id":"123",
             "MIN": 20 if i<=5 else 30,"PTS": 10 if i<=5 else 15,
             "REB": 4 if i<=5 else 6,"AST": 4 if i<=5 else 6,
             "PRA": 18 if i<=5 else 27}
            for i in range(1,11)]


class StandardMinutes(TestCase):
    def test_exact_shadow_weights_pre_game_and_market_scope(self):
        rows=games()
        snapshot=deepcopy(rows)
        index=model.index_history(rows)
        for market, value in (("PTS",13.5), ("AST",5.4), ("PRA",24.3)):
            result=model.forecast(index,"123","NOP",market,"2026-12-11")
            self.assertEqual(result["projection"],value)
            self.assertEqual(result["history_games"],10)
            self.assertEqual(result["latest_history_date"],"2026-12-10")
        self.assertIsNone(model.forecast(index,"123","NOP","REB","2026-12-11"))
        self.assertIsNone(model.forecast(index,"123","NOP","PTS","2026-12-08"))
        self.assertIsNone(model.forecast(index,"123","SAC","PTS","2026-12-11"))
        self.assertEqual(rows,snapshot)

    def test_skip_conflicting_day_unverified_and_dnp_keep_identical_duplicate(self):
        rows=games()
        rows.extend([dict(rows[7]),{**rows[6],"MIN":20},
                     {**rows[8],"date":"2026-12-11","final_confirmed":False},
                     {**rows[8],"date":"2026-12-12","dnp_final_verified":True,"dnp_reason":"injured"}])
        result=model.forecast(model.index_history(rows),"123","NOP","PTS","2026-12-13")
        self.assertEqual(result["history_games"],9)
        self.assertEqual(result["latest_history_date"],"2026-12-10")
