import unittest
from copy import deepcopy

from iphone_bot.nba_free_backup import allowance, build, provider

NOW = provider.timeparse("2026-12-12T15:00:00Z")
START = "2026-12-12T22:00:00+00:00"
GAME = "Milwaukee Bucks @ Memphis Grizzlies"
SCHEDULE = {"games":[{"id":"401910090","game":GAME,"start":START,
                       "home_abbreviation":"MEM","away_abbreviation":"MIL"}]}
BASE = {"player":"Ryan Rollins","team":"MIL","stat":"PTS","game":GAME,
        "start":START,"projection":17.3,"is_pregame_prediction":True,"line":None}
FORECASTS={"predictions":[BASE]}
INJURIES={"status":"OFFICIAL_NBA_REPORT_VERIFIED","injury_data_verified":True,
          "report_issued_at":"2026-12-12T14:45:00Z","players":[]}
OFFER={"id":"pp_321","league":"NBA","status":"active","player":"Ryan Rollins","team":"MIL",
       "event_starts_at":START,"opponent":"MEM","observed_at":"2026-12-12T14:50:00Z",
       "market":"Points","period":"Full Game","line":17.5,"sides":["more","less"],"tier":"standard"}
PAGE={"meta":{"mode":"live","source_status":"fresh","next_cursor":"opaque"}, "data":[OFFER]}

class Backup(unittest.TestCase):
    def test_exact_schedule_join_and_no_pick(self):
        r=build(PAGE,SCHEDULE,FORECASTS,INJURIES,NOW)
        self.assertEqual(r["gamesCovered"],1)
        self.assertEqual(r["matchedComparisons"],1)
        self.assertTrue(r["sourcePageIncomplete"])
        self.assertFalse(r["calibrated"])
        self.assertTrue(r["rows"][0]["near"])
        self.assertNotIn("id",r["rows"][0])
        self.assertNotIn("direction",r["rows"][0])

    def test_out_status_and_conflicting_duplicate_block(self):
        injuries=deepcopy(INJURIES)
        injuries["players"]=[{"game_date":"2026-12-12","team":"MIL","player":"Ryan Rollins","status":"OUT"}]
        self.assertEqual(build(PAGE,SCHEDULE,FORECASTS,injuries,NOW)["rows"],[])
        p={**PAGE,"data":[OFFER,{**OFFER,"id":"pp_322","line":19.5}]}
        self.assertEqual(build(p,SCHEDULE,FORECASTS,INJURIES,NOW)["rows"],[])

    def test_stale_and_goblin_inputs_rejected(self):
        for changed in [{"observed_at":"2026-12-12T13:45:00Z"},{"tier":"goblin"},{"opponent":"LAL"}]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                build({**PAGE,"data":[{**OFFER,**changed}]},SCHEDULE,FORECASTS,INJURIES,NOW)

    def test_budget_requires_exact_receipt_and_current_window(self):
        r={"checked_at":"2026-12-12T14:39:56.115607Z","remaining_credits_header":99,
           "usage_unit":"credits","request_cost":1,"status":"LIVE_READ_SUCCEEDED"}
        self.assertEqual(allowance(r,NOW),99)
        for drift in [{"remaining_credits_header":10},{"usage_unit":"requests"}]:
            with self.subTest(drift=drift), self.assertRaises(ValueError):
                allowance({**r,**drift},NOW)
        with self.assertRaises(ValueError):
            allowance(r,provider.timeparse("2026-12-12T17:00:00Z"))
