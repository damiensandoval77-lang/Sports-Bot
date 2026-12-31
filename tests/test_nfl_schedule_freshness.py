"""Fresh source verification must not leave unchanged schedules stale forever."""
import copy
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from scripts import export_nfl_schedule
from scripts.export_nfl_schedule import unchanged_and_recent

class ScheduleFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.payload={'season':2026,'generated_at':'2026-12-13T18:00:00+00:00',
                      'games':[{'game_id':'2026_14_LAC_LV','kickoff_utc':'2026-12-13T21:05:00+00:00'}]}

    def test_recent_identical_source_keeps_receipt_without_mutating_inputs(self):
        previous={**self.payload,'generated_at':'2026-12-13T06:00:00+00:00'}
        original=copy.deepcopy(previous)
        self.assertTrue(unchanged_and_recent(previous,self.payload))
        self.assertEqual(previous,original)

    def test_verified_unchanged_source_renews_after_24_hours(self):
        for stamp in ['2026-12-12T18:00:00+00:00','2026-12-10T18:00:00+00:00',
                      '2026-12-14T18:00:00+00:00','invalid',None]:
            with self.subTest(stamp=stamp):
                self.assertFalse(unchanged_and_recent({**self.payload,'generated_at':stamp},self.payload))

    def test_renew_before_receiving_yards_pilot_loses_its_24h_schedule(self):
        # Last unchanged export before the Dec 31 pilot checked at 11:33 UTC.
        previous = {**self.payload, 'generated_at': '2026-12-30T11:22:47.755370+00:00'}
        verified = {**self.payload, 'generated_at': '2026-12-31T02:00:16+00:00'}
        self.assertFalse(unchanged_and_recent(previous, verified))
        just_before = {**self.payload, 'generated_at': '2026-12-31T01:22:47.755369+00:00'}
        at_renewal = {**self.payload, 'generated_at': '2026-12-31T01:22:47.755370+00:00'}
        self.assertTrue(unchanged_and_recent(previous, just_before))
        self.assertFalse(unchanged_and_recent(previous, at_renewal))

    def test_changed_schedule_publishes_even_with_recent_receipt(self):
        changed=copy.deepcopy(self.payload)
        changed['games'][0]['kickoff_utc']='2026-12-13T21:25:00+00:00'
        self.assertFalse(unchanged_and_recent(self.payload,changed))

    def test_verified_fresh_source_replaces_a_corrupt_existing_schedule(self):
        source=io.StringIO()
        writer=csv.DictWriter(source,fieldnames=['season','game_type','game_id','week',
            'gameday','gametime','home_team','away_team','home_score','away_score'])
        writer.writeheader()
        for i in range(272):
            week=min(18,i//15+1)
            writer.writerow({'season':2026,'game_type':'REG','game_id':f'2026_{week:02d}_{i}_ZZ',
                'week':week,'gameday':'2027-01-15','gametime':'13:00','home_team':'ZZ',
                'away_team':'AA','home_score':'','away_score':''})
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)/'schedule.json'
            output.write_text('{broken json')
            with patch.object(export_nfl_schedule,'OUTPUT',output), patch.object(
                    export_nfl_schedule.urllib.request,'urlopen',return_value=io.BytesIO(source.getvalue().encode())), redirect_stdout(io.StringIO()):
                export_nfl_schedule.run()
            renewed=json.loads(output.read_text())
            self.assertEqual(renewed['game_count'],272)
            self.assertEqual(len(renewed['games']),272)
            self.assertEqual(len({g['week'] for g in renewed['games']}),18)
            self.assertIn('generated_at',renewed)

if __name__=='__main__':
    unittest.main()
