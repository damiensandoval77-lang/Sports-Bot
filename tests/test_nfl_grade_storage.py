import gzip,hashlib, pathlib,tempfile,unittest
from unittest.mock import patch
from scripts import reconcile_nfl_picks as grading
from scripts.nfl_csv_storage import stored_csv,open_csv,logical_sha256
class TestNFLGradeStorage(unittest.TestCase):
 def test_plain_gzip_equivalence_and_fail_closed(self):
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td)/'pp_graded_2026.csv'
   raw=b'player,market,actual\r\nA,REC_YDS,17\r\n'
   p.write_bytes(raw)
   self.assertEqual(logical_sha256(p),hashlib.sha256(raw).hexdigest())
   z=p.with_suffix('.csv.gz')
   z.write_bytes(gzip.compress(raw,mtime=0))
   with self.assertRaisesRegex(ValueError,'Ambiguous NFL CSV'):stored_csv(p)
   p.unlink()
   self.assertEqual(logical_sha256(p),hashlib.sha256(raw).hexdigest())
   with open_csv(p) as f:self.assertEqual(f.read(),raw.decode())
   z.write_bytes(b'corrupt')
   with self.assertRaises(OSError):logical_sha256(p)
 def test_migrate_grade_writer_preserves_logical_bytes(self):
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'pp_graded_2026.csv'
   rows=[{'player':'A','actual':17}]
   fields=['player','actual']
   self.assertTrue(grading.write_csv_if_changed(path,rows,fields))
   logical=path.read_bytes()
   with patch.object(grading,'ARCHIVE_COMPRESS_BYTES',1):
    self.assertTrue(grading.write_csv_if_changed(path,rows,fields))
    zipped=path.with_suffix('.csv.gz')
    self.assertFalse(path.exists())
    self.assertEqual(gzip.decompress(zipped.read_bytes()),logical)
    first=zipped.read_bytes()
    self.assertFalse(grading.write_csv_if_changed(path,rows,fields))
    self.assertEqual(zipped.read_bytes(),first)
if __name__=='__main__': unittest.main()
