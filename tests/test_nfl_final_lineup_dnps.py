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

class ConfirmedInvalidFixtures(unittest.TestCase):
    def test_each_confirmation_requires_matching_final_and_reviewed_scope(self):
        import json
        from reconcile_nfl_picks import (conflict_scopes,verified_boxscores,confirmed_misassignments,
                                         read_csv,CONFLICT)
        root=Path(__file__).resolve().parents[1]/"docs/nfl/data"
        schedule={g["game_id"]:g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
        pending=[r for r in read_csv(root/"pp_grading_pending_2026.csv") if r["grade_status"]==CONFLICT]
        scopes=conflict_scopes(root,schedule)
        boxes,invalid=verified_boxscores(schedule,root/"boxscores")
        review=lambda rows:confirmed_misassignments(rows,scopes,schedule,boxes,invalid)
        result=review(pending)
        self.assertEqual(len(result),24)
        self.assertEqual(len({(r["player_id"],r["game_id"]) for r in result}),6)
        self.assertTrue(all(r["game_id"]!=r["verified_game_id"] for r in result))
        self.assertTrue(all(not r["result"] and not r["won"] and not r["actual"] for r in pending))
        row=pending[0]
        item=review([row])[0]
        self.assertFalse(review([dict(row,line="979")]))
        with self.assertRaises(ValueError):review([row,row])
        with self.assertRaises(ValueError):review([dict(row,won="1")])
        actual=boxes[item["verified_game_id"]].pop(item["player_id"])
        self.assertFalse(review([row]))
        boxes[item["verified_game_id"]][item["player_id"]]=dict(actual,team=row["team"])
        self.assertFalse(review([row]))
