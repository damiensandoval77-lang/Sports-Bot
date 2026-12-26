import copy
import datetime as dt
import unittest
from unittest.mock import patch

from iphone_bot.current_standard_source_health import check
from iphone_bot.production_readiness import check as readiness, deferred_standard_comparisons
from iphone_bot.pipeline_heartbeat import evaluate as heartbeat
from iphone_bot.tests.test_automatic_line_coverage import fixtures, NOW, TIP
from iphone_bot.tests.test_production_readiness import fixtures as readiness_fixtures, NOW as READY_NOW


def source_fixture():
    data = fixtures()
    board, schedule = data[1], data[0]
    board["handoff_observation"] = {"mode": "github-shared-nba-v1", "last_observed_at": NOW.isoformat()}
    board["credit_upper_bounds"] = {"monthly_cap": 450, "daily_cap": 12}
    report = {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1", "generated_at": NOW.isoformat(),
              "input_errors": [], "games": [{"sport": "NBA", "game_id": "401910098",
              "start": TIP.isoformat(), "away": "Boston Celtics", "home": "Brooklyn Nets",
              "originally_saved_pretip_quotes": 1}]}
    return board, schedule, report


class CurrentStandardSourceTests(unittest.TestCase):
    def test_history_requires_original_quote_season_log_and_independent_final(self):
        from iphone_bot.nba_standard_quote_archive import freeze
        board,schedule,receipt=source_fixture()
        game=schedule["games"][0]
        game.update(game_state="pre",away_abbreviation="BOS",home_abbreviation="BKN")
        q=board["quotes"][0]
        row=dict(player=q["player"],player_id="111",team="BOS",games=1,
                 latest_game="2026-12-12",log=[["2026-12-12","SAS",4,3,2,9,18]])
        final=dict(player=row["player"],team="BOS",opponent="SAS",date=row["latest_game"],
                   source="NBA_CDN_FINAL",source_game_id="0022600123",nba_person_id="111",
                   final_confirmed=True,PTS=4,REB=3,AST=2,PRA=9,MIN=18)
        other=dict(player="Other",player_id="222",start=q["event_start"])
        inputs={"current_form.json":dict(players=[row],season="2026-27",updated_at=NOW.isoformat(),
                 source_version="2026-12-14",player_count=1,failed_game_count=0,
                 log_fields=["date","opponent","PTS","REB","AST","PRA","MIN"]),
                "verified_final_player_cache.json":dict(rows=[final]),
                "nba/standard-quotes/2026-12-14.json":freeze([q],"2026-12-14",NOW),
                "verified_nba_roster_departures.json":dict(status="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED",roster_departures=[]),
                "ai_projection_fallback.json":dict(status="PREGAME_PROJECTIONS_NO_LINES",predictions=[other]),
                "ai_no_line_pregame_archive.json":dict(status="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                                                      predictions=[other],prediction_versions=[])}
        def evaluate(data):
            return check(board,schedule,receipt,NOW,inputs=data)
        accepted=evaluate(inputs)
        self.assertEqual(accepted["verified_history_exclusions"],1)
        self.assertEqual(accepted["frozen_research_comparisons"],0)
        self.assertEqual(accepted["source_quotes"],1)
        self.assertEqual(accepted["unresolved_quotes"],0)
        for mutate in (
            lambda d:d["current_form.json"]["players"][0].update(games=5),
            lambda d:d["current_form.json"]["players"][0].update(team="SAS"),
            lambda d:d["current_form.json"].update(players=[row,row],player_count=2),
            lambda d:d["current_form.json"].update(failed_game_count=1),
            lambda d:d["nba/standard-quotes/2026-12-14.json"]["records"].clear(),
            lambda d:d["verified_final_player_cache.json"]["rows"][0].update(nba_person_id="333"),
            lambda d:d["verified_final_player_cache.json"]["rows"][0].update(final_confirmed=False),
            lambda d:d["verified_final_player_cache.json"]["rows"][0].update(PTS=5,PRA=10),
            lambda d:d["ai_no_line_pregame_archive.json"]["prediction_versions"].append(dict(other,player_id="111"))):
            bad=copy.deepcopy(inputs)
            mutate(bad)
            self.assertEqual(evaluate(bad)["unresolved_quotes"],1)
        # Current-team sample and lifetime season totals differ after a trade.
        traded=copy.deepcopy(inputs)
        player=traded["current_form.json"]["players"][0]
        player.update(games=6)
        player["log"][:0]=[["2026-12-0"+str(d),"LAL",3,2,1,6,12] for d in range(1,6)]
        proof=dict(player_id="111",player=q["player"],game_id=game["id"],team="BOS",
                   start=game["start"],same_team_dates=["2026-12-12"],form_at=NOW.isoformat(),
                   reason="INSUFFICIENT_SAME_TEAM_HISTORY")
        self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        traded["ai_projection_fallback.json"].update(generated_at=NOW.isoformat(),history_exclusions=[proof])
        self.assertEqual(evaluate(traded)["verified_history_exclusions"],1)
        # A later refresh with identical player evidence must not invalidate
        # the recorded as-of hold; a changed player or missing snapshot must.
        refreshed=copy.deepcopy(traded)
        old_time=(NOW-dt.timedelta(minutes=20)).isoformat()
        refreshed["ai_projection_fallback.json"]["history_exclusions"][0]["form_at"]=old_time
        refreshed["ai_projection_form_evidence.json"]=copy.deepcopy(refreshed["current_form.json"])
        refreshed["ai_projection_form_evidence.json"]["updated_at"]=old_time
        self.assertEqual(evaluate(refreshed)["verified_history_exclusions"],1)
        for mutate in (
            lambda d:d.pop("ai_projection_form_evidence.json"),
            lambda d:d["ai_projection_form_evidence.json"].update(updated_at=(NOW-dt.timedelta(minutes=21)).isoformat()),
            lambda d:d["current_form.json"]["players"][0].update(games=7),
            lambda d:d["current_form.json"]["players"][0].update(team="MIA"),
            lambda d:d["ai_projection_form_evidence.json"]["players"][0]["log"][0].__setitem__(2,99),
            lambda d:d["current_form.json"].update(source_version="2026-12-13"),
        ):
            bad=copy.deepcopy(refreshed)
            mutate(bad)
            self.assertEqual(evaluate(bad)["unresolved_quotes"],1)
        for change in (dict(team="MIA"),dict(game_id="401999999"),
                       dict(same_team_dates=["2026-12-10","2026-12-12"]),dict(reason="GAP_OVER_NINE_DAYS")):
            with patch.dict(proof,change):
                self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        # A re-entry gap needs official inactive evidence, a complete fresh
        # log and a source exclusion. Missing data cannot authorize a hold.
        player["log"].pop()
        player.update(games=5,latest_game="2026-12-05")
        proof.update(reason="GAP_OVER_NINE_DAYS",same_team_dates=[r[0] for r in player["log"]])
        finals=traded["verified_final_player_cache.json"]["rows"]
        finals.clear()
        self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        inactive=dict(final,dnp_final_verified=True,dnp_reason="Inactive")
        finals.append(inactive)
        self.assertEqual(evaluate(traded)["unresolved_quotes"],1)  # nine days is eligible
        player.update(latest_game="2026-12-04")
        player["log"]=[["2026-11-30","LAL",4,3,2,9,18]]+player["log"][:-1]
        proof.update(same_team_dates=[r[0] for r in player["log"]])
        self.assertEqual(evaluate(traded)["verified_history_exclusions"],1)
        older=dict(final,date="2026-12-01",opponent="LAL",source_game_id="0022600108")
        finals.append(older)
        result=evaluate(traded)["games"][0]["verified_abstentions"][0]
        self.assertEqual(result["earlier_stat_discrepancies"],["2026-12-01"])
        with patch.dict(older,opponent="DET"):
            self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        with patch.dict(older,date="2026-12-04"):
            self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        with patch.dict(inactive,final_confirmed=False):
            self.assertEqual(evaluate(traded)["unresolved_quotes"],1)
        # Legacy official rows without a person ID may be ignored only for
        # a long-gap hold backed by a separately ID-verified last appearance
        # and recent DNP. They are never counted as verified appearances.
        legacy_case=copy.deepcopy(traded)
        legacy_finals=legacy_case["verified_final_player_cache.json"]["rows"]
        latest=dict(final,date="2026-12-04",opponent="LAL",PTS=3,REB=2,AST=1,PRA=6,MIN=12,
                    source_game_id="0022600110")
        legacy=dict(final,date="2026-11-30",opponent="LAL",source_game_id="0022600100")
        legacy.pop("nba_person_id")
        legacy_finals.extend([latest,legacy])
        result=evaluate(legacy_case)["games"][0]["verified_abstentions"][0]
        self.assertEqual(result["older_unidentified_cache_dates_not_used"],["2026-11-30"])
        self.assertNotIn(legacy["source_game_id"],result["verified_game_ids"])
        for change in (dict(PTS=5,PRA=10),dict(nba_person_id="333"),dict(opponent="DET"),
                       dict(date="2026-12-04"),dict(final_confirmed=False)):
            with patch.dict(legacy,change):
                self.assertEqual(evaluate(legacy_case)["unresolved_quotes"],1)
        legacy_finals.remove(latest)
        self.assertEqual(evaluate(legacy_case)["unresolved_quotes"],1)
        # A game with no frozen comparisons can never be excused in full.
        files=readiness_fixtures()
        files["nba_odds_github_board.json"]=board
        with patch("iphone_bot.production_readiness.check_shared_source",return_value=accepted):
            self.assertEqual(readiness(READY_NOW,files)["status"],"DEGRADED")


    def test_verified_recent_trade_proves_new_team_history_shortage(self):
        from iphone_bot.nba_model_eligibility import _new_team_history
        from iphone_bot.nba_standard_quote_archive import freeze
        board,schedule,receipt=source_fixture()
        game=schedule["games"][0]
        game.update(game_state="pre",away_abbreviation="BOS",home_abbreviation="BKN")
        q=board["quotes"][0]
        q.update(source="prizepicks_partner",event_id="pp:12345",provider_projection_id="123",
                 provider_player_id="456",provider_team="BOS",provider_opponent="BKN",
                 provider_updated_at=q["captured_at"],provider_start_time=q["event_start"],
                 odds_type="standard",allowed_wager_types="under_or_over",is_promo=False,duration="Full")
        player=dict(player=q["player"],player_id="111",team="LAC",latest_game="2026-12-11",
                    games=6,log=[["2026-12-11","SAS",4,3,2,9,18]])
        previous=dict(id="401910090",away_abbreviation="ATL",home_abbreviation="BOS",
                      date_eastern="2026-12-13",start="2026-12-13T23:00:00Z")
        target={**game,"date_eastern":"2026-12-14"}
        move=dict(status="OFFICIAL_TRADE_VERIFIED",player_id="111",player=q["player"],
                  departed_team="LAC",destination_team="BOS",effective_at="2026-12-12T15:00:00Z",
                  observed_at="2026-12-12T16:00:00Z",sources=[
                  "https://www.nba.com/celtics/news/fixture-trade",
                  "https://www.nba.com/clippers/news/fixture-trade",
                  "https://www.nba.com/player/111/source-player"])
        final=dict(player=q["player"],team="BOS",opponent="ATL",date="2026-12-13",
                   source="NBA_CDN_FINAL",source_game_id="0022600123",nba_person_id="111",
                   final_confirmed=True,dnp_final_verified=True,dnp_reason="Inactive")
        other=dict(player="Other",player_id="222",start=q["event_start"])
        inputs={"current_form.json":dict(players=[player],season="2026-27",updated_at=NOW.isoformat(),
                 source_version="2026-12-14",player_count=1,failed_game_count=0,
                 log_fields=["date","opponent","PTS","REB","AST","PRA","MIN"]),
                "verified_final_player_cache.json":dict(version=1,rows=[final]),
                "nba/standard-quotes/2026-12-14.json":freeze([q],"2026-12-14",NOW),
                "verified_nba_roster_departures.json":dict(status="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED",roster_departures=[move]),
                "ai_projection_fallback.json":dict(status="PREGAME_PROJECTIONS_NO_LINES",predictions=[other],generated_at=NOW.isoformat()),
                "ai_no_line_pregame_archive.json":dict(status="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                                                       predictions=[other],prediction_versions=[]),
                "nba_season_schedule_2026_27.json":dict(generated_at=NOW.isoformat(),games=[previous,target]),
                "official_nba_game_ids.json":dict(version=1,games=[dict(date="2026-12-13",away="ATL",home="BOS",game_id="0022600123")])}
        # Only the large season archive validation is mocked; date/pair/ID and
        # player-level official final validation run unchanged.
        with patch("iphone_bot.official_form_supplement.validate"):
            result=check(board,schedule,receipt,NOW,inputs=inputs)
            self.assertEqual(result["unresolved_quotes"],0)
            self.assertEqual(result["frozen_research_comparisons"],0)
            proof,=result["games"][0]["verified_abstentions"]
            self.assertEqual(proof["reason"],"VERIFIED_NEW_TEAM_INSUFFICIENT_HISTORY")
            self.assertEqual(proof["appearances"],0)
            self.assertEqual(proof["verified_dnp_game_ids"],["0022600123"])
            for mutate in (
                lambda d:d["verified_final_player_cache.json"]["rows"].clear(),
                lambda d:d["verified_final_player_cache.json"]["rows"][0].update(nba_person_id="999"),
                lambda d:d["verified_final_player_cache.json"]["rows"][0].update(team="LAC"),
                lambda d:d["verified_final_player_cache.json"]["rows"][0].update(final_confirmed=False),
                lambda d:d["official_nba_game_ids.json"]["games"].clear(),
                lambda d:d["verified_nba_roster_departures.json"]["roster_departures"][0].update(destination_team="MIA"),
                lambda d:d["verified_nba_roster_departures.json"]["roster_departures"][0].update(observed_at=NOW.isoformat()),
                lambda d:d["ai_no_line_pregame_archive.json"]["prediction_versions"].append(dict(other,player_id="111")),
                lambda d:d["nba/standard-quotes/2026-12-14.json"]["records"].clear(),
            ):
                bad=copy.deepcopy(inputs)
                mutate(bad)
                self.assertEqual(check(board,schedule,receipt,NOW,inputs=bad)["unresolved_quotes"],1)

    def test_operational_research_coverage_never_certifies_primary_picks(self):
        files = readiness_fixtures()
        files["nba_odds_github_board.json"] = {}
        result = {"errors":[],"missing_due_games":0,"waiting_games":0,
            "source_quotes":1,"frozen_research_comparisons":1,"games":[],
            "observed_at":READY_NOW.isoformat(),"status":"OBSERVED_STANDARD_QUOTES"}
        with patch("iphone_bot.production_readiness.check_shared_source", return_value=result):
            report=readiness(READY_NOW,files)
        self.assertEqual(report["status"],"READY")
        self.assertTrue(report["operationally_ready"])
        self.assertFalse(report["ready_for_trustworthy_picks"])
        self.assertEqual(report["primary_pick_certification"],"NOT_CERTIFIED_SHARED_RESEARCH")

    def test_shared_heartbeat_keeps_real_past_gaps_and_never_wakes_retired_feeds(self):
        board, schedule, receipt = source_fixture()
        receipt["games"].append({"sport":"NBA","started":True,"game_has_capture_proof":False,
            "game":"Missed Away @ Home","start":(NOW-dt.timedelta(days=1)).isoformat()})
        result = heartbeat(NOW, {"nba_odds_github_board.json":board,
            "nba_schedule.json":schedule,"automatic_line_coverage.json":receipt}, {"events":[]})
        stages = {row["stage"]:row for row in result["stages"]}
        self.assertEqual(stages["lines_publish"]["status"], "OK")
        self.assertIsNone(stages["lines_publish"]["recovery_workflow"])
        self.assertEqual(stages["historical_capture_integrity"]["status"], "FAIL")
        self.assertEqual(stages["picks_frozen"]["recovery_workflow"], "nba-current-exact-line-comparisons.yml")
        self.assertFalse(stages["picks_frozen"]["evidence"]["calibrated"])

    def test_real_line_coverage_does_not_invent_model_or_full_provider_coverage(self):
        result = check(*source_fixture(), NOW)
        self.assertEqual(result["status"], "OBSERVED_STANDARD_QUOTES")
        self.assertEqual(result["source_quotes"], 1)
        self.assertEqual(result["frozen_research_comparisons"], 0)
        self.assertFalse(result["provider_board_complete"])

    def test_waiting_and_due_failures_are_separate(self):
        board, schedule, report = source_fixture()
        board["quotes"] = []
        schedule["games"][0]["start"] = (NOW+dt.timedelta(hours=7)).isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["games"][0]["status"], "WAITING_FOR_CAPTURE_WINDOW")
        schedule["games"][0]["start"] = (NOW+dt.timedelta(hours=2)).isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["games"][0]["status"], "WAITING_FOR_PROVIDER_LINES")
        schedule["games"][0]["start"] = TIP.isoformat()
        self.assertEqual(check(board, schedule, report, NOW)["status"], "CAPTURE_GAPS")

    def test_current_quote_requires_separate_original_archive_receipt(self):
        board, schedule, report = source_fixture()
        report["games"][0]["originally_saved_pretip_quotes"] = 0
        result = check(board, schedule, report, NOW)
        self.assertEqual(result["games"][0]["status"], "ARCHIVE_PROOF_MISSING")
        self.assertEqual(result["status"], "CAPTURE_GAPS")

    def test_stale_clock_invalid_quote_and_bad_limits_stay_blocked(self):
        for kind in ("clock", "quote", "caps", "receipt"):
            with self.subTest(kind=kind):
                board, schedule, report = source_fixture()
                if kind == "clock": board["handoff_observation"]["last_observed_at"] = (NOW-dt.timedelta(hours=1)).isoformat()
                if kind == "quote": board["quotes"][0]["is_standard"] = False
                if kind == "caps": board["credit_upper_bounds"]["daily_cap"] = 100
                if kind == "receipt": report["input_errors"] = ["INVALID_CALENDAR"]
                self.assertEqual(check(board, schedule, report, NOW)["status"], "BLOCKED")

    def test_permanent_fourteen_policy_respects_effective_date_and_monthly_cap(self):
        from iphone_bot.current_standard_source_health import approved_credit_bounds
        now=dt.datetime(2026,12,26,22,tzinfo=dt.timezone.utc)
        caps={"day_utc":"2026-12-26","month_utc":"2026-12","monthly":449,
              "daily":14,"daily_cap":14,"monthly_cap":450}
        self.assertTrue(approved_credit_bounds({},caps,now))
        for patch in ({"day_utc":"2026-12-25"},{"day_utc":"2026-12-27"},
                      {"month_utc":"2027-01"},{"daily":15},{"monthly":451},
                      {"daily_cap":15},{"monthly_cap":500}):
            self.assertFalse(approved_credit_bounds({},dict(caps,**patch),now))

    def test_dated_owner_extension_is_accepted_only_with_exact_claim_evidence(self):
        from iphone_bot.current_standard_source_health import approved_credit_bounds
        now=dt.datetime(2026,12,14,22,tzinfo=dt.timezone.utc)
        caps={"day_utc":"2026-12-14","month_utc":"2026-12","daily":14,
              "monthly":120,"daily_cap":14,"monthly_cap":450}
        attempts=[{"budget_authorization":"owner-approved-2026-12-14-two-game-extension",
                   "claimed_at":"2026-12-14T21:48:50+00:00","canonical_id":g,
                   "requested_markets":["player_points"],"maximum_reserved":1,"credits":1}
                  for g in ("401910113","401910114")]
        board={"attempts":attempts}
        self.assertTrue(approved_credit_bounds(board,caps,now))
        # Historical approved receipt remains readable; the collector's
        # effective cap has separately reverted after midnight.
        self.assertTrue(approved_credit_bounds(board,caps,now+dt.timedelta(days=1)))
        self.assertFalse(approved_credit_bounds(board,caps,now-dt.timedelta(days=1)))
        for patch in ({"day_utc":"2026-12-15"},{"daily":15},{"monthly":451},
                      {"monthly_cap":451},{"daily_cap":15},{"daily_cap":12}):
            with self.subTest(patch=patch):
                self.assertFalse(approved_credit_bounds(board,{**caps,**patch},now))
        self.assertFalse(approved_credit_bounds({"attempts":attempts[:1]},caps,now))
        for patch in ({"canonical_id":"401910115"},{"requested_markets":["player_assists"]},
                      {"maximum_reserved":2},{"claimed_at":"2026-12-15T01:00:00Z"},
                      {"credits":2},{"budget_authorization":"unapproved"}):
            with self.subTest(patch=patch):
                bad=[{**attempts[0],**patch},attempts[1]]
                self.assertFalse(approved_credit_bounds({"attempts":bad},caps,now))
        self.assertFalse(approved_credit_bounds({"attempts":attempts+[attempts[0]]},caps,now))

    def test_recovery_exception_requires_exact_original_claim_and_recomputed_bound(self):
        from iphone_bot.tests.test_nba_odds_github_collector import SharedCollectorTests
        from iphone_bot.current_standard_source_health import approved_credit_bounds
        fixture=SharedCollectorTests()
        fixture.setUp()
        fixture.setup_recovery_extension()
        fixture.schedule["games"]=[]
        fixture.state["credit_upper_bounds"]={"day_utc":"2026-12-19","month_utc":"2026-12",
            "monthly":170,"daily":16,"monthly_cap":450,"daily_cap":12}
        fixture.run_once()
        board=fixture.state
        caps=board["credit_upper_bounds"]
        self.assertTrue(approved_credit_bounds(board,caps,fixture.now))
        self.assertFalse(approved_credit_bounds(board,{**caps,"daily":17},fixture.now))
        self.assertFalse(approved_credit_bounds(board,caps,fixture.now+dt.timedelta(days=1)))
        self.assertFalse(approved_credit_bounds({**board,"attempts":[]},caps,fixture.now))

    def test_readiness_recognizes_the_actual_authorized_receipt(self):
        board,schedule,receipt=source_fixture()
        now=dt.datetime(2026,12,14,22,tzinfo=dt.timezone.utc)
        board["handoff_observation"]["last_observed_at"]=now.isoformat()
        receipt["generated_at"]=now.isoformat()
        board["credit_upper_bounds"]={"day_utc":"2026-12-14","month_utc":"2026-12",
            "daily_cap":14,"monthly_cap":450,"daily":14,"monthly":120}
        board["attempts"]=[{"budget_authorization":"owner-approved-2026-12-14-two-game-extension",
             "claimed_at":"2026-12-14T21:48:50Z","canonical_id":g,
             "requested_markets":["player_points"],"maximum_reserved":1,"credits":1}
             for g in ("401910113","401910114")]
        self.assertNotIn("SHARED_COLLECTOR_LIMITS_UNVERIFIED",check(board,schedule,receipt,now)["errors"])
        board["attempts"]=[]
        self.assertIn("SHARED_COLLECTOR_LIMITS_UNVERIFIED",check(board,schedule,receipt,now)["errors"])

    def test_wrong_game_quote_is_rejected_and_historical_quotes_do_not_cover_today(self):
        board, schedule, report = source_fixture()
        board["quotes"][0]["matchup"] = "Boston Celtics @ Chicago Bulls"
        self.assertEqual(check(board, schedule, report, NOW)["status"], "BLOCKED")
        board, schedule, report = source_fixture()
        board["quotes"][0]["canonical_game_id"] = "401910099"
        result = check(board, schedule, report, NOW)
        self.assertEqual(result["source_quotes"], 0)
        self.assertEqual(result["status"], "CAPTURE_GAPS")

    def test_invalid_board_has_stable_fail_closed_output(self):
        _, schedule, report = source_fixture()
        result = check({}, schedule, report, NOW)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["source_quotes"], 0)

    def test_readiness_uses_current_source_and_records_expected_wait_without_certifying_picks(self):
        files = readiness_fixtures()
        game = files["nba_schedule.json"]["games"][0]
        game.update(id="401910098", away="Away", home="Home",
                    start=(READY_NOW+dt.timedelta(hours=7)).isoformat())
        for prediction in files["ai_projection_fallback.json"]["predictions"]:
            prediction["start"]=game["start"]
        files["nba_odds_github_board.json"] = {"schema": 1, "source": "the_odds_api", "quotes": [],
            "handoff_observation": {"mode": "github-shared-nba-v1", "last_observed_at": READY_NOW.isoformat()},
            "credit_upper_bounds": {"monthly_cap": 450, "daily_cap": 12}}
        files["automatic_line_coverage.json"] = {"schema": "AUTOMATIC_STANDARD_LINE_COVERAGE_V1",
            "generated_at": READY_NOW.isoformat(), "input_errors": [], "games": []}
        files["prizepicks_site.json"] = {"generated_at": "2026-10-01T00:00:00Z"}
        result = readiness(READY_NOW, files)
        self.assertEqual(result["components"]["prizepicks_lines"]["state"], "WAITING")
        self.assertEqual(result["status"], "WAITING_FOR_CAPTURE")
        self.assertFalse(result["ready_for_trustworthy_picks"])
        self.assertEqual(result["legacy_source_diagnostics"]["prizepicks_lines"]["state"], "DEGRADED")
        files["nba_odds_github_board.json"] = {}
        self.assertEqual(readiness(READY_NOW, files)["status"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()

class DeferredComparisonWindowTests(unittest.TestCase):
    def test_early_unmatched_quotes_wait_without_disappearing(self):
        now = dt.datetime.fromisoformat("2026-12-21T05:58:30+00:00")
        row = {"unresolved_quotes": 2, "status": "WAITING_FOR_CAPTURE_WINDOW",
               "capture_window_open": False, "capture_due": False,
               "capture_window_opens_at": "2026-12-21T18:30:00+00:00"}
        self.assertEqual(deferred_standard_comparisons([row], 2, now), 2)
        self.assertEqual(deferred_standard_comparisons([row], 3, now), 0)
        self.assertEqual(deferred_standard_comparisons([row], 2,
            dt.datetime.fromisoformat(row["capture_window_opens_at"])), 0)

    def test_ambiguous_or_missed_window_never_defers_unmatched_rows(self):
        now = dt.datetime.fromisoformat("2026-12-21T05:58:30+00:00")
        valid = {"unresolved_quotes": 2, "status": "WAITING_FOR_CAPTURE_WINDOW",
                 "capture_window_open": False, "capture_due": False,
                 "capture_window_opens_at": "2026-12-21T18:30:00+00:00"}
        due = {**valid, "status": "MISSING_DUE_CAPTURE", "capture_due": True}
        self.assertEqual(deferred_standard_comparisons([valid, due], 4, now), 2)
        self.assertEqual(deferred_standard_comparisons([{**valid, "capture_window_open": None}], 2, now), 0)
