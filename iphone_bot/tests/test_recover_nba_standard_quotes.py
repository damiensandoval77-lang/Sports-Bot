import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from iphone_bot import recover_nba_standard_quotes as recovery
from iphone_bot.tests.test_nba_standard_quote_archive import quote


class RecoverStandardQuotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run_git("init", "-q")
        self.run_git("config", "user.name", "Fixture")
        self.run_git("config", "user.email", "fixture@example.test")
        self.board = self.root / recovery.BOARD_PATH
        self.board.parent.mkdir()
        self.original = {"schema": 1, "source": "the_odds_api", "quotes": [quote()]}
        self.now = recovery.moment("2026-12-14T04:00:00Z")

    def run_git(self, *args, env=None):
        return subprocess.check_output(["git", *args], cwd=self.root, env=env,
                                       stderr=subprocess.PIPE, text=True).strip()

    def source(self, at="2026-12-13T21:02:00Z"):
        self.board.write_text(json.dumps(self.original) + "\n")
        self.run_git("add", recovery.BOARD_PATH)
        task_env = {**os.environ, "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at}
        self.run_git("commit", "-qm", "Original source capture", env=task_env)
        sha = self.run_git("rev-parse", "HEAD")
        return {"commit_sha": sha, "committed_at": self.run_git("show", "-s", "--format=%cI", sha),
            "blob_sha": self.run_git("rev-parse", sha + ":" + recovery.BOARD_PATH),
            "path": recovery.BOARD_PATH, "event_id": quote()["event_id"],
            "quotes": copy.deepcopy(self.original["quotes"])}

    def test_original_blob_restores_quote_without_inventing_new_pretip_archive_time(self):
        source = self.source()
        original_state = {"schema": 1, "source": "the_odds_api", "quotes": [], "attempts": [],
            "credit_upper_bounds": {"monthly": 109, "daily": 3, "monthly_cap": 450, "daily_cap": 12},
            "provider_ledger": {"unchanged": True}, "generated_at": "2026-12-14T01:31:18Z"}
        self.board.write_text(json.dumps(original_state))
        paths = recovery.recover([source], self.now, self.root, True)
        result = json.loads(paths[0].read_text())
        board = json.loads(self.board.read_text())
        self.assertEqual(result["records"][0]["quote"], quote())
        self.assertEqual(result["recovered_at"], self.now.isoformat())
        self.assertNotIn("archived_at", result["records"][0])
        self.assertEqual(result["original_snapshots"][0]["commit_sha"], source["commit_sha"])
        self.assertEqual(board["quotes"], [quote()])
        for key, value in original_state.items():
            if key != "quotes": self.assertEqual(board[key], value)
        raw = paths[0].read_bytes(); board_raw = self.board.read_bytes()
        recovery.recover(result, self.now, self.root, True)
        self.assertEqual(paths[0].read_bytes(), raw)
        self.assertEqual(self.board.read_bytes(), board_raw)

    def test_permanent_receipt_replays_exact_source_objects_independently_of_record_order(self):
        self.original["quotes"].append({**quote(), "player": "Another Player", "line": 11.5})
        source = self.source()
        paths = recovery.recover([source], self.now, self.root, True)
        document = json.loads(paths[0].read_text())
        raw = paths[0].read_bytes(); board_raw = self.board.read_bytes()
        document["records"].reverse()
        recovery.recover(document, self.now, self.root, True)
        self.assertEqual(paths[0].read_bytes(), raw)
        self.assertEqual(self.board.read_bytes(), board_raw)
        document["records"][0]["quote"]["line"] = 99
        with self.assertRaises(ValueError):
            recovery.recover(document, self.now, self.root, True)

    def test_pre_tip_timestamp_in_late_committed_payload_is_not_enough(self):
        source = self.source("2026-12-14T02:01:00Z")
        with self.assertRaises(ValueError):
            recovery.recover([source], self.now, self.root)
        self.assertFalse((self.root / recovery.FOLDER).exists())

    def test_changed_quote_or_blob_proof_is_rejected_before_any_writes(self):
        source = self.source()
        altered = copy.deepcopy(source)
        altered["quotes"][0]["line"] = 100
        with self.assertRaises(ValueError): recovery.recover([altered], self.now, self.root)
        altered = {**source, "blob_sha": "0" * 40}
        with self.assertRaises(ValueError): recovery.recover([altered], self.now, self.root)
        self.assertFalse((self.root / recovery.FOLDER).exists())

    def test_existing_model_attachment_is_preserved_without_being_added_to_recovered_source(self):
        source = self.source()
        current = copy.deepcopy(self.original)
        current["quotes"][0]["model_attachment"] = {"original_saved_value": True}
        self.board.write_text(json.dumps(current))
        paths = recovery.recover([source], self.now, self.root, True)
        self.assertEqual(json.loads(self.board.read_text())["quotes"], current["quotes"])
        self.assertNotIn("model_attachment", json.loads(paths[0].read_text())["records"][0]["quote"])


if __name__ == "__main__":
    unittest.main()
