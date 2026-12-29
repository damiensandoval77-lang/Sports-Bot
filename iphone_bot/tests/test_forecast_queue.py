import datetime as dt
import json
import unittest
from iphone_bot.forecast_queue import SEED, collect
from iphone_bot.reviewed_participation import BOOKS, verified_absences
from iphone_bot.grade_frozen_ai_forecasts import FINAL_CACHE, read_cache


class RecoveryTest(unittest.TestCase):
    def test_rollover_preserves_unresolved_only(self):
        now = dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc)
        rows = [r['original'] for r in json.loads(SEED.read_text())]
        self.assertEqual(len(rows), 20)
        self.assertEqual(collect([],rows,[dict(rows[0],status='GRADED')],now), rows[1:])
        self.assertEqual(collect([dict(rows[0], captured_at=rows[0]['start'])],[],[],now), [])
        with self.assertRaises(ValueError):
            collect([dict(rows[0],projection=99)],rows,[],now)

    def test_only_complete_reconciled_games(self):
        books = json.loads(BOOKS.read_text())
        rows = read_cache(FINAL_CACHE)
        verified = verified_absences(rows,books)
        self.assertEqual({(r['date'], r['source_game_id'],
                           r['player_id']) for r in verified}, {
            ('2026-12-01', '0022600326', '1628396'),
            ('2026-12-08', '0022601230', '1643133'),
            ('2026-12-12', '0022600341', '1643133'),
            ('2026-12-14', '0022600361', '1643133'),
            ('2026-12-28', '0022600461', '201942'),
        })
        self.assertEqual(len(verified),5)
        waived = next(r for r in verified if r['player_id']=='201942')
        self.assertTrue(waived['nonparticipant_final_verified'])
        self.assertEqual(waived['verified_nonparticipation_evidence']['participant_count'],14)
        self.assertEqual(waived['verified_nonparticipation_evidence']['team_points'],101)
        for b in books:
            p = next(r for r in rows if r['team']==b['team'] and r['date']==b['date'] and r.get('MIN'))
            rest = [r for r in rows if r is not p]
            for sample in (rest, rest+[dict(p,PTS=p['PTS']+1)], rows+[dict(p,nba_person_id=b['player_id'])]):
                self.assertEqual(verified_absences(sample,[b]),[])
