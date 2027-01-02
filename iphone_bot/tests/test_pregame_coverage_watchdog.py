import datetime as dt
import unittest
from iphone_bot.pregame_coverage_watchdog import check, collector_followup_needed

NOW=dt.datetime(2026,11,9,23,40,tzinfo=dt.timezone.utc)
START="2026-11-10T00:00:00+00:00"
GAME="Cleveland Cavaliers @ Charlotte Hornets"
SCHEDULE={"coverage_complete":True,
 "official_fixture_reconciliation":{"verified_daily_counts":{"2026-11-09":{"complete":True}}},
 "games":[{"id":"41","game":GAME,"date_eastern":"2026-11-09","start":START}]}
PRED={"game":GAME,"start":START,"player":"Test","player_id":"1","is_pregame_prediction":True,"line":None,"direction":None}
FORECAST={"predictions":[PRED]}
ARCHIVE={"predictions":[{**PRED,"captured_at":"2026-11-09T23:31:00+00:00"}]}
QUICK={"matched_by_game":{GAME:17},"partial_provider_board":True}

class CoverageWatchdogTests(unittest.TestCase):
    def test_research_coverage_does_not_hide_zero_official_locks_before_tip(self):
        readiness={"game_date_eastern":"2026-11-09",
                   "primary_pick_certification":"NOT_CERTIFIED_SHARED_RESEARCH"}
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK,readiness,
                {"status":"FROZEN_NEW_AI_ALL_MARKET","records":[]})
        self.assertEqual(r["status"],"COVERED")
        self.assertEqual(r["games_with_published_comparisons"],1)
        self.assertEqual(r["games_with_official_standard_locks"],0)
        self.assertEqual(r["games"][0]["official_standard_locks"],0)
        self.assertEqual(r["official_lock_attention"],[])
        self.assertEqual(r["research_only_lock_observations"],[{"game":GAME,"start":START.replace("Z","+00:00"),
            "status":"NO_OFFICIAL_LOCKS_BEFORE_TIP","count":0,
            "primary_certification":"NOT_CERTIFIED_SHARED_RESEARCH"}])

    def test_verified_zero_raises_attention_without_current_research_only_mode(self):
        empty={"status":"FROZEN_NEW_AI_ALL_MARKET","records":[]}
        for day, mode in (("2026-11-09","LEGACY_PRIMARY_GATES_APPLY"),
                          ("2026-11-08","NOT_CERTIFIED_SHARED_RESEARCH")):
            with self.subTest(day=day, mode=mode):
                r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK,
                        {"game_date_eastern":day,"primary_pick_certification":mode},empty)
                self.assertEqual(r["official_lock_attention"][0]["count"],0)
                self.assertEqual(r["research_only_lock_observations"],[])

    def test_unverified_ledger_still_raises_attention_in_research_only_mode(self):
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK,
                {"game_date_eastern":"2026-11-09","primary_pick_certification":"NOT_CERTIFIED_SHARED_RESEARCH"})
        self.assertIsNone(r["official_lock_attention"][0]["count"])
        self.assertEqual(r["official_lock_attention"][0]["status"],"LOCK_LEDGER_UNVERIFIED")
        self.assertEqual(r["research_only_lock_observations"],[])

    def test_missing_ledger_is_unverified_not_an_empty_ledger(self):
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK)
        self.assertIsNone(r["games_with_official_standard_locks"])
        self.assertEqual(r["official_lock_attention"][0]["status"],"LOCK_LEDGER_UNVERIFIED")
        self.assertIsNone(r["official_lock_attention"][0]["count"])

    def test_only_exact_verified_pretip_locks_count(self):
        lock={"game":GAME,"start":START,"player_id":"1","team":"CLE","stat":"AST","line":4.5,
              "pickem_tier":"standard","standard_line_two_sided_verified":True,"research_only":True,
              "captured_at":"2026-11-09T23:35:00Z","market_updated":"2026-11-09T23:32:00Z"}
        rejected=[{**lock,"player_id":str(i+10),**change} for i,change in enumerate((
            {"captured_at":"2026-11-10T00:00:00Z"},{"captured_at":"2026-11-09T23:41:00Z"},
            {"pickem_tier":"goblin"},{"standard_line_two_sided_verified":False},
            {"start":"2026-11-10T00:01:00Z"},{"game":"Other Fixture"},
            {"market_updated":"2026-11-09T23:36:00Z"},{"line":None}))]
        ledger={"status":"FROZEN_NEW_AI_ALL_MARKET","records":[lock,lock,*rejected]}
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK,locked=ledger)
        self.assertEqual(r["games"][0]["official_standard_locks"],1)
        self.assertEqual(r["games"][0]["official_lock_status"],"PUBLISHED_STANDARD_LOCKS_PRESENT")
        self.assertEqual(r["official_lock_attention"],[])

    def test_no_repeated_imminent_warning_outside_capture_window(self):
        ledger={"status":"FROZEN_NEW_AI_ALL_MARKET","records":[]}
        for minutes,expected in ((-11,"WAITING_FOR_OFFICIAL_LOCK_WINDOW"),
                                 (20,"TIP_PASSED_WITHOUT_OFFICIAL_LOCKS")):
            r=check(NOW+dt.timedelta(minutes=minutes),SCHEDULE,FORECAST,ARCHIVE,QUICK,locked=ledger)
            self.assertEqual(r["games"][0]["official_lock_status"],expected)
            self.assertEqual(r["official_lock_attention"],[])

    def test_source_publications_trigger_coverage_check(self):
        from pathlib import Path
        workflow=Path(".github/workflows/pregame_coverage_watchdog.yml").read_text()
        self.assertIn("  push:",workflow)
        for input_file in (
            "docs/nba_schedule.json",
            "docs/ai_projection_fallback.json",
            "docs/ai_no_line_pregame_archive.json",
            "docs/ai_prizepicks_quick_join_health.json",
        ):
            self.assertIn(input_file,workflow)
        self.assertNotIn("'docs/pregame_coverage_watchdog.json'",workflow)

    def test_dispatched_collector_uses_workflow_path_not_dynamic_run_name(self):
        import re
        from pathlib import Path
        workflow = Path(".github/workflows/pregame_coverage_watchdog.yml").read_text()
        guard = workflow.split("  verify:", 1)[1].split("    runs-on:", 1)[0]
        # Run 53291221828: the dispatch label contains the cron timestamp.
        run = {"name": "NBA collector - cloudflare-cron:2027-01-02T11:30:00.000Z",
               "path": ".github/workflows/nba-odds-github-collector.yml"}
        match = re.search(r"workflow_run\.(name|path) == '([^']+)' &&\s*"
                          r"contains\(fromJSON\('\[\"schedule\",\"workflow_dispatch\"\]'", guard)
        self.assertIsNotNone(match)
        field, expected = match.groups()
        self.assertEqual(run[field], expected)
        self.assertNotEqual(dict(run, path=".github/workflows/unrelated.yml")[field], expected)

    def test_collector_followup_requires_trusted_main_completion(self):
        from pathlib import Path
        workflow=Path(".github/workflows/pregame_coverage_watchdog.yml").read_text()
        for guard in ("Shared NBA standard prop collector",
                      "workflow_run.conclusion == 'success'",
                      "workflow_run.head_repository.full_name == github.repository",
                      "workflow_run.head_branch == 'main'",
                      '["schedule","workflow_dispatch"]', "--collector-followup"):
            self.assertIn(guard,workflow)

    def test_late_goblin_publication_rechecks_an_already_checked_game(self):
        from iphone_bot.pregame_coverage_watchdog import goblin_watch, publisher_followup_needed
        from pathlib import Path
        checked = NOW - dt.timedelta(minutes=6)
        old = {"checked_at": checked.isoformat(), "games": SCHEDULE["games"],
               "goblin_coverage": goblin_watch(checked, SCHEDULE, {}, {})}
        self.assertFalse(collector_followup_needed(NOW, SCHEDULE, old))
        new = (NOW - dt.timedelta(minutes=2)).isoformat()
        offer = {"id": "saved", "game_id": "41", "start": START, "observed_at": new,
                 "status": "eligible", "frozen_at": new}
        board = {"generated_at": new, "coverage": {"NBA": {"checked_at": new}},
                 "candidates": [offer], "results": {"outcomes": [offer]}}
        self.assertTrue(publisher_followup_needed(NOW, old, board))
        after = goblin_watch(NOW, SCHEDULE, {}, board)
        self.assertEqual(after["sports"]["NBA"]["games"][0]["status"], "FROZEN_AND_CURRENT_LINES")
        self.assertFalse(publisher_followup_needed(NOW, dict(old, goblin_coverage=after), board))
        self.assertFalse(publisher_followup_needed(NOW, dict(old, checked_at=new), board))
        self.assertFalse(publisher_followup_needed(NOW+dt.timedelta(minutes=20), old,
                                                  dict(board, generated_at=START)))
        for stamp in (None, "bad", checked.isoformat(), (NOW+dt.timedelta(seconds=1)).isoformat()):
            self.assertFalse(publisher_followup_needed(NOW, old, {"generated_at": stamp}))
        workflow = Path(".github/workflows/pregame_coverage_watchdog.yml").read_text()
        self.assertIn("github.event.workflow_run.name == 'Learn from verified sports finals'", workflow)
        self.assertIn("--publisher-followup", workflow)
        self.assertIn("git diff --quiet -- docs/pregame_coverage_watchdog.json", workflow)

    def test_missing_imminent_receipt_triggers_one_followup(self):
        self.assertTrue(collector_followup_needed(NOW,SCHEDULE,{}))
        self.assertFalse(collector_followup_needed(NOW,SCHEDULE,{
            "checked_at":"2026-11-09T23:35:00Z", "games":[{"game":GAME,"start":START}]}))
        for stamp in ("2026-11-09T23:28:00Z","2026-11-09T23:41:00Z"):
            self.assertTrue(collector_followup_needed(NOW,SCHEDULE,{
                "checked_at":stamp,"games":[{"game":GAME,"start":START}]}))
        self.assertTrue(collector_followup_needed(NOW,SCHEDULE,{
            "checked_at":"2026-11-09T23:35:00Z","games":[{"game":"Different game","start":START}]}))

    def test_followup_skips_games_outside_final_half_hour(self):
        for minutes in (-11,20,90):
            self.assertFalse(collector_followup_needed(NOW+dt.timedelta(minutes=minutes),SCHEDULE,{}))

    def test_publisher_refreshes_overdue_snapshot_without_an_imminent_alert(self):
        from unittest.mock import patch
        from pathlib import Path
        from iphone_bot import pregame_coverage_watchdog as watch
        import json
        previous = {"date_eastern": "2026-11-09", "goblin_coverage": {},
                    "full_game_model_coverage": {}}

        def fixture(path):
            if path.name == "pregame_coverage_watchdog.json":
                return json.dumps(previous)
            return "{}"

        with patch.object(watch.sys, "argv", ["watchdog", "--publisher-followup"]), \
             patch.object(Path, "read_text", fixture), \
             patch.object(watch.dt, "datetime", wraps=dt.datetime) as clock, \
             patch.object(watch, "check", side_effect=RuntimeError("entered audit")) as audit:
            clock.now.return_value = NOW
            previous["checked_at"] = (NOW-dt.timedelta(minutes=29)).isoformat()
            watch.main()
            audit.assert_not_called()
            previous["checked_at"] = (NOW-dt.timedelta(minutes=30)).isoformat()
            with self.assertRaisesRegex(RuntimeError, "entered audit"):
                watch.main()
            audit.assert_called_once()
            previous["checked_at"] = NOW.isoformat()
            with patch.object(watch, "publisher_followup_needed", return_value=True):
                with self.assertRaisesRegex(RuntimeError, "entered audit"):
                    watch.main()
            self.assertEqual(audit.call_count, 2)

    def test_snapshot_refresh_is_due_even_without_imminent_games(self):
        from iphone_bot.pregame_coverage_watchdog import snapshot_refresh_needed
        fresh={"checked_at":NOW.isoformat(),"date_eastern":"2026-11-09",
               "goblin_coverage":{},"full_game_model_coverage":{}}
        self.assertFalse(snapshot_refresh_needed(NOW,fresh))
        self.assertFalse(snapshot_refresh_needed(NOW+dt.timedelta(minutes=29),fresh))
        self.assertTrue(snapshot_refresh_needed(NOW+dt.timedelta(minutes=30),fresh))
        self.assertTrue(snapshot_refresh_needed(NOW,{}))
        self.assertTrue(snapshot_refresh_needed(NOW,{**fresh,"date_eastern":"2026-11-08"}))
        self.assertTrue(snapshot_refresh_needed(NOW,{**fresh,"checked_at":(NOW+dt.timedelta(seconds=1)).isoformat()}))
        self.assertTrue(snapshot_refresh_needed(NOW,{**fresh,"goblin_coverage":None}))
        self.assertTrue(snapshot_refresh_needed(NOW,{**fresh,"full_game_model_coverage":None}))
        # Real overnight pattern: collector runs with no imminent NBA games,
        # but its prior full-game/Goblin report is many hours old.
        overnight=NOW+dt.timedelta(hours=6)
        self.assertFalse(collector_followup_needed(overnight,{},fresh))
        self.assertTrue(snapshot_refresh_needed(overnight,fresh))

    def test_all_eight_style_coverage_counts_are_explicit(self):
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,QUICK)
        self.assertEqual(r["status"],"COVERED")
        self.assertEqual(r["games_with_frozen_forecasts"],1)
        self.assertEqual(r["games_with_published_comparisons"],1)
        self.assertTrue(r["provider_board_partial"])

    def test_missing_immutable_capture_imminent_tipoff_is_critical(self):
        r=check(NOW,SCHEDULE,FORECAST,{},QUICK)
        self.assertEqual(r["status"],"AT_RISK")
        self.assertIn(GAME,r["critical_games"])
        self.assertIn("IMMINENT_TIPOFF_WITHOUT_FROZEN_AI",r["games"][0]["reasons"])

    def test_late_capture_cannot_count_as_pretip(self):
        archive={"predictions":[{**PRED,"captured_at":"2026-11-10T00:01:00Z"}]}
        self.assertEqual(check(NOW,SCHEDULE,FORECAST,archive,QUICK)["status"],"AT_RISK")

    def test_missing_compared_lines_watch_not_fabrication(self):
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,{"matched_by_game":{},"partial_provider_board":True})
        self.assertEqual(r["status"],"AT_RISK")
        self.assertEqual(r["games"][0]["published_prizepicks_matches"],0)
        self.assertIn("NO_PUBLISHED_PRIZEPICKS_AI_COMPARISON",r["games"][0]["reasons"])

    def test_saved_standard_receipt_distinguishes_capture_from_publication(self):
        proof={"checked_at":"2026-11-09T23:37:00Z", "active_standard_source":{"games":[
            {"game_id":"41","start":START,"frozen_research_comparisons":43,
             "original_pretip_archive_proof":True}]}}
        r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,{},proof)
        self.assertEqual(r["status"],"MONITORING")
        self.assertEqual(r["games"][0]["published_prizepicks_matches"],0)
        self.assertEqual(r["games"][0]["saved_standard_comparisons"],43)
        self.assertEqual(r["games"][0]["reasons"],["SAVED_STANDARD_COMPARISONS_PRESENT_PUBLICATION_NOT_VERIFIED"])
        self.assertEqual(check(NOW,SCHEDULE,FORECAST,{}, {}, proof)["status"],"AT_RISK")

    def test_stale_or_wrong_game_receipt_cannot_clear_alert(self):
        row={"game_id":"41","start":START,"frozen_research_comparisons":43,
             "original_pretip_archive_proof":True}
        fresh="2026-11-09T23:37:00Z"
        for stamp, candidate in [
            ("2026-11-09T23:00:00Z",row), ("2026-11-10T00:01:00Z",row),
            (fresh,{**row,"game_id":"99"}), (fresh,{**row,"start":"2026-11-10T00:01:00Z"}),
            (fresh,{**row,"original_pretip_archive_proof":False}),
            (fresh,{**row,"frozen_research_comparisons":True}),
        ]:
            with self.subTest(stamp=stamp,candidate=candidate):
                proof={"checked_at":stamp,"active_standard_source":{"games":[candidate]}}
                r=check(NOW,SCHEDULE,FORECAST,ARCHIVE,{},proof)
                self.assertEqual(r["status"],"AT_RISK")
                self.assertEqual(r["games"][0]["saved_standard_comparisons"],0)

    def test_hours_before_tipoff_missing_frozen_snapshot_is_watch(self):
        early=NOW-dt.timedelta(hours=2)
        r=check(early,SCHEDULE,FORECAST,{},QUICK)
        self.assertEqual(r["status"],"MONITORING")
        self.assertFalse(r["critical_games"])

    def test_started_forecast_only_is_not_complete_quote_coverage(self):
        # Regress IND-PHI: 92 frozen no-line forecasts but zero provider matches.
        later=NOW+dt.timedelta(hours=1)
        r=check(later,SCHEDULE,{},ARCHIVE,{"matched_by_game":{}})
        self.assertEqual(r["status"],"MONITORING")
        self.assertEqual(r["games"][0]["state"],"FORECAST_ONLY")
        self.assertEqual(r["games"][0]["published_prizepicks_matches"],0)
        self.assertEqual(r["games"][0]["reasons"],["POST_TIP_QUOTE_CAPTURE_NOT_ASSESSED"])
        self.assertEqual(r["critical_games"],[])

    def test_current_matches_cannot_prove_historical_quote_capture(self):
        r=check(NOW+dt.timedelta(hours=1),SCHEDULE,{},ARCHIVE,QUICK)
        self.assertEqual(r["games"][0]["state"],"FORECAST_ONLY")
        self.assertEqual(r["status"],"MONITORING")

    def test_exact_tipoff_does_not_promote_forecast_to_covered(self):
        tip=dt.datetime.fromisoformat(START)
        r=check(tip,SCHEDULE,FORECAST,ARCHIVE,QUICK)
        self.assertEqual(r["games"][0]["state"],"FORECAST_ONLY")

    def test_after_tipoff_missing_capture_is_critical(self):
        later=NOW+dt.timedelta(hours=1)
        r=check(later,SCHEDULE,FORECAST,{},QUICK)
        self.assertEqual(r["status"],"AT_RISK")
        self.assertIn("TIPOFF_WITHOUT_FROZEN_AI",r["games"][0]["reasons"])


    def test_goblin_coverage_separates_missed_freeze_and_started_grades(self):
        from iphone_bot.pregame_coverage_watchdog import goblin_watch
        def game(gid, start):
            return dict(game_id=gid, away="AA", home="BB", kickoff_utc=start)
        missed, decided, imminent = "2026-11-09T18:00:00Z", "2026-11-09T19:00:00Z", START
        schedule = {"games":[game("SEA", missed), game("CHI", decided), game("NEXT", imminent)]}
        good = dict(id="verified", game_id="CHI", start=decided,
                    frozen_at="2026-11-09T18:50:00Z", status="win")
        late = dict(id="late", game_id="SEA", start=missed,
                    frozen_at="2026-11-09T18:00:01Z", status="win")
        report = {"generated_at":NOW.isoformat(),
                  "coverage":{"NFL":{"checked_at":"2026-11-09T22:59:00Z","status":"stale"}},
                  "nfl_evaluation":{"outcomes":[good,late],"predictions":[]}}
        r = goblin_watch(NOW, {}, schedule, report)["sports"]["NFL"]
        self.assertEqual(r["games_with_frozen"],1)
        self.assertEqual(r["games_with_decisions"],1)
        self.assertEqual([x["status"] for x in r["games"]],
            ["MISSED_PREGAME_FREEZE","GRADED","NO_FROZEN_GOBLIN_BEFORE_START"])
        self.assertEqual([x["game_id"] for x in r["imminent_attention"]],["NEXT"])
        self.assertFalse(r["source_fresh"])
        r = goblin_watch(NOW, {}, schedule, {})["sports"]["NFL"]
        self.assertEqual(r["games"][0]["status"],"PREGAME_EVIDENCE_UNVERIFIED")
        self.assertIsNone(r["games"][0]["frozen"])
        # A report from before kickoff cannot prove the deadline was missed.
        report["generated_at"] = "2026-11-09T17:50:00Z"
        r = goblin_watch(NOW, {}, schedule, report)["sports"]["NFL"]
        self.assertEqual(r["games"][0]["status"],"PREGAME_EVIDENCE_UNVERIFIED")

    def test_goblin_partial_and_all_void_games_are_not_misreported(self):
        from iphone_bot.pregame_coverage_watchdog import goblin_watch
        start="2026-11-09T19:00:00Z"
        game={"game_id":"A","kickoff_utc":start,"away":"AA","home":"BB"}
        frozen=[dict(id=str(i),game_id="A",start=start,frozen_at="2026-11-09T18:50:00Z",status=state)
                for i,state in enumerate(("win","loss","void","push","pending"))]
        report={"generated_at":NOW.isoformat(),"nfl_evaluation":{"outcomes":frozen}}
        def row():
            return goblin_watch(NOW,{},{"games":[game]},report)["sports"]["NFL"]["games"][0]
        self.assertEqual(row()["status"],"PARTIALLY_GRADED")
        self.assertEqual((row()["frozen"],row()["settled"],row()["pending"],row()["voids"],row()["pushes"]),
                         (5,4,1,1,1))
        frozen[-1]["status"]="overdue"
        self.assertEqual(row()["status"],"GRADING_NEEDS_REVIEW")
        self.assertEqual(row()["unresolved"],1)
        frozen[-1]["status"]="void"
        self.assertEqual(row()["status"],"GRADED")
        self.assertEqual((row()["settled"],row()["pending"]),(5,0))
        for entry in frozen:entry["status"]="void"
        self.assertEqual(row()["status"],"SETTLED_NO_WIN_LOSS")
        self.assertEqual(row()["voids"],5)

    def test_frozen_goblin_and_current_market_are_independent(self):
        from iphone_bot.pregame_coverage_watchdog import goblin_watch
        row = dict(id="verified", game_id="41", start=START, frozen_at="2026-11-09T23:30:00Z",
                   observed_at="2026-11-09T23:29:00Z", status="pending")
        report = {"generated_at":NOW.isoformat(), "results":{"outcomes":[row]},
                  "coverage":{"NBA":{"checked_at":"2026-11-09T23:35:00Z","status":"observed"}},
                  "candidates":[{**row,"status":"eligible"}]}
        r = goblin_watch(NOW,SCHEDULE,{},report)["sports"]["NBA"]
        self.assertEqual(r["games"][0]["status"],"FROZEN_AND_CURRENT_LINES")
        self.assertFalse(r["imminent_attention"])
        report["candidates"][0]["observed_at"] = "2026-11-09T23:00:00Z"
        r = goblin_watch(NOW,SCHEDULE,{},report)["sports"]["NBA"]
        self.assertEqual(r["games"][0]["status"],"FROZEN_BUT_NO_CURRENT_LINES")
        self.assertEqual(r["games"][0]["frozen"],1)
        self.assertEqual(len(r["imminent_attention"]),1)
        report["generated_at"] = "2026-11-09T23:20:00Z"
        r = goblin_watch(NOW,SCHEDULE,{},report)["sports"]["NBA"]
        self.assertEqual(r["games"][0]["status"],"PREGAME_EVIDENCE_UNVERIFIED")


    def test_full_game_coverage_checks_each_model_and_only_prices_that_were_frozen(self):
        from iphone_bot.pregame_coverage_watchdog import full_game_model_watch
        now=dt.datetime(2026,11,10,6,30,tzinfo=dt.timezone.utc)
        kickoff="2026-11-10T00:00:00+00:00"
        schedule={"games":[{"game_id":"A","kickoff_utc":kickoff,"home":"TEN","away":"IND","status":"final"},
                           {"game_id":"B","kickoff_utc":"2026-11-10T06:45:00+00:00","home":"NYG","away":"BAL","status":"scheduled"}]}
        old=dict(sport="NFL",game_id="A",start=kickoff,home="TEN",away="IND",model="NFL_GAME_V1",
                 id="original",captured_at="2026-11-09T23:20:00Z",first_recorded_at="2026-11-09T23:25:00Z",
                 invalidated=False,status="settled",winner_grade={"outcome":"win"},markets={},grades={})
        current={**old,"model":"NFL_GAME_V2","id":"new","markets":{"spread":{},"total":{}},
                 "grades":{"spread":{"first":{"outcome":"loss"}}}}
        late={**current,"id":"post-start","first_recorded_at":"2026-11-10T00:02:00Z"}
        report={"evidence":{"schema":"DAMES_GAME_EVIDENCE_REPORT_V1","research_only":True,
                            "generated":now.isoformat(),"current":[],"results":[old,current,late]}}
        r=full_game_model_watch(now,{},schedule,report)
        self.assertEqual([(x["game_id"],x["model"],x["status"]) for x in r["by_sport"]["NFL"]],[
            ("A","NFL_GAME_V1","GRADED"),("A","NFL_GAME_V2","UNRESOLVED_FINAL_GRADES"),
            ("B","NFL_GAME_V2","NO_FROZEN_MODEL_BEFORE_START")])
        self.assertEqual(r["by_sport"]["NFL"][1]["graded_markets"],["spread"])
        self.assertEqual(len(r["attention"]),2)
        report["evidence"]["results"]=[old,late]
        r=full_game_model_watch(now,{},schedule,report)
        self.assertEqual(r["by_sport"]["NFL"][1]["status"],"MISSED_PREGAME_MODEL_FREEZE")

if __name__=="__main__":unittest.main()


