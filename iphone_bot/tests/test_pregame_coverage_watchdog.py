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

    def test_collector_followup_requires_trusted_main_completion(self):
        from pathlib import Path
        workflow=Path(".github/workflows/pregame_coverage_watchdog.yml").read_text()
        for guard in ("Shared NBA standard prop collector",
                      "workflow_run.conclusion == 'success'",
                      "workflow_run.head_repository.full_name == github.repository",
                      "workflow_run.head_branch == 'main'",
                      '["schedule","workflow_dispatch"]', "--collector-followup"):
            self.assertIn(guard,workflow)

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

if __name__=="__main__":unittest.main()


