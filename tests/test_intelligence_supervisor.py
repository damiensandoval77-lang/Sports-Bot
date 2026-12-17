import importlib.util
from pathlib import Path
from datetime import datetime,timezone,timedelta
import tempfile, json, unittest
spec=importlib.util.spec_from_file_location("supervisor",Path(__file__).resolve().parents[1]/"research/intelligence_supervisor.py")
s=importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
class SupervisorTests(unittest.TestCase):
    def test_separate_lines_and_missing(self):
        data={"cards":[{"sport":"NBA","stat":"PTS","line":12.5,"models":{"A":13},"chosen":"A","reasons":["thin edge","calibration pending","thin edge"]},{"sport":"NBA","stat":"PTS","line":None},{"sport":"NFL","stat":"REC","line":3.5,"models":{},"chosen":"A","reasons":[]}],"calibration":{"a":{"validated":False},"b":{"validated":True}},"markets":{}}
        r=s.predictions(data)
        self.assertEqual(r["line_cards"],2)
        self.assertEqual(r["no_line_cards"],1)
        self.assertEqual(r["uncalibrated_cards"],2)
        self.assertEqual(r["reason_counts"]["thin edge"],1)
        self.assertEqual(r["groups"]["NFL REC"]["missing_projection"],1)
        self.assertEqual(r["groups"]["NFL REC"]["unexplained_uncalibrated"],1)
        self.assertEqual(r["validated_cohorts"],1)
    def test_incident_memory_and_recovery(self):
        now=datetime.now(timezone.utc)
        d={"release":{"checks":{"capture":{"state":"DEGRADED","issues":["missing"]}}}}
        m={"release":{"ok":True,"sha256":"1"}}
        a=s.detect(d,m)
        first=s.remember({},a,d,m,now)
        repeated=s.remember(first,a,d,m,now+timedelta(minutes=1))
        self.assertEqual(repeated["incidents"]["release:capture"]["distinct_observations"],1)
        m["release"]["sha256"]="2"
        second=s.remember(repeated,a,d,m,now)
        self.assertEqual(second["incidents"]["release:capture"]["distinct_observations"],2)
        missing=s.remember(second,{}, {},{"release":{"ok":False}},now)
        self.assertEqual(missing["incidents"]["release:capture"]["state"],"UNVERIFIED")
        ready={"release":{"checks":{"capture":{"state":"READY"}}}}
        cleared=s.remember(second,{},ready,m,now)
        self.assertEqual(cleared["incidents"]["release:capture"]["state"],"CLEARED_FROM_REPORT")
        recur=s.remember(cleared,a,d,m,now)
        self.assertEqual(recur["incidents"]["release:capture"]["episodes"],2)
    def test_stale_inputs_and_capture_deadline(self):
        now=datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as p:
            root=Path(p)
            target=root/s.SOURCES["learning"]
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({"generated":(now-timedelta(hours=4)).isoformat(),"cards":[],"calibration":{},"markets":{}}))
            data,meta=s.read_sources(root,now)
            self.assertFalse(meta["learning"]["ok"])
            self.assertNotIn("learning",data)
        a=s.detect({"capture":{"games":[{"game_id":"a","capture_due":False,"standard_source_quotes":0},{"game_id":"b","capture_due":True,"standard_source_quotes":0}]}},{})
        self.assertNotIn("capture:a",a)
        self.assertIn("capture:b",a)
if __name__=="__main__": unittest.main()

class ComparisonHistoryTests(unittest.TestCase):
    def test_legacy_replay_requires_original_fingerprint_and_count(self):
        from hashlib import sha256
        from unittest.mock import patch
        from research import intelligence_comparison_history as history
        self.assertEqual(history.OLD,"d3539b1da1e5ca96a544ab9f44e604b910e85ef3")
        self.assertEqual(history.OLD_REPORT_SHA256,"90aee77d5480b3ab34889b39036b71214437283a023930d2ff0c5ac3255681cc")
        raw=b"original historical report"
        digest=sha256(raw).hexdigest()
        pending={"comparison:401910119":{"last_fingerprint":digest,"evidence":{"unresolved_quotes":6}},
                 "comparison:401910122":{"last_fingerprint":digest,"evidence":{"unresolved_quotes":4}},
                 "comparison:401910126":{"last_fingerprint":"b"*64,"evidence":{"unresolved_quotes":6}}}
        with patch.object(history,"OLD_REPORT_SHA256",digest):
            self.assertEqual(set(history.matching_legacy_incidents(pending,raw)),{"comparison:401910119"})
            self.assertEqual(history.matching_legacy_incidents(pending,raw+b"\n"),{})

    def test_exact_historical_receipt_closes_only_original_ids(self):
        from research.intelligence_comparison_history import recent_receipts
        now=datetime(2026,12,17,18,tzinfo=timezone.utc)
        uid="a"*64
        game={"game_id":"g","start":(now+timedelta(hours=1)).isoformat(),
              "source_quotes":1,"unresolved_quotes":0,"original_pretip_archive_proof":True,
              "resolved_quote_ids":[uid]}
        old={"incidents":{"comparison:g":{"state":"UNVERIFIED","source":"production",
            "last_seen":(now-timedelta(minutes=5)).isoformat(),
            "evidence":{"unresolved_quotes":1,"unresolved_quote_ids":[uid],"start":game["start"]}}}}
        report={"checked_at":now.isoformat(),"active_standard_source":{"errors":[],"games":[game]}}
        receipts=recent_receipts({},report,now)
        after=now+timedelta(hours=2)
        prod={"comparison_resolution_receipts":receipts,"active_standard_source":{"games":[]}}
        self.assertEqual(s.remember(old,{},{"production":prod},{"production":{"ok":True}},after)["incidents"]["comparison:g"]["state"],"CLEARED_FROM_REPORT")
        receipts["g"]["resolved_quote_ids"]=["b"*64]
        self.assertEqual(s.remember(old,{},{"production":prod},{"production":{"ok":True}},after)["incidents"]["comparison:g"]["state"],"UNVERIFIED")
        self.assertFalse(recent_receipts({},{"checked_at":now.isoformat(),"active_standard_source":{"errors":["bad"],"games":[game]}},now))
        self.assertFalse(recent_receipts({},{"checked_at":after.isoformat(),"active_standard_source":{"games":[game]}},after))
