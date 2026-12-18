"""Exercise the NBA model-status publisher against a moving local Git remote."""
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

PUBLISH = Path(__file__).resolve().parents[2] / "scripts/publish_nba_model_status.sh"
FEED = "docs/ai_projection_fallback.json"
STATUS = "docs/model_status.json"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.rstrip()


class ModelStatusPublicationTests(unittest.TestCase):
    def prepare(self, root):
        remote, live, audit = (root / p for p in ("remote.git", "live", "audit"))
        git(root, "init", "--bare", "--initial-branch=main", str(remote))
        git(root, "clone", str(remote), str(live))
        git(live, "config", "user.name", "Test")
        git(live, "config", "user.email", "test@example.invalid")
        (live / "docs").mkdir()
        (live / "iphone_bot").mkdir()
        (live / "iphone_bot/check_models.py").write_text(
            'from pathlib import Path\n'
            'Path("docs/model_status.json").write_text(Path("docs/ai_projection_fallback.json").read_text())\n'
        )
        (live / FEED).write_text("opening forecast")
        (live / STATUS).write_text("previous report")
        git(live, "add", ".")
        git(live, "commit", "-m", "initial inputs")
        git(live, "push", "origin", "HEAD:main")
        git(root, "clone", str(remote), str(audit))
        git(audit, "config", "user.name", "Test")
        git(audit, "config", "user.email", "test@example.invalid")
        return remote, live, audit

    def publish(self, audit):
        r = subprocess.run(["bash", str(PUBLISH)], cwd=audit, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_report_is_published_and_same_report_is_a_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, _, audit = self.prepare(Path(tmp))
            self.publish(audit)
            self.assertEqual(git(remote, "show", f"main:{STATUS}"), "opening forecast")
            head = git(remote, "rev-parse", "main")
            self.publish(audit)
            self.assertEqual(git(remote, "rev-parse", "main"), head)

    def test_report_is_recomputed_when_main_moves_after_first_computation(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, live, audit = self.prepare(Path(tmp))
            (live / FEED).write_text("newer forecast, first report is obsolete")
            (live / "docs/unrelated.json").write_text("keep this")
            git(live, "add", ".")
            git(live, "commit", "-m", "new evidence and unrelated update")
            hook = audit / ".git/hooks/pre-push"
            hook.write_text('#!/bin/sh\nset -e\nrm "$0"\n'
                            f"git -C {shlex.quote(str(live))} push origin HEAD:main\n")
            hook.chmod(0o755)
            r = self.publish(audit)
            self.assertIn("rejected", r.stderr)
            self.assertEqual(git(remote, "show", f"main:{STATUS}"), "newer forecast, first report is obsolete")
            self.assertEqual(git(remote, "show", "main:docs/unrelated.json"), "keep this")


if __name__ == "__main__":
    unittest.main()
