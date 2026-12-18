"""Failure diagnostics must explain readiness without inventing coverage."""

import datetime as dt
import unittest
from unittest.mock import Mock

from iphone_bot.verify_browser_dashboard import (
    BrowserProbeFailure, capture_readiness, failed_probe, readiness_diagnostics,
)


class BrowserProbeDiagnosticsTests(unittest.TestCase):
    def test_evidence_timeout_identifies_each_unmet_predicate(self):
        snapshot=dict(roster_status="ready",archive_status=None,market_status="unavailable",
                      archive_loader=dict(status="unavailable",attempts=1,error="archive_timeout"),
                      predicates=dict(roster_ready=True,forecast_archive_ready=False,market_snapshot_usable=False))
        details=readiness_diagnostics(snapshot,"evidence_readiness")
        self.assertEqual(details["blocked_predicates"],["forecast_archive_ready","market_snapshot_usable"])
        self.assertEqual(details["readiness"]["archive_loader"]["error"],"archive_timeout")
        result=failed_probe(BrowserProbeFailure("evidence_readiness",TimeoutError("45 seconds"),details),
                            dt.datetime(2026,12,18,tzinfo=dt.timezone.utc))
        self.assertFalse(result["browser_render_verified"])
        self.assertEqual(result["status"],"DEGRADED")
        self.assertIsNone(result["rendered_ai_cards"])
        self.assertIsNone(result["missing_official_games"])
        self.assertEqual(result["diagnostics"],details)
        self.assertEqual(result["reasons"],["PUBLIC_BROWSER_PROBE_FAILED"])

    def test_source_readiness_does_not_mislabel_later_evidence_phases(self):
        details=readiness_diagnostics(dict(predicates=dict(dashboard_complete=False,today_api=True,game_lines_api=True)),"source_readiness")
        self.assertEqual(details["blocked_predicates"],["dashboard_complete"])
        complete=readiness_diagnostics(dict(predicates=dict(roster_ready=True,forecast_archive_ready=True,market_snapshot_usable=True)),"evidence_readiness")
        self.assertEqual(complete["blocked_predicates"],[])

    def test_unreadable_page_preserves_the_probe_failure_and_unknown_counts(self):
        page=Mock();page.evaluate.side_effect=RuntimeError("browser disconnected")
        snapshot=capture_readiness(page)
        self.assertIn("browser disconnected",snapshot["diagnostic_error"])
        details=readiness_diagnostics(snapshot,"evidence_readiness")
        self.assertEqual(len(details["blocked_predicates"]),3)
        result=failed_probe(RuntimeError("launch failed"),dt.datetime.now(dt.timezone.utc))
        self.assertEqual(result["diagnostics"],{})
        self.assertIsNone(result["line_and_projection_cards"])


if __name__=="__main__":
    unittest.main()
