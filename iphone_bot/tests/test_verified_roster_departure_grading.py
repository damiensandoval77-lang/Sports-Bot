"""Reviewed pretip departures exclude only the immutable former-team forecast."""
import copy
import datetime as dt
import json
from pathlib import Path
import unittest

from iphone_bot.grade_frozen_ai_forecasts import key, settle_predictions
from iphone_bot.verified_pretip_trade import verified_roster_departure_rows

FIXTURE=json.loads((Path(__file__).parent/"fixtures/nba_pretip_departures_20261213.json").read_text())
NOW=dt.datetime(2026,12,14,11,tzinfo=dt.timezone.utc)


class ReviewedDepartureGradingTests(unittest.TestCase):
    def setUp(self):
        self.original=copy.deepcopy(FIXTURE)
        self.predictions=self.original["predictions"]
        self.finals=self.original["final_rows"]
        self.evidence=self.original["reviewed_departures"]
        self.p=next(p for p in self.predictions if p["player_id"]=="1629008")
        self.receipt=next(r for r in self.evidence["roster_departures"]
                          if r["player_id"]==self.p["player_id"])

    def rows(self,predictions=None,finals=None,evidence=None):
        return verified_roster_departure_rows(
            self.predictions if predictions is None else predictions,
            self.finals if finals is None else finals,
            self.evidence if evidence is None else evidence,now=NOW)

    def test_exact_sixteen_original_forecasts_excluded_and_lawson_four_stay_pending(self):
        before=copy.deepcopy(self.original)
        transfers=self.rows()
        self.assertEqual(len(transfers),4)
        prior=self.original["prior_verified_records"]
        result=settle_predictions(self.predictions,self.finals,existing=prior,
                                 confirmed_transfers=transfers)
        self.assertEqual(result["new_transfers"],16)
        self.assertEqual(result["new_grades"],0)
        self.assertEqual(result["new_exclusions"],0)
        records={key(r):r for r in result["records"]}
        for saved in prior:self.assertEqual(records[key(saved)],saved)
        pending=[]
        for p in self.predictions:
            if key(p) not in records:
                pending.append(p)
                continue
            row=records[key(p)]
            self.assertEqual(row["status"],"EXCLUDED_VERIFIED_NONPARTICIPANT")
            for field in ("actual","error","absolute_error","minutes","betting_grade","line"):
                self.assertIsNone(row[field])
            for field in ("player_id","player","team","game","start","stat","captured_at","projection"):
                self.assertEqual(row[field],p[field])
            proof=row["verified_nonparticipation_evidence"]
            self.assertEqual(proof["original_start"],p["start"])
            self.assertEqual(proof["observed_at"],"2026-12-14T00:36:10.856301+00:00")
            self.assertEqual(row["source_game_id"],
                "0022600349" if p["team"]=="BKN" else "0022600354")
        self.assertEqual(len(pending),4)
        self.assertEqual({p["player_id"] for p in pending},{"1643133"})
        self.assertEqual(self.original,before)

    def test_future_or_at_tip_departure_cannot_exclude(self):
        for effective in (self.p["start"],"2026-12-13T21:00:00+00:00"):
            with self.subTest(effective=effective):
                self.receipt["effective_at"]=effective
                self.assertEqual(self.rows([self.p]),[])

    def test_wrong_player_id_name_or_former_team_cannot_exclude(self):
        for field,value in (("player_id","9999999"),("player","Different Player"),
                            ("departed_team","NOP")):
            with self.subTest(field=field):
                evidence=copy.deepcopy(self.evidence)
                target=next(r for r in evidence["roster_departures"] if r["player_id"]==self.p["player_id"])
                target[field]=value
                self.assertEqual(self.rows([self.p],evidence=evidence),[])

    def test_unreviewed_missing_or_future_observation_cannot_exclude(self):
        for mutate in (lambda e:e.update(status="UNVERIFIED"),
                       lambda e:e["roster_departures"].clear(),
                       lambda e:e["roster_departures"][0].update(observed_at="2026-12-15T00:00:00Z"),
                       lambda e:e["roster_departures"][0].update(sources=["https://example.com/trade"])):
            evidence={**self.evidence,"roster_departures":[copy.deepcopy(self.receipt)]}
            mutate(evidence)
            self.assertEqual(self.rows([self.p],evidence=evidence),[])

    def test_non_pregame_or_line_backed_original_is_not_reclassified(self):
        for change in ({"captured_at":self.p["start"]},{"is_pregame_prediction":False},{"line":10.5}):
            with self.subTest(change=change):
                self.assertEqual(self.rows([{**self.p,**change}]),[])

    def test_final_proof_requires_both_exact_teams_and_date(self):
        bkn=[r for r in self.finals if r["source_game_id"]=="0022600349"]
        cases=[[],[r for r in bkn if r["team"]=="BOS"],
               [r for r in bkn if r["team"]=="BOS"]+[r for r in bkn if r["team"]=="BKN"][:4],
               [{**r,"date":"2026-12-12"} for r in bkn],
               [{**r,"opponent":"MIL"} for r in bkn],
               [{**r,"final_confirmed":False} for r in bkn],
               [{**r,"source":"UNVERIFIED"} for r in bkn],
               [{**r,"source_game_id":"wrong"} for r in bkn],
               [{**r,"MIN":None} for r in bkn]]
        for rows in cases:
            with self.subTest(rows=rows[:1]):self.assertEqual(self.rows([self.p],finals=rows),[])

    def test_played_or_explicit_dnp_on_former_team_blocks_exclusion(self):
        base=next(r for r in self.finals if r["team"]=="BKN")
        for conflict in ({**base,"player":self.p["player"],"nba_person_id":self.p["player_id"]},
                         {**base,"player":self.p["player"],"dnp_final_verified":True,"dnp_reason":"INACTIVE"},
                         {**base,"player":"Different Spelling","nba_person_id":self.p["player_id"]}):
            with self.subTest(conflict=conflict):
                self.assertEqual(self.rows([self.p],finals=self.finals+[conflict]),[])

    def test_conflicting_destinations_or_verified_return_do_not_authorize_exclusion(self):
        for change in ({"destination_team":"LAL"},
                       {"departed_team":"NOP","destination_team":"BKN","effective_at":"2026-12-12T12:00:00Z"}):
            evidence=copy.deepcopy(self.evidence)
            evidence["roster_departures"].append({**self.receipt,**change})
            self.assertEqual(self.rows([self.p],evidence=evidence),[])

    def test_conflicting_final_event_ids_fail_closed(self):
        rows=[r for r in self.finals if r["source_game_id"]=="0022600349"]
        self.assertEqual(self.rows([self.p],finals=rows+[
            {**r,"source_game_id":"0022600999"} for r in rows]),[])

    def test_conflicting_receipt_names_fail_closed_in_both_input_orders(self):
        wrong={**self.receipt,"player":"Different Player"}
        for receipts in ([self.receipt,wrong],[wrong,self.receipt]):
            evidence={**self.evidence,"roster_departures":receipts}
            self.assertEqual(self.rows([self.p],evidence=evidence),[])

    def test_transfer_evidence_cannot_spill_into_wrong_id_or_earlier_tip(self):
        self.receipt["effective_at"]="2026-12-13T18:30:00+00:00"
        early={**self.p,"start":"2026-12-13T18:00:00+00:00"}
        wrong_id={**self.p,"player_id":"9999999"}
        predictions=[early,self.p,wrong_id]
        transfers=self.rows(predictions)
        self.assertEqual(len(transfers),1)
        result=settle_predictions(predictions,self.finals,confirmed_transfers=transfers)
        self.assertEqual(result["new_transfers"],1)
        self.assertEqual([key(r) for r in result["records"]],[key(self.p)])

    def test_conflicting_transfer_proofs_do_not_select_a_favorable_exclusion(self):
        transfers=self.rows([self.p])
        conflict=copy.deepcopy(transfers[0]);conflict["source_game_id"]="0022600999"
        self.assertEqual(settle_predictions([self.p],self.finals,
            confirmed_transfers=transfers+[conflict])["records"],[])


if __name__=="__main__":unittest.main()
