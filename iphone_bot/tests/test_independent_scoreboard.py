import datetime as dt
import unittest
from iphone_bot.refresh_independent_scoreboard import snapshot, nba_live_scoreboard, NBA_LIVE_URLS, started_games_missing_scores, observation_day

UTC=dt.timezone.utc
NOW=dt.datetime(2026,11,9,12,tzinfo=UTC)
DAY=dt.date(2026,11,9)

def event(id="123"):
    return {"id":id,"date":"2026-11-09T23:00:00Z",
            "competitions":[{"competitors":[
                {"homeAway":"home","team":{"displayName":"Home","abbreviation":"HOM"},"score":"0"},
                {"homeAway":"away","team":{"displayName":"Away","abbreviation":"AWY"},"score":"0"}]}],
            "status":{"type":{"state":"pre"}}}

class IndependentScoreboardTests(unittest.TestCase):
    def test_fetches_schedule_and_labels_not_odds(self):
        r=snapshot([DAY],reader=lambda _: [event()],now=NOW)
        self.assertEqual(r["total_games"],1)
        self.assertEqual(r["status"],"OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES")
        self.assertFalse(r["is_sportsbook_feed"])
        self.assertFalse(r["is_prizepicks_feed"])

    def test_no_games_is_valid_when_provider_responds(self):
        r=snapshot([DAY],reader=lambda _: [],now=NOW)
        self.assertEqual(r["total_games"],0)
        self.assertIsNone(r["error"])

    def test_failure_keeps_old_capture_time(self):
        prior={"generated_at":"2026-11-09T10:00:00+00:00","games":[{"id":"old"}],"total_games":1}
        def fail(_): raise OSError("network unavailable")
        r=snapshot([DAY],reader=fail,now=NOW,previous=prior)
        self.assertEqual(r["status"],"STALE_UPSTREAM_ERROR")
        self.assertEqual(r["generated_at"],prior["generated_at"])
        self.assertEqual(r["games"],prior["games"])

    def test_failure_without_history_never_marks_fresh(self):
        def fail(_): raise TimeoutError("timeout")
        r=snapshot([DAY],reader=fail,now=NOW)
        self.assertEqual(r["status"],"UNAVAILABLE_UPSTREAM_ERROR")
        self.assertIsNone(r["generated_at"])

    def test_duplicate_dates_fail_closed(self):
        r=snapshot([DAY,DAY],reader=lambda _: [event()],now=NOW)
        self.assertEqual(r["status"],"UNAVAILABLE_UPSTREAM_ERROR")


    def test_empty_provider_response_rejected_if_schedule_has_games(self):
        baseline={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat()}]}
        r=snapshot([DAY],reader=lambda _: [],now=NOW,schedule=baseline)
        self.assertEqual(r["status"],"UNAVAILABLE_UPSTREAM_ERROR")
        self.assertIsNone(r["generated_at"])

    def test_provider_missing_one_matchup_retains_previous(self):
        baseline={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat()},
                           {"game":"Other @ Other Home","date_eastern":DAY.isoformat()}]}
        prior={"generated_at":"2026-11-09T10:00:00+00:00",
               "games":[{"id":"saved"}],"total_games":1}
        r=snapshot([DAY],reader=lambda _: [event()],now=NOW,
                   previous=prior,schedule=baseline)
        self.assertEqual(r["status"],"STALE_UPSTREAM_ERROR")
        self.assertEqual(r["generated_at"],prior["generated_at"])

    def test_espn_http_200_missing_official_game_uses_full_fallback(self):
        baseline={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat()},
                           {"game":"Washington Wizards @ Detroit Pistons","date_eastern":DAY.isoformat()}]}
        def fallback(_):
            return {"events":[{"id":"123","game":"Away @ Home",
                    "date_eastern":DAY.isoformat(),"start":"2026-11-09T23:00:00Z"},
                    {"id":"0022600205","game":"Washington Wizards @ Detroit Pistons",
                    "date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z"}],
                    "source":"Previously verified NBA schedule cache (NOT live scores)"}
        r=snapshot([DAY],reader=lambda _: [event()],now=NOW,
                   schedule=baseline,fallback=fallback)
        self.assertEqual(r["total_games"],2)
        self.assertEqual(r["status"],"NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE")
        self.assertFalse(r["is_live_score_source"])

    def test_complete_provider_matches_known_slate(self):
        baseline={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat()}]}
        r=snapshot([DAY],reader=lambda _: [event()],now=NOW,schedule=baseline)
        self.assertEqual(r["total_games"],1)
        self.assertEqual(r["status"],"OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES")

    def test_incomplete_schedule_not_used_as_coverage_assertion(self):
        baseline={"coverage_complete":False,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Other @ Other Home","date_eastern":DAY.isoformat()}]}
        r=snapshot([DAY],reader=lambda _: [event()],now=NOW,schedule=baseline)
        self.assertEqual(r["status"],"OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES")


    def test_espn_http_failure_uses_independent_nba_schedule(self):
        def blocked(_): raise OSError("ESPN unavailable")
        def backup(_):
            return {"events":[{"id":"nba-1","game":"Away @ Home",
                     "date_eastern":DAY.isoformat(),"game_state":"pre",
                     "start":"2026-11-09T23:00:00+00:00"}],
                    "source":"NBA public CDN season schedule","rejected":0}
        r=snapshot([DAY],reader=blocked,fallback=backup,now=NOW)
        self.assertEqual(r["status"],"NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE")
        self.assertFalse(r["is_live_score_source"])
        self.assertEqual(r["total_games"],1)

    def test_both_sources_fail_produces_explicit_unavailable_status(self):
        def blocked(_): raise OSError("ESPN unavailable")
        def failed(_): raise RuntimeError("NBA CDN unavailable")
        r=snapshot([DAY],reader=blocked,fallback=failed,now=NOW)
        self.assertEqual(r["status"],"UNAVAILABLE_UPSTREAM_ERROR")
        self.assertIsNone(r["generated_at"])


    def test_nba_live_cdn_scoreboard_parses_real_score_pair(self):
        def response(_):
            return {"scoreboard":{"games":[
                {"gameId":"0022600001","gameDateTimeUTC":"2026-11-09T23:00:00Z",
                 "gameStatus":2,"period":2,
                 "awayTeam":{"teamCity":"Away","teamName":"Team","teamTricode":"AWY","score":53},
                 "homeTeam":{"teamCity":"Home","teamName":"Team","teamTricode":"HOM","score":58}}
            ]}}
        result=nba_live_scoreboard([DAY],requester=response)
        self.assertEqual(result["events"][0]["away_score"],53)
        self.assertEqual(result["events"][0]["home_score"],58)
        self.assertEqual(result["events"][0]["game_state"],"in")

    def test_stale_espn_schedule_after_tipoff_tries_real_live_fallback(self):
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat(),
                            "start":"2026-11-10T00:00:00Z"}]}
        calls=[]
        def fallback(_):
            calls.append(True)
            return {"events":[{"id":"nba-verified","game":"Away @ Home",
                "date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z",
                "game_state":"in","home_score":43,"away_score":41}],
                "source":"NBA official liveData scoreboard via NBA CDN"}
        r=snapshot([DAY],reader=lambda _: [event()],schedule=schedule,now=now,fallback=fallback)
        self.assertEqual(len(calls),1)
        self.assertEqual(r["status"],"OBSERVED_NBA_LIVE_SCOREBOARD")
        self.assertEqual(r["games"][0]["home_score"],43)

    def test_stale_espn_and_stale_live_fallback_fail_closed(self):
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat(),
                            "start":"2026-11-10T00:00:00Z"}]}
        def stale(_):
            return {"events":[{"id":"nba-verified","game":"Away @ Home",
                "date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z",
                "game_state":"pre","home_score":None,"away_score":None}],
                "source":"NBA official liveData scoreboard via NBA CDN"}
        r=snapshot([DAY],reader=lambda _: [event()],schedule=schedule,now=now,
                   fallback=stale,previous={"generated_at":"2026-11-09T17:00:00Z",
                      "games":[{"id":"old"}]})
        self.assertEqual(r["status"],"STALE_UPSTREAM_ERROR")
        self.assertEqual(r["generated_at"],"2026-11-09T17:00:00Z")

    def test_post_tip_grace_does_not_require_immediate_live_scores(self):
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat(),
                            "start":"2026-11-10T00:00:00Z"}]}
        rows=[{"game":"Away @ Home","date_eastern":DAY.isoformat(),
               "game_state":"pre","home_score":None,"away_score":None}]
        now=dt.datetime(2026,11,10,0,5,tzinfo=UTC)
        self.assertFalse(started_games_missing_scores(rows,schedule,[DAY],now))
        self.assertTrue(started_games_missing_scores(
            rows,schedule,[DAY],now+dt.timedelta(minutes=10)))

    def test_cdn_fallback_after_s3_http_error(self):
        visited=[]
        def response(url):
            visited.append(url)
            if url==NBA_LIVE_URLS[0]:raise OSError("403")
            return {"scoreboard":{"games":[]}}
        r=nba_live_scoreboard([DAY],requester=response)
        self.assertEqual(visited,list(NBA_LIVE_URLS))
        self.assertIn("NBA CDN",r["source"])

    def test_healthy_s3_first_has_truthful_source_and_no_duplicate_request(self):
        seen=[]
        def response(url):
            seen.append(url)
            return {"scoreboard":{"games":[]}}
        result=nba_live_scoreboard([DAY],requester=response)
        self.assertEqual(seen,[NBA_LIVE_URLS[0]])
        self.assertIn("s3.amazonaws.com",seen[0])
        self.assertIn("mediaops S3",result["source"])

    def test_both_live_sources_fail_without_false_scores(self):
        def fail(_):raise OSError("blocked")
        with self.assertRaises(RuntimeError):
            nba_live_scoreboard([DAY],requester=fail)

    def test_http_success_with_rejected_rows_tries_second_live_source(self):
        visited=[]
        decisions=iter([False,True])
        def response(url):
            visited.append(url)
            return {"scoreboard":{"games":[]}}
        result=nba_live_scoreboard([DAY],requester=response,
                                  validate_rows=lambda rows:next(decisions))
        self.assertEqual(visited,list(NBA_LIVE_URLS))
        self.assertIn('NBA CDN',result['source'])

    def test_both_http_successes_with_stale_rows_fail_closed(self):
        with self.assertRaises(RuntimeError):
            nba_live_scoreboard([DAY],requester=lambda url:{'scoreboard':{'games':[]}},
                               validate_rows=lambda rows:False)


    def test_cached_dated_schedule_cannot_be_called_live(self):
        baseline={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],
                  "games":[{"game":"Away @ Home","date_eastern":DAY.isoformat()}]}
        def blocked(_):raise OSError("blocked")
        def cached(_):
            return {"events":[{"id":"123","game":"Away @ Home","date_eastern":DAY.isoformat(),
                    "start":"2026-11-09T23:00:00Z","game_state":"pre",
                    "away_score":None,"home_score":None}],
                    "source":"Previously verified NBA schedule cache (NOT live scores)"}
        r=snapshot([DAY],reader=blocked,fallback=cached,now=NOW,schedule=baseline)
        self.assertEqual(r["status"],"NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE")
        self.assertFalse(r["is_live_score_source"])
        self.assertEqual(r["total_games"],1)


class PartialCurrentScoreTests(unittest.TestCase):
    def test_current_official_fallback_partial_survives_with_truthful_source(self):
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        live={"id":"0022600231","game":"A @ B","date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z","game_state":"in","home_score":15,"away_score":12}
        delayed={"id":"0022600232","game":"C @ D","date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z","game_state":"pre","home_score":None,"away_score":None}
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],"games":[live,delayed]}
        def fail(_):raise OSError("ESPN blocked")
        result=snapshot([DAY],reader=fail,fallback=lambda _: {"events":[live,delayed],"source":"NBA official liveData scoreboard via mediaops S3"},schedule=schedule,now=now)
        self.assertEqual(result["status"],"OBSERVED_NBA_LIVE_SCOREBOARD")
        self.assertIn("mediaops S3",result["source"]);self.assertNotIn("ESPN",result["source"])
        self.assertEqual(result["error"],"PARTIAL_CURRENT_SCOREBOARD")
        self.assertFalse(result["coverage_complete"])
        self.assertEqual(result["games"][0]["home_score"],15)
        self.assertEqual(result["games"][1]["game_state"],"unknown")
        self.assertIsNone(result["games"][1]["home_score"])

    def test_schedule_cache_scores_cannot_be_salvaged_as_current(self):
        def fail(_):raise OSError("blocked")
        cached={"id":"1","game":"A @ B","date_eastern":DAY.isoformat(),"game_state":"in","home_score":15,"away_score":12}
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],"games":[{"game":"M @ N","date_eastern":DAY.isoformat()}]}
        previous={"generated_at":"2026-11-09T01:00:00Z","games":[cached]}
        result=snapshot([DAY],reader=fail,fallback=lambda _:{"events":[cached],"source":"Previously verified NBA schedule cache (NOT live scores)"},schedule=schedule,previous=previous,now=NOW)
        self.assertEqual(result["status"],"STALE_UPSTREAM_ERROR")
        self.assertEqual(result["generated_at"],previous["generated_at"])

    def test_official_mirrors_tried_before_returning_validated_partial(self):
        raw={"gameId":"0022600231","gameTimeUTC":"2026-11-09T23:00:00Z","gameStatus":2,"period":1,
             "homeTeam":{"teamName":"Home","teamCity":"B","teamTricode":"B","score":15},
             "awayTeam":{"teamName":"Away","teamCity":"A","teamTricode":"A","score":12}}
        seen=[]
        def request(url):seen.append(url);return {"scoreboard":{"games":[raw]}}
        result=nba_live_scoreboard([DAY],requester=request,validate_rows=lambda _:False,allow_partial=True)
        self.assertEqual(seen,list(NBA_LIVE_URLS))
        self.assertEqual(result["events"][0]["home_score"],15)
        self.assertIn("mediaops S3",result["source"])
        second={**raw,"gameId":"0022600232","homeTeam":{**raw["homeTeam"],"teamName":"Other"}}
        richer=nba_live_scoreboard([DAY],requester=lambda url:{"scoreboard":{"games":[raw] if url==NBA_LIVE_URLS[0] else [raw,second]}},validate_rows=lambda _:False,allow_partial=True)
        self.assertEqual(len(richer["events"]),2)
        self.assertIn("NBA CDN",richer["source"])
        with self.assertRaises(RuntimeError):
            nba_live_scoreboard([DAY],requester=lambda _:{"scoreboard":{"games":[]}},validate_rows=lambda _:False,allow_partial=True)

    def test_richer_primary_partial_wins_and_is_classified_as_observed(self):
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        first=event("one"); second=event("two")
        for e in (first,second):
            e["status"]["type"]["state"]="in"
            e["competitions"][0]["competitors"][0]["score"]="20"
            e["competitions"][0]["competitors"][1]["score"]="18"
        second["competitions"][0]["competitors"][0]["team"]["displayName"]="Other Home"
        missing={"game":"Missing @ Matchup","date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z"}
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],"games":[missing]}
        live={"id":"official","game":"A @ B","date_eastern":DAY.isoformat(),"game_state":"in","home_score":12,"away_score":11}
        r=snapshot([DAY],reader=lambda _:[first,second],fallback=lambda _:{"events":[live],"source":"NBA official liveData scoreboard via mediaops S3"},schedule=schedule,now=now)
        self.assertEqual(len(r["games"]),2)
        self.assertEqual(r["status"],"OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES")
        self.assertNotIn("NBA official",r["source"])
        self.assertEqual(r["error"],"PARTIAL_CURRENT_SCOREBOARD")

    def test_valid_peer_survives_failed_fallback_without_old_scores(self):
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        live=event("live")
        live["status"]["type"]["state"]="in"
        live["competitions"][0]["competitors"][0]["score"]="51"
        live["competitions"][0]["competitors"][1]["score"]="49"
        missing={"game":"Missing @ Matchup", "date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z"}
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],"games":[missing]}
        def fail(_):raise RuntimeError("upstream unavailable")
        old={"generated_at":"2026-11-09T20:00:00Z","games":[{**missing,"home_score":20,"away_score":21}]}
        out=snapshot([DAY],reader=lambda _: [live],fallback=fail,schedule=schedule,now=now,previous=old)
        self.assertEqual(out["error"],"PARTIAL_CURRENT_SCOREBOARD")
        self.assertEqual(out["generated_at"],now.isoformat())
        self.assertEqual(out["games"][0]["home_score"],51)
        self.assertEqual(len(out["games"]),1)
        self.assertNotIn(missing,out["games"])

    def test_partial_delayed_pregame_is_unknown_and_scoreless(self):
        from iphone_bot.refresh_independent_scoreboard import salvage_current_scores
        now=dt.datetime(2026,11,10,0,30,tzinfo=UTC)
        delayed={"id":"d","game":"D @ E","date_eastern":DAY.isoformat(),"start":"2026-11-10T00:00:00Z","game_state":"pre","home_score":0,"away_score":0}
        live={"id":"a","game":"A @ B","date_eastern":DAY.isoformat(),"game_state":"in","home_score":12,"away_score":14}
        schedule={"coverage_complete":True,"dates_eastern":[DAY.isoformat()],"games":[delayed]}
        out=salvage_current_scores({"games":[live,delayed]},[DAY],schedule,now)
        self.assertEqual(out["games"][1]["game_state"],"unknown")
        self.assertIsNone(out["games"][1]["home_score"])
        self.assertEqual(out["games"][0]["home_score"],12)

    def test_no_valid_current_score_does_not_restamp_prior(self):
        from iphone_bot.refresh_independent_scoreboard import salvage_current_scores
        for rows in ([{"id":"a","date_eastern":DAY.isoformat(),"game":"A @ B","game_state":"pre"}], [None]):
            self.assertIsNone(salvage_current_scores({"games":rows},[DAY],{},NOW))

    def test_duplicate_fixture_rejected(self):
        from iphone_bot.refresh_independent_scoreboard import salvage_current_scores
        row={"id":"a","date_eastern":DAY.isoformat(),"game":"A @ B","game_state":"in","home_score":2,"away_score":2}
        self.assertIsNone(salvage_current_scores({"games":[row,{**row,"id":"b"}]},[DAY],{},NOW))


class LiveDayRolloverTests(unittest.TestCase):
    def test_keeps_active_indiana_clippers_on_the_verified_prior_slate(self):
        # Original score/status from the 23:52 receipt; matchup ID remains exact.
        now = dt.datetime.fromisoformat("2026-12-21T05:04:20+00:00")
        observed = "2026-12-21T04:52:22+00:00"
        row = {"game": "Indiana Pacers @ LA Clippers", "id": "0022600409",
               "start": "2026-12-21T03:00:00+00:00", "date_eastern": "2026-12-20",
               "away_score": 105, "home_score": 98, "game_state": "in"}
        scoreboard = {"status": "OBSERVED_NBA_LIVE_SCOREBOARD",
                      "generated_at": observed, "games": [row]}
        self.assertEqual(observation_day(scoreboard, now), dt.date(2026, 12, 20))
        box = {k:v for k,v in row.items() if k not in ("game_state", "start")}
        box.update(state="in", game_start=row["start"], observed_at=observed)
        player = {"status": "OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES",
                  "captured_at": observed, "games": [box]}
        self.assertEqual(observation_day(player, now), dt.date(2026, 12, 20))

    def test_does_not_hold_new_day_for_final_stale_or_unverified_rows(self):
        today = dt.date(2026, 12, 21)
        now = dt.datetime.fromisoformat("2026-12-21T05:04:20+00:00")
        row = {"game": "Indiana Pacers @ LA Clippers", "id": "0022600409",
               "start": "2026-12-21T03:00:00+00:00", "away_score": 105, "home_score": 98}
        verified = {"status": "OBSERVED_NBA_LIVE_SCOREBOARD",
                    "generated_at": "2026-12-21T04:52:22+00:00"}
        self.assertEqual(observation_day({**verified, "games":[{**row, "game_state":"post"}]}, now), today)
        self.assertEqual(observation_day({**verified, "games":[{**row, "game_state":"in",
            "observed_at":"2026-12-21T04:30:00+00:00"}]}, now), today)
        self.assertEqual(observation_day({**verified, "status":"NBA_CDN_SCHEDULE_FALLBACK_NOT_CONFIRMED_LIVE",
            "games":[{**row, "game_state":"in"}]}, now), today)


class SupplementalOfficialScoreTests(unittest.TestCase):
    def fixture(self):
        now=dt.datetime(2026,12,24,0,45,tzinfo=UTC)
        old="2026-12-24T00:42:07+00:00"
        seen="2026-12-24T00:44:25+00:00"
        start="2026-12-24T00:30:00+00:00"
        day="2026-12-23"
        cases=[("0022600427","San Antonio Spurs @ Brooklyn Nets",0,3),
               ("0022600428","Chicago Bulls @ Miami Heat",0,0),
               ("0022600430","Houston Rockets @ Philadelphia 76ers",0,2)]
        rows=[dict(id=gid,game=game,start=start,date_eastern=day,game_state="unknown",
                   away_score=None,home_score=None) for gid,game,a,h in cases]
        rows.append(dict(id="0022600426",game="Portland Trail Blazers @ Boston Celtics",
                         start=start,date_eastern=day,game_state="in",away_score=3,home_score=2))
        boxes=[dict(id=gid,game=game,game_start=start,state="in",away_score=a,home_score=h,
                    observed_at=seen,period=1,clock="PT10M49.00S",
                    source_url="https://cdn.nba.com/static/json/liveData/boxscore/boxscore_"+gid+".json")
               for gid,game,a,h in cases]
        boxes.append({**boxes[0], "id":"0022600426","game":rows[-1]["game"],"away_score":99,
                      "source_url":"https://cdn.nba.com/static/json/liveData/boxscore/boxscore_0022600426.json"})
        report=dict(status="OBSERVED_NBA_LIVE_SCOREBOARD",error="PARTIAL_CURRENT_SCOREBOARD",
                    generated_at=old,dates_eastern=[day],games=rows)
        tracker=dict(status="OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES",date_eastern=day,
                     captured_at=seen,games=boxes)
        return report,tracker,now

    def test_three_missing_peers_use_exact_official_scores_including_zero(self):
        from iphone_bot.refresh_independent_scoreboard import supplement_partial_scoreboard
        report,tracker,now=self.fixture()
        result=supplement_partial_scoreboard(report,tracker,now)
        self.assertEqual(result["supplemented_score_count"],3)
        self.assertEqual([(g["away_score"],g["home_score"]) for g in result["games"]],
                         [(0,3),(0,0),(0,2),(3,2)])
        self.assertEqual(result["generated_at"],report["generated_at"])
        self.assertEqual(result["error"],report["error"])
        self.assertEqual(result["games"][0]["observed_at"],tracker["captured_at"])
        self.assertIsNone(report["games"][0]["home_score"])

    def test_stale_future_older_and_invalid_receipts_do_not_become_scores(self):
        from iphone_bot.refresh_independent_scoreboard import supplement_partial_scoreboard
        from copy import deepcopy
        report,tracker,now=self.fixture()
        for field,value in (("observed_at","2026-12-24T00:42:00+00:00"),
                            ("observed_at","2026-12-24T00:45:01+00:00"),
                            ("game_start","2026-12-24T00:31:00+00:00"),
                            ("game","Wrong @ Teams"),("source_url","https://example.test/boxscore"),
                            ("clock","bad"),("away_score",False),("state","pre")):
            with self.subTest(field=field,value=value):
                bad=deepcopy(tracker);bad["games"][0][field]=value
                actual=supplement_partial_scoreboard(report,bad,now)
                self.assertIsNone(actual["games"][0]["home_score"])
                self.assertEqual(actual["supplemented_score_count"],2)
        bad=deepcopy(tracker);bad["games"].append(bad["games"][0])
        self.assertIsNone(supplement_partial_scoreboard(report,bad,now)["games"][0]["home_score"])
        self.assertIs(supplement_partial_scoreboard(report,tracker,now+dt.timedelta(minutes=6)),report)

    def test_readiness_uses_exact_receipts_but_reports_upstream_error(self):
        from iphone_bot.production_readiness import check
        from iphone_bot.tests.test_production_readiness import fixtures
        report,tracker,now=self.fixture()
        data=fixtures(now)
        data["nba_schedule.json"].update(games=report["games"],total_games=4)
        report["is_live_score_source"]=True
        data["nba_scoreboard_independent.json"]=report
        data["nba_player_tracking_independent.json"]=tracker
        result=check(now,data)["components"]["scoreboard"]
        self.assertEqual(result["state"],"READY")
        self.assertEqual(result["upstream_error"],"PARTIAL_CURRENT_SCOREBOARD")
        self.assertEqual(result["supplemental_official_scores"],3)
        tracker["games"].pop(0)
        result=check(now,data)["components"]["scoreboard"]
        self.assertEqual(result["state"],"BLOCKED")
        self.assertIn("IN_PROGRESS_GAME_MISSING_LIVE_SCORE",result["reasons"])


if __name__=="__main__":
    unittest.main()
