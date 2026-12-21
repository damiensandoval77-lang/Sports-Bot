import unittest
from datetime import datetime,timezone,timedelta
from iphone_bot.daily_projection_fallback import apply_official_out,build,retain_verified_upcoming
class MockEstimator:
 def predict(self,x):return [7.5]
def schedule(now):
 tip=(now+timedelta(hours=4)).isoformat()
 return {"generated_at":now.isoformat(),"games":[{
     "game":"Boston Celtics @ Miami Heat","start":tip,"game_state":"pre"}]}
def history(now):
 today=now.date()
 # prior 8 days, no same-game.
 return [{"id":"1","team":"BOS","date":(today-timedelta(days=d)).isoformat(),
    "PTS":20,"REB":5,"AST":7,"MIN":30,"FGA":13,"FG3A":6,"TOV":2}
    for d in range(1,9)]
def form(now):
 return {"season":"2026-27","updated_at":now.isoformat(),
  "players":[{"player_id":"1","player":"Test Player","team":"BOS"}]}
class ModelFallbackTests(unittest.TestCase):
 def setUp(self):
  self.now=datetime(2026,11,8,20,0,tzinfo=timezone.utc)
  self.models={x:{"features":["PTS_L5","DAYS_REST"],"fill_values":{},
      "model":MockEstimator()} for x in ("PTS","REB","AST","PRA")}
 def test_eligible_games_produce_stats_but_never_fabricated_lines(self):
  report=build(schedule(self.now),form(self.now),history(self.now),self.models,self.now)
  self.assertEqual(report["status"],"PREGAME_PROJECTIONS_NO_LINES")
  self.assertEqual(report["games_covered"],1)
  self.assertEqual(len(report["predictions"]),4)
  self.assertTrue(all(p["captured_at"]==self.now.isoformat() for p in report["predictions"]))
  self.assertEqual(report["predictions"][0]["projection"],7.5)
  self.assertIsNone(report["predictions"][0]["line"])
  self.assertIsNone(report["predictions"][0]["direction"])
  self.assertFalse(report["has_calibrated_hit_percentages"])
 def test_standard_candidate_is_captured_without_changing_any_baseline(self):
  from iphone_bot.nba_standard_minutes import index_history
  games=history(self.now)
  official=[{**r,"nba_person_id":"1","player":"Test Player","opponent":"MIA",
    "source":"NBA_CDN_FINAL","source_game_id":str(i),
    "final_confirmed":True,"PRA":32} for i,r in enumerate(games)]
  base=build(schedule(self.now),form(self.now),games,self.models,self.now)
  candidate=build(schedule(self.now),form(self.now),games,self.models,self.now,
                  standard_history=index_history(official))
  by_stat={p["stat"]:p for p in candidate["predictions"]}
  self.assertNotIn("nba_standard_candidate",by_stat["REB"])
  for market, expected in (("PTS",20),("AST",7),("PRA",32)):
   self.assertEqual(by_stat[market]["nba_standard_candidate"]["projection"],expected)
  self.assertEqual([{k:v for k,v in p.items() if k!="nba_standard_candidate"}
                    for p in candidate["predictions"]],base["predictions"])
 def test_only_real_history_holds_get_dated_reasons(self):
  games=history(self.now)
  g=schedule(self.now)
  g["games"][0]["id"]="401234567"
  def evaluate(rows):
   return build(g,form(self.now),rows,self.models,self.now)
  team_change=[{**r,"team":"MIA"} if i>=3 else r for i,r in enumerate(games)]
  result=evaluate(team_change)
  self.assertFalse(result["predictions"])
  hold,=result["history_exclusions"]
  self.assertEqual(hold["reason"],"INSUFFICIENT_SAME_TEAM_HISTORY")
  self.assertEqual(hold["same_team_dates"],sorted(r["date"] for r in games[:3]))
  self.assertEqual(hold["game_id"],"401234567")
  old=history(self.now-timedelta(days=9))
  self.assertEqual(evaluate(old)["history_exclusions"][0]["reason"],"GAP_OVER_NINE_DAYS")
  self.assertFalse(evaluate(history(self.now-timedelta(days=8)))["history_exclusions"])
  self.assertFalse(evaluate([{**r,"TOV":None} for r in games])["history_exclusions"])
  self.assertFalse(evaluate([])["history_exclusions"])
 def test_temporary_failure_keeps_real_upcoming_pretip_forecasts(self):
  old=build(schedule(self.now),form(self.now),history(self.now),self.models,self.now)
  failed={"status":"MODEL_OR_INPUT_UNAVAILABLE","generated_at":(self.now+timedelta(minutes=10)).isoformat(),
          "predictions":[]}
  recovered=retain_verified_upcoming(old,failed,self.now+timedelta(minutes=10))
  self.assertEqual(len(recovered["predictions"]),4)
  self.assertTrue(all(p["retained_verified_pretip"] for p in recovered["predictions"]))
  self.assertTrue(all(p["captured_at"]==self.now.isoformat() for p in recovered["predictions"]))
  expired=retain_verified_upcoming(old,failed,self.now+timedelta(hours=13))
  self.assertEqual(expired["predictions"],[])
  # A second successful file write must not extend the original row lifetime.
  for row in recovered["predictions"]:
   row["captured_at"]=(self.now-timedelta(hours=11)).isoformat()
  self.assertEqual(retain_verified_upcoming(recovered,failed,self.now+timedelta(hours=2))["predictions"],[])
 def test_never_reuses_pretip_projection_after_game_starts(self):
  old=build(schedule(self.now),form(self.now),history(self.now),self.models,self.now)
  failed={"status":"MODEL_OR_INPUT_UNAVAILABLE","predictions":[]}
  after=self.now+timedelta(hours=5)
  self.assertFalse(retain_verified_upcoming(old,failed,after)["predictions"])

 def test_stale_schedule_blocks_future_projections(self):
  p=schedule(self.now);p["generated_at"]=(self.now-timedelta(days=2)).isoformat()
  report=build(p,form(self.now),history(self.now),self.models,self.now)
  self.assertEqual(report["status"],"SCHEDULE_STALE")
  self.assertEqual(report["predictions"],[])
 def test_games_after_tipoff_are_hidden(self):
  p=schedule(self.now);p["games"][0]["start"]=(self.now-timedelta(minutes=5)).isoformat()
  self.assertEqual(build(p,form(self.now),history(self.now),
    self.models,self.now)["predictions"],[])
 def test_same_game_outcomes_do_not_change_feature_history(self):
  base=build(schedule(self.now),form(self.now),history(self.now),self.models,self.now)
  future={**history(self.now)[0],"date":self.now.date().isoformat(),"PTS":1000}
  other=build(schedule(self.now),form(self.now),
     history(self.now)+[future],self.models,self.now)
  self.assertEqual(base["predictions"],other["predictions"])

 def test_verified_out_is_applied_after_previous_forecast_retention(self):
  original=build(schedule(self.now),form(self.now),history(self.now),self.models,self.now)
  later=self.now+timedelta(minutes=10)
  held=retain_verified_upcoming(original,{"status":"MODEL_OR_INPUT_UNAVAILABLE","predictions":[]},later)
  evidence={"status":"OFFICIAL_NBA_REPORT_VERIFIED","injury_data_verified":True,
            "report_issued_at":later.isoformat(),"players":[{"player_id":"1","team":"BOS","game_date":"2026-11-08","status":"Out"}]}
  result=apply_official_out(held,evidence,later)
  self.assertEqual(result["official_out_rows_withheld"],4)
  self.assertEqual(result["predictions"],[])
  self.assertEqual(len(original["predictions"]),4)
  self.assertEqual(result["status"],"NO_ELIGIBLE_PLAYER_PROJECTIONS")
  for corrupt in [{"report_issued_at":(later+timedelta(minutes=1)).isoformat()},
                  {"report_issued_at":(later-timedelta(hours=9)).isoformat()},
                  {"injury_data_verified":False},
                  {"players":[{**evidence["players"][0],"team":"MIA"}]},
                  {"players":[{**evidence["players"][0],"game_date":"2026-11-09"}]},
                  {"players":[evidence["players"][0],{**evidence["players"][0],"status":"Available"}]}]:
   self.assertEqual(apply_official_out(held,{**evidence,**corrupt},later)["predictions"],held["predictions"])
