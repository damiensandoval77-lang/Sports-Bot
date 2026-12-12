"""Focused pre-kickoff receipt and output safety tests."""
import csv
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nfl_receiving_prospective_shadow as shadow


class ShadowTests(unittest.TestCase):
    at = datetime(2026,12,12,17,tzinfo=timezone.utc)
    digest = "c"*64
    commit = "a"*40

    def make_rows(self, records):
        s=io.StringIO()
        fields=("captured_at","game_id","season","week","player_id","target","odds_type","line","proj","pick","team","opponent")
        w=csv.DictWriter(s,fieldnames=fields)
        w.writeheader()
        w.writerows(records)
        return gzip.compress(s.getvalue().encode())

    def data(self, records=None):
        default=dict(captured_at=(self.at-timedelta(days=2)).isoformat(),game_id="2026_14_A_B",
                     season=2026,week=14,player_id="known",target="REC_YDS",odds_type="standard",
                     line="65.5",proj=68.0,pick="More",team="B",opponent="A")
        schedule={"season":2026,"generated_at":(self.at-timedelta(hours=3)).isoformat(),
                  "games":[dict(game_id=default["game_id"],season=2026,week=14,status="scheduled",
                                kickoff_utc=(self.at+timedelta(hours=2)).isoformat(),home="A",away="B")]}
        items=[default] if records is None else [{**default,**r} for r in records]
        return {"schedule_2026.json":json.dumps(schedule).encode(),
                "frozen_pick_history_2026.csv.gz":self.make_rows(items),
                **{n:b"x" for n in shadow.SOURCE_FILES}}

    def test_preflight_is_redacted_and_archived_age_is_reported(self):
        p=shadow.preflight(self.data(),self.at)
        self.assertEqual(p["exact_standard_receiving_quotes"],1)
        self.assertEqual(p["newest_quote_age_hours"],48)
        self.assertEqual(p["captured_forecasts"],0)
        self.assertNotIn("known",str(p))

    def test_only_newest_exact_standard_receiving(self):
        p=self.data([{},{"target":"RUSH_YDS"},{"odds_type":"goblin"},
                     {"captured_at":(self.at-timedelta(hours=10)).isoformat(),"line":"66.5"}])
        _,desired=shadow.schedule(p["schedule_2026.json"],self.at)
        r=shadow.exact_quotes(p["frozen_pick_history_2026.csv.gz"],desired,self.at)
        self.assertEqual([x["line"] for x in r],["66.5"])

    def test_untrusted_future_and_conflicting_quote_rejected(self):
        for r in ([{"captured_at":(self.at+timedelta(minutes=1)).isoformat()}],
                  [{},{"line":"70.5"}]):
            with self.subTest(r=r),self.assertRaises(shadow.ShadowBlocked):
                shadow.preflight(self.data(r),self.at)

    def test_no_stale_schedule_and_no_past_game(self):
        d=self.data()
        with self.assertRaises(shadow.ShadowBlocked):
            shadow.preflight(d,self.at+timedelta(days=3))
        later=self.at+timedelta(hours=3)
        self.assertEqual(shadow.preflight(d,later)["exact_standard_receiving_quotes"],0)

    def test_moved_source_and_old_receipt_rejected(self):
        d=self.data()
        receipt=shadow.receipt_for(self.commit,d,self.at)
        with self.assertRaisesRegex(shadow.ShadowBlocked,"receipt_hash"):
            shadow.verify_receipt(receipt,{**d,"players.csv":b"changed"},self.at+timedelta(minutes=1))
        with self.assertRaisesRegex(shadow.ShadowBlocked,"stale_or_future"):
            shadow.verify_receipt(receipt,d,self.at+timedelta(hours=3))

    def test_no_line_means_no_source_processing_and_no_output(self):
        d=self.data([])
        receipt=shadow.receipt_for(self.commit,d,self.at)
        with patch.object(shadow.chain,"coverage_rows",side_effect=AssertionError):
            p=shadow.capture_payload(receipt,d,self.at+timedelta(minutes=1),self.digest)
        self.assertEqual(p["forecasts"],[])

    def test_full_payload_separates_receipt_frozen_quote_and_capture_time(self):
        d=self.data()
        receipt=shadow.receipt_for(self.commit,d,self.at)
        at=self.at+timedelta(minutes=1)
        params={"pass_volume":36,"target_share":.25,"catch_rate":.6,"yards_per_catch":12}
        feature=(params,{**params,"pass_volume":40},[30,40],[40,41],[11,12]),None
        with patch.object(shadow.chain,"coverage_rows",return_value=({}, {}, {})),patch.object(
                shadow.chain,"features",return_value=feature) as fit:
            p=shadow.capture_payload(receipt,d,at,self.digest)
        self.assertEqual(fit.call_args.args[0],at)
        self.assertEqual(p["aggregate"]["captured_forecasts"],1)
        self.assertEqual(p["captured_at"],at.isoformat())
        self.assertEqual(p["quote_scope"],"ARCHIVED_STANDARD_NOT_CURRENT_ODDS")
        self.assertNotEqual(p["forecasts"][0]["captured_at"],p["captured_at"])
        self.assertEqual(p["model_bundle_sha256"],self.digest)
        self.assertEqual(len(p["forecasts"][0]["arms"]),6)
        for arm in p["forecasts"][0]["arms"].values():
            self.assertEqual(arm["more_count"]+arm["push_count"]+arm["less_count"],p["forecast_draws"])

    def test_private_guard_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            repo=root/"repo";repo.mkdir()
            dest=root/"receipts"; dest.mkdir(mode=0o700)
            self.assertEqual(shadow.private(dest,repo),dest.resolve())
            with self.assertRaises(shadow.ShadowBlocked):
                shadow.private(repo,repo)
            out=dest/"capture"
            shadow.write_once(out,b"first")
            with self.assertRaises(shadow.ShadowBlocked):
                shadow.write_once(out,b"second")
            self.assertEqual(out.read_bytes(),b"first")
            self.assertEqual(os.stat(out).st_mode & 0o777,0o600)


if __name__=="__main__":
    unittest.main()
