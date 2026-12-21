"""Tests for deployed-site pipeline heartbeat, failed-run discovery and data gaps."""
import datetime as dt
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from iphone_bot import pipeline_heartbeat as heartbeat
from iphone_bot.pipeline_heartbeat import evaluate
NOW=dt.datetime(2026,11,11,23,30,tzinfo=dt.timezone.utc)
def time(**kw):return (NOW+dt.timedelta(**kw)).isoformat()
GAME="Miami Heat @ Utah Jazz"
def site(start=None,snapshot=None,ledger=None,model=None):
    start=start or time(minutes=30)
    return {"prizepicks.json":{"generated_at":time(minutes=-15),"board_offers":[{"game":GAME,"starts_at":start,"more_tier":"standard","less_tier":"standard"}]},
            "prizepicks_site.json":{"generated_at":snapshot or time(minutes=-10),"board_offers":[{"game":GAME,"starts_at":start,"more_tier":"standard","less_tier":"standard"}]},
            "lagged_matchup_all_market_ledger.json":{"records":ledger or []},
            "lagged_matchup_live_all_markets.json":model or {},
            "nba_schedule.json":{"games":[{"game":GAME,"start":start}]},
            "nba_scoreboard_independent.json":{},"nba_player_tracking_independent.json":{}}
def stage(r,name):return next(x for x in r["stages"] if x["stage"]==name)
class Heartbeat(unittest.TestCase):
    def test_early_unmodeled_quotes_become_a_gap_only_when_capture_window_opens(self):
        s=site()
        s["nba_odds_github_board.json"]={}
        game=dict(game_id="401910162",capture_window_open=False,source_quotes=2,
                  frozen_research_comparisons=0,unresolved_quotes=2)
        shared=dict(errors=[],observed_at=NOW.isoformat(),missing_due_games=0,
                    waiting_games=1,status="WAITING_FOR_CAPTURE",games=[game],
                    source_quotes=2,frozen_research_comparisons=0,verified_history_exclusions=0)
        with patch("iphone_bot.current_standard_source_health.check",return_value=shared):
            early=stage(evaluate(NOW,s),"picks_frozen")
            self.assertEqual(early["status"],"WARN")
            self.assertIsNone(early["recovery_workflow"])
            self.assertEqual(early["evidence"]["unresolved_quotes"],2)
            self.assertEqual(early["evidence"]["deferred_unresolved_quotes"],2)
            game["capture_window_open"]=True
            shared["waiting_games"]=0
            active=stage(evaluate(NOW,s),"picks_frozen")
            self.assertEqual(active["status"],"FAIL")
            self.assertEqual(active["recovery_workflow"],"nba-current-exact-line-comparisons.yml")
            self.assertEqual(active["evidence"]["active_unresolved_quotes"],2)

    def test_live_fetch_passes_complete_nba_history_evidence_to_heartbeat(self):
        # The exact comparison evaluator cannot clear a new-team history hold
        # without the season, official fixture IDs and legitimate revisions.
        needed = {
            "nba_season_schedule_2026_27.json",
            "official_nba_game_ids.json",
            "nba/verified_historical_start_revisions.json",
        }
        fetched = []
        def fetch(url):
            fetched.append(url)
            return {"fixture_input": url}

        with tempfile.TemporaryDirectory() as directory:
            report = str(Path(directory) / "heartbeat.json")
            with patch.object(heartbeat, "fetch", side_effect=fetch), \
                 patch.object(heartbeat, "evaluate", return_value={"overall": "OK", "stages": []}) as check, \
                 patch.object(heartbeat.sys, "argv", ["pipeline_heartbeat", report]):
                self.assertEqual(heartbeat.main(), 0)
            inputs = check.call_args.args[1]
            for name in needed:
                url = f"{heartbeat.SITE}/{name}"
                self.assertEqual(inputs.get(name), {"fixture_input": url}, name)
                self.assertEqual(fetched.count(url), 1, name)

    def test_quote_freshness_matches_sixty_minute_contract(self):
        for seconds,expected in ((0,"OK"),(3599,"OK"),(3600,"OK"),(3601,"WARN"),(4800,"WARN")):
            s=site();s["prizepicks.json"]["generated_at"]=time(seconds=-seconds)
            row=stage(evaluate(NOW,s),"lines_fresh")
            self.assertEqual(row["status"],expected,seconds)
            self.assertEqual(row["evidence"]["max_age_minutes"],60)
            self.assertIsNone(row["recovery_workflow"])

    def test_invalid_quote_time_warns_without_provider_dispatch(self):
        for value in (None,"broken",42,time(seconds=1),"2026-11-11T23:29:00"):
            s=site();s["prizepicks.json"]["generated_at"]=value
            row=stage(evaluate(NOW,s),"lines_fresh")
            self.assertEqual(row["status"],"WARN",value)
            self.assertIsNone(row["evidence"]["age_minutes"])
            self.assertIsNone(row["recovery_workflow"])

    def test_fresh_publisher_does_not_relabel_stale_provider_quotes(self):
        s=site();s["prizepicks.json"]["generated_at"]=time(minutes=-80)
        s["prizepicks_site.json"]["generated_at"]=time(minutes=-1)
        self.assertEqual(stage(evaluate(NOW,s),"lines_fresh")["status"],"WARN")

    def test_future_live_observations_do_not_count_as_fresh(self):
        s=site(start=time(minutes=-30))
        s["nba_scoreboard_independent.json"]={"generated_at":time(hours=24),
            "games":[{"game":GAME,"game_state":"in"}]}
        s["nba_player_tracking_independent.json"]={"captured_at":time(hours=24),
            "games":[{"game":GAME,"observed_at":time(hours=24),"player_rows":[{"player":"A","PTS":12}]}]}
        report=evaluate(NOW,s,{"events":[]})
        self.assertEqual(stage(report,"live_scores")["status"],"FAIL")
        self.assertEqual(stage(report,"live_players")["status"],"FAIL")
        self.assertEqual(stage(report,"live_players")["evidence"]["stale_game_observations"],[GAME])

    def test_future_lines_cannot_pass_publish_freshness(self):
        for filename in ("prizepicks.json","prizepicks_site.json"):
            s=site()
            s[filename]["generated_at"]=time(hours=24)
            self.assertEqual(stage(evaluate(NOW,s),"lines_publish")["status"],"FAIL")

    def test_future_grading_report_cannot_confirm_zero_backlog(self):
        s=site()
        s["nightly_grade_health.json"]={"checked_at":time(hours=24),
            "prizepicks_overdue":0,"ai_forecasts_ungraded":0}
        self.assertEqual(stage(evaluate(NOW,s),"grading_report")["status"],"WARN")

    def test_old_published_lines_fail(self):
        self.assertEqual(stage(evaluate(NOW,site(snapshot=time(hours=-6))),"lines_publish")["status"],"FAIL")
    def test_missing_picks_three_hours_before_tip_fail(self):
        self.assertEqual(stage(evaluate(NOW,site()),"picks_frozen")["status"],"FAIL")
    def test_missing_picks_five_hours_before_tip_warn(self):
        self.assertEqual(stage(evaluate(NOW,site(start=time(hours=5))),"picks_frozen")["status"],"WARN")
    def test_matching_saved_picks_good(self):
        start=time(minutes=30)
        self.assertEqual(stage(evaluate(NOW,site(start=start,ledger=[{"game":GAME,"start":start}])),"picks_frozen")["status"],"OK")
    def test_older_matchup_does_not_count(self):
        self.assertEqual(stage(evaluate(NOW,site(ledger=[{"game":GAME,"start":time(days=-20)}])),"picks_frozen")["status"],"FAIL")
    def test_model_timestamp_cannot_hide_missing_games(self):
        report=evaluate(NOW,site(model={"generated_at":time(minutes=-2)}))
        self.assertEqual(stage(report,"picks_frozen")["status"],"FAIL")
        self.assertTrue(stage(report,"picks_frozen")["evidence"]["missing"])
    def test_missing_game_alert_includes_exact_model_withhold_reason(self):
        diagnostic={"observed_provider_quote_rows":78,"verified_standard_offers":24,
                    "frozen_forecasts":0,"excluded":{"INJURY_AFFECTED_PROJECTION_WITHHELD":24}}
        model={"generated_at":time(minutes=-2),"game_diagnostics":{GAME:diagnostic}}
        report=stage(evaluate(NOW,site(model=model)),"picks_frozen")
        self.assertEqual(report["status"],"FAIL")
        self.assertEqual(report["evidence"]["excluded_by_game"][GAME]["frozen_forecasts"],0)
        self.assertEqual(report["evidence"]["excluded_by_game"][GAME]["excluded"],diagnostic["excluded"])

    def test_schedule_without_any_source_quotes_must_not_be_green(self):
        s=site()
        s["prizepicks.json"]["board_offers"]=[]
        s["prizepicks_site.json"]["board_offers"]=[]
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"lines_coverage")["status"],"FAIL")
        self.assertIsNone(stage(report,"lines_coverage")["recovery_workflow"])
        self.assertEqual(report["overall"],"FAIL")

    def test_verified_provider_tip_shift_does_not_fake_missing_line(self):
        s=site()
        offset=time(minutes=40)
        for f in ("prizepicks.json","prizepicks_site.json"):
            s[f]["board_offers"][0]["starts_at"]=offset
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"lines_coverage")["status"],"OK")
        self.assertEqual(stage(report,"picks_frozen")["status"],"FAIL")
        s["lagged_matchup_all_market_ledger.json"]["records"]=[
            {"game":GAME,"start":offset,"grade":"PENDING"}]
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"picks_frozen")["status"],"OK")

    def test_yesterday_matchup_never_counts_as_todays_standard_lines(self):
        s=site()
        for f in ("prizepicks.json","prizepicks_site.json"):
            s[f]["board_offers"][0]["starts_at"]=time(days=-1)
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"lines_coverage")["status"],"FAIL")

    def test_missing_source_quotes_early_in_day_is_a_warning_not_fake_zero(self):
        s=site(start=time(hours=5))
        s["prizepicks.json"]["board_offers"]=[]
        s["prizepicks_site.json"]["board_offers"]=[]
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"lines_coverage")["status"],"WARN")

    def test_partial_primary_frozen_market_is_not_hidden_by_game_coverage(self):
        s=site()
        start=time(minutes=30)
        s["lagged_matchup_all_market_ledger.json"]["records"]=[{"game":GAME,"start":start,"grade":"PENDING"}]
        s["tonight_capture_gradeability.json"]={
            "game_date_eastern":"2026-11-11","status":"CAPTURE_INCOMPLETE",
            "games":[{"game":GAME,"start":start,
                      "standard_player_stat_markets_never_primary_frozen":11,
                      "missing_primary_without_any_ai_receipt":3}]}
        s["nba_schedule.json"]["games"][0]["date_eastern"]="2026-11-11"
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"picks_frozen")["status"],"OK")
        cap=stage(report,"capture_integrity")
        self.assertEqual(cap["status"],"FAIL")
        self.assertEqual(cap["evidence"]["without_any_ai_receipt"],3)

    def test_incomplete_pretip_capture_never_backdates_after_tip(self):
        s=site(start=time(minutes=-70))
        report=evaluate(NOW,s)
        picked=stage(report,"picks_frozen")
        self.assertEqual(picked["status"],"FAIL")
        self.assertTrue(picked["evidence"]["too_late_to_capture"])
        self.assertIsNone(picked["recovery_workflow"])

    def test_espn_unavailable_during_possible_live_game_is_not_green(self):
        s=site(start=time(minutes=-75))
        # Missing official ESPN response is uncertainty; avoid a false OK.
        report=evaluate(NOW,s,espn=None)
        self.assertEqual(stage(report,"live_scores")["status"],"WARN")
        self.assertEqual(stage(report,"live_players")["status"],"WARN")

    def test_scoreboard_live_game_with_missing_player_rows_is_failure(self):
        s=site(start=time(minutes=-75))
        s["nba_scoreboard_independent.json"]={
            "generated_at":time(minutes=-3),
            "games":[{"game":GAME,"game_state":"in"}]}
        report=evaluate(NOW,s)
        self.assertEqual(stage(report,"live_players")["status"],"FAIL")

    def test_fresh_feed_wrapper_does_not_hide_old_retained_live_game(self):
        s=site(start=time(minutes=-75))
        s["nba_scoreboard_independent.json"]={
            "generated_at":time(minutes=-3),
            "games":[{"game":GAME,"game_state":"in"}]}
        s["nba_player_tracking_independent.json"]={
            "captured_at":time(minutes=-3),
            "status":"PARTIAL_NBA_PLAYER_BOXSCORES",
            "games":[{"game":GAME,"observed_at":time(minutes=-48),
                      "player_rows":[{"player":"A","PTS":12}]}]}
        row=stage(evaluate(NOW,s),"live_players")
        self.assertEqual(row["status"],"FAIL")
        self.assertIn(GAME,row["evidence"]["stale_game_observations"])

    def test_new_per_game_live_observation_can_satisfy_live_coverage(self):
        s=site(start=time(minutes=-75))
        s["nba_scoreboard_independent.json"]={
            "generated_at":time(minutes=-3),
            "games":[{"game":GAME,"game_state":"in"}]}
        s["nba_player_tracking_independent.json"]={
            "captured_at":time(minutes=-3),
            "games":[{"game":GAME,"observed_at":time(minutes=-3),
                      "player_rows":[{"player":"A","PTS":12}]}]}
        row=stage(evaluate(NOW,s,espn={"events":[]}),"live_players")
        self.assertEqual(row["status"],"OK")

    def test_missing_schedule_fails_even_when_no_markets_expected(self):
        self.assertEqual(stage(evaluate(NOW,{}),"schedule")["status"],"FAIL")

    def test_unreadable_ledger_cannot_report_settlement_complete(self):
        s = site()
        s["lagged_matchup_all_market_ledger.json"] = None
        report = evaluate(NOW, s)
        settlement = stage(report, "settlement")
        self.assertEqual(settlement["status"], "FAIL")
        self.assertIsNone(settlement["evidence"]["count"])
        self.assertEqual(stage(report, "picks_frozen")["status"], "FAIL")

    def test_fresh_audit_without_ai_report_cannot_report_zero_backlog(self):
        s = site()
        s["nightly_grade_health.json"] = {
            "checked_at": time(minutes=-2),
            "prizepicks_overdue": 0,
            "ai_forecasts_ungraded": None,
        }
        report = evaluate(NOW, s)
        self.assertEqual(stage(report, "prizepicks_grade_backlog")["status"], "OK")
        self.assertEqual(stage(report, "ai_grade_backlog")["status"], "WARN")

    def test_overdue_pending_requires_settlement(self):
        r={"game":GAME,"start":time(hours=-10),"grade":"PENDING"}
        self.assertEqual(stage(evaluate(NOW,site(ledger=[r])),"settlement")["status"],"FAIL")
    def test_alert_evidence_survives_disabled_github_issues(self):
        from pathlib import Path
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/pipeline-heartbeat.yml").read_text()
        self.assertIn("GITHUB_STEP_SUMMARY",workflow)
        self.assertIn("gh api \"repos/$GH_REPO\" --jq '.has_issues'",workflow)
        self.assertIn("GitHub Issues disabled or unavailable",workflow)
        self.assertIn('steps.health.outputs.code != \'0\'',workflow)

    def test_missing_feeds_report_non_ok(self):
        self.assertEqual(evaluate(NOW,{})["overall"],"FAIL")

class NFLHeartbeat(unittest.TestCase):
    def fixture(self):
        from iphone_bot.nfl_grading_heartbeat import HEALTH,SCHEDULE,BOX
        s=site()
        games=[{"game_id":f"g{i}","status":"scheduled","kickoff_utc":time(days=1)} for i in range(272)]
        games[0].update(status="final",home_score=20,away_score=10,kickoff_utc=time(hours=-14))
        s[SCHEDULE]={"season":2026,"games":games}
        s[BOX]={"final_games":1,"verified_games":1,"pending_games":0,"overdue_games":0}
        s[HEALTH]={"official_grading_scope":"FROZEN_STANDARD_LINE_ONLY","expected_final_picks":10,"graded_picks":7,"void_picks":1,"pending_picks":2,
            "standard_expected_final_picks":10,"standard_graded_picks_including_pushes":7,"standard_void_picks":1,"standard_pending_picks":2,
            "standard_overdue_pending_picks":2,"standard_final_pick_game_ids":["g0"],"source_snapshot_status":"verified","invalid_boxscore_games":[]}
        s["automatic_line_coverage.json"]={"schema":"AUTOMATIC_STANDARD_LINE_COVERAGE_V1","generated_at":NOW.isoformat(),
            "input_errors":[],"games":[{"sport":"NFL","game_id":"g0","game_has_capture_proof":True,"quotes_with_model_projection":10}]}
        return s
    def test_missing_player_backlog_is_not_healthy_when_all_games_are_final(self):
        r=evaluate(NOW,self.fixture())
        self.assertEqual(stage(r,"nfl_final_sources")["status"],"OK")
        self.assertEqual(stage(r,"nfl_grade_accountability")["status"],"OK")
        self.assertEqual(stage(r,"nfl_unresolved_player_grades")["status"],"FAIL")
        self.assertEqual(stage(r,"nfl_unresolved_player_grades")["recovery_workflow"],"nfl-pick-grading.yml")
    def test_missing_final_modeled_game_requests_free_grading(self):
        from iphone_bot.nfl_grading_heartbeat import HEALTH
        s=self.fixture();s[HEALTH]["standard_final_pick_game_ids"]=[]
        row=stage(evaluate(NOW,s),"nfl_grade_accountability")
        self.assertEqual(row["status"],"FAIL")
        self.assertEqual(row["evidence"]["missing_final_modeled_games"],["g0"])
        self.assertEqual(row["recovery_workflow"],"nfl-pick-grading.yml")
    def test_invalid_counts_or_final_source_refresh_fail_independently(self):
        from iphone_bot.nfl_grading_heartbeat import HEALTH,BOX
        s=self.fixture();s[HEALTH]["standard_pending_picks"]=0;s[BOX]["verified_games"]=0
        r=evaluate(NOW,s)
        self.assertEqual(stage(r,"nfl_final_sources")["recovery_workflow"],"nfl-boxscores-publish.yml")
        self.assertEqual(stage(r,"nfl_grade_accountability")["status"],"FAIL")
    def test_confirmed_fixture_errors_are_not_unresolved_or_graded(self):
        from iphone_bot.nfl_grading_heartbeat import HEALTH,SCHEDULE
        s=self.fixture()
        s[SCHEDULE]["games"][0].update(home="ARI",away="LA",week=10)
        s[SCHEDULE]["games"][1].update(home="BAL",away="LAC",week=10,status="final",home_score=3,away_score=0,kickoff_utc=time(hours=-14))
        rows=[dict(game_id="g0",verified_game_id="g1",week=10,team="ARI",weekly_team="BAL",
            target=t,player_id="123",player="Test",decision="EXCLUDE_INVALID_FIXTURE",
            captured_at=time(hours=-15)) for t in ("PASS_YDS","PASS_CMP")]
        s[HEALTH].update(standard_pending_by_game={"g0":2},standard_pending_by_market={"PASS_YDS":1,"PASS_CMP":1},
            standard_overdue_pending_picks=0,standard_invalid_fixtures=2,standard_quarantined_team_conflicts=2,
            standard_invalid_fixture_records=rows,standard_unresolved_excluding_invalid=0)
        def current():return stage(evaluate(NOW,s),"nfl_unresolved_player_grades")
        self.assertEqual(current()["evidence"]["pending_standard"],0)
        self.assertEqual(current()["evidence"]["confirmed_invalid"],2)
        self.assertEqual(current()["evidence"]["pending_by_market"],{})
        from iphone_bot.app_release_gate import evaluate as release
        from iphone_bot.nfl_grading_heartbeat import BOX
        source=dict(nfl_grading=s[HEALTH],nfl_schedule=s[SCHEDULE],nfl_box_health=s[BOX])
        report=release(source,NOW)
        self.assertEqual(report["evidence"]["nfl_pending_standard"],0)
        self.assertEqual(report["evidence"]["nfl_invalid_fixtures"],2)
        self.assertIn("NFL_INVALID_FIXTURES_QUARANTINED",report["checks"]["nfl_grading"]["issues"])
        rows[1]["verified_game_id"]="g0"
        self.assertEqual(release(source,NOW)["evidence"]["nfl_pending_standard"],2)
        self.assertEqual(current()["status"],"FAIL")

    def test_complete_valid_ledger_reports_zero_backlog(self):
        from iphone_bot.nfl_grading_heartbeat import HEALTH
        s=self.fixture();s[HEALTH].update(graded_picks=9,pending_picks=0,standard_graded_picks_including_pushes=9,standard_pending_picks=0,standard_overdue_pending_picks=0)
        self.assertEqual(stage(evaluate(NOW,s),"nfl_unresolved_player_grades")["status"],"OK")
if __name__=="__main__":unittest.main()
