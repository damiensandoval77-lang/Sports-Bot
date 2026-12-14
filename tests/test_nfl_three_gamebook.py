import copy,hashlib,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import verified_nfl_gamebook as b
import reconcile_nfl_picks as r
GAMES={'2026_10_BUF_NYJ':17,'2026_10_SEA_LV':16,'2026_10_MIN_GB':10}
class ThreeReviewedGamebooksTests(unittest.TestCase):
 def test_replay_only_reviewed_standard_outcomes_and_preserve_targets_and_injury_hold(self):
  root=ROOT/'docs/nfl/data';s={x['game_id']:x for x in json.loads((root/'schedule_2026.json').read_text())['games']}
  h=r.read_csv(root/r.ARCHIVE.name);before=copy.deepcopy(h)
  args=(r.verified_inactives(root),r.verified_zero_snaps(root),r.verified_full_game_scoring(root))
  with patch.object(b,'REVIEWED_GAMES',{k:v for k,v in b.REVIEWED_GAMES.items() if k not in GAMES}):
   boxes,bad=r.verified_boxscores(s,root/'boxscores');oldg,oldp,n=r.grade_finals(h,s,boxes,bad,*args)
  boxes,bad=r.verified_boxscores(s,root/'boxscores');newg,newp,m=r.grade_finals(h,s,boxes,bad,*args)
  key=lambda x:tuple(x.get(k) for k in r.KEY)
  old={key(x):x for x in oldg+oldp};new={key(x):x for x in newg+newp}
  self.assertEqual(n,m);self.assertEqual(set(old),set(new));self.assertEqual(h,before)
  # Complete primary fantasy components may already settle part of the
  # original 43-row recovery. Every original reviewed quote/outcome remains
  # pinned; only its still-pending subset may change in this source overlay.
  fixture=json.loads((ROOT/'tests/fixtures/nfl_reviewed_gamebook_settlements.json').read_text())
  reviewed={key(x):x for x in fixture['records'] if x['game_id'] in GAMES}
  self.assertEqual(len(reviewed),43)
  for game,count in GAMES.items():
   self.assertEqual(fixture['gamebook_transcription_sha256'][game],b.REVIEWED_GAMES[game]['sha'])
   self.assertEqual(sum(row['game_id']==game for row in reviewed.values()),count)
  for identity,expected in reviewed.items():
   self.assertIn(identity,new)
   for field in ('actual','result','won','grade_status'):self.assertEqual(new[identity][field],expected[field],(identity,field))
   frozen=hashlib.sha256(json.dumps({f:new[identity].get(f,'') for f in r.FIELDS},sort_keys=True,separators=(',',':')).encode()).hexdigest()
   self.assertEqual(frozen,expected['frozen_fields_sha256'],identity)
  for row in oldg:self.assertEqual(new[key(row)],row,'Previously graded outcome changed')
  changed=[(old[k],new[k]) for k in old if old[k]!=new[k]]
  unresolved=set(reviewed)&{key(row) for row in oldp}
  self.assertEqual({key(c) for a,c in changed},unresolved)
  for a,c in changed:
   self.assertEqual(c['odds_type'],'standard');self.assertTrue(c['target']!='TGT' or (c['game_id']=='2026_10_SEA_LV' and c['player_id']=='00-0040648'));self.assertEqual(c['grade_status'],'graded')
   self.assertNotEqual(c['player_id'],'00-0041511')
   for field in r.FIELDS:self.assertEqual(a.get(field),c.get(field),field)
  self.assertEqual(sum(x['odds_type']=='standard' for x in oldp)-sum(x['odds_type']=='standard' for x in newp),len(unresolved))
  held=[x for x in newp if x['game_id']=='2026_10_BUF_NYJ' and x['player_id']=='00-0041511' and x['odds_type']=='standard']
  self.assertEqual(len(held),4)
  self.assertNotIn('00-0041391',boxes['2026_10_BUF_NYJ']) # Defender not a fantasy candidate.
 def test_transcripts_and_exact_event_guards(self):
  root=ROOT/'docs/nfl/data';s={x['game_id']:x for x in json.loads((root/'schedule_2026.json').read_text())['games']}
  for game in GAMES:
   d=json.loads((root/'boxscores'/f'verified_gamebook_{game}.json').read_text())
   b.validate(d,s[game])
   with self.assertRaises(ValueError):b.validate(d,{**s[game],'status':'pre'})
   d['players'][0]['fumbles_lost']+=1
   with self.assertRaises(ValueError):b.validate(d,s[game])
if __name__=='__main__':unittest.main()
