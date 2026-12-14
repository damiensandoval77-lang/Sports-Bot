"""Eligibility, cutoff, and frozen outcome checks for the workload challenger."""
import csv
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from nfl_workload_challenger import make_panels, utc, workload, replay, summary

CAP=utc('2026-12-01T20:00:00Z')
def past(n):return CAP-timedelta(days=n)

def panel(targets=(4,3,2,1,3)):
    used={('MIN','x'):[(past(i+1),str(i),40,.6,{'targets':v,'carries':None}) for i,v in enumerate(targets)]}
    vol={'MIN':[(past(i+1),str(i),60) for i in range(5)]}
    return used,vol

class WorkloadTests(unittest.TestCase):
    def test_strict_pretip_boundary_and_current_game_exclusion(self):
        used,vol=panel()
        ref,_=workload(CAP,'current','MIN','x','targets',used,vol)
        used['MIN','x'] += [
            (CAP-timedelta(hours=7),'same-day-unsettled',10,.1,{'targets':10}),
            (past(1),'current',15,.2,{'targets':15})]
        vol['MIN'] += [(CAP-timedelta(hours=7),'same-day-unsettled',100),(past(1),'current',100)]
        out,reason=workload(CAP,'current','MIN','x','targets',used,vol)
        self.assertIsNone(reason)
        self.assertEqual(ref,out)
        self.assertTrue(.9375<=out['multiplier']<=1.0625)

    def test_missing_stat_is_not_a_zero(self):
        panel_unknown=panel((4,None,4,4,4))
        feature,reason=workload(CAP,'current','MIN','x','targets',*panel_unknown)
        self.assertIsNone(feature)
        self.assertIn('MISSING',reason)
        panel_zero=panel((4,0,4,4,4))
        feature,reason=workload(CAP,'current','MIN','x','targets',*panel_zero)
        self.assertIsNone(reason)
        self.assertEqual(feature['short_opportunities_per_snap'],8/120)

    def test_registry_same_name_or_wrong_team_cannot_create_usage(self):
        g={'g':{'status':'final','week':11,'home':'NE','away':'MIN',
                'home_score':9,'away_score':10,'kickoff_utc':'2026-11-20T20:00:00Z'}}
        reg=[dict(pfr_id='ok',gsis_id='owner'),dict(pfr_id='bad',gsis_id='other'),
             dict(pfr_id='bad',gsis_id='other2')]
        shared=dict(game_id='g',week='11',season='2026')
        snaps=[dict(**shared,game_type='REG',team='MIN',opponent='NE',position='WR',
                    pfr_player_id=i,offense_snaps='20',offense_pct='.3') for i in ('ok','bad')]
        stats=[dict(**shared,season_type='REG',team='NE',opponent_team='MIN',
                    player_id='owner',targets='10',carries='0')]
        used,_,audit=make_panels(g,reg,snaps,stats,[])
        self.assertEqual(set(used),{('MIN','owner')})
        self.assertIsNone(used['MIN','owner'][0][-1]['targets'])
        self.assertEqual(audit['positive_offense_snap_games_without_stat_row'],1)

    def test_preserves_saved_side_when_distribution_disagrees_and_pushes(self):
        with tempfile.TemporaryDirectory() as d:
            f,q=[Path(d)/k for k in ('grade.csv','pending.csv')]
            g={'g':{'status':'final','week':12,'home':'NE','away':'MIN',
                    'home_score':9,'away_score':10,'kickoff_utc':'2026-12-01T23:00:00Z'}}
            base=dict(odds_type='standard',game_id='g',target='TGT',team='MIN',opponent='NE',position='WR',
                      pick='Less',line='4',proj='5',captured_at=CAP.isoformat(),grade_status='graded',won='',
                      player_id='x',actual='4')
            for fn,rr in ((f,[base]),(q,[])):
                with fn.open('w') as stream:
                    w=csv.DictWriter(stream,fieldnames=list(base));w.writeheader();w.writerows(rr)
            rows,_=replay(f,q,g,*panel())
            self.assertTrue(rows[0]['eligible'])
            self.assertEqual(rows[0]['candidate'],'Less')
            result=summary(rows)
            self.assertEqual(result['pushes'],1)
            self.assertEqual(result['decisions'],0)

if __name__=='__main__':unittest.main()
