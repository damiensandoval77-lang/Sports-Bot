from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import unittest

from iphone_bot.native_prizepicks_refresh_window import decide


D = "2026-12-12"
NOW = datetime(2026, 12, 12, 17, tzinfo=timezone.utc)

def docs():
    game = {"date_eastern": D, "start": "2026-12-12T22:00:00Z", "game": "Boston Celtics @ Miami Heat",
            "away_abbreviation": "BOS", "home_abbreviation": "MIA", "id": "1", "game_state": "pre"}
    today = {"status": "THIRD_PARTY_NBA_SCHEDULE_ONLY", "coverage_complete": True,
             "dates_eastern": [D, "2026-12-13"], "games": [game], "total_games": 1,
             "generated_at": "2026-12-12T16:00:00Z"}
    baseline = {**deepcopy(today), "status": "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"}
    health = {"source": "native_prizepicks_public", "http_status": 403,
              "checked_at": "2026-12-12T15:32:20Z",
              "status": "NATIVE_REFRESH_FAILED_PRIOR_SNAPSHOT_PRESERVED"}
    return today, baseline, health


class NativeRefreshWindowTests(unittest.TestCase):
    def test_respects_explicit_provider_denial_without_changing_receipt(self):
        s, b, h = docs()
        before = deepcopy(h)
        report = decide(s, b, h, NOW)
        self.assertEqual(report["reason"], "EXPLICIT_PROVIDER_DENIAL_COOLDOWN")
        self.assertEqual(report["earliest_normal_retry_at"], "2026-12-12T21:32:20+00:00")
        self.assertFalse(report["request_allowed"])
        self.assertFalse(report["paid_fallback"])
        self.assertEqual(report["provider_requests_made_by_gate"], 0)
        self.assertEqual(before, h)

    def test_normal_bounded_request_only_after_pause(self):
        s, b, h = docs()
        now = datetime(2026, 12, 12, 21, 40, tzinfo=timezone.utc)
        self.assertTrue(decide(s, b, h, now)["request_allowed"])
        self.assertTrue(decide(s, b, None, NOW)["request_allowed"])

    def test_delayed_tick_post_tip_does_not_request(self):
        s, b, _ = docs()
        s["games"][0]["game_state"] = "in"
        self.assertEqual(decide(s, b, None, datetime(2026, 12, 12, 22, 1, tzinfo=timezone.utc))["reason"],
                         "NO_VERIFIED_GAME_IN_NEXT_SIX_HOURS")

    def test_stale_mismatched_ambiguous_schedule_fails_closed(self):
        s, b, _ = docs()
        s["games"][0]["start"] = "2026-12-12T22:30:00Z"
        self.assertEqual(decide(s, b, None, NOW)["reason"], "CURRENT_AND_SEASON_SCHEDULE_DISAGREE")
        s["generated_at"] = "2026-12-09T18:00:00Z"
        self.assertEqual(decide(s, b, None, NOW)["reason"], "VERIFIED_SCHEDULE_CACHE_UNAVAILABLE")
        s, b, _ = docs()
        s["games"].append(deepcopy(s["games"][0]))
        s["total_games"] = 2
        self.assertEqual(decide(s, b, None, NOW)["reason"], "AMBIGUOUS_FIXTURES")

    def test_untrusted_or_future_health_fails_closed(self):
        s, b, h = docs()
        h["checked_at"] = "2026-12-12T18:00:00Z"
        self.assertEqual(decide(s, b, h, NOW)["reason"], "INVALID_NATIVE_HEALTH_TIMESTAMP")
        h["source"] = "independent_prizepicksapi_com"
        self.assertEqual(decide(s, b, h, NOW)["reason"], "UNRECOGNIZED_NATIVE_HEALTH_RECEIPT")

    def test_workflow_does_not_fetch_in_pr_or_on_skip_and_never_publishes_old_board(self):
        path = Path(__file__).resolve().parents[2] / ".github/workflows/nba-prizepicks-full-slate.yml"
        workflow = path.read_text()
        self.assertIn("python -m iphone_bot.native_prizepicks_refresh_window", workflow)
        self.assertIn("id: native_fetch\n        if: github.event_name != 'pull_request' && steps.preflight.outputs.request_allowed == 'true'", workflow)
        self.assertEqual(workflow.count("steps.native_fetch.outcome == 'success'"), 2)
        self.assertIn("steps.publish.outputs.changed == 'true'", workflow)
        self.assertIn("steps.native_fetch.outcome == 'failure'", workflow)
        push_block = workflow.split("  push:", 1)[1].split("  schedule:", 1)[0]
        self.assertIn("manual_refresh_request.json", push_block)
        self.assertNotIn("fetch_native_prizepicks.py", push_block)
        self.assertNotIn(".github/workflows/", push_block)


if __name__ == "__main__":
    unittest.main()
