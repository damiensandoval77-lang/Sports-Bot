"""NFL Goblin source validation: no inferred direction or extra provider request."""
import csv
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from iphone_bot import nfl_goblin_source as g

NOW=dt.datetime(2026,12,19,20,5,tzinfo=dt.timezone.utc)
CAP="2026-12-19T20:00:00+00:00"
TIP="2026-12-19T22:00:00+00:00"


def fixture():
    p=dict(schema=g.SCHEMA,source="prizepicks_partner",sport="NFL",period="full_game",
        provider_projection_id="10",provider_player_id="11",provider_game_id="provider-event",
        provider_team="SEA",provider_start_time=TIP,stat="Receptions",line=3.5,
        observed_at=CAP,provider_updated_at=CAP,sides=["More"],
        source_proof={"odds_type":"goblin","allowed_wager_types":"over"},
        scope=dict(single_player=True,pre_game=True,full_game=True,promo=False))
    p["sha256"]=g.digest(p)
    ev=dict(game_id="2026_15_SEA_PHI",player_id="00-123",team="SEA",opponent="PHI",target="REC",
        provider_game_id="provider-event",provider_start_time=TIP,captured_at=CAP,original_line=3.5,
        goblin_source_receipt=p)
    row={**{k:ev[k] for k in ("game_id","player_id","team","opponent","target","provider_game_id","provider_start_time","captured_at")},
         "provider_team":"SEA","projection_id":"10","stat":"Receptions","line":"3.5","odds_type":"goblin",
         "matchup_evidence":json.dumps(ev)}
    game=dict(game_id=row["game_id"],home="PHI",away="SEA",kickoff_utc=TIP,status="scheduled")
    return row,game


class NFLGoblinSourceTests(unittest.TestCase):
    def test_actual_offered_side_binds_to_exact_original_contract(self):
        row,game=fixture()
        offer,reason=g.validate(row,game,NOW)
        self.assertIsNone(reason)
        self.assertEqual(offer["sides"],["More"])
        for changed in (dict(line="4.5"),dict(team="PHI"),dict(projection_id="other"),dict(matchup_evidence="{}")):
            self.assertIsNone(g.validate({**row,**changed},game,NOW)[0])
        self.assertIsNone(g.validate(row,{**game,"kickoff_utc":"2026-12-19T23:00:00Z"},NOW)[0])
        self.assertIsNone(g.validate(row,game,dt.datetime(2026,12,19,22,tzinfo=dt.timezone.utc))[0])

    def test_current_snapshot_counts_and_no_prediction_promotion(self):
        row,game=fixture()
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);dest=root/"docs/nfl/data";dest.mkdir(parents=True)
            (dest/"schedule_2026.json").write_text(json.dumps({"games":[game]}))
            (dest/"latest_2026.json").write_text(json.dumps(dict(season=2026,captured_at=CAP,rows=1,files=["latest_2026_00.csv"])))
            with (dest/"latest_2026_00.csv").open("w",newline="") as stream:
                w=csv.DictWriter(stream,fieldnames=list(row));w.writeheader();w.writerow(row)
            report=g.coverage(root,NOW)
            self.assertEqual(report["verified_sides"],1)
            self.assertEqual(report["eligible"],0)
            self.assertEqual(report["status"],"verified_source_awaiting_nfl_model_evaluation")
            self.assertEqual(g.coverage(root,NOW+dt.timedelta(hours=1))["status"],"stale")
