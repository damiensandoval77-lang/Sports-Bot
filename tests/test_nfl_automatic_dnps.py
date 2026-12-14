"""Test automation using reviewed source-shape fixtures without network requests."""
import copy
import csv
import io
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import nfl_reviewed_dnp as d
import recover_nfl_explicit_dnps as a
from reconcile_nfl_picks import grade_finals

ROOT = Path(__file__).resolve().parents[1]/"docs/nfl/data"

def csv_bytes(rows):
    f=io.StringIO()
    w=csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return f.getvalue().encode()

class AutomaticDNPTests(unittest.TestCase):
    def setUp(self):
        self.reviewed = json.loads((ROOT/d.FILENAME).read_text())["records"][0]
        self.schedule = {g["game_id"]:g for g in json.loads((ROOT/"schedule_2026.json").read_text())["games"]}
        self.gid = self.reviewed["game_id"]
        self.pid = self.reviewed["player_id"]
        self.registry = [self.reviewed["identity_row"]]
        self.snap = self.reviewed["snap_row"]
        game = self.schedule[self.gid]
        # Complete fictional peer identities merely exercise the coverage gate;
        # the candidate itself retains the real checked-in receipt fields.
        self.snaps = [self.snap] + [{**self.snap, "team":team, "pfr_player_id":f"test-{team}-{i}"}
                       for team in (game["home"],game["away"]) for i in range(25)]
        self.pending = [{**m, **{k:self.reviewed[k] for k in ("game_id","player_id","player","team")},
                         "odds_type":"standard","grade_status":"player_not_in_verified_boxscore"}
                        for m in self.reviewed["standard_markets"]]
        self.previous={"schema":d.AUTO_SCHEMA,"season":2026,"records":[]}

    def build(self, **kw):
        args=dict(pending=self.pending,schedule=self.schedule,boxes={self.gid:{}},invalid=set(),
                  registry_bytes=csv_bytes(self.registry),snap_bytes=csv_bytes(self.snaps),previous=self.previous)
        args.update(kw)
        return a.build(**args)

    def test_explicit_receipt_grades_void_and_idempotence(self):
        result=self.build()
        self.assertEqual(len(result["records"]),1)
        scopes=d.validate_document(result,self.schedule,d.AUTO_SCHEMA)
        self.assertEqual(len(scopes),len(self.pending))
        grades,pending,_=grade_finals(self.pending,self.schedule,{self.gid:{}},set(),no_offense_dnp=scopes)
        self.assertEqual(len(grades),len(self.pending))
        self.assertFalse(pending)
        self.assertTrue(all(r["grade_status"]=="void_verified_no_offensive_snap" and r["won"]=="" for r in grades))
        self.assertEqual(self.build(previous=result),result)

    def test_no_missing_zero_or_ambiguous_identity(self):
        for count in ("", "1", "0.5", "-1"):
            rows=[{**self.snap,"offense_snaps":count}]+self.snaps[1:]
            self.assertFalse(self.build(snap_bytes=csv_bytes(rows))["records"])
        self.assertFalse(self.build(snap_bytes=csv_bytes(self.snaps[1:]))["records"])
        self.assertFalse(self.build(snap_bytes=csv_bytes([self.snap]+self.snaps))["records"])
        ambiguous=self.registry+[{**self.registry[0],"gsis_id":"00-9999999"}]
        self.assertFalse(self.build(registry_bytes=csv_bytes(ambiguous))["records"])
        self.assertFalse(self.build(snap_bytes=csv_bytes([self.snap]))["records"])
        self.assertFalse(self.build(snap_bytes=csv_bytes([{**self.snap,"st_snaps":"0"}]+self.snaps[1:]))["records"])

    def test_no_fantasy_alts_postgame_or_conflicting_boxscore(self):
        for field,value in (("target","FPTS"),("odds_type","goblin"),("captured_at","2026-12-14T00:00:00Z")):
            rows=[{**r,field:value} for r in self.pending]
            self.assertFalse(self.build(pending=rows)["records"])
        self.assertFalse(self.build(boxes={self.gid:{self.pid:{"carries":1}}})["records"])
        self.assertFalse(self.build(invalid={self.gid})["records"])
        self.assertFalse(self.build(reviewed=[self.reviewed])["records"])
        changed=copy.deepcopy(self.schedule)
        changed[self.gid]["status"]="scheduled"
        self.assertFalse(self.build(schedule=changed)["records"])

if __name__=="__main__":
    unittest.main()
