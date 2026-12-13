"""Lossless NFL history migration, append and repeated-run safeguards."""
import csv
import gzip
import io
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import reconcile_nfl_picks as r

class StorageTests(unittest.TestCase):
    def test_archive_keeps_same_eastern_slate_finals_without_mixing_future_or_old_finals(self):
        now=datetime(2026,12,14,3,0,tzinfo=timezone.utc)  # Dec. 13, 10 p.m. ET
        schedule={
            "IND_PHI":{"status":"final","kickoff_utc":"2026-12-13T18:00:00+00:00"},
            "late_today":{"status":"final","kickoff_utc":"2026-12-14T01:20:00+00:00"},
            "last_night":{"status":"final","kickoff_utc":"2026-12-13T01:20:00+00:00"},
            "ongoing":{"status":"started_unconfirmed","kickoff_utc":"2026-12-14T01:15:00+00:00"},
            "future":{"status":"scheduled","kickoff_utc":"2026-12-14T04:00:00+00:00"},
            "unknown":{"status":"final","kickoff_utc":None},
        }
        self.assertEqual(r.dashboard_archive_game_ids(schedule,now),{"IND_PHI","late_today","ongoing"})

    def test_migration_append_and_idempotence(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/r.ARCHIVE.name
            rows=[{"player":"José", "line":"12.5"}]
            fields=["player","line"]
            r.write_csv_if_changed(path,rows,fields)
            original=path.read_bytes()
            with patch.object(r,"ARCHIVE_COMPRESS_BYTES",1):
                self.assertTrue(r.write_csv_if_changed(path,rows,fields))
            gz=path.with_suffix(".csv.gz")
            self.assertFalse(path.exists())
            self.assertEqual(gzip.decompress(gz.read_bytes()),original)
            self.assertEqual(r.read_csv(path),rows)
            rows.append({"player":"Another", "line":"11.5"})
            self.assertTrue(r.write_csv_if_changed(path,rows,fields))
            self.assertEqual(r.read_csv(path),rows)
            before=gz.read_bytes()
            self.assertFalse(r.write_csv_if_changed(path,rows,fields))
            self.assertEqual(before,gz.read_bytes())
    def test_ambiguous_and_corrupt_archives_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/r.ARCHIVE.name
            gz=path.with_suffix(".csv.gz")
            gz.write_bytes(b"bad gzip")
            with self.assertRaises(OSError):r.read_csv(path)
            path.write_text("player\nold\n")
            with self.assertRaises(ValueError):r.read_csv(path)
if __name__=="__main__":unittest.main()
