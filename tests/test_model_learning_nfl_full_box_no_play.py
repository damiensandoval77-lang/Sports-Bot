"""Research-only no-play exclusions from complete published NFL boxscores."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from learning import nfl_final_markets as f
from learning.feeds import stamp
from scripts.nfl_verified_participation import SCHEMA,REGISTRY_SOURCE,SNAP_SOURCE

GID="2026_15_BAL_PIT"
START="2026-12-20T18:00:00+00:00"
OBS="2026-12-22T12:20:45+00:00"
NOW=stamp("2026-12-22T19:25:00+00:00")
GAME={"game_id":GID,"week":15,"away":"BAL","home":"PIT","away_score":24,"home_score":17,
      "kickoff_utc":START,"status":"final"}
def player(pid,club,**kw):
    return {"player_id":pid,"player":"Test "+pid,"team":club,"receptions":0,"receiving_yards":0,
            "receiving_tds":0,"attempts":0,"targets":0,"carries":0,"completions":0,"passing_yards":0,**kw}
def snap(pid,club):
    return {"schema":SCHEMA,"season":2026,"week":15,"game_id":GID,"player_id":pid,
            "pfr_player_id":"Example01","team":club,"opponent":"PIT","offense_snaps":12,
            "identity_source":REGISTRY_SOURCE,"snap_source":SNAP_SOURCE,
            "identity_sha256":"a"*64,"snap_sha256":"b"*64}
A="00-0000001"; B="00-0000002"; C="00-0000003"; D="00-0000004"; E="00-0000005"
F="00-0000006"
KEY=lambda pid:("NFL",GID,stamp(START),"BAL",pid,"Longest Reception")
class FullNFLBoxscoreNoPlay(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.docs=Path(self.tmp.name);self.root=self.docs/"nfl/data/boxscores";self.root.mkdir(parents=True)
        self.manifest={"season":2026,"source":"nflverse stats_player_week_2026.parquet",
                       "updated_at":OBS,"game_ids":[GID],"games_with_stats":1}
        self.box={k:v for k,v in GAME.items() if k not in ("kickoff_utc","status")}
        self.box["players"]=[player(A,"BAL",carries=2),
            player(B,"BAL",offensive_participation=snap(B,"BAL")),
            player(C,"BAL",receptions=3,receiving_yards=40,targets=4),
            player(D,"BAL",attempts=4,completions=3,passing_yards=40),
            player(E,"BAL"),player(F,"PIT",carries=1)]
    def run_check(self):
        (self.root/"manifest.json").write_text(json.dumps(self.manifest))
        (self.root/"week_15.json").write_text(json.dumps({"season":2026,"week":15,"games":[self.box]}))
        with patch.object(f,"DOCS",self.docs):
            return f.final_no_play({}, {GID:GAME}, NOW)
    def test_reconciled_positive_participation_explicit_zero_is_excluded(self):
        result=self.run_check()
        self.assertIn(KEY(A),result);self.assertIn(KEY(B),result)
        self.assertNotIn(KEY(C),result);self.assertNotIn(KEY(E),result)
        self.assertNotIn(KEY("00-0999999"),result)
        self.assertTrue(all(x[-1]=="Longest Reception" for x in result))
    def test_fail_closed_on_incomplete_or_mismatched_finals(self):
        original=copy.deepcopy(self.box)
        for mutate in (
            lambda b:b["players"][2].update(receptions=2),
            lambda b:b["players"][2].update(receiving_yards=39),
            lambda b:b["players"][2].update(receptions=None),
            lambda b:b["players"].append(copy.deepcopy(b["players"][0])),
            lambda b:b.update(away_score=99)):
            self.box=copy.deepcopy(original);mutate(self.box)
            self.assertNotIn(KEY(A),self.run_check())
        self.box=copy.deepcopy(original)
        self.manifest["updated_at"]="2026-12-20T17:59:00+00:00"
        self.assertFalse(self.run_check())
    def test_no_fabricated_snap_or_missing_count(self):
        self.box["players"][1]["offensive_participation"]["player_id"]="00-0999999"
        self.assertNotIn(KEY(B),self.run_check())
        self.box["players"][0]["receptions"]=None
        self.assertNotIn(KEY(A),self.run_check())
if __name__=="__main__":unittest.main()
