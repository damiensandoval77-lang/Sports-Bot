import datetime as dt
import unittest

from iphone_bot.collector_injury_preflight import needed
from iphone_bot.nba_market_projection_join import collection_context


class PreflightTests(unittest.TestCase):
    def test_never_backdate_future_or_restore_stale_report(self):
        now = dt.datetime(2026,12,14,18,tzinfo=dt.timezone.utc)
        schedule = {"games":[{"start":(now+dt.timedelta(hours=2)).isoformat()}]}
        def report(minutes):
            return dict(status='OFFICIAL_NBA_REPORT_VERIFIED', injury_data_verified=True,
                        players=[dict(player_id='7',team='SAC',game_date='2026-12-14',status='Out')],
                        report_issued_at=(now-dt.timedelta(minutes=minutes)).isoformat())
        self.assertTrue(needed(schedule,report(61),now))
        self.assertFalse(needed(schedule,report(20),now))
        self.assertEqual(collection_context(report(91),report(-1),now),{})
        self.assertEqual(collection_context(report(110),report(5),now),report(5))
        self.assertEqual(collection_context(report(1),report(60),now),report(1))
