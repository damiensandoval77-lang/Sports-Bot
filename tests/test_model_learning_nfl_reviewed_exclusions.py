import copy,json,tempfile,unittest
from pathlib import Path
from learning import nfl_reviewed_research_exclusions as r
from learning.feeds import stamp
NOW=stamp("2026-12-22T19:45:00+00:00")
ROOT=Path(__file__).resolve().parents[1]
ROWS=json.loads("[{\"player_id\":\"00-0040122\",\"team\":\"LV\",\"receptions\":4,\"receiving_yards\":86,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":1},{\"player_id\":\"00-0039338\",\"team\":\"LV\",\"receptions\":9,\"receiving_yards\":110,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0040650\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0037304\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0037093\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0037487\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0039407\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0041562\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":17,\"passing_yards\":224,\"receiving_tds\":0},{\"player_id\":\"00-0034759\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0039066\",\"team\":\"LV\",\"receptions\":2,\"receiving_yards\":18,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0040878\",\"team\":\"LV\",\"receptions\":0,\"receiving_yards\":0,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":0},{\"player_id\":\"00-0038563\",\"team\":\"LV\",\"receptions\":2,\"receiving_yards\":10,\"completions\":0,\"passing_yards\":0,\"receiving_tds\":1}]")
class ReviewedResearchExclusions(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.doc=json.loads((ROOT/"docs/nfl/data/boxscores"/r.FILE).read_text())
        self.games={x["game_id"]:{k:x[k] for k in ("game_id","week","away","home","away_score","home_score","kickoff_utc")}
                    | {"status":"final"} for x in self.doc["records"]}
        self.manifest={"season":2026,"source":"nflverse stats_player_week_2026.parquet",
                       "updated_at":"2026-12-22T12:20:45+00:00","game_ids":["2026_15_DEN_LV"]}
        self.box={k:v for k,v in self.games["2026_15_DEN_LV"].items() if k not in ("kickoff_utc","status")}
        self.box["players"]=copy.deepcopy(ROWS)
    def run_check(self,now=NOW):
        (self.root/r.FILE).write_text(json.dumps(self.doc))
        (self.root/"manifest.json").write_text(json.dumps(self.manifest))
        (self.root/"week_15.json").write_text(json.dumps({"season":2026,"week":15,"games":[self.box]}))
        return r.reviewed_exclusions(self.games,now,self.root)
    def test_exact_scopes_and_reasons(self):
        result=self.run_check()
        self.assertEqual(len(result),5)
        self.assertEqual(sorted(result.values()),["EXCLUDED_VERIFIED_NONPARTICIPANT","NFL_VERIFIED_INACTIVE",
                         "NFL_VERIFIED_INACTIVE","NFL_VERIFIED_INACTIVE","VERIFIED_NO_QUALIFYING_PLAY"])
        self.assertTrue(all(k[-1] in ("FG Made","Kicking Points","Longest Reception") for k in result))
    def test_tamper_and_wrong_fixture_cannot_exclude(self):
        original=copy.deepcopy(self.doc)
        self.doc["records"][0]["market"]="REC_YDS"
        self.assertEqual(self.run_check(),{})
        self.doc=original
        self.games["2026_15_BAL_PIT"]["home_score"]=99
        self.assertEqual(len(self.run_check()),3)
        self.assertEqual(self.run_check(stamp("2026-12-20T17:00:00Z")),{})
    def test_nailor_requires_complete_independent_receiving_allocation(self):
        self.box["players"][0]["receptions"]=None
        result=self.run_check()
        self.assertEqual(len(result),4)
        self.assertNotIn("VERIFIED_NO_QUALIFYING_PLAY",result.values())
        self.box["players"]=copy.deepcopy(ROWS)
        self.box["players"].append({"player_id":"00-0037291","team":"LV","receptions":1,
                                    "receiving_yards":5,"receiving_tds":0,"completions":0,"passing_yards":0})
        self.assertEqual(len(self.run_check()),4)
if __name__=="__main__":unittest.main()
