import datetime as dt
import unittest
from learning import nba_combined_goblin_archive as m

NOW=dt.datetime.fromisoformat("2026-12-20T17:30:00+00:00")
TIP="2026-12-20T18:00:00+00:00"

def fixture():
    source=dict(id="offer-1",game_id="401123456",player_id="42",
                stat="PTS",start=TIP,line=5,side="More")
    vector=dict(source,game=source["game_id"],council_status="eligible",
                models=dict(A=6,B=4,C=5,D=8,E=7),
                vector_saved_at=NOW.isoformat(),vector_digest="vector-receipt")
    display=dict(source,tier="goblin",display_version_id="display-version",
                 projection=7,original_forecast_at=NOW.isoformat())
    council=dict(current=[vector],prediction_view={"predictions":[display]})
    ledger=dict(predictions=[{"id":"offer-1","candidate":source}],
        display_versions=[{"id":"display-version","candidate":source,
                           "model_evidence":{"forecast_captured_at":NOW.isoformat()}}],
        settlements=[dict(source,sport="NBA",status="pending")])
    return source,vector,council,ledger

class GoblinAllArmArchiveTests(unittest.TestCase):
    def test_first_display_stays_frozen_and_grades_all_point_forecasts(self):
        source,vector,council,ledger=fixture()
        archive,report=m.reconcile(council,ledger,[],NOW)
        self.assertEqual(report["frozen_offers"],1)
        final=NOW+dt.timedelta(hours=3)
        before=archive[source["id"]]["models"].copy()
        vector["models"]=dict(A=2,B=2,C=2,D=2,E=2)
        ledger["settlements"]=[dict(source,sport="NBA",status="win",actual=7)]
        archive,report=m.reconcile(council,ledger,list(archive.values()),final)
        self.assertEqual(archive[source["id"]]["models"],before)
        arms=report["games"][0]["arms"]
        self.assertTrue(all(a["point_graded"]==1 for a in arms.values()))
        self.assertEqual((arms["A"]["win"],arms["B"]["opposite_unoffered_no_decision"],
                          arms["C"]["at_line_no_decision"],arms["E"]["mean_absolute_error"]),(1,1,1,0))
        self.assertNotIn("loss",arms["B"])

    def test_requires_actual_pretip_display_and_exact_final(self):
        source,vector,council,ledger=fixture()
        self.assertEqual(m.reconcile(council,ledger,[],NOW+dt.timedelta(hours=2))[1]["frozen_offers"],0)
        council["prediction_view"]["predictions"][0]["display_version_id"]="missing"
        self.assertEqual(m.reconcile(council,ledger,[],NOW)[1]["withheld_current"],1)
        source,vector,council,ledger=fixture()
        archive,_=m.reconcile(council,ledger,[],NOW)
        ledger["settlements"]=[dict(source,sport="NBA",line=5.5,status="win",actual=7)]
        arm=m.reconcile(council,ledger,list(archive.values()),NOW)[1]["games"][0]["arms"]["A"]
        self.assertEqual((arm["settlement_unverified"],arm["point_graded"]),(1,0))
