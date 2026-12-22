import json, tempfile, unittest
from pathlib import Path
from iphone_bot import goblin_ledger_storage as m

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=Path(tmp.name)
        self.value={"schema":m.SCHEMA, **{k:[{"id":k,"values":[2.5,True,"José",None],"sha256":"saved"}] for k in m.COLLECTIONS}}
        legacy=self.root/m.LEGACY
        legacy.parent.mkdir(parents=True)
        legacy.write_text(json.dumps(self.value),encoding="utf-8")
        self.legacy=legacy.read_bytes()

    def test_legacy_migration_and_ordered_roundtrip(self):
        self.assertEqual(m.load(self.root),self.value)
        m.save(self.root,self.value)
        self.assertEqual(m.load(self.root),self.value)
        self.assertEqual((self.root/m.LEGACY).read_bytes(),self.legacy)

    def test_bytes_are_reproducible(self):
        m.save(self.root,self.value)
        old=(self.root/m.PACKED).read_bytes()
        m.save(self.root,self.value)
        self.assertEqual(old,(self.root/m.PACKED).read_bytes())

    def test_corrupt_new_store_never_falls_back(self):
        (self.root/m.PACKED).write_bytes(b"broken")
        with self.assertRaises(OSError):
            m.load(self.root)

    def test_guard_keeps_previous_packed_snapshot(self):
        m.save(self.root,self.value)
        old=(self.root/m.PACKED).read_bytes()
        with self.assertRaises(ValueError):
            m.save(self.root,self.value,max_bytes=4)
        self.assertEqual(old,(self.root/m.PACKED).read_bytes())
