"""No-token/network tests for secure private-to-public NFL snapshot transfer."""
import base64
import csv
import urllib.error
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from sync_private_nfl_snapshot import sync,validate_payload,resolve_source_commit,request_bytes,github_json,PrivateAccessRejected
COMMIT="a"*40
CAPTURE="2026-11-09T17:00:00+00:00"
NAME="latest_2026_00.csv"
def payload(rows=8,capture=CAPTURE):
    data=[]
    for i in range(rows):
        data.append(dict(captured_at=capture,game_id=f"g{i%2}",player_id=f"p{i}",
            target="REC_YDS",line="60.5",projection_id=f"quote{i}",
            pick="More",model_pct="58",odds_type="standard"))
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=list(data[0]))
    writer.writeheader();writer.writerows(data)
    manifest={"season":2026,"captured_at":capture,"rows":rows,"files":[NAME]}
    return {NAME:out.getvalue().encode(),
            "latest_2026.json":json.dumps(manifest).encode(),
            "nfl_capture_coverage.json":json.dumps({"schema":"NFL_CAPTURE_COVERAGE_V1",
                "captured_at":capture,"provider_standard_offers":rows,
                "matched_provider_standard_offers":rows,"model_supported_provider_standard_offers":rows,
                "verified_model_standard_rows":rows,"unmatched_provider_standard_offers":0,
                "identity_matched_provider_standard_offers":rows,"unmatched":[]}).encode()}
class TestNFLSync(unittest.TestCase):
    def audited_payload(self, checked="2026-11-09T18:00:00+00:00", pending=8):
        data=payload()
        manifest=json.loads(data["latest_2026.json"])
        manifest["health"]={"captured_at":CAPTURE,"rows":8,"games":2,"players":8,"ok":True}
        manifest["pipeline_health"]={"checked_at":checked,"latest_capture":CAPTURE,
            "status":"needs_review","grading":{"missing_lines":pending}}
        data["latest_2026.json"]=json.dumps(manifest).encode()
        return data

    def test_later_same_capture_audit_refreshes_only_metadata_after_exact_byte_proof(self):
        now=datetime(2026,11,9,21,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);old=self.audited_payload()
            sync(lambda n:old[n],out,source_commit=COMMIT,now=now)
            before=(out/NAME).read_bytes(); quote=(out/"standard_quote_only_2026.json").read_bytes()
            newer=self.audited_payload("2026-11-09T20:00:00+00:00",pending=12)
            fetched=[]
            def fetch(name):
                fetched.append(name);return newer[name]
            with patch("reconcile_nfl_picks.run") as archive:
                result=sync(fetch,out,source_commit=COMMIT,now=now)
                archive.assert_not_called()
            self.assertEqual(result["reason"],"health_metadata_refresh")
            self.assertIn(NAME,fetched)
            published=json.loads((out/"latest_2026.json").read_text())
            self.assertEqual(published["captured_at"],CAPTURE)
            self.assertEqual(published["pipeline_health"]["grading"]["missing_lines"],12)
            self.assertEqual((out/NAME).read_bytes(),before)
            self.assertEqual((out/"standard_quote_only_2026.json").read_bytes(),quote)
            self.assertFalse(sync(fetch,out,source_commit=COMMIT,now=now)["changed"])

    def test_health_refresh_rejects_invalid_chronology_or_capture_provenance(self):
        now=datetime(2026,11,9,21,tzinfo=timezone.utc)
        changes=[("pipeline_health","checked_at","2026-11-09T22:00:00+00:00"),
            ("pipeline_health","checked_at","2026-11-09T20:00:00"),
            ("pipeline_health","checked_at","2026-11-09T16:00:00+00:00"),
            ("pipeline_health","checked_at","2026-11-09T18:00:00+00:00"),
            ("pipeline_health","checked_at","2026-11-09T17:30:00+00:00"),
            ("pipeline_health","latest_capture","2026-11-09T18:30:00+00:00"),
            ("health","captured_at","2026-11-09T18:30:00+00:00"),
            ("health","rows",7), ("health","rows",True)]
        for section,key,value in changes:
            with self.subTest(section=section,key=key,value=value), tempfile.TemporaryDirectory() as folder:
                out=Path(folder);old=self.audited_payload()
                sync(lambda n:old[n],out,source_commit=COMMIT,now=now)
                before={p.name:p.read_bytes() for p in out.iterdir()}
                bad=self.audited_payload("2026-11-09T20:00:00+00:00",pending=0)
                m=json.loads(bad["latest_2026.json"]);m[section][key]=value
                bad["latest_2026.json"]=json.dumps(m).encode()
                self.assertFalse(sync(lambda n:bad[n],out,source_commit=COMMIT,now=now)["changed"])
                self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()})

    def test_same_capture_changed_source_forecast_cannot_be_relabelled_as_health_refresh(self):
        now=datetime(2026,11,9,21,tzinfo=timezone.utc)
        for changed in ("chunk","manifest"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as folder:
                out=Path(folder);old=self.audited_payload()
                sync(lambda n:old[n],out,source_commit=COMMIT,now=now)
                before={p.name:p.read_bytes() for p in out.iterdir()}
                newer=self.audited_payload("2026-11-09T20:00:00+00:00")
                if changed=="chunk":newer[NAME]=newer[NAME].replace(b"60.5",b"61.5")
                else:
                    m=json.loads(newer["latest_2026.json"]);m["rows"]=9
                    newer["latest_2026.json"]=json.dumps(m).encode()
                with self.assertRaisesRegex(ValueError,"Same-capture private NFL"):
                    sync(lambda n:newer[n],out,source_commit=COMMIT,now=now)
                self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()})

    def test_failed_same_capture_source_download_preserves_last_good_metadata(self):
        now=datetime(2026,11,9,21,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);old=self.audited_payload()
            sync(lambda n:old[n],out,source_commit=COMMIT,now=now)
            before={p.name:p.read_bytes() for p in out.iterdir()}
            newer=self.audited_payload("2026-11-09T20:00:00+00:00")
            def fail(name):
                if name==NAME:raise OSError("source download failed")
                return newer[name]
            with self.assertRaisesRegex(OSError,"source download failed"):
                sync(fail,out,source_commit=COMMIT,now=now)
            self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()})

    def test_future_new_capture_cannot_replace_verified_published_forecasts(self):
        now=datetime(2026,11,9,21,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);old=payload()
            sync(lambda n:old[n],out,source_commit=COMMIT,now=now)
            before={p.name:p.read_bytes() for p in out.iterdir()}
            future=payload(capture="2026-11-09T21:00:01+00:00")
            fetched=[]
            def fetch(name):
                fetched.append(name);return future[name]
            with self.assertRaisesRegex(ValueError,"future private NFL capture"):
                sync(fetch,out,source_commit=COMMIT,now=now)
            self.assertEqual(fetched,["latest_2026.json"])
            self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir()})

    def test_atomic_verified_copy_and_idempotence(self):
        with tempfile.TemporaryDirectory() as folder:
            data=payload()
            out=Path(folder)
            self.assertTrue(sync(lambda n:data[n],out,source_commit=COMMIT)["changed"])
            self.assertEqual(json.loads((out/"latest_2026.json").read_text())["rows"],8)
            original=(out/NAME).read_bytes()
            self.assertFalse(sync(lambda n:data[n],out,source_commit=COMMIT)["changed"])
            self.assertEqual(original,(out/NAME).read_bytes())
    def test_archives_old_snapshot_before_rotation_and_failure_blocks_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);old=payload();sync(lambda n:old[n],out,source_commit=COMMIT)
            (out/"schedule_2026.json").write_text("{}")
            newer=payload(capture="2026-11-10T17:00:00+00:00")
            seen=[]
            def archive(root):
                seen.append(json.loads((root/"latest_2026.json").read_text())["captured_at"])
            with patch("reconcile_nfl_picks.run",side_effect=archive):
                sync(lambda n:newer[n],out,source_commit=COMMIT)
            self.assertEqual(seen,[CAPTURE])
            newer2=payload(capture="2026-11-11T17:00:00+00:00")
            before=(out/NAME).read_bytes()
            with patch("reconcile_nfl_picks.run",side_effect=ValueError("archive failed")):
                with self.assertRaisesRegex(ValueError,"archive failed"):
                    sync(lambda n:newer2[n],out,source_commit=COMMIT)
            self.assertEqual((out/NAME).read_bytes(),before)

    def test_bad_new_chunk_preserves_last_good(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)
            data=payload()
            sync(lambda n:data[n],out,source_commit=COMMIT)
            previous=(out/"latest_2026.json").read_bytes()
            newer=payload(capture="2026-11-10T17:00:00+00:00")
            newer[NAME]=newer[NAME].replace(b"60.5",b"INVALID")
            with self.assertRaisesRegex(ValueError,"Invalid frozen line"):
                sync(lambda n:newer[n],out,source_commit=COMMIT)
            self.assertEqual(previous,(out/"latest_2026.json").read_bytes())
    def test_same_capture_bootstraps_quote_receipt_without_rewriting_models(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);data=payload()
            sync(lambda n:data[n],out,source_commit=COMMIT)
            previous=(out/NAME).read_bytes()
            (out/"standard_quote_only_2026.json").unlink()
            result=sync(lambda n:data[n],out,source_commit=COMMIT)
            self.assertEqual(result["reason"],"quote_only_refresh")
            self.assertEqual(previous,(out/NAME).read_bytes())
            self.assertEqual(json.loads((out/"standard_quote_only_2026.json").read_text())["source_commit"],COMMIT)
    def test_invalid_quote_receipt_preserves_last_good_entire_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);data=payload()
            sync(lambda n:data[n],out,source_commit=COMMIT)
            before={p.name:p.read_bytes() for p in out.iterdir() if p.is_file()}
            newer=payload(capture="2026-11-10T17:00:00+00:00")
            receipt=json.loads(newer["nfl_capture_coverage.json"])
            receipt["provider_standard_offers"]+=1
            newer["nfl_capture_coverage.json"]=json.dumps(receipt).encode()
            with self.assertRaisesRegex(ValueError,"disagrees"):
                sync(lambda n:newer[n],out,source_commit=COMMIT)
            self.assertEqual(before,{p.name:p.read_bytes() for p in out.iterdir() if p.is_file()})
    def test_partial_chunk_blocks_publication(self):
        data=payload()
        data["latest_2026.json"]=json.dumps({"season":2026,
            "captured_at":CAPTURE,"rows":9,"files":[NAME]}).encode()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError,"Incomplete private NFL capture"):
                sync(lambda n:data[n],Path(folder),source_commit=COMMIT)
            self.assertFalse((Path(folder)/"latest_2026.json").exists())
    def test_file_traversal_rejected_before_download(self):
        with tempfile.TemporaryDirectory() as folder:
            data={"latest_2026.json":json.dumps({"season":2026,
                "captured_at":CAPTURE,"rows":8,
                "files":["../../secrets.csv"]}).encode()}
            with self.assertRaisesRegex(ValueError,"Unsafe chunk names"):
                sync(lambda n:data[n],Path(folder),source_commit=COMMIT)
    def test_invalid_identity_rejected(self):
        data=payload()
        data[NAME]=data[NAME].replace(b"quote0",b"")
        manifest=json.loads(data["latest_2026.json"].decode())
        with self.assertRaisesRegex(ValueError,"Blank NFL frozen prediction identity"):
            validate_payload(manifest,{NAME:data[NAME]})
class PinnedPrivateSourceTests(unittest.TestCase):
    def test_all_files_use_the_same_immutable_commit(self):
        sha="a"*40
        data={"encoding":"base64","content":base64.b64encode(b"example").decode()}
        with patch("sync_private_nfl_snapshot.github_json",side_effect=[
            {"object":{"type":"commit","sha":sha}},data,data,data]) as get:
            pinned=resolve_source_commit("fixture-token")
            self.assertEqual(pinned,sha)
            self.assertEqual(request_bytes("latest_2026.json","fixture-token",pinned),b"example")
            self.assertEqual(request_bytes(NAME,"fixture-token",pinned),b"example")
            self.assertEqual(request_bytes("nfl_capture_coverage.json","fixture-token",pinned),b"example")
        urls=[call.args[0] for call in get.call_args_list]
        self.assertTrue(urls[0].endswith("/git/ref/heads/main"))
        self.assertTrue(all(url.endswith("?ref="+sha) for url in urls[1:]))
    def test_reject_unpinned_branch_and_unsafe_file(self):
        with patch("sync_private_nfl_snapshot.github_json") as get:
            with self.assertRaisesRegex(ValueError,"Invalid pinned"):
                request_bytes(NAME,"fixture-token","main")
            with self.assertRaisesRegex(ValueError,"Unsafe"):
                request_bytes("../other","fixture-token","a"*40)
            get.assert_not_called()
    def test_auth_rejection_is_sanitized_and_not_retried(self):
        for code in (401,403,404):
            with patch("sync_private_nfl_snapshot.urllib.request.urlopen",
                side_effect=urllib.error.HTTPError("https://example.invalid",code,"denied",{},None)) as call:
                with self.assertRaisesRegex(PrivateAccessRejected,f"HTTP {code}"):
                    github_json("https://example.invalid","fixture-token")
                self.assertEqual(call.call_count,1)

if __name__=="__main__":
    unittest.main()
