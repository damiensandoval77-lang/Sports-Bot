"""Exercise real Git races without network access or credentials."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location("publish_nfl_snapshot", Path(__file__).resolve().parents[1] / "scripts/publish_nfl_snapshot.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class SnapshotPublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote.git"
        self.worker = self.root / "worker"
        self.other = self.root / "other"
        self.git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(self.root, "clone", str(self.remote), str(self.worker))
        self.configure(self.worker)
        self.write(self.worker, "docs/nfl/data/latest_2026.json", "old NFL\n")
        self.write(self.worker, "docs/nba_live.json", "old NBA\n")
        self.write(self.worker, "scripts/audit_nfl_reliability.py", "old validator\n")
        self.commit(self.worker, "baseline")
        self.git(self.worker, "push", "origin", "main")
        self.git(self.root, "clone", str(self.remote), str(self.other))
        self.configure(self.other)
        self.write(self.worker, "docs/nfl/data/latest_2026.json", "validated NFL\n")
        self.commit(self.worker, "validated NFL snapshot")
        self.original = self.git(self.worker, "rev-parse", "HEAD").strip()

    def git(self, cwd, *args):
        return subprocess.check_output(["git", *args], cwd=cwd, text=True, stderr=subprocess.PIPE)

    def configure(self, repo):
        self.git(repo, "config", "user.name", "test")
        self.git(repo, "config", "user.email", "test@example.invalid")

    def write(self, repo, name, text):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, repo, message):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-m", message)

    def competing_change(self, name, text):
        self.write(self.other, name, text)
        self.commit(self.other, "competing writer")
        self.git(self.other, "push", "origin", "main")

    def test_unrelated_nba_writer_preserves_both_commits(self):
        self.competing_change("docs/nba_live.json", "new NBA\n")
        self.assertEqual(MODULE.publish(self.worker), 0)
        self.git(self.other, "fetch", "origin", "main")
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nfl/data/latest_2026.json"), "validated NFL\n")
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nba_live.json"), "new NBA\n")

    def test_independent_live_scoreboard_writer_preserves_both(self):
        self.competing_change("docs/nfl/data/live_2026.json", "fresh live scoreboard\n")
        self.assertEqual(MODULE.publish(self.worker), 0)
        self.git(self.other, "fetch", "origin", "main")
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nfl/data/latest_2026.json"), "validated NFL\n")
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nfl/data/live_2026.json"), "fresh live scoreboard\n")

    def test_live_scoreboard_overlap_refuses_to_replay(self):
        self.git(self.worker, "reset", "--hard", "HEAD^")
        self.write(self.worker, "docs/nfl/data/live_2026.json", "local live scoreboard\n")
        self.commit(self.worker, "local live snapshot")
        original = self.git(self.worker, "rev-parse", "HEAD").strip()
        self.competing_change("docs/nfl/data/live_2026.json", "competing scoreboard\n")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.assertEqual(self.git(self.worker, "rev-parse", "HEAD").strip(), original)

    def test_scoreboard_plus_changed_boxscores_still_requires_regeneration(self):
        self.write(self.other, "docs/nfl/data/live_2026.json", "fresh live scoreboard\n")
        self.competing_change("docs/nfl/data/final_boxscores_2026.json", "changed final evidence\n")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.assertEqual(self.git(self.worker, "rev-parse", "HEAD").strip(), self.original)

    def test_incoming_nfl_history_requires_full_regeneration(self):
        self.competing_change("docs/nfl/data/frozen_pick_history_2026.csv", "new frozen evidence\n")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.assertEqual(self.git(self.worker, "rev-parse", "HEAD").strip(), self.original)
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nfl/data/latest_2026.json"), "old NFL\n")

    def test_incoming_validator_requires_full_regeneration(self):
        self.competing_change("scripts/audit_nfl_reliability.py", "new validator\n")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.assertEqual(self.git(self.worker, "rev-parse", "HEAD").strip(), self.original)

    def test_validator_renamed_outside_protected_paths_requires_regeneration(self):
        self.git(self.other, "mv", "scripts/audit_nfl_reliability.py", "validator.py")
        self.commit(self.other, "move validator")
        self.git(self.other, "push", "origin", "main")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.assertEqual(self.git(self.worker, "rev-parse", "HEAD").strip(), self.original)

    def test_multiple_local_commits_are_never_pushed(self):
        self.write(self.worker, "docs/nfl/data/extra.json", "second local change\n")
        self.commit(self.worker, "another local commit")
        self.assertEqual(MODULE.publish(self.worker), 75)
        self.git(self.other, "fetch", "origin", "main")
        self.assertEqual(self.git(self.other, "show", "origin/main:docs/nfl/data/latest_2026.json"), "old NFL\n")


if __name__ == "__main__":
    unittest.main()
