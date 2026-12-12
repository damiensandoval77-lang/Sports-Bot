from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import unittest

from iphone_bot import nba_joint_opportunity as n

UTC=timezone.utc
NOW=datetime(2026,12,12,15,0,tzinfo=UTC)
TIP="2026-12-13T01:00:00+00:00"
PRE="2026-12-12T11:00:00+00:00"
PUBLISHED="2026-12-12T11:01:00+00:00"
PUB_REPORT="2026-12-12T12:03:00+00:00"
EVENT={"id":"123","game":"Denver Nuggets @ Los Angeles Lakers","date_eastern":"2026-12-12",
       "away_abbreviation":"DEN","home_abbreviation":"LAL","start":TIP}
REPORT={"status":"OFFICIAL_NBA_REPORT_VERIFIED","injury_data_verified":True,
        "source_pdf":"https://ak-static.cms.nba.com/referee/injury/Injury-Report-example.pdf",
        "report_issued_at":"2026-12-12T12:00:00Z","generated_at":"2026-12-12T12:01:00Z",
        "players":[{"player_id":"999","team":"LAL","game_date":"2026-12-12","status":"QUESTIONABLE"}]}


def bundle():
    hist={("777","LAL"):{}}
    by_team={"LAL":{}}
    pace={"LAL":[],"DEN":[]}
    for i in range(1,13):
        d=(date(2026,12,12)-timedelta(days=i)).isoformat()
        hist[("777","LAL")][d]={(24+(i>6)*8,14,6,5)}
        by_team["LAL"][d]={("ESPN_FINAL","historical_fixture"):{"777",*({"999"} if i<=6 else set())}}
        pace["LAL"].append((d,99,43,42))
        pace["DEN"].append((d,104,47,46))
    return hist,by_team,pace,({},{},{}),{},{},{},12


def forecasts():
    return [{"player_id":"777","team":"LAL","game":EVENT["game"],"start":TIP,"captured_at":PRE,
             "stat":m,"projection":v,"line":None,"is_pregame_prediction":True}
             for m,v in zip(n.MARKETS,(15,6,5,26))]


class JointTrialTests(unittest.TestCase):
    def build(self,report=REPORT,report_pub=PUB_REPORT,data=None,rows=None,schedule=None,now=NOW):
        return n.build(schedule or [EVENT], forecasts() if rows is None else rows, report,
                       bundle() if data is None else data, now, PUBLISHED,report_pub)

    def test_report_after_baseline_can_drive_new_pretip_scenario_but_unknown_is_not_available(self):
        result=self.build()
        c=result["candidates"][0]
        self.assertEqual(c["player_status"],"NOT_LISTED_OR_UNVERIFIED")
        self.assertEqual(c["if_player_plays_confirmed_out_context"]["qualified_teammates"],{})
        alt=c["if_relevant_questionable_or_doubtful_teammates_sit"]
        self.assertEqual(alt["qualified_teammates"],{"999":1.5})
        self.assertGreater(alt["lanes"]["typical_minutes"]["minutes"],c["if_player_plays_confirmed_out_context"]["lanes"]["typical_minutes"]["minutes"])
        self.assertFalse(result["line_backed"])
        self.assertFalse(result["promotion_eligible"])

    def test_confirmed_out_excluded_and_future_stale_or_wrong_date_report_cannot_change(self):
        out=deepcopy(REPORT);out["players"][0].update(player_id="777",status="OUT")
        self.assertEqual(self.build(out)["exclusions"],{"official_player_out":1})
        self.assertEqual(len(self.build(out,"2026-12-12T16:00:00Z")["candidates"]),1)
        stale={**out,"report_issued_at":"2026-12-11T23:00:00Z","generated_at":"2026-12-11T23:01:00Z"}
        self.assertEqual(len(self.build(stale,"2026-12-11T23:02:00Z")["candidates"]),1)
        out["players"][0]["game_date"]="2026-12-13"
        self.assertEqual(len(self.build(out)["candidates"]),1)

    def test_same_day_stats_wrong_team_conflicting_baseline_and_post_tip_fail_closed(self):
        d=bundle()
        d[0][("777","LAL")]["2026-12-12"]={(48,60,40,40)}
        d[2]["DEN"].append(("2026-12-12",120,60,60))
        self.assertEqual(self.build(data=d),self.build())
        rows=forecasts()
        self.assertEqual(self.build(rows=rows+[{**rows[0],"projection":99}])["candidates"],[])
        self.assertEqual(self.build(now=datetime.fromisoformat(TIP))["candidates"],[])
        self.assertEqual(self.build(rows=[{**r,"team":"BOS"} for r in rows])["candidates"],[])
        self.assertEqual(self.build(schedule=[EVENT,EVENT])["candidates"],[])

    def test_pra_joint_sum_and_adverse_status(self):
        report=deepcopy(REPORT);report["players"][0].update(player_id="777",status="DOUBTFUL")
        c=self.build(report)["candidates"][0]
        self.assertEqual(c["if_player_does_not_play"],"NO_FORECAST_DNP_EXCLUDED")
        lanes=c["if_player_plays_confirmed_out_context"]["lanes"]
        for lane in lanes.values():
            self.assertAlmostEqual(lane["PRA"],sum(lane[m] for m in n.MARKETS[:3]),places=3)
        self.assertLessEqual(lanes["lower_minutes"]["minutes"],lanes["typical_minutes"]["minutes"])
        self.assertLessEqual(lanes["typical_minutes"]["minutes"],lanes["higher_minutes"]["minutes"])
        self.assertEqual(c["rebounds_input"],"TEAM_FIELD_GOAL_MISS_ENVIRONMENT_PROXY")

    def test_verified_event_and_full_composition_required_for_settlement(self):
        snapshot=self.build()
        played=[{"player":"Test"+str(i),"nba_person_id":str(i+777+100*j),
           "team":own,"opponent":opp,"date":"2026-12-12","source":"ESPN_FINAL",
           "source_game_id":"123","final_confirmed":True,"PTS":10,"REB":2,"AST":6,"PRA":18,"MIN":24}
          for j,(own,opp) in enumerate((("LAL","DEN"),("DEN","LAL"))) for i in range(8)]
        outcomes=[{**r,"status":"GRADED","actual":act,"final_source":"ESPN_FINAL","source_game_id":"123"}
                  for r,act in zip(forecasts(),(10,2,6,18))]
        self.assertEqual(n.evaluate(snapshot,[EVENT],played,outcomes)["paired"],1)
        self.assertIsNone(n.evaluate(snapshot,[EVENT],played,outcomes)["hit_rate"])
        self.assertEqual(n.evaluate(snapshot,[EVENT],played,outcomes[:-1])["paired"],0)
        self.assertEqual(n.evaluate(snapshot,[{**EVENT,"id":"321"}],played,outcomes)["paired"],0)


if __name__=="__main__":
    unittest.main()
