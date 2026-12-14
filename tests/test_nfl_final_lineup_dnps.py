import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from recover_nfl_final_lineup_dnps import parse_entries,lineups_valid,no_participation
class LineupTests(unittest.TestCase):
    def test_lineup_player_wrap_and_name(self):
        self.assertEqual(parse_entries("RB 23 D.Montgomery, QB 9 M.Stafford WR 18 J.Smith Jr.")[0]["name"],"D.Montgomery")
        self.assertEqual(len(parse_entries("WR 18 J.Smith Jr. 3QB 15 J.Brissett")),2)
    def fixture(self):
        side={"starters":[dict(number=i,name=f"A.Test",position="WR") for i in range(22)],
              "substitutions":[dict(number=i,name="B.Peer",position="WR") for i in range(22,46)],
              "did_not_play":[],"not_active":[]}
        return {"lineups":{"JAX":side,"TEN":{k:[dict(x) for x in v] for k,v in side.items()}}}
    def test_only_complete_rosters_allow_nonparticipation(self):
        book=self.fixture()
        identity={"display_name":"David Montgomery","last_name":"Montgomery"}
        self.assertTrue(lineups_valid(book))
        self.assertTrue(no_participation(book,identity))
        book["lineups"]["TEN"]["substitutions"][0]["name"]="D.Montgomery"
        self.assertFalse(no_participation(book,identity))
        book["lineups"]["TEN"]["substitutions"].pop()
        self.assertFalse(lineups_valid(book))
    def test_same_surname_different_initial_is_not_same_player(self):
        book=self.fixture()
        identity={"display_name":"Wan'Dale Robinson","last_name":"Robinson"}
        entry=book["lineups"]["TEN"]["substitutions"][0]
        entry["name"]="M.Robinson"
        self.assertTrue(no_participation(book,identity))
        for name in ("W.Robinson","Wa.Robinson","Robinson","William Robinson"):
            entry["name"]=name
            self.assertFalse(no_participation(book,identity))
if __name__=="__main__":unittest.main()
