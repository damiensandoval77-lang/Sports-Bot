"""Pure offline contract tests for the eight-game readiness audit."""
import datetime as dt
import unittest
from unittest.mock import patch
from iphone_bot.end_to_end_readiness import evaluate

NOW = dt.datetime(2026, 11, 9, 17, 30, tzinfo=dt.timezone.utc)
GAME = "Washington Wizards @ Detroit Pistons"

def fixtures():
    t = "2026-11-09T17:25:00+00:00"
    slate = {"generated_at": t, "games":[{"game":GAME,"date_eastern":"2026-11-09"}],
             "official_fixture_reconciliation":{"verified_daily_counts":{
                 "2026-11-09":{"complete":True,"official_expected":1}}}}
    health = {"generated_at":t,"provider_generated_at":t,"model_generated_at":t,
              "status":"FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS",
              "matched_by_game":{GAME:10,"Tomorrow @ Team":5},
              "partial_provider_board":False,"source_coverage_complete":True,
              "research_only":True}
    production = {"checked_at":t,"game_date_eastern":"2026-11-09",
                  "ready_for_trustworthy_picks":True}
    grades = {"generated_at":t,"game_date_eastern":"2026-11-08",
              "ungraded":0,"recorded_pregame_forecasts":10}
    return slate, health, production, grades

class ReadinessTests(unittest.TestCase):
    def test_posttip_uses_frozen_capture_not_expired_live_offer(self):
        a=fixtures()
        a[0]["games"][0]["start"]="2026-11-09T16:00:00+00:00"
        a[1].clear()
        capture={"game_date_eastern":"2026-11-09","checked_at":NOW.isoformat(),
                 "games":[{"game":GAME,"frozen_line_backed":4,"standard_markets_without_frozen_model":0}]}
        result=evaluate(*a,now=NOW,capture=capture)
        self.assertEqual(result["status"],"READY")
        capture["games"][0]["standard_markets_without_frozen_model"]=1
        result=evaluate(*a,now=NOW,capture=capture)
        self.assertIn("ARCHIVED_STANDARD_THRESHOLDS_WITHOUT_PRIMARY_MODEL",result["failures"])
        self.assertNotIn("STALE_PRIZEPICKS_SOURCE",result["failures"])
        self.assertIn("STALE_OR_MISSING_CAPTURE_AUDIT",evaluate(*a,now=NOW)["failures"])

    def test_validated_season_requires_exact_matchup_not_only_count(self):
        a=fixtures()
        a[0]["official_fixture_reconciliation"]={}
        game=a[0]["games"][0]
        game.update(away_abbreviation="WAS",home_abbreviation="DET",start="2026-11-09T20:00:00Z")
        season={"games":[dict(game)]}
        with patch("iphone_bot.season_schedule_baseline.validate"):
            result=evaluate(*a,now=NOW,season=season)
            self.assertEqual(result["status"],"READY")
            season["games"][0]["away_abbreviation"]="CHA"
            self.assertIn("INCOMPLETE_VERIFIED_SLATE",evaluate(*a,now=NOW,season=season)["failures"])
        self.assertIn("INCOMPLETE_VERIFIED_SLATE",evaluate(*a,now=NOW,season=season)["failures"])

    def test_healthy_snapshot(self):
        result = evaluate(*fixtures(), now=NOW)
        self.assertEqual(result["status"], "READY")
        self.assertEqual(result["matched_offers_today"], 10)
        self.assertEqual(result["other_day_game_labels"], ["Tomorrow @ Team"])
    def test_missing_eighth_game_match_is_not_ready(self):
        a = fixtures()
        a[0]["games"].append({"game":"Second @ Game","date_eastern":"2026-11-09"})
        a[0]["official_fixture_reconciliation"]["verified_daily_counts"]["2026-11-09"]["official_expected"]=2
        self.assertIn("GAMES_WITHOUT_VERIFIED_COMPARISONS", evaluate(*a, now=NOW)["failures"])
    def test_partial_feed_is_not_ready_even_with_many_matches(self):
        a = fixtures()
        a[1]["partial_provider_board"]=True
        self.assertIn("PARTIAL_PRIZEPICKS_BOARD",evaluate(*a,now=NOW)["failures"])
    def test_stale_data_and_missing_grades_fail(self):
        a=fixtures()
        a[1]["provider_generated_at"]="2026-11-09T12:00:00+00:00"
        a[3]["ungraded"]=24
        failures=evaluate(*a,now=NOW)["failures"]
        self.assertIn("STALE_PRIZEPICKS_SOURCE",failures)
        self.assertIn("PREVIOUS_DAY_FORECASTS_UNGRADED",failures)
    def test_expected_pre_capture_wait_does_not_certify_picks(self):
        a = fixtures()
        a[0]["games"][0]["start"] = "2026-11-10T00:00:00Z"
        a[2].update(status="WAITING_FOR_CAPTURE", operationally_ready=False,
                    ready_for_trustworthy_picks=False, blocking_components=[], degraded_components=[],
                    waiting_components=["pregame_capture", "prizepicks_lines"])
        row = {"status":"WAITING_FOR_CAPTURE_WINDOW", "capture_due":False, "unresolved_quotes":0}
        shared = {"games":{GAME:row}, "waiting_games":1, "errors":[]}
        result = evaluate(*a, now=NOW, shared=shared)
        self.assertEqual(result["status"], "WAITING_FOR_CAPTURE")
        self.assertFalse(result["pick_certified"])
        self.assertEqual(result["failures"], [])
        self.assertIn("PUBLISHED_PICK_BOARD_NOT_READY", result["readiness_holds"])
        for changed in (dict(capture_due=True), dict(unresolved_quotes=1), dict(status="CAPTURE_OPEN")):
            self.assertEqual(evaluate(*a, now=NOW, shared=dict(shared, games={GAME:dict(row, **changed)}))["status"], "DEGRADED")
        for changed in (dict(blocking_components=["public_browser"]), dict(degraded_components=["nightly_grades"]),
                        dict(checked_at="2026-11-09T15:00:00Z"), dict(status="DEGRADED")):
            b = list(a); b[2] = dict(a[2], **changed)
            self.assertEqual(evaluate(*b, now=NOW, shared=shared)["status"], "DEGRADED")
        a[3]["ungraded"] = 1
        self.assertEqual(evaluate(*a, now=NOW, shared=shared)["status"], "DEGRADED")

    def test_explicit_deferred_quotes_wait_only_when_both_receipts_agree(self):
        a = fixtures()
        a[0]["games"][0]["start"] = "2026-11-10T00:00:00Z"
        comparisons = dict(state="WAITING", reasons=["WAITING_FOR_COMPARISON_CAPTURE_WINDOW"],
                           unresolved_quotes=3, deferred_unresolved_quotes=3)
        a[2].update(status="WAITING_FOR_CAPTURE", operationally_ready=False,
                    ready_for_trustworthy_picks=False, blocking_components=[], degraded_components=[],
                    waiting_components=["pregame_capture", "prizepicks_lines", "current_standard_model_comparisons"],
                    components={"current_standard_model_comparisons":comparisons})
        row = {"status":"WAITING_FOR_CAPTURE_WINDOW", "capture_due":False, "unresolved_quotes":3}
        shared = {"games":{GAME:row}, "waiting_games":1, "errors":[]}
        result = evaluate(*a, now=NOW, shared=shared)
        self.assertEqual(result["status"], "WAITING_FOR_CAPTURE")
        self.assertFalse(result["pick_certified"])
        self.assertEqual(result["shared_evidence"]["games"][GAME]["unresolved_quotes"], 3)
        for changed in (dict(unresolved_quotes=2), dict(capture_due=True), dict(unresolved_quotes=True),
                        dict(status="CAPTURE_OPEN")):
            self.assertEqual(evaluate(*a, now=NOW, shared=dict(shared, games={GAME:dict(row, **changed)}))["status"], "DEGRADED")
        comparisons["deferred_unresolved_quotes"] = 2
        self.assertEqual(evaluate(*a, now=NOW, shared=shared)["status"], "DEGRADED")

    def test_missing_schedule_fails_closed(self):
        self.assertIn("INCOMPLETE_VERIFIED_SLATE",evaluate({}, {}, {}, {}, now=NOW)["failures"])

if __name__ == "__main__":
    unittest.main()

class SharedReadinessTests(unittest.TestCase):
    def test_archive_requires_original_exact_fixture_and_verified_comparison(self):
        from iphone_bot.tests.test_nba_prospective_comparisons import quote, PRETIP, AFTER
        from iphone_bot.nba_standard_quote_archive import freeze
        from iphone_bot.end_to_end_readiness import shared_evidence
        q = quote()
        game = dict(id=q["canonical_game_id"], start=q["event_start"], date_eastern="2026-12-13",
                    game=q["matchup"], away="New Orleans Pelicans", home="Sacramento Kings")
        archive = freeze([q], game["date_eastern"], PRETIP)
        def result():
            return shared_evidence({"games":[game]}, {}, {},
                {"nba/standard-quotes/2026-12-13.json": archive}, AFTER-dt.timedelta(minutes=1))
        self.assertEqual(result()["matched_by_game"][game["game"]], 1)
        self.assertIn("ARCHIVED_STANDARD_MARKETS_MISSING", result()["errors"])
        game["start"]="2026-12-14T02:15:00Z"
        self.assertIn("ARCHIVE_FIXTURE_MISMATCH", result()["errors"])
        archive["records"][0]["quote"]["line"]=50
        self.assertIn("INVALID_STANDARD_LINE_ARCHIVE", result()["errors"])

    def test_shared_source_supersedes_retired_health_and_keeps_strict_pick_gate(self):
        a = fixtures()
        a[1].clear()
        a[2].update(operationally_ready=True, ready_for_trustworthy_picks=False)
        evidence={"matched_by_game":{GAME:8}, "errors":[]}
        r=evaluate(*a, now=NOW, shared=evidence)
        self.assertEqual(r["failures"], ["PUBLISHED_PICK_BOARD_NOT_READY"])
        self.assertEqual(r["matched_offers_today"], 8)
        evidence["errors"]=["SHARED_COLLECTOR_OBSERVATION_STALE_OR_INVALID"]
        self.assertIn(evidence["errors"][0], evaluate(*a,now=NOW,shared=evidence)["failures"])
