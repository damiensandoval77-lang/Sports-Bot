"""Public deployment checks use the same genuine saved source as the app."""
import datetime as dt
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from iphone_bot.verify_deployed_dashboard import evaluate, run, run_with_retry

ROOT=Path(__file__).resolve().parents[2]
NOW=dt.datetime(2026,12,14,1,42,tzinfo=dt.timezone.utc)
HTML=('<div id="cards"></div><script src="feeds.js?bundle=r56"></script> '
      'm.nba( m.nbaStandardQuotes( getJSON("nba_odds_github_board.json")')
SHELL=('<body data-app-shell="simple"><script src="simple-app.js?v=current"></script>'
       '<script src="simple-today.js?v=current"></script>')
SITE="https://example.github.io/Sports-Bot/"


def fixtures(now=NOW):
    # Original Dec13 quotes and frozen comparison remain unchanged. Only the
    # isolated collector observation and coverage wrapper reflect this test.
    board=json.loads((ROOT/"tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
    board["handoff_observation"]={"mode":"github-shared-nba-v1","last_observed_at":now.isoformat()}
    board["credit_upper_bounds"]={"monthly_cap":450,"daily_cap":12}
    game=json.loads((ROOT/"tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())["games"][0]
    schedule={"coverage_complete":True,"dates_eastern":["2026-12-13"],"games":[game]}
    coverage={"schema":"AUTOMATIC_STANDARD_LINE_COVERAGE_V1","generated_at":now.isoformat(),
              "input_errors":[],"games":[{"sport":"NBA","game_id":game["id"],
              "start":game["start"],"away":game["away"],"home":game["home"],
              "originally_saved_pretip_quotes":2}]}
    return board,schedule,coverage


class PublicDeploymentCanaryTests(unittest.TestCase):
    def evaluate(self,board=None,schedule=None,coverage=None,now=NOW,html=SHELL,classic=HTML):
        defaults=fixtures(now)
        return evaluate(SITE,html,defaults[0] if board is None else board,now,
                        classic_html=classic,schedule=defaults[1] if schedule is None else schedule,
                        coverage=defaults[2] if coverage is None else coverage)

    def test_pages_propagation_recovers_and_keeps_failed_observation(self):
        failed={"status":"DEGRADED","reasons":["PUBLIC_BOARD_JSON_HTTP_FAILED:OSError"]}
        ready={"status":"READY","reasons":[],"matched_offers":1}
        probe=Mock(side_effect=[failed,ready]);sleep=Mock()
        result=run_with_retry(SITE,probe=probe,sleep=sleep)
        self.assertEqual(result["status"],"READY")
        self.assertEqual(result["attempt_count"],2)
        self.assertEqual(result["attempts"][0]["reasons"],failed["reasons"])
        sleep.assert_called_once_with(20)

    def test_persistent_bad_data_exhausts_budget_without_false_green(self):
        probe=Mock(return_value={"status":"DEGRADED","reasons":["SHARED_COLLECTOR_OBSERVATION_STALE_OR_INVALID"]})
        sleep=Mock();result=run_with_retry(SITE,probe=probe,sleep=sleep)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["attempt_count"],3)
        self.assertEqual(probe.call_count,3);self.assertEqual(sleep.call_count,2)

    def test_ready_or_normal_wait_does_not_repeat_requests(self):
        for status in ("READY","WAITING_FOR_CAPTURE"):
            probe=Mock(return_value={"status":status,"reasons":[]});sleep=Mock()
            self.assertEqual(run_with_retry(SITE,probe=probe,sleep=sleep)["attempt_count"],1)
            probe.assert_called_once();sleep.assert_not_called()

    def test_invalid_retry_budgets_rejected(self):
        for options in ({"attempts":0},{"attempts":4},{"delay":21},{"delay":-1}):
            with self.subTest(options=options),self.assertRaises(ValueError):
                run_with_retry(SITE,**options)

    def test_current_public_files_are_read_and_unrelated_legacy_health_is_unused(self):
        board,schedule,coverage=fixtures()
        responses={SITE+"dames-picks/":SHELL,SITE+"dames-picks/classic.html":HTML,
                   SITE+"nba_odds_github_board.json":json.dumps(board),
                   SITE+"nba_schedule.json":json.dumps(schedule),
                   SITE+"automatic_line_coverage.json":json.dumps(coverage)}
        request=Mock(side_effect=responses.__getitem__)
        result=run(SITE,NOW,request=request)
        self.assertEqual(result["status"],"READY",result)
        self.assertEqual(result["standard_source"]["source_quotes"],2)
        self.assertEqual(result["matched_offers"],1)
        self.assertFalse(result["browser_render_verified"])
        self.assertFalse(result["provider_board_complete"])
        self.assertFalse(result["all_players_and_lines_verified"])
        self.assertFalse(result["calibrated_probability_available"])
        self.assertEqual(result["model_certification_state"],"NOT_CERTIFIED")
        self.assertNotIn("ai_prizepicks_quick_join_health.json",str(request.call_args_list))
        for suffix in ("dames-picks/","dames-picks/index.html","dames-picks/classic.html"):
            self.assertEqual(run(SITE+suffix,NOW,request=responses.__getitem__)["status"],"READY")

    def test_deployed_old_html_fails_even_with_new_source(self):
        result=self.evaluate(html='<div id="ai-board"></div>',classic="")
        self.assertIn("DEPLOYED_HTML_MISSING_NEW_PRIZEPICKS_HANDOFF",result["reasons"])
        self.assertEqual(result["status"],"DEGRADED")
        self.assertFalse(result["html_deployment_verified"])

    def test_current_shell_and_shared_source_renderer_are_independently_required(self):
        for shell,classic,reason in (
            (HTML,HTML,"DEPLOYED_HTML_MISSING_CURRENT_APP_SHELL"),
            (SHELL,SHELL,"DEPLOYED_HTML_MISSING_AI_BOARD"),
            (SHELL,HTML.replace('m.nbaStandardQuotes(',''),"DEPLOYED_HTML_MISSING_CURRENT_STANDARD_SOURCE")):
            with self.subTest(reason=reason):
                result=self.evaluate(html=shell,classic=classic)
                self.assertEqual(result["status"],"DEGRADED")
                self.assertIn(reason,result["reasons"])

    def test_public_url_unreachable_reported_without_invented_render_proof(self):
        def unavailable(url):raise OSError("Could not reach website")
        result=run(SITE,NOW,request=unavailable)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertTrue(any("HTTP_FAILED" in reason for reason in result["reasons"]))
        self.assertFalse(result["browser_render_verified"])

    def test_quote_only_capture_is_not_a_model_or_calibration_claim(self):
        board,_,_=fixtures();board["quotes"]=[board["quotes"][0]]
        result=self.evaluate(board=board)
        self.assertEqual(result["standard_source"]["source_quotes"],1)
        self.assertEqual(result["matched_offers"],0)
        self.assertIn("PUBLIC_RESEARCH_COMPARISONS_MISSING_DUE_GAME",result["reasons"])
        self.assertEqual(result["model_certification_state"],"NOT_CERTIFIED")

    def test_fresh_current_collector_can_wait_without_any_pregame_quote(self):
        early=NOW-dt.timedelta(hours=7)
        board,schedule,coverage=fixtures(early);board["quotes"]=[]
        coverage["games"][0]["originally_saved_pretip_quotes"]=0
        result=self.evaluate(board,schedule,coverage,now=early)
        self.assertEqual(result["status"],"WAITING_FOR_CAPTURE")
        self.assertEqual(result["standard_source"]["source_quotes"],0)
        self.assertEqual(result["matched_offers"],0)
        self.assertFalse(result["all_players_and_lines_verified"])

    def test_due_missing_capture_still_fails(self):
        board,schedule,coverage=fixtures();board["quotes"]=[]
        coverage["games"][0]["originally_saved_pretip_quotes"]=0
        result=self.evaluate(board,schedule,coverage)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIn("PUBLIC_STANDARD_CAPTURE_MISSING_DUE_GAME",result["reasons"])

    def test_non_object_board_retains_failure_receipt_instead_of_crashing(self):
        for payload in ([],"invalid",42,True):
            with self.subTest(payload=payload):
                result=self.evaluate(board=payload)
                self.assertEqual(result["status"],"DEGRADED")
                self.assertIn("SHARED_STANDARD_BOARD_INVALID",result["reasons"])
                json.dumps(result)

    def test_saved_quote_cannot_make_stale_collector_or_receipt_look_fresh(self):
        board,schedule,coverage=fixtures()
        board["handoff_observation"]["last_observed_at"]=(NOW-dt.timedelta(hours=2)).isoformat()
        coverage["generated_at"]=(NOW-dt.timedelta(hours=2)).isoformat()
        result=self.evaluate(board,schedule,coverage)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIn("SHARED_COLLECTOR_OBSERVATION_STALE_OR_INVALID",result["reasons"])
        self.assertIn("AUTOMATIC_CAPTURE_RECEIPT_INVALID_OR_STALE",result["reasons"])
        self.assertTrue(result["html_deployment_verified"])

    def test_empty_or_wrong_day_schedule_cannot_prove_no_games(self):
        for schedule in ({},[],{"coverage_complete":True,"dates_eastern":["2026-12-12"],"games":[]},
                         {"coverage_complete":True,"dates_eastern":42,"games":[]}):
            with self.subTest(schedule=schedule):
                result=self.evaluate(schedule=schedule)
                self.assertEqual(result["status"],"DEGRADED")
                self.assertIn("PUBLIC_OFFICIAL_SCHEDULE_UNVERIFIED",result["reasons"])

    def test_current_source_trigger_and_no_pages_self_trigger(self):
        workflow=(ROOT/".github/workflows/verify_public_dashboard.yml").read_text()
        self.assertIn("Shared NBA standard prop collector",workflow)
        self.assertIn("Audit NBA slate versus verified sportsbook props (no API credits)",workflow)
        self.assertNotIn("workflows: ['Publish lightweight verified PrizePicks AI comparisons']",workflow)
        self.assertNotIn("Controlled Sports-Bot GitHub Pages deployment",workflow)


if __name__=="__main__":unittest.main()
