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
    def test_compound_requires_independent_identity_and_distinct_initial(self):
        from recover_nfl_final_lineup_dnps import distinguish_compounds
        book=self.fixture()
        player={"display_name":"Wan'Dale Robinson","gsis_id":"one"}
        entry=book["lineups"]["TEN"]["substitutions"][0]
        entry.update(name="D.Martin-Robinson",number=88)
        row=dict(team="TEN",full_name="David Martin-Robinson",status="ACT",gsis_id="two",jersey_number="88")
        for data in [[],[row,row],[dict(row,gsis_id="one")],[dict(row,jersey_number="89")]]:
            self.assertFalse(no_participation(book,distinguish_compounds(player,book,data)))
        self.assertTrue(no_participation(book,distinguish_compounds(player,book,[row])))
        entry.update(name="W.Martin-Robinson")
        self.assertFalse(no_participation(book,distinguish_compounds(player,book,[dict(row,full_name="Will Martin-Robinson")])))
    def test_wrong_team_holds_do_not_grade_on_other_team_or_inactive_status(self):
        import json
        from reconcile_nfl_picks import conflict_scopes,grade_finals
        root=Path(__file__).resolve().parents[1]/"docs/nfl/data"
        schedule={r["game_id"]:r for r in json.loads((root/"schedule_2026.json").read_text())["games"]}
        held=conflict_scopes(root,schedule)
        self.assertEqual(len(held),24)
        k=next(iter(held))
        row=dict(zip(("game_id","player_id","team","target","line","pick","captured_at"),k))
        row.update(odds_type="standard",player=held[k][0])
        grades,pending,_=grade_finals([row],schedule,{k[0]:{}},set(),{k[:2]},conflicts=held)
        self.assertFalse(grades)
        self.assertEqual(pending[0]["grade_status"],"quarantined_team_conflict")
        self.assertFalse(pending[0]["result"])
if __name__=="__main__":unittest.main()
