import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from game_predictions.common import UTC,save
from game_predictions.feeds import PATH,decimal_odds,parse_scoreboard,refresh

NOW=dt.datetime(2026,12,18,18,tzinfo=UTC)

def sample():
    game=dict(sport='NFL',game_id='2026_15_SEA_PHI',home='PHI',away='SEA',start='2026-12-19T22:00:00+00:00',status='scheduled')
    teams=[{'homeAway':side,'team':{'id':i,'abbreviation':code},'score':'0'} for side,i,code in [('home','21','PHI'),('away','26','SEA')]]
    odds={'provider':{'id':'100','name':'DraftKings'},'homeTeamOdds':{'team':{'id':'21','abbreviation':'PHI'}},'awayTeamOdds':{'team':{'id':'26','abbreviation':'SEA'}},
          'moneyline':{'home':{'close':{'odds':'+120'}},'away':{'close':{'odds':'-130'}}},
          'pointSpread':{'home':{'close':{'line':'+2.5','odds':'-110'}},'away':{'close':{'line':'-2.5','odds':'-110'}}},
          'total':{'over':{'close':{'line':'o43.5','odds':'-115'}},'under':{'close':{'line':'u43.5','odds':'-105'}}}}
    event={'id':'401873125','date':game['start'],'status':{'type':{'state':'pre','completed':False,'name':'STATUS_SCHEDULED'}},'season':{'type':2},
           'competitions':[{'id':'401873125','neutralSite':False,'competitors':teams,'odds':[odds]}]}
    return game,{'events':[event]}

class FeedTests(unittest.TestCase):
    def parse(self,body,game,now=NOW):
        return parse_scoreboard(body,'NFL',[game],now,'https://site.api.espn.com/scoreboard')

    def test_exact_pregame_contract_and_real_both_side_prices(self):
        game,body=sample();games,quotes,rejected=self.parse(body,game)
        self.assertFalse(rejected);self.assertEqual(len(games),1)
        self.assertEqual([q['market'] for q in quotes],['moneyline','spread','total'])
        self.assertEqual(quotes[0]['sides']['home'],2.2)
        self.assertEqual(quotes[1]['line'],2.5);self.assertEqual(quotes[2]['line'],43.5)
        self.assertTrue(all(q['includes_overtime'] for q in quotes))
        self.assertTrue(all(q['quote_role']=='observed_pregame' for q in quotes))
        self.assertIsNone(games[0]['home_score'])

    def test_live_or_started_quotes_are_not_pregame_evidence(self):
        game,body=sample()
        self.assertEqual(self.parse(body,game,dt.datetime(2026,12,20,tzinfo=UTC))[1],[])
        body['events'][0]['status']['type'].update(state='in',name='STATUS_IN_PROGRESS')
        self.assertEqual(self.parse(body,game)[1],[])

    def test_swapped_rescheduled_fixture_and_wrong_team_prices_rejected(self):
        game,body=sample()
        self.assertEqual(self.parse(body,dict(game,home='SEA',away='PHI'))[0],[])
        self.assertEqual(self.parse(body,dict(game,start='2026-12-19T23:00:00+00:00'))[0],[])
        body['events'][0]['competitions'][0]['odds'][0]['homeTeamOdds']['team']['id']='99'
        self.assertEqual(self.parse(body,game)[1],[])

    def test_inconsistent_lines_and_missing_prices(self):
        game,body=sample();q=body['events'][0]['competitions'][0]['odds'][0]
        q['pointSpread']['away']['close']['line']='-3.5';q['total']['under']['close']['line']='u44.5'
        q['overUnder']=43.5
        self.assertEqual([q['market'] for q in self.parse(body,game)[1]],['moneyline'])
        game,body=sample();q=body['events'][0]['competitions'][0]['odds'][0]
        del q['total']['under']['close']['odds']
        self.assertIsNone(next(q for q in self.parse(body,game)[1] if q['market']=='total')['sides'])

    def test_only_explicit_integer_final_scores_settle(self):
        game,body=sample();e=body['events'][0];e['status']['type'].update(state='post',completed=True,name='STATUS_FINAL')
        e['competitions'][0]['competitors'][0]['score']='21';e['competitions'][0]['competitors'][1]['score']='0'
        games,quotes,_=self.parse(body,game,dt.datetime(2026,12,20,tzinfo=UTC))
        self.assertEqual(games[0]['away_score'],0);self.assertEqual(games[0]['status'],'final');self.assertFalse(quotes)
        e['status']['type']['completed']=False
        self.assertNotEqual(self.parse(body,game,dt.datetime(2026,12,20,tzinfo=UTC))[0][0]['status'],'final')

    def test_repeated_refresh_keeps_original_receipt_and_no_extra_request(self):
        game,body=sample()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            save(root/'docs/nfl/data/schedule_2026.json',{'generated_at':NOW.isoformat(),'source':'nflverse','games':[{'game_id':game['game_id'],'home':game['home'],'away':game['away'],'kickoff_utc':game['start'],'status':'scheduled'}]})
            calls=[]
            def fetch(url):calls.append(url);return copy.deepcopy(body)
            first=refresh(root,NOW,fetch);second=refresh(root,NOW+dt.timedelta(minutes=1),fetch)
            self.assertEqual(len(calls),1);self.assertEqual(first['quotes'],second['quotes'])
            self.assertEqual(second['request_count'],0);self.assertEqual(second['paid_requests'],0)
            self.assertTrue((root/PATH).exists())

    def test_american_price_validation(self):
        for x in (True,1.9,0,None):self.assertIsNone(decimal_odds(x))
        self.assertEqual(decimal_odds(-200),1.5)

    def test_failed_receipt_stays_visible_during_request_cooldown(self):
        game,_=sample()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            save(root/'docs/nfl/data/schedule_2026.json',{'generated_at':NOW.isoformat(),'games':[{'game_id':game['game_id'],'home':game['home'],'away':game['away'],'kickoff_utc':game['start'],'status':'scheduled'}]})
            calls=[]
            def fail(url):calls.append(url);raise OSError('offline')
            first=refresh(root,NOW,fail);second=refresh(root,NOW+dt.timedelta(minutes=1),fail)
            self.assertEqual(first['errors'],second['errors'])
            self.assertEqual(first['requests'],second['requests'])
            self.assertEqual(len(calls),1)

    def test_old_pending_recovery_cannot_starve_current_dates(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);nba=[];nfl=[];entries={}
            for offset in range(-14,3):
                start=(NOW+dt.timedelta(days=offset)).isoformat();gid=str(401900000+offset)
                nba.append({'id':gid,'start':start,'home_abbreviation':'BOS','away_abbreviation':'NYK','status':'scheduled'})
                nid='2026_'+str(offset+30)+'_SEA_PHI'
                nfl.append({'game_id':nid,'kickoff_utc':start,'home':'PHI','away':'SEA','status':'scheduled'})
                for sport,identifier in [('NBA',gid),('NFL',nid)]:
                    entries[sport+identifier]={'forecast':{'sport':sport,'game_id':identifier},'final_original':None}
            save(root/'docs/nba_schedule.json',{'generated_at':NOW.isoformat(),'games':nba})
            save(root/'docs/nfl/data/schedule_2026.json',{'generated_at':NOW.isoformat(),'games':nfl})
            save(root/'data/game_predictions/evidence.json',{'entries':entries})
            report=refresh(root,NOW,lambda _: {'events':[]})
            self.assertLessEqual(report['request_count'],12)
            self.assertIn('NBA:2026-12-18',report['requests'])
            self.assertIn('NFL:2026-12-20',report['requests'])
            self.assertLessEqual(sum(key.split(':')[1]<'2026-12-17' for key in report['requests']),4)

    def test_real_response_clock_cannot_backdate_a_quote_across_kickoff(self):
        game,body=sample();game['start']=(NOW+dt.timedelta(seconds=1)).isoformat();body['events'][0]['date']=game['start']
        class Clock(dt.datetime):
            current=NOW
            @classmethod
            def now(cls,tz=None):return cls.current
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            save(root/'docs/nfl/data/schedule_2026.json',{'generated_at':NOW.isoformat(),'games':[{'game_id':game['game_id'],'home':game['home'],'away':game['away'],'kickoff_utc':game['start'],'status':'scheduled'}]})
            def fetch(_):Clock.current=NOW+dt.timedelta(seconds=2);return body
            with patch('game_predictions.feeds.dt.datetime',Clock):report=refresh(root,fetch=fetch)
            self.assertFalse(report['quotes'])
            self.assertEqual(next(iter(report['games'].values()))['observed_at'],Clock.current.isoformat())

    def test_twelve_recent_requests_cap_survives_another_invocation(self):
        game,_=sample()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            save(root/'docs/nfl/data/schedule_2026.json',{'generated_at':NOW.isoformat(),'games':[{'game_id':game['game_id'],'home':game['home'],'away':game['away'],'kickoff_utc':game['start'],'status':'scheduled'}]})
            save(root/PATH,{'schema':'DAMES_GAME_OBSERVATIONS_V1','games':{},'quotes':[],
                'requests':{'NBA:2026-12-'+str(i+1).zfill(2):{'at':NOW.isoformat(),'status':'observed'} for i in range(12)}})
            calls=[]
            report=refresh(root,NOW+dt.timedelta(minutes=1),lambda u:calls.append(u))
            self.assertEqual(report['request_count'],0);self.assertFalse(calls)

if __name__=='__main__':unittest.main()
