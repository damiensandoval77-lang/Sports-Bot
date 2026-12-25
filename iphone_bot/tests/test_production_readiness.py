import datetime as dt
import unittest
from iphone_bot.production_readiness import check, provider_confirms_pregame

NOW=dt.datetime(2026,11,9,18,0,tzinfo=dt.timezone.utc)
STAMP="2026-11-09T17:50:00+00:00"
GAME={"game":"Away @ Home","date_eastern":"2026-11-09","away_abbreviation":"AAA","home_abbreviation":"HHH",
      "start":"2026-11-10T00:00:00+00:00","game_state":"pre"}
def fixtures(now=NOW):
    return {
     "nba_schedule.json":{"generated_at":STAMP,"coverage_complete":True,
         "total_games":1,"games":[dict(GAME)]},
     "ai_projection_fallback.json":{"generated_at":STAMP,
         "status":"PREGAME_PROJECTIONS_NO_LINES",
         "predictions":[dict(game=GAME["game"],is_pregame_prediction=True,team=team,
                             player_id=pid,stat=stat,projection=6.25,captured_at=STAMP,start=GAME["start"])
                        for team,pid in (("AAA","1"),("HHH","2")) for stat in ("PTS","REB","AST","PRA")]},
     "nba_scoreboard_independent.json":{"generated_at":STAMP,
         "status":"NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE",
         "is_live_score_source":False,"games":[dict(GAME)]},
     "prizepicks_site.json":{"generated_at":STAMP,
         "status":"LIVE_THIRD_PARTY_PRIZEPICKS_LINES","complete_provider_board":True,
         "partial_board":False,"board_coverage_scope":"NBA_ACTIVE_STANDARD_TIER_ONLY","board_offers":[{"starts_at":GAME["start"],"game":GAME["game"],"is_demo":False,"more_tier":"standard","less_tier":"standard"}]},
     "nightly_grade_health.json":{"checked_at":STAMP,
         "game_date_eastern":"2026-11-08",
         "prizepicks_overdue":0,"paper_overdue":0,"capture_missing":False,
         "ai_forecasts_ungraded":0,
         "ai_forecast_accuracy_status":"AI_PRETIP_FORECASTS_GRADED"},
     "tonight_capture_gradeability.json":{
         "status":"CAPTURE_VERIFIED","checked_at":STAMP,
         "game_date_eastern":"2026-11-09",
         "current_upcoming_coverage":{"status":"COMPLETE","missing_primary_offers":0,"issues":[],
             "games":[{"game":GAME["game"],"start":GAME["start"],"verified_current_offers":3,
                       "matched_primary_offers":3,"missing_primary_offers":0}]},
         "games":[{"game":GAME["game"],"issues":[]}],
         "summary":{"schedule_games":1,"games_with_saved_source_quotes":1,
                    "games_with_frozen_ai":1,"games_with_line_backed_models":1,
                    "total_line_backed":3,"total_standard_source_quotes":3,
                    "total_standard_markets_without_frozen_model":0,
                    "total_missing_primary_with_separate_research_receipt":0,
                    "total_missing_primary_without_any_ai_receipt":0}},
     "dames-picks/published_pick_settlement.json":{
         "checked_at":STAMP,"status":"READY",
         "counts":{"frozen_picks":3,"graded":0,"pending":3}},
     "dames-picks/browser_readiness.json":{
         "checked_at":STAMP,"status":"READY","browser_render_verified":True,
         "site_url":"https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/",
         "app_title":"Dame's Picks · NBA + NFL",
         "NBA":{"selected":"NBA","loaded":True,"rows":3,"rendered":3,"errors":[]},
         "NFL":{"selected":"NFL","loaded":True,"rows":3,"rendered":3,"errors":[]}},
     "nba_schedule_horizon_audit.json":{
         "status":"READY","checked_at":STAMP,"season_fixed_games":1200,
         "next_14_days":[{"date_eastern":(NOW.date()+dt.timedelta(days=n)).isoformat(),
                          "known_games":1,"games":[]} for n in range(14)],
         "next_two_days_reconciliation":{
             "2026-11-09":{"season_fixed_games":1,"daily_games":1,"missing":[]},
             "2026-11-10":{"season_fixed_games":1,"daily_games":1,"missing":[]}}},
     "nba_player_tracking_independent.json":{},
     "data.json":{"updated_at":STAMP,"slate_events_checked":1,
                  "market_coverage_limited":False,
                  "picks":[{"game":GAME["game"],"line":18.5}]},
     "ai_comparisons.json":{"generated_at":STAMP,
                             "comparisons":[{"game":GAME["game"],"projection":19}]}
    }
class StrictProductionReadinessTests(unittest.TestCase):
    def test_archive_and_current_capture_horizons(self):
        from iphone_bot.production_readiness import current_capture
        from iphone_bot.current_standard_source_health import CAPTURE_WINDOW
        cutoff = NOW - CAPTURE_WINDOW
        self.assertTrue(current_capture({"captured_at":cutoff.isoformat()}, NOW))
        self.assertFalse(current_capture({"captured_at":(cutoff-dt.timedelta(seconds=1)).isoformat()}, NOW))
        for bad in (None, "not a clock", (NOW+dt.timedelta(seconds=1)).isoformat()):
            with self.assertRaises(ValueError):
                current_capture({"captured_at":bad}, NOW)

    def test_exact_standard_coverage_exposes_partial_players_and_missing_market_receipts(self):
        from iphone_bot.production_readiness import player_line_coverage
        from iphone_bot.tests.test_nba_prospective_comparisons import quote, PRETIP
        from iphone_bot.nba_standard_quote_archive import freeze
        q=quote()
        g=dict(id=q["canonical_game_id"],game=q["matchup"],start=q["event_start"],
               away_abbreviation="NOP",home_abbreviation="SAC")
        p=dict(is_pregame_prediction=True,player_id="1629627",team="NOP",stat="PTS",
               game=g["game"],start=g["start"],captured_at=q["captured_at"])
        board=dict(quotes=[q],attempts=[dict(canonical_id=g["id"],cutoff=g["start"],
            outcome="verified",requested_markets=["player_points","player_assists"],
            verified_rows_by_market={"player_points":1},source_pairs_by_market={"player_points":2})])
        original=freeze([q],"2026-12-13",PRETIP)
        def run():
            return player_line_coverage(board,[g],[p,dict(p,player_id="456"),dict(p,stat="AST")],original,{},PRETIP)
        result=run()
        game=result["games"][0]
        self.assertEqual((game["projected_players"],game["players_without_verified_match"]),(2,1))
        self.assertEqual(game["markets"]["PTS"]["projections_without_verified_match"],1)
        self.assertEqual(game["markets"]["AST"]["state"],"no_verified_lines")
        self.assertEqual(game["markets"]["REB"]["state"],"not_requested")
        self.assertIn("MISSING_STANDARD_MARKET_AST",result["issues"])
        self.assertIn("STANDARD_PAIRS_WITHHELD_FOR_REVIEW",result["issues"])
        board["quotes"]=[]
        self.assertIn("ARCHIVED_PLAYER_MARKET_MISSING_FROM_BOARD",run()["issues"])

    def test_row_age_not_reset_by_regenerated_envelope(self):
        d=fixtures()
        rows=d["ai_projection_fallback.json"]["predictions"]
        rows[0].update(captured_at="2026-11-09T16:22:00Z",retained_verified_pretip=True)
        result=check(NOW,d)["components"]["ai_forecasts"]
        self.assertEqual((result["artifact_age_minutes"],result["age_minutes"]),(10,98))
        self.assertEqual(result["verified_upcoming_rows"],8)
        rows[0]["captured_at"]="2026-11-09T15:59:59Z"
        result=check(NOW,d)["components"]["ai_forecasts"]
        self.assertEqual(result["state"],"BLOCKED")
        self.assertIn("STALE_FORECAST_ROWS",result["reasons"])

    def test_unverified_forecasts_never_count_as_complete(self):
        for change in ({"captured_at":None},{"captured_at":"2026-11-09T18:00:01Z"},
                       {"start":"2026-11-10T00:05:00Z"},{"stat":"REB"},{"projection":None},
                       {"projection":float("nan")},{"team":"ZZZ"},{"direction":"MORE"}):
            d=fixtures()
            d["ai_projection_fallback.json"]["predictions"][0].update(change)
            self.assertEqual(check(NOW,d)["components"]["ai_forecasts"]["state"],"BLOCKED",change)
    def delayed_tip_fixture(self):
        data=fixtures()
        game=data["nba_schedule.json"]["games"][0]
        game.update(start="2026-11-09T17:55:00+00:00", id="123")
        data["nba_scoreboard_independent.json"].update(
            generated_at="2026-11-09T17:59:00+00:00",
            status="OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES", is_live_score_source=True,
            games=[dict(game)])
        return data

    def test_fresh_exact_provider_pregame_does_not_require_invented_scores(self):
        data=self.delayed_tip_fixture()
        result=check(NOW,data)
        self.assertEqual(result["started_not_marked_final"],0)
        self.assertEqual(result["components"]["scoreboard"]["state"],"READY")
        self.assertFalse(result["components"]["live_player_stats"]["required"])

    def test_pregame_exemption_fails_closed_for_untrusted_or_stale_observations(self):
        import copy
        base=self.delayed_tip_fixture()
        for change in ({"generated_at":"2026-11-09T17:54:00Z"},
                       {"generated_at":"2026-11-09T18:01:00Z"},
                       {"generated_at":"2026-11-09T17:54:59Z"},
                       {"status":"STALE_UPSTREAM_ERROR"},
                       {"is_live_score_source":False}, {"error":"TimeoutError"}):
            data=copy.deepcopy(base);data["nba_scoreboard_independent.json"].update(change)
            result=check(NOW,data)
            self.assertEqual(result["started_not_marked_final"],1,change)
            self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",result["components"]["scoreboard"]["reasons"])
        for key,value in (("game_state","unknown"),("date_eastern","2026-11-08"),("game","Other @ Team"),("id",None)):
            data=copy.deepcopy(base);data["nba_scoreboard_independent.json"]["games"][0][key]=value
            self.assertEqual(check(NOW,data)["started_not_marked_final"],1,(key,value))

    def test_pregame_cannot_override_prior_live_or_ambiguous_fixture(self):
        data=self.delayed_tip_fixture();game=data["nba_schedule.json"]["games"][0]
        sb=data["nba_scoreboard_independent.json"]
        game["game_state"]="in"
        self.assertFalse(provider_confirms_pregame(game,sb,NOW))
        game["game_state"]="pre";sb["games"].append(dict(sb["games"][0]))
        self.assertFalse(provider_confirms_pregame(game,sb,NOW))

    def test_pregame_cannot_erase_prior_live_player_evidence(self):
        data=self.delayed_tip_fixture()
        data["nba_player_tracking_independent.json"]={
            "status":"OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES", "date_eastern":"2026-11-09",
            "captured_at":"2026-11-09T17:58:00Z", "games":[
                {"game":GAME["game"],"state":"in","observed_at":"2026-11-09T17:58:00Z"}]}
        self.assertEqual(check(NOW,data)["started_not_marked_final"],1)

    def test_conflicting_score_period_or_team_cannot_confirm_pregame(self):
        for key,value in (("home_score",2),("away_score","1"),("period",1),
                          ("home_abbreviation","WRONG"),("away_abbreviation","WRONG")):
            data=self.delayed_tip_fixture();game=data["nba_schedule.json"]["games"][0]
            game.update(away_abbreviation="AAA",home_abbreviation="HHH")
            sb=data["nba_scoreboard_independent.json"]
            sb["games"][0].update(away_abbreviation="AAA",home_abbreviation="HHH")
            sb["games"][0][key]=value
            self.assertFalse(provider_confirms_pregame(game,sb,NOW),(key,value))

    def test_healthy_complete_pregame_is_ready(self):
        r=check(NOW,fixtures())
        self.assertEqual(r["status"],"READY",r["components"])
        self.assertTrue(r["ready_for_trustworthy_picks"])
        self.assertFalse(r["readiness_is_not_model_accuracy"] is False)

    def test_released_season_calendar_required_even_if_today_props_exist(self):
        data=fixtures()
        data["nba_schedule_horizon_audit.json"]={}
        result=check(NOW,data)
        self.assertIn("season_calendar",result["blocking_components"])
        self.assertIn("FULL_SEASON_CALENDAR_NOT_VERIFIED",
                      result["components"]["season_calendar"]["reasons"])

    def test_known_missing_future_games_fail_schedule_readiness(self):
        data=fixtures()
        data["nba_schedule_horizon_audit.json"]["next_two_days_reconciliation"]["2026-11-09"]["missing"]=[
            {"game":"Away @ Home","id":"123"}]
        result=check(NOW,data)
        self.assertIn("KNOWN_TODAY_GAMES_MISSING",
                      result["components"]["season_calendar"]["reasons"])
        self.assertFalse(result["ready_for_trustworthy_picks"])

    def test_stale_horizon_report_cannot_claim_full_calendar(self):
        data=fixtures()
        data["nba_schedule_horizon_audit.json"]["checked_at"]="2026-11-08T10:00:00Z"
        result=check(NOW,data)
        self.assertIn("SEASON_HORIZON_AUDIT_STALE",
                      result["components"]["season_calendar"]["reasons"])

    def test_unscoped_complete_provider_never_makes_standard_board_green(self):
        data=fixtures()
        data["prizepicks_site.json"]["board_coverage_scope"]="UNVERIFIED_LEGACY_SCOPE"
        result=check(NOW,data)
        self.assertIn("STANDARD_ONLY_PROVIDER_SCOPE_UNVERIFIED",
                      result["components"]["prizepicks_lines"]["reasons"])
        self.assertFalse(result["ready_for_trustworthy_picks"])

    def test_fresh_provider_board_missing_entire_matchup_fails(self):
        data=fixtures()
        data["prizepicks_site.json"]["board_offers"][0]["game"]="Another @ Matchup"
        result=check(NOW,data)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIn("UPCOMING_MATCHUPS_WITHOUT_STANDARD_PROVIDER_LINES",
                      result["components"]["prizepicks_lines"]["reasons"])

    def test_alternate_tiers_cannot_masquerade_as_standard_coverage(self):
        data=fixtures()
        data["prizepicks_site.json"]["board_offers"][0]["more_tier"]="demon"
        result=check(NOW,data)
        self.assertIn("UPCOMING_MATCHUPS_WITHOUT_STANDARD_PROVIDER_LINES",
                      result["components"]["prizepicks_lines"]["reasons"])

    def test_missing_projections_block(self):
        data=fixtures()
        data["ai_projection_fallback.json"]["predictions"]=[]
        r=check(NOW,data)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertIn("UPCOMING_MATCHUPS_MISSING_AI",r["components"]["ai_forecasts"]["reasons"])

    def test_stale_partial_prizepicks_degrades_and_not_ready(self):
        data=fixtures()
        data["prizepicks_site.json"].update({
            "generated_at":"2026-11-09T09:24:00Z",
            "partial_board":True,"complete_provider_board":False})
        r=check(NOW,data)
        self.assertEqual(r["status"],"DEGRADED")
        self.assertFalse(r["ready_for_trustworthy_picks"])
        self.assertIn("STALE_SOURCE",r["components"]["prizepicks_lines"]["reasons"])
        self.assertIn("PARTIAL_PRIZEPICKS_PROVIDER_COVERAGE",
                      r["components"]["prizepicks_lines"]["reasons"])

    def test_live_fallback_completion_refreshes_readiness(self):
        from pathlib import Path
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/production_readiness.yml").read_text()
        block=workflow.split("workflow_run:",1)[1].split("schedule:",1)[0]
        self.assertIn("Backup NBA live player tracker observations (no sportsbook API)",block)
        self.assertIn("Independent NBA player boxscores",block)

    def live_fallback_fixture(self):
        data=fixtures()
        data["nba_schedule.json"]["games"][0]["start"]="2026-11-09T16:00:00Z"
        data["live_player_tracking.json"]={"status":"OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK",
            "date_eastern":"2026-11-09","captured_at":NOW.isoformat(),
            "player_totals_are_observations":True,"games":[{"game":GAME["game"],
            "state":"in","stale":False,"event_id":"123","observed_at":NOW.isoformat(),
            "player_rows":[{"PTS":2}]}]}
        return data

    def test_verified_fresh_espn_fallback_covers_official_outage(self):
        result=check(NOW,self.live_fallback_fixture())
        self.assertEqual(result["components"]["live_player_stats"]["state"],"READY")

    def test_fallback_rejects_stale_missing_wrong_day_or_unverified_rows(self):
        mutations=[{"stale":True},{"player_rows":[]},{"event_id":"bad"},
                   {"observed_at":"2026-11-09T17:54:00Z"},{"game":"Wrong @ Game"}]
        for mutation in mutations:
            data=self.live_fallback_fixture()
            data["live_player_tracking.json"]["games"][0].update(mutation)
            self.assertEqual(check(NOW,data)["components"]["live_player_stats"]["state"],"BLOCKED")
        for mutation in [{"date_eastern":"2026-11-08"},{"captured_at":"2026-11-09T17:54:00Z"},
                         {"player_totals_are_observations":False}]:
            data=self.live_fallback_fixture();data["live_player_tracking.json"].update(mutation)
            self.assertEqual(check(NOW,data)["components"]["live_player_stats"]["state"],"BLOCKED")

    def test_scoreboard_team_alias_is_same_matchup(self):
        data=fixtures()
        data["nba_schedule.json"]["games"][0].update(away_abbreviation="WAS",home_abbreviation="DET")
        data["nba_scoreboard_independent.json"]["games"][0].update(away_abbreviation="WSH",home_abbreviation="DET")
        self.assertNotIn("SCOREBOARD_MISSING_SCHEDULED_MATCHUPS",check(NOW,data)["components"]["scoreboard"]["reasons"])

    def test_tipoff_requires_live_scores_and_player_stats(self):
        data=fixtures()
        data["nba_schedule.json"]["games"][0]["start"]="2026-11-09T16:00:00Z"
        data["nba_schedule.json"]["games"][0]["game_state"]="in"
        r=check(NOW,data)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertIn("scoreboard",r["blocking_components"])
        self.assertIn("live_player_stats",r["blocking_components"])
        self.assertIn("SCHEDULE_FALLBACK_NOT_LIVE_SCORES",
                      r["components"]["scoreboard"]["reasons"])

    def test_official_game_count_rejects_false_complete_seven_games(self):
        data=fixtures()
        data["verified_official_nba_fixtures.json"]={
            "official_expected_daily_counts":{"2026-11-09":8},
            "fixtures":[{"id":"0022600205","date_eastern":"2026-11-09",
                         "away_abbreviation":"WAS","home_abbreviation":"DET"}]}
        result=check(NOW,data)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertIn("OFFICIAL_NBA_SLATE_COUNT_MISMATCH",
                      result["components"]["schedule"]["reasons"])
        self.assertIn("OFFICIAL_NBA_MATCHUP_MISSING",
                      result["components"]["schedule"]["reasons"])

    def test_previous_day_carryover_waits_for_new_scoreboard_but_requires_live_players(self):
        now = dt.datetime(2026, 11, 10, 5, 10, tzinfo=dt.timezone.utc)
        stamp = now.isoformat()
        data = fixtures(now)
        upcoming = dict(GAME, date_eastern="2026-11-10", start="2026-11-11T00:00:00Z")
        carried = dict(GAME, game="Old Away @ Old Home", id="0022600001",
                       start="2026-11-10T02:30:00Z", away_score=65, home_score=72, game_state="in")
        data["nba_schedule.json"].update(generated_at=stamp, games=[upcoming])
        data["nba_scoreboard_independent.json"].update(generated_at=stamp, dates_eastern=["2026-11-09"],
            status="OBSERVED_NBA_LIVE_SCOREBOARD", is_live_score_source=True, games=[carried])
        data["nba_player_tracking_independent.json"] = dict(captured_at=stamp,
            status="OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES", games=[dict(carried, player_rows=[{}])])
        current = check(now, data)["components"]
        self.assertEqual(current["scoreboard"]["state"], "WAITING")
        self.assertEqual(current["live_player_stats"]["state"], "READY")
        data["nba_player_tracking_independent.json"]["games"] = []
        self.assertEqual(check(now, data)["components"]["live_player_stats"]["state"], "BLOCKED")
        data["nba_schedule.json"]["games"][0]["start"] = "2026-11-10T05:40:00Z"
        self.assertEqual(check(now, data)["components"]["scoreboard"]["state"], "BLOCKED")

    def test_scoreboard_missing_even_one_scheduled_matchup_blocks(self):
        data=fixtures()
        data["nba_schedule.json"]["games"].append({
            "game":"Washington Wizards @ Detroit Pistons",
            "date_eastern":"2026-11-09","start":"2026-11-10T00:00:00Z",
            "game_state":"pre","away_abbreviation":"WAS","home_abbreviation":"DET"})
        data["nba_schedule.json"]["total_games"]=2
        result=check(NOW,data)
        self.assertIn("SCOREBOARD_MISSING_SCHEDULED_MATCHUPS",
                      result["components"]["scoreboard"]["reasons"])
        self.assertEqual(result["status"],"BLOCKED")

    def test_empty_games_cannot_claim_healthy(self):
        data=fixtures()
        data["nba_schedule.json"].update({"games":[],"total_games":0})
        self.assertEqual(check(NOW,data)["status"],"BLOCKED")

    def test_legacy_sportsbook_outage_does_not_block_verified_prizepicks_site(self):
        data=fixtures()
        data["data.json"]["picks"]=[]
        data["ai_comparisons.json"]["comparisons"]=[]
        r=check(NOW,data)
        self.assertEqual(r["status"],"READY")
        self.assertFalse(r["components"]["published_pick_cards"]["required"])
        self.assertEqual(r["components"]["published_pick_cards"]["state"],"DEGRADED")
        self.assertIn("NO_PUBLISHED_PROJECTION_VS_LINE_CARDS",
                      r["components"]["published_pick_cards"]["reasons"])

    def test_unchanged_stale_cards_fail_even_with_current_automatic_models(self):
        data=fixtures()
        data["data.json"]["updated_at"]="2026-11-07T23:51:00Z"
        data["ai_comparisons.json"]["generated_at"]="2026-11-07T23:52:00Z"
        r=check(NOW,data)
        self.assertIn("PUBLISHED_PICK_BOARD_STALE",
                      r["components"]["published_pick_cards"]["reasons"])

    def test_raw_quote_not_modeled_is_visible_but_not_a_fabricated_pick(self):
        data=fixtures()
        capture=data["tonight_capture_gradeability.json"]
        capture["status"]="CAPTURE_INCOMPLETE"
        capture["games"][0]["issues"]=["STANDARD_MARKETS_WITHOUT_FROZEN_MODEL"]
        capture["summary"].update(
            total_standard_markets_without_frozen_model=3,
            total_missing_primary_with_separate_research_receipt=2,
            total_missing_primary_without_any_ai_receipt=1)
        result=check(NOW,data)
        self.assertEqual(result["status"],"READY",result["components"])
        self.assertTrue(result["ready_for_trustworthy_picks"])
        self.assertFalse(result["components"]["unmodeled_provider_market_coverage"]["required"])
        self.assertIn("STANDARD_QUOTES_WITHOUT_PRIMARY_FROZEN_MODEL",
                      result["components"]["unmodeled_provider_market_coverage"]["reasons"])
        self.assertEqual(result["components"]["pregame_capture"]["state"],"READY")

    def test_current_missing_primary_remains_required_despite_research(self):
        data=fixtures()
        cur=data["tonight_capture_gradeability.json"]["current_upcoming_coverage"]
        cur.update(status="INCOMPLETE",missing_primary_offers=1)
        cur["games"][0].update(matched_primary_offers=2,missing_primary_offers=1)
        result=check(NOW,data)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertTrue(result["components"]["current_primary_model_coverage"]["required"])
        self.assertIn("CURRENT_STANDARD_OFFERS_WITHOUT_PRIMARY_MODEL",result["components"]["current_primary_model_coverage"]["reasons"])

    def test_absent_current_coverage_cannot_claim_ready(self):
        data=fixtures();data["tonight_capture_gradeability.json"].pop("current_upcoming_coverage")
        self.assertEqual(check(NOW,data)["components"]["current_primary_model_coverage"]["state"],"DEGRADED")

    def test_research_receipts_do_not_substitute_for_a_published_model(self):
        data=fixtures()
        capture=data["tonight_capture_gradeability.json"]
        capture["status"]="CAPTURE_INCOMPLETE"
        capture["games"][0]["issues"]=["PROVIDER_QUOTES_WITH_NO_FROZEN_LINE_BACKED_MODEL"]
        capture["summary"].update(
            games_with_line_backed_models=0,total_line_backed=0,
            total_standard_markets_without_frozen_model=3,
            total_missing_primary_with_separate_research_receipt=3,
            total_missing_primary_without_any_ai_receipt=0)
        result=check(NOW,data)
        self.assertNotEqual(result["status"],"READY")
        self.assertIn("UPCOMING_GAMES_WITHOUT_GRADEABLE_SAVED_PICKS",
                      result["components"]["pregame_capture"]["reasons"])

    def test_verified_final_missing_on_published_pick_blocks_ready(self):
        data=fixtures()
        data["dames-picks/published_pick_settlement.json"]["status"]="DEGRADED"
        result=check(NOW,data)
        self.assertIn("published_pick_settlement",result["degraded_components"])
        self.assertIn("PUBLISHED_FROZEN_PICKS_NOT_GRADEABLE",
                      result["components"]["published_pick_settlement"]["reasons"])

    def test_stale_published_gradeability_audit_blocks_ready(self):
        data=fixtures()
        data["dames-picks/published_pick_settlement.json"]["checked_at"]="2026-11-08T10:00:00Z"
        result=check(NOW,data)
        self.assertIn("PUBLISHED_GRADEABILITY_AUDIT_STALE",
                      result["components"]["published_pick_settlement"]["reasons"])

    def test_wrong_slate_and_stale_capture_cannot_claim_ready(self):
        data=fixtures()
        capture=data["tonight_capture_gradeability.json"]
        capture["checked_at"]="2026-11-08T11:00:00Z"
        capture["game_date_eastern"]="2026-11-08"
        result=check(NOW,data)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIn("CAPTURE_REPORT_STALE",result["components"]["pregame_capture"]["reasons"])
        self.assertIn("CAPTURE_REPORT_WRONG_SLATE_DATE",result["components"]["pregame_capture"]["reasons"])

    def test_inconsistent_capture_counts_fail_closed(self):
        data=fixtures()
        data["tonight_capture_gradeability.json"]["summary"].update(
            total_standard_markets_without_frozen_model=2,
            total_missing_primary_with_separate_research_receipt=2,
            total_missing_primary_without_any_ai_receipt=2)
        result=check(NOW,data)
        self.assertIn("CAPTURE_RECONCILIATION_INCONSISTENT",
                      result["components"]["pregame_capture"]["reasons"])

    def test_unified_browser_requires_both_leagues_even_if_nba_has_many_cards(self):
        data=fixtures()
        browser=data["dames-picks/browser_readiness.json"]
        browser["NBA"]["rendered"]=191
        browser["NFL"]["rendered"]=0
        result=check(NOW,data)
        self.assertFalse(result["ready_for_trustworthy_picks"])
        self.assertIn("NFL_PUBLIC_CARDS_NOT_RENDERED",
                      result["components"]["public_browser"]["reasons"])

    def test_unified_browser_missing_published_cards_blocks_ready(self):
        data=fixtures()
        data["dames-picks/browser_readiness.json"].update(
            status="DEGRADED",browser_render_verified=False)
        data["dames-picks/browser_readiness.json"]["NBA"]["rendered"]=0
        result=check(NOW,data)
        self.assertIn("public_browser",result["degraded_components"])
        self.assertIn("UNIFIED_BROWSER_NOT_VERIFIED",
                      result["components"]["public_browser"]["reasons"])
        self.assertIn("NBA_PUBLIC_CARDS_NOT_RENDERED",
                      result["components"]["public_browser"]["reasons"])

    def test_old_standalone_browser_cannot_make_unified_ready(self):
        data=fixtures()
        data["dames-picks/browser_readiness.json"]={}
        data["browser_card_probe.json"]={
           "status":"READY","browser_render_verified":True,
           "rendered_verified_standard_lines":999}
        result=check(NOW,data)
        self.assertFalse(result["ready_for_trustworthy_picks"])
        self.assertIn("UNIFIED_BROWSER_NOT_VERIFIED",
                      result["components"]["public_browser"]["reasons"])

    def test_stale_unified_browser_proof_fails(self):
        data=fixtures()
        data["dames-picks/browser_readiness.json"]["checked_at"]="2026-11-09T10:00:00Z"
        result=check(NOW,data)
        self.assertIn("UNIFIED_BROWSER_PROBE_STALE",
                      result["components"]["public_browser"]["reasons"])

    def test_nightly_grade_incomplete_degrades(self):
        data=fixtures()
        data["nightly_grade_health.json"]["ai_forecasts_ungraded"]=24
        r=check(NOW,data)
        self.assertEqual(r["status"],"DEGRADED")
        self.assertIn("PREVIOUS_DAY_AI_GRADING_INCOMPLETE",
                      r["components"]["nightly_grades"]["reasons"])

    def test_verified_published_quick_join_reports_research_path_separately(self):
        data=fixtures()
        data["ai_prizepicks_quick_join_health.json"]={
            "status":"FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS",
            "research_only":True,
            "generated_at":STAMP,"provider_generated_at":STAMP,
            "offers_matched":6,"matched_by_game":{GAME["game"]:6},
            "partial_provider_board":False,"source_coverage_complete":True}
        data["dashboard_html"]='fetchJSON("ai_prizepicks_quick_join.json") verifiedPublishedPrizePicksJoins('
        data["data.json"]["picks"]=[]
        data["ai_comparisons.json"]["comparisons"]=[]
        result=check(NOW,data)
        self.assertEqual(result["components"]["prizepicks_research_cards"]["state"],"READY")
        self.assertFalse(result["components"]["prizepicks_research_cards"]["required"])
        self.assertEqual(result["components"]["published_pick_cards"]["state"],"DEGRADED")
        self.assertFalse(result["components"]["published_pick_cards"]["required"])
        # Passing comes from the separately verified full primary fixture and
        # public browser, not the research quick-join or legacy sportsbook.
        self.assertEqual(result["components"]["public_browser"]["state"],"READY")
        self.assertTrue(result["ready_for_trustworthy_picks"])

    def test_quick_join_does_not_masquerade_as_live_if_feed_partial_or_ui_missing(self):
        data=fixtures()
        data["ai_prizepicks_quick_join_health.json"]={
            "status":"FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS",
            "research_only":True,"generated_at":STAMP,
            "provider_generated_at":STAMP,"offers_matched":6,
            "matched_by_game":{GAME["game"]:6},
            "partial_provider_board":True,"source_coverage_complete":False}
        result=check(NOW,data)
        reasons=result["components"]["prizepicks_research_cards"]["reasons"]
        self.assertIn("PP_RESEARCH_SOURCE_PARTIAL",reasons)
        self.assertIn("DASHBOARD_PP_JOIN_HANDOFF_NOT_PRESENT",reasons)
        self.assertEqual(result["components"]["prizepicks_research_cards"]["state"],"DEGRADED")

    def test_legacy_sportsbook_outage_does_not_hide_missing_prizepicks_browser(self):
        data=fixtures()
        data["data.json"]["picks"]=[]
        data["ai_comparisons.json"]["comparisons"]=[]
        data["dames-picks/browser_readiness.json"]["browser_render_verified"]=False
        result=check(NOW,data)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIn("public_browser",result["degraded_components"])

    def test_missing_nightly_grade_report_degrades(self):
        data=fixtures()
        data["nightly_grade_health.json"]={}
        r=check(NOW,data)
        self.assertNotEqual(r["status"],"READY")

    def test_all_inputs_missing_fail_closed(self):
        r=check(NOW,{})
        self.assertEqual(r["status"],"BLOCKED")
        self.assertFalse(r["ready_for_trustworthy_picks"])



class VerifiedTipTransitionTests(unittest.TestCase):
    def pinned(self):
        import json
        # Exact source observations, minimized to IND and one already live peer.
        # Sports-Bot commit 80bc40e3c6621a55b920018a636b29ad45ad532f, at 02:00:05 UTC.
        data=json.loads("{\"nba_schedule.json\":{\"status\":\"THIRD_PARTY_NBA_SCHEDULE_ONLY\",\"generated_at\":\"2026-12-24T01:25:38.568488+00:00\",\"source\":\"sportsdataverse hoopR 2026-27 ESPN-sourced season schedule\",\"source_url\":\"https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/main/nba/schedules/parquet/nba_schedule_2027.parquet\",\"source_records_rejected\":0,\"timezone\":\"America/New_York\",\"dates_eastern\":[\"2026-12-23\",\"2026-12-24\"],\"games\":[{\"id\":\"401910176\",\"game\":\"San Antonio Spurs @ Brooklyn Nets\",\"home\":\"Brooklyn Nets\",\"away\":\"San Antonio Spurs\",\"home_abbreviation\":\"BKN\",\"away_abbreviation\":\"SAS\",\"start\":\"2026-12-24T00:30:00+00:00\",\"date_eastern\":\"2026-12-23\",\"game_state\":\"pre\",\"home_score\":null,\"away_score\":null,\"clock\":null,\"period\":null,\"status_detail\":null},{\"id\":\"401910183\",\"game\":\"Indiana Pacers @ Phoenix Suns\",\"home\":\"Phoenix Suns\",\"away\":\"Indiana Pacers\",\"home_abbreviation\":\"PHX\",\"away_abbreviation\":\"IND\",\"start\":\"2026-12-24T02:00:00+00:00\",\"date_eastern\":\"2026-12-23\",\"game_state\":\"pre\",\"home_score\":null,\"away_score\":null,\"clock\":null,\"period\":null,\"status_detail\":null}],\"total_games\":2,\"coverage_complete\":true,\"has_sportsbook_props\":false,\"has_verified_player_availability\":false,\"limitations\":[\"Season schedule and dates only; neither player prop lines nor injuries\",\"A season file cannot guarantee late postponements or last-minute time changes\"],\"official_fixture_reconciliation\":{\"status\":\"NO_COUNT_REFERENCE\",\"verified_daily_counts\":{},\"newly_recovered\":[],\"official_daily_schedule_url\":\"https://www.nba.com/games?date=2026-11-09\"},\"season_baseline_status\":\"VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE\",\"season_baseline_total\":1231},\"nba_scoreboard_independent.json\":{\"generated_at\":\"2026-12-24T01:59:35.488322+00:00\",\"status\":\"OBSERVED_NBA_LIVE_SCOREBOARD\",\"source\":\"NBA official liveData scoreboard via mediaops S3\",\"is_live_score_source\":true,\"dates_eastern\":[\"2026-12-23\"],\"total_games\":2,\"games\":[{\"id\":\"0022600427\",\"game\":\"San Antonio Spurs @ Brooklyn Nets\",\"away\":\"San Antonio Spurs\",\"home\":\"Brooklyn Nets\",\"away_abbreviation\":\"SAS\",\"home_abbreviation\":\"BKN\",\"away_score\":44,\"home_score\":41,\"period\":3,\"start\":\"2026-12-24T00:30:00+00:00\",\"date_eastern\":\"2026-12-23\",\"game_state\":\"in\"},{\"id\":\"0022600434\",\"game\":\"Indiana Pacers @ Phoenix Suns\",\"away\":\"Indiana Pacers\",\"home\":\"Phoenix Suns\",\"away_abbreviation\":\"IND\",\"home_abbreviation\":\"PHX\",\"away_score\":null,\"home_score\":null,\"period\":null,\"start\":\"2026-12-24T02:00:00+00:00\",\"date_eastern\":\"2026-12-23\",\"game_state\":\"pre\"}],\"source_records_rejected\":0,\"is_sportsbook_feed\":false,\"is_prizepicks_feed\":false,\"error\":null},\"nba_player_tracking_independent.json\":{\"status\":\"OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES\",\"captured_at\":\"2026-12-24T01:59:36.170519+00:00\",\"date_eastern\":\"2026-12-23\",\"source\":\"NBA public liveData scoreboard and game boxscore\",\"games\":[{\"game\":\"San Antonio Spurs @ Brooklyn Nets\",\"id\":\"0022600427\",\"state\":\"in\",\"period\":3,\"clock\":\"PT10M11.00S\",\"shortDetail\":\"Q3 10:11\",\"game_start\":\"2026-12-24T00:30:00+00:00\",\"away_score\":44,\"home_score\":41,\"source_url\":\"https://nba-prod-us-east-1-mediaops-stats.s3.amazonaws.com/NBA/liveData/boxscore/boxscore_0022600427.json\",\"observed_at\":\"2026-12-24T01:59:36.170519+00:00\",\"player_rows\":[{\"player\":\"Devin Vassell\",\"player_id\":\"1630170\",\"team\":\"SAS\",\"PTS\":3,\"REB\":2,\"AST\":3,\"PRA\":8}]}],\"errors\":[],\"coverage\":{\"observed_game_count\":11,\"active_or_final_count\":11,\"complete\":true,\"retained_prior_game_count\":0},\"not_sportsbook_lines\":true,\"not_ai_projections\":true},\"official_nba_game_ids.json\":{\"version\":1,\"games\":[{\"date\":\"2026-12-23\",\"away\":\"CHA\",\"home\":\"ORL\",\"game_id\":\"0022600424\"},{\"date\":\"2026-12-23\",\"away\":\"CHI\",\"home\":\"MIA\",\"game_id\":\"0022600428\"},{\"date\":\"2026-12-23\",\"away\":\"CLE\",\"home\":\"WAS\",\"game_id\":\"0022600425\"},{\"date\":\"2026-12-23\",\"away\":\"DAL\",\"home\":\"SAC\",\"game_id\":\"0022600436\"},{\"date\":\"2026-12-23\",\"away\":\"DEN\",\"home\":\"LAL\",\"game_id\":\"0022600435\"},{\"date\":\"2026-12-23\",\"away\":\"DET\",\"home\":\"ATL\",\"game_id\":\"0022600423\"},{\"date\":\"2026-12-23\",\"away\":\"GSW\",\"home\":\"LAC\",\"game_id\":\"0022600437\"},{\"date\":\"2026-12-23\",\"away\":\"HOU\",\"home\":\"PHI\",\"game_id\":\"0022600430\"},{\"date\":\"2026-12-23\",\"away\":\"IND\",\"home\":\"PHX\",\"game_id\":\"0022600434\"},{\"date\":\"2026-12-23\",\"away\":\"MIN\",\"home\":\"MIL\",\"game_id\":\"0022600432\"},{\"date\":\"2026-12-23\",\"away\":\"OKC\",\"home\":\"NOP\",\"game_id\":\"0022600433\"},{\"date\":\"2026-12-23\",\"away\":\"POR\",\"home\":\"BOS\",\"game_id\":\"0022600426\"},{\"date\":\"2026-12-23\",\"away\":\"SAS\",\"home\":\"BKN\",\"game_id\":\"0022600427\"},{\"date\":\"2026-12-23\",\"away\":\"TOR\",\"home\":\"MEM\",\"game_id\":\"0022600431\"},{\"date\":\"2026-12-23\",\"away\":\"UTA\",\"home\":\"NYK\",\"game_id\":\"0022600429\"}]}}")
        now=dt.datetime.fromisoformat("2026-12-24T02:00:05.112549+00:00")
        return data,now

    def test_pinned_boundary_protects_peer_and_does_not_reopen_capture(self):
        data,now=self.pinned()
        r=check(now,data)
        self.assertEqual(r["started_not_marked_final"],1)
        self.assertEqual(r["upcoming_games"],0)
        self.assertEqual(r["components"]["scoreboard"]["state"],"READY")
        self.assertEqual(r["components"]["live_player_stats"]["state"],"READY")
        self.assertEqual(r["components"]["scoreboard"]["verified_tip_transition_games"],["Indiana Pacers @ Phoenix Suns"])
        # Missing score or totals on the already live peer must still block.
        peer=next(g for g in data["nba_scoreboard_independent.json"]["games"] if g["game"].startswith("San Antonio"))
        peer["home_score"]=None
        data["nba_player_tracking_independent.json"]["games"]=[]
        r=check(now,data)
        self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",r["components"]["scoreboard"]["reasons"])
        self.assertIn("ACTIVE_GAMES_MISSING_PLAYER_TOTALS",r["components"]["live_player_stats"]["reasons"])

    def test_transition_fails_closed_on_outage_ambiguity_stale_and_live_contradiction(self):
        import copy
        base,now=self.pinned()
        def run(data,at=now):
            return check(at,data)["components"]["scoreboard"]
        for key,value in (("status","OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES"),
                          ("error","TimeoutError"),("generated_at","2026-12-24T01:58:00+00:00"),
                          ("generated_at","2026-12-24T02:01:00+00:00")):
            d=copy.deepcopy(base);d["nba_scoreboard_independent.json"][key]=value
            self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",run(d)["reasons"],(key,value))
        for key,value in (("start","2026-12-24T02:01:00+00:00"),
                          ("id","0022600435"),("game_state","unknown"),("home_abbreviation","LAL"),
                          ("observed_at","2026-12-24T01:57:00+00:00"),("home_score",1)):
            d=copy.deepcopy(base)
            next(g for g in d["nba_scoreboard_independent.json"]["games"] if g["game"].startswith("Indiana"))[key]=value
            # A present actual home score alone still cannot eliminate the missing away score.
            self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",run(d)["reasons"],(key,value))
        d=copy.deepcopy(base);d["official_nba_game_ids.json"]["games"]=[]
        self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",run(d)["reasons"])
        d=copy.deepcopy(base);d["nba_player_tracking_independent.json"]["games"].append(dict(
            game="Indiana Pacers @ Phoenix Suns",state="in",id="0022600434",observed_at=now.isoformat()))
        self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",run(d)["reasons"])
        self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",run(base,now+dt.timedelta(seconds=91))["reasons"])


class VerifiedNoGameDayTests(unittest.TestCase):
    def fixture(self):
        data=fixtures()
        day=NOW.date().isoformat()
        tomorrow=(NOW.date()+dt.timedelta(days=1)).isoformat()
        data["nba_schedule.json"].update(games=[],total_games=0,dates_eastern=[day,tomorrow],coverage_complete=True)
        cal=data["nba_schedule_horizon_audit.json"]
        cal.update(season="2026-27",season_fixed_games=900)
        cal["next_14_days"][0].update(known_games=0,games=[])
        cal["next_two_days_reconciliation"][day]=dict(season_fixed_games=0,daily_games=0,missing=[])
        days=[(NOW.date()+dt.timedelta(days=1+i//15)).isoformat() for i in range(900)]
        data["nba_season_schedule_2026_27.json"]=dict(
            season="2026-27",status="VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE",
            coverage="PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY",games=[
                dict(id=str(400000000+i),date_eastern=d) for i,d in enumerate(days)],
            total_games=900,first_day="2026-10-20",last_day="2027-04-11",
            daily_counts={d:15 for d in days})
        return data,day

    def test_verified_zero_game_day_is_ready_without_reopening_grade(self):
        d,day=self.fixture()
        d["nightly_grade_health.json"]["game_date_eastern"]="2026-11-07"
        actual=check(NOW,d)
        s=actual["components"]["schedule"]
        self.assertEqual(s["state"],"READY")
        self.assertIs(s["verified_no_game_day"],True)
        self.assertEqual(actual["today_schedule_games"],0)
        self.assertIn("WRONG_GRADING_DATE",actual["components"]["nightly_grades"]["reasons"])

    def test_verified_empty_slate_receipt_survives_midnight(self):
        import copy
        d,day=self.fixture()
        prior=check(NOW,d)
        receipt=prior["verified_no_game_dates"][day]
        self.assertTrue(receipt["verified_no_game_day"])
        tomorrow=(NOW.date()+dt.timedelta(days=1)).isoformat()
        now=NOW+dt.timedelta(days=1)
        stamp=now.isoformat()
        d["previous_readiness"]=prior
        health=dict(checked_at=stamp,game_date_eastern=day,
                    status="NO_LOCKED_RECORDS_FOR_TARGET_DATE",capture_missing=True,
                    ai_forecast_accuracy_status="NO_VERIFIED_AI_FORECAST_ACTUALS")
        for key in ("prizepicks_saved","prizepicks_settled","prizepicks_void",
                    "prizepicks_pending","prizepicks_overdue","paper_saved","paper_pending",
                    "paper_overdue","ai_forecasts_recorded","ai_forecasts_graded",
                    "ai_forecasts_ungraded","ai_forecasts_verified_dnp_excluded",
                    "ai_forecasts_accounted_for"):
            health[key]=0
        zero=dict(frozen=0,graded=0,verified_exclusion=0,unresolved=0,overdue=0)
        d.update({
            "nightly_grade_health.json":health,
            "production_grading_reconciliation.json":dict(
                checked_at=stamp,game_date_eastern=day,status="READY",blockers={},
                uses_real_verified_final_sources_only=True,no_fabricated_dnp_or_final=True,
                ai_only=zero.copy(),standard_line=dict(zero,push=0),
                unresolved_ai_only=[],unresolved_standard=[],published_report_reconciliation={}),
            "official_nba_game_ids.json":dict(version=1,games=[]),
            "verified_official_nba_fixtures.json":{},
            "automatic_line_coverage.json":dict(generated_at=stamp,
                schema="AUTOMATIC_STANDARD_LINE_COVERAGE_V1",input_errors=[],games=[]),
            "comparison_archive":dict(schema="NBA_PROSPECTIVE_EXACT_LINE_COMPARISONS_V1",records=[]),
            "nba_odds_github_board.json":{},
        })
        actual=check(now,d)
        grades=actual["components"]["nightly_grades"]
        self.assertEqual(grades["state"],"READY",grades)
        self.assertTrue(grades["shared_evidence"]["verified_no_game_day"])
        self.assertEqual(grades["shared_evidence"]["graded"],0)
        self.assertEqual(actual["verified_no_game_dates"],{day:receipt})
        # Later checks on the same date inherit the genuine earlier receipt.
        d["previous_readiness"]=actual
        self.assertEqual(check(now,d)["components"]["nightly_grades"]["state"],"READY")
        for path,key,value in (
                ("previous_readiness","verified_no_game_dates",{}),
                ("nightly_grade_health.json","ai_forecasts_ungraded",1),
                ("nightly_grade_health.json","game_date_eastern",tomorrow),
                ("production_grading_reconciliation.json","ai_only",dict(zero,frozen=1)),
                ("automatic_line_coverage.json","games",[dict(sport="NBA",date_eastern=day)]),
                ("official_nba_game_ids.json","games",[dict(date=day)]),
                ("verified_official_nba_fixtures.json","official_expected_daily_counts",{day:1}),
                ("nba_season_schedule_2026_27.json","daily_counts",{day:1}),
                ("comparison_archive","schema","unverified")):
            bad=copy.deepcopy(d)
            bad[path][key]=value
            with self.subTest(path=path,key=key):
                got=check(now,bad)["components"]["nightly_grades"]
                self.assertEqual(got["state"],"DEGRADED",got)

    def test_empty_source_is_not_proof_absent_or_contradictory_calendar(self):
        import copy
        base,day=self.fixture()
        scenarios=[
            (["nba_schedule.json","coverage_complete"],False),
            (["nba_schedule.json","dates_eastern"],[]),
            (["nba_schedule.json","generated_at"],"2026-11-08T10:00:00Z"),
            (["nba_schedule_horizon_audit.json","checked_at"],"2026-11-08T10:00:00Z"),
            (["nba_schedule_horizon_audit.json","status"],"BLOCKED"),
            (["nba_schedule_horizon_audit.json","next_14_days",0,"known_games"],1),
            (["nba_schedule_horizon_audit.json","next_two_days_reconciliation",day,"missing"],["missing"]),
            (["nba_schedule_horizon_audit.json","next_two_days_reconciliation",day,"daily_games"],1),
            (["nba_season_schedule_2026_27.json"],{}),
            (["nba_season_schedule_2026_27.json","games",0,"date_eastern"],day),
            (["nba_season_schedule_2026_27.json","games",0,"id"],"400000001"),
            (["nba_season_schedule_2026_27.json","total_games"],899)]
        for keys,value in scenarios:
            d=copy.deepcopy(base);target=d
            for key in keys[:-1]:target=target[key]
            target[keys[-1]]=value
            result=check(NOW,d)["components"]["schedule"]
            self.assertEqual(result["state"],"BLOCKED",keys)
            self.assertIn("NO_TODAY_GAMES_IN_SCHEDULE",result["reasons"],keys)
            self.assertIs(result["verified_no_game_day"],False)

if __name__=="__main__":
    unittest.main()
