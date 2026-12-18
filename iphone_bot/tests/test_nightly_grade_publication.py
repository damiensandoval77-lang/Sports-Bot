"""Exercise the nightly report publisher against an advancing Git remote."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.publish_sports_snapshot import publish


OUTPUT = "docs/nightly_grade_health.json"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class NightlyPublicationTests(unittest.TestCase):
    def repositories(self, root):
        remote, writer, audit = (root / name for name in ("remote.git", "writer", "audit"))
        git(root, "init", "--bare", "--initial-branch=main", str(remote))
        git(root, "clone", str(remote), str(writer))
        for name, value in (("user.name", "Test"), ("user.email", "test@example.invalid")):
            git(writer, "config", name, value)
        self.commit(writer, OUTPUT, "previous audit")
        git(writer, "push", "origin", "HEAD:main")
        git(root, "clone", str(remote), str(audit))
        git(audit, "config", "user.name", "Test")
        git(audit, "config", "user.email", "test@example.invalid")
        self.commit(audit, OUTPUT, "new audit")
        return remote, writer, audit

    def commit(self, repo, path, content):
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
        git(repo, "add", path)
        git(repo, "commit", "-m", path)

    def test_unrelated_main_advance_preserves_both_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, writer, audit = self.repositories(Path(tmp))
            self.commit(writer, "docs/unrelated.json", "other job")
            git(writer, "push", "origin", "HEAD:main")
            self.assertEqual(publish("nightly_grades", repo=audit), 0)
            self.assertEqual(git(remote, "show", f"main:{OUTPUT}"), "new audit")
            self.assertEqual(git(remote, "show", "main:docs/unrelated.json"), "other job")

    def test_new_grading_input_or_newer_output_requires_recomputation(self):
        changes = ("docs/ai_forecast_grade_status_2026-12-17.json",
                   "docs/ai_forecast_today_grade_status.json",
                   "docs/prizepicks_research_ledger.json", OUTPUT)
        for path in changes:
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                remote, writer, audit = self.repositories(Path(tmp))
                self.commit(writer, path, "newer evidence")
                git(writer, "push", "origin", "HEAD:main")
                self.assertEqual(publish("nightly_grades", repo=audit), 75)
                self.assertEqual(git(remote, "show", f"main:{path}"), "newer evidence")
                self.assertEqual(git(remote, "show", f"main:{OUTPUT}"),
                                 "newer evidence" if path == OUTPUT else "previous audit")


if __name__ == "__main__":
    unittest.main()
