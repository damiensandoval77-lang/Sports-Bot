from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import unittest

from iphone_bot import assist_opportunity_trial as t


START="2026-12-13T01:00:00+00:00"
EVENT={"id":"123","game":"Denver Nuggets @ Los Angeles Lakers","date_eastern":"2026-12-12",
       "away_abbreviation":"DEN","home_abbreviation":"LAL","start":START}
LOCK=datetime(2026,12,12,20,tzinfo=timezone.utc)


def inputs():
    h={("777","LAL"):{}}
    clubs={"LAL":[],"DEN":[]}
    for i in range(1,11):
        d=(date(2026,12,12)-timedelta(days=i)).isoformat()
        h[("777","LAL")][d]={(28,5)}
        clubs["LAL"].append((d,48,40,26,38,20))
        clubs["DEN"].append((d,48,35,21,45,36))
    return (h,{},{}),clubs


def forecast():
    return {"player_id":"777","team":"LAL","opponent":"DEN","game":EVENT["game"],"start":START,
            "stat":"AST","line":None,"projection":5.0,"is_pregame_prediction":True,
            "captured_at":"2026-12-12T18:00:00+00:00"}


def finals():
    rows=[{"player":"Test"+str(i),"nba_person_id":str(i+777+100*j),
           "team":own,"opponent":opp,"date":"2026-12-12","source":"ESPN_FINAL",
           "source_game_id":"123","final_confirmed":True,"PTS":10,"REB":2,"AST":6,"PRA":18,"MIN":24}
          for j,(own,opp) in enumerate((("LAL","DEN"),("DEN","LAL"))) for i in range(8)]
    out={**forecast(),"actual":6,"grade":"GRADED","final_source":"ESPN_FINAL","source_game_id":"123"}
    return rows,out


class AssistTrial(unittest.TestCase):
    def test_real_assisted_baskets_change_opponent_feature_and_same_day_is_excluded(self):
        history,clubs=inputs()
        a=t.candidate("777","LAL","DEN","2026-12-12",5,history,clubs)
        self.assertGreater(a["opponent_factor"],1)
        self.assertGreater(a["opportunity"],a["workload_only"])
        clubs["DEN"].append(("2026-12-12",48,38,10,55,0))
        history[0][("777","LAL")]["2026-12-12"]={(41,20)}
        self.assertEqual(a,t.candidate("777","LAL","DEN","2026-12-12",5,history,clubs))
        self.assertIsNone(t.candidate("777","DEN","LAL","2026-12-12",5,history,clubs))

    def test_exact_line_replay_earliest_wins_later_revision_and_reports_push(self):
        hist,clubs=inputs()
        cache,out=finals()
        row={**out,"line":6,"market_updated":"2026-12-12T17:30:00Z",
             "pickem_tier":"standard","standard_line_two_sided_verified":True,
             "estimated_hit_chance":{"modeled_direction":"Less"}}
        later={**row,"line":5.5,"captured_at":"2026-12-12T19:00:00Z"}
        r=t.replay([EVENT],[later,row],cache,hist,clubs)["exact_standard_lines"]
        self.assertEqual((r["eligible_identity_groups"],r["all"]["paired"],r["all"]["pushes"],r["all"]["decisions"]),(1,1,1,0))
        r=t.replay([EVENT],[row,{**row,"projection":4.8}],cache,hist,clubs)["exact_standard_lines"]
        self.assertEqual(r["exclusions"],{"ambiguous_original_or_event":1})
        wrong={**row,"source_game_id":"wrong"}
        self.assertEqual(t.replay([EVENT],[wrong],cache,hist,clubs)["exact_standard_lines"]["exclusions"],{"unverified_final":1})

    def test_freeze_never_rewrites_lines_accepts_only_pretip_and_preserves_candidate_values(self):
        hist,clubs=inputs()
        r=forecast()
        snap=t.freeze([EVENT],[r,{**r,"player_id":"888","line":5.5}],LOCK,hist,clubs)
        self.assertEqual(len(snap["rows"]),1)
        self.assertEqual(snap["rows"][0]["event_id"],EVENT["id"])
        self.assertFalse(snap["line_backed"])
        self.assertEqual(r,forecast())
        self.assertFalse(t.freeze([EVENT],[r],datetime.fromisoformat(START),hist,clubs)["rows"])
        bad=deepcopy(snap);bad["rows"]*=2
        with self.assertRaisesRegex(ValueError,"Ambiguous"):
            t.settle(bad,[EVENT],[],[])

    def test_settle_pairs_exact_played_final_only(self):
        hist,clubs=inputs()
        snapshot=t.freeze([EVENT],[forecast()],LOCK,hist,clubs)
        cache,grade=finals()
        result=t.settle(snapshot,[EVENT],cache,[{**grade,"status":"GRADED"}])
        self.assertEqual(result["summary"]["paired"],1)
        self.assertEqual(result["summary"]["mae"]["baseline"],1.0)
        self.assertIsNone(result["hit_rate"])
        dnp={**grade,"status":"EXCLUDED_VERIFIED_DNP","actual":None,"verified_dnp_reason":"Injury"}
        self.assertEqual(t.settle(snapshot,[EVENT],cache,[dnp])["unmatched_or_not_played"],1)
        self.assertEqual(t.settle(snapshot,[{**EVENT,"id":"456"}],cache,
                                  [{**grade,"status":"GRADED"}])["unmatched_or_not_played"],1)

    def test_complete_box_rejects_partial_and_incoherent_score(self):
        rows=[]
        for side,own,opp in [(0,"DEN","LAL"),(1,"LAL","DEN")]:
            for i in range(8):
                # Eight players with 30 minutes each = 240 team minutes.
                points=10 if not side else 11
                rows.append({"game_id":"123","season_type":"2","game_date":"2026-12-12",
                             "game_date_time":START,"team_abbreviation":own,"opponent_team_abbreviation":opp,
                             "athlete_id":str(i+100*side),"athlete_display_name":"Test"+str(i),
                             "minutes":"30","field_goals_made":"5","field_goals_attempted":"8",
                             "three_point_field_goals_made":str(side),"three_point_field_goals_attempted":"2",
                             "free_throws_made":"0","free_throws_attempted":"0","points":str(points),
                             "rebounds":"2","assists":"2","team_score":str(80+8*side),
                             "opponent_team_score":str(88-8*side)})
        self.assertIn("123",t.team_boxes(rows,[EVENT]))
        self.assertFalse(t.team_boxes(rows[:-1],[EVENT]))
        self.assertFalse(t.team_boxes([*rows,{**rows[0],"assists":"3"}],[EVENT]))
        self.assertFalse(t.team_boxes([{**r,"game_date":"2026-12-11"} for r in rows],[EVENT]))


if __name__=="__main__":
    unittest.main()
