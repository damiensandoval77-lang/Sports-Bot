"""Exact official receiving-yards correction; no target or alternate-tier inference."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import reconcile_nfl_picks as r

GID='2026_15_NE_KC'
PID='00-0040563'
ROW=dict(game_id=GID,player_id=PID,player='Efton Chism III',position='WR',
         team='NE',opponent='KC',captured_at='2026-12-22T00:24:43.439053+00:00',
         target='REC_YDS',line='0.5',pick='More',odds_type='standard')
GAME=dict(game_id=GID,status='final',away='NE',home='KC',away_score=23,
          home_score=20,kickoff_utc='2026-12-22T01:15:00+00:00')
# Exact final NE participants and receiving fields from the published Week 15
# boxscore; the seven receivers account for 23 receptions and 255 yards.
PEERS=json.loads("{\"00-0036979\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0},\"00-0040556\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0},\"00-0038621\":{\"team\":\"NE\",\"receptions\":2,\"receiving_yards\":25},\"00-0041395\":{\"team\":\"NE\",\"receptions\":3,\"receiving_yards\":75},\"00-0033090\":{\"team\":\"NE\",\"receptions\":5,\"receiving_yards\":40},\"00-0040147\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0},\"00-0040131\":{\"team\":\"NE\",\"receptions\":1,\"receiving_yards\":12},\"00-0040568\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0},\"00-0033555\":{\"team\":\"NE\",\"receptions\":5,\"receiving_yards\":33},\"00-0036187\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0},\"00-0036875\":{\"team\":\"NE\",\"receptions\":4,\"receiving_yards\":43},\"00-0037816\":{\"team\":\"NE\",\"receptions\":3,\"receiving_yards\":27},\"00-0038476\":{\"team\":\"NE\",\"receptions\":0,\"receiving_yards\":0}}")

class ReceivingYardsOnly(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.doc=json.loads((ROOT/'docs/nfl/data/verified_zero_snap_stats_2026.json').read_text())
        (self.path/r.ZERO_SNAPS.name).write_text(json.dumps(self.doc))
        self.scopes={}
        self.zero=r.verified_zero_snaps(self.path,self.scopes)
        self.schedule={GID:copy.deepcopy(GAME)}
        self.boxes={GID:copy.deepcopy(PEERS)}

    def grade(self,**overrides):
        row={**ROW,**overrides}
        return r.grade_finals([row],self.schedule,self.boxes,{},zero_snaps=self.zero,scoped_zero_snaps=self.scopes)

    def test_exact_original_line_moves_only_from_hold_to_loss(self):
        before=copy.deepcopy(ROW)
        self.assertNotIn((GID,PID),self.zero)
        old,pending,n=r.grade_finals([ROW],self.schedule,self.boxes,{})
        self.assertEqual((len(old),len(pending),n),(0,1,1))
        self.assertEqual(pending[0]['grade_status'],'player_not_in_verified_boxscore')
        graded,pending,n=self.grade()
        self.assertEqual((len(graded),len(pending),n),(1,0,1))
        self.assertEqual({k:graded[0][k] for k in ('actual','result','won','grade_status')},
                         {'actual':'0','result':'Less','won':'0','grade_status':'graded'})
        self.assertEqual(ROW,before)
        self.assertTrue(all(graded[0][k]==v for k,v in before.items()))

    def test_nonexact_capture_or_tier_or_market_remains_held(self):
        for overrides in ({'captured_at':'2026-12-22T00:23:00+00:00'},
                          {'odds_type':'goblin'},{'target':'REC'},{'target':'TGT'},
                          {'line':'1.5'},{'pick':'Less'},{'opponent':'BUF'},{'player':'Not Chism'}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.grade(**overrides)[1][0]['grade_status'],'player_not_in_verified_boxscore')

    def test_incomplete_and_wrong_team_totals_are_not_a_zero(self):
        for field in ('receptions','receiving_yards'):
            with self.subTest(field=field):
                self.boxes[GID]=copy.deepcopy(PEERS)
                self.boxes[GID]['00-0038621'][field]=None
                self.assertFalse(self.grade()[0])
                self.boxes[GID]=copy.deepcopy(PEERS)
                self.boxes[GID]['00-0038621'][field]+=1
                self.assertFalse(self.grade()[0])
        self.boxes[GID]=copy.deepcopy(PEERS)
        self.schedule[GID]['away_score']=99
        self.assertFalse(self.grade()[0])

    def test_later_nonzero_stat_is_a_conflict_not_an_overwrite(self):
        self.boxes[GID][PID]={'team':'NE','receiving_yards':7}
        with self.assertRaisesRegex(ValueError,'conflicts with later final stat'):
            self.grade()

    def test_modified_receipt_is_rejected(self):
        self.doc['zero_receiving_yards_only_players'][0]['line']=1.5
        (self.path/r.ZERO_SNAPS.name).write_text(json.dumps(self.doc))
        with self.assertRaisesRegex(ValueError,'Unreviewed receiving-yards-only evidence'):
            r.verified_zero_snaps(self.path,{})

if __name__=='__main__':unittest.main()
