import contextlib
import io
import gzip
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.publish_sports_snapshot import publish


class Publication(unittest.TestCase):
    def test_real_concurrent_pushes(self):
        for kind,path,remote,expected in (
                ("learning","docs/model_learning.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/model_learning.json","docs/injury_context.json",75),
                ("learning","docs/model_learning.json","docs/model_learning.json",75),
                ("learning","data/model_lab/calibration_trials.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/model_learning.json","data/model_lab/calibration_trials.json",75),
                ("learning","docs/slip_value.json","docs/nba_scoreboard_independent.json",0),
                ("learning","data/model_lab/slips.json","data/model_lab/payout_quotes.json",75),
                ("learning","docs/market_intelligence.json","docs/nba_scoreboard_independent.json",0),
                ("learning","data/model_lab/market_learning.json","docs/market_quote_collection.json",75),
                ("learning","data/model_lab/market_learning.json","data/model_lab/market_quotes.json",75),
                ("learning","docs/goblin_candidates.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/goblin_browser.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/goblin_candidates.json","docs/goblin_browser.json",75),
                ("learning","data/goblin/frozen_evidence.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/goblin_candidates.json","data/goblin/frozen_evidence.json",75),
                ("learning","docs/goblin_candidates.json","data/goblin/frozen_evidence.json.gz",75),
                ("learning","docs/goblin_candidates.json","docs/ai_no_line_pregame_archive.json",75),
                ("learning","docs/goblin_candidates.json","docs/nba_odds_github_board.json",75),
                ("comparisons","docs/nba_current_comparison_status.json","docs/nba_player_tracking_independent.json",0),
                ("comparisons","docs/nba_current_comparison_status.json","docs/nba_odds_github_board.json",75),
                ("learning","docs/unreviewed.json","docs/news.json",75)):
            with self.subTest(remote=remote),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                def git(repo,*args):
                    return subprocess.check_output(["git","-c","user.name=test","-c","user.email=t@example.org",
                                                    *args],cwd=repo,text=True,stderr=subprocess.PIPE)
                def commit(repo,key,value):
                    dest=repo/key
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_text(value)
                    git(repo,"add",key)
                    git(repo,"commit","-m",value)
                git(root,"init","-b","main","writer")
                a=root/"writer"
                commit(a,"docs/base.json","base")
                git(root,"clone","--bare","writer","origin")
                git(a,"remote","add","origin",(root/"origin").as_uri())
                git(root,"clone","--depth=1",(root/"origin").as_uri(),"bot")
                b=root/"bot"
                git(b,"config","user.name","test")
                git(b,"config","user.email","t@example.org")
                commit(b,path,"model")
                commit(a,remote,"external")
                git(a,"push","origin","main")
                self.assertEqual(publish(kind,b),expected)
                self.assertEqual(git(root/"origin","show","main:"+remote),"external")
                if not expected:self.assertEqual(git(root/"origin","show","main:"+path),"model")

    def test_learning_oversized_blob_stops_before_push(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(repo, *args):
                return subprocess.check_output(["git", "-c", "user.name=test",
                                                "-c", "user.email=t@example.invalid", *args],
                                               cwd=repo, text=True, stderr=subprocess.PIPE)
            git(root, "init", "-b", "main", "writer")
            writer = root / "writer"
            (writer / "initial").write_text("base")
            git(writer, "add", ".")
            git(writer, "commit", "-m", "base")
            git(root, "clone", "--bare", "writer", "origin")
            git(root, "clone", "--depth=1", (root / "origin").as_uri(), "bot")
            bot = root / "bot"
            report = bot / "docs/model_learning.json"
            report.parent.mkdir()
            report.write_text("too large")
            git(bot, "add", ".")
            git(bot, "commit", "-m", "generated")
            prior = git(root / "origin", "rev-parse", "main")
            output = io.StringIO()
            with patch("scripts.publish_sports_snapshot.MAX_PUBLISH_BLOB_BYTES", 4):
                with contextlib.redirect_stdout(output):
                    self.assertEqual(publish("learning", bot), 76)
            self.assertIn("file limit exceeded (docs/model_learning.json: 9 bytes)", output.getvalue())
            self.assertEqual(git(root / "origin", "rev-parse", "main"), prior)

    def test_learning_size_warning_must_not_mask_a_ref_race(self):
        # A failed push can include a nonblocking size advisory AND a
        # concurrent ref update. Only the latter requires recomputation.
        warning = "remote: warning: GH001: Large files detected. fake-private-token\n"
        race = "remote: error: cannot lock ref 'refs/heads/main': is at abc but expected def\n"
        hard = "remote: error: GH001: Large files detected. fake-private-token\n"
        for stderr, code in (
            (warning + race, 75),
            (warning + "! [rejected] HEAD -> main (fetch first)", 75),
            (warning + "! [rejected] HEAD -> main (non-fast-forward)", 75),
            (hard + race, 76),
            (warning + race + hard, 76),
            (warning + race + "remote: error: File x exceeds GitHub's file size limit", 76),
            (warning + "remote: unknown problem", 76),
            ("GH001: Large files detected", 76),
        ):
            with self.subTest(stderr=stderr), patch("scripts.publish_sports_snapshot.subprocess.run") as run:
                run.side_effect = [
                    subprocess.CompletedProcess([], 0, value, "")
                    for value in ("", "child parent", "docs/model_learning.json\0",
                                  "100644 blob abc 10\tdocs/model_learning.json\0", "child")
                ] + [subprocess.CompletedProcess([], 1, "", stderr)]
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(publish("learning", retries=0), code)
                self.assertNotIn("fake-private-token", output.getvalue())
                self.assertIn("concurrent main advance" if code == 75 else "GitHub file size limit",
                              output.getvalue())

    def test_learning_remote_size_rejection_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(repo, *args):
                return subprocess.check_output(["git", "-c", "user.name=test",
                                                "-c", "user.email=t@example.invalid", *args],
                                               cwd=repo, text=True, stderr=subprocess.PIPE)
            git(root, "init", "-b", "main", "writer")
            writer = root / "writer"
            (writer / "initial").write_text("base")
            git(writer, "add", ".")
            git(writer, "commit", "-m", "base")
            git(root, "clone", "--bare", "writer", "origin")
            git(root, "clone", "--depth=1", (root / "origin").as_uri(), "bot")
            hook = root / "origin/hooks/pre-receive"
            hook.write_text("#!/bin/sh\necho 'GH001: Large files detected fake-private-token' >&2\nexit 1\n")
            hook.chmod(0o755)
            bot = root / "bot"
            report = bot / "docs/model_learning.json"
            report.parent.mkdir()
            report.write_text("{}")
            git(bot, "add", ".")
            git(bot, "commit", "-m", "generated")
            prior = git(root / "origin", "rev-parse", "main")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(publish("learning", bot), 76)
            self.assertIn("GitHub file size limit", output.getvalue())
            self.assertNotIn("fake-private-token", output.getvalue())
            self.assertEqual(git(root / "origin", "rev-parse", "main"), prior)


class ValidationStateWorkflow(unittest.TestCase):
    """Run the actual publication loop with a deterministic ledger producer.

    The producer stands in for model fitting only. Git, the snapshot publisher,
    the workflow's staging list and its retry/reset sequence are all real.
    """
    STATE = "data/model_lab/calibration_trials.json"
    REPORT = "docs/model_learning.json"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.writer = self.root / "writer"
        self.bot = self.root / "bot"
        self.git(self.root, "init", "-b", "main", str(self.writer))
        self.git(self.writer, "config", "user.name", "test")
        self.git(self.writer, "config", "user.email", "test@example.invalid")
        source = Path(__file__).resolve().parents[1]
        workflow = (source / ".github/workflows/model-learning.yml").read_text()
        step = workflow.split("      - name: Freeze predictions and score verified results\n", 1)[1]
        self.loop = textwrap.dedent(step.split("        run: |\n", 1)[1]
                                   .split("      - name:", 1)[0])
        for path in ("data/model_lab/feeds.json", "data/model_lab/slips.json", "docs/slip_value.json",
                     "data/model_lab/market_learning.json", "docs/market_intelligence.json", self.REPORT):
            self.write(self.writer, path, {})
        self.frozen = {"original": {"saved": "2026-12-18T10:00:00+00:00", "p": 0.57}}
        self.freeze_path = "data/model_lab/frozen_v2/2026-12-19.json"
        self.write(self.writer, self.freeze_path, self.frozen)
        self.goblin_frozen = {"original": {"side": "Less", "line": 29.5, "frozen_at": "2026-12-18T10:00:00Z"}}
        self.write(self.writer, "data/goblin/frozen_evidence.json", self.goblin_frozen)
        (self.writer / "iphone_bot").mkdir()
        (self.writer / "iphone_bot/__init__.py").write_text("")
        (self.writer / "iphone_bot/publish_goblin_candidates.py").write_text(textwrap.dedent('''\
            import gzip, json, sys
            from pathlib import Path
            assert sys.argv[1:] == ["--publish"]
            state = json.loads(Path("data/goblin/frozen_evidence.json").read_text())
            Path("data/goblin/frozen_evidence.json.gz").write_bytes(gzip.compress(json.dumps(state).encode(), mtime=0))
            Path("docs/goblin_candidates.json").write_text(json.dumps({"evidence": state}))
            Path("docs/goblin_browser.json").write_text(json.dumps({"evidence": state}))
            Path("docs/nba_goblin_results.json").write_text(json.dumps({"evidence": state}))
            shard = Path("data/goblin/combined_vectors/2026-12-20.json")
            shard.parent.mkdir(parents=True, exist_ok=True)
            shard.write_text(json.dumps({"source": state}))
            '''))
        (self.writer / "scripts").mkdir()
        (self.writer / "scripts/publish_sports_snapshot.py").write_bytes(
            (source / "scripts/publish_sports_snapshot.py").read_bytes())
        (self.writer / "learning").mkdir()
        (self.writer / "learning/__init__.py").write_text("")
        (self.writer / "learning/pipeline.py").write_text(textwrap.dedent('''\
            import json, os, subprocess
            from pathlib import Path
            state_path = Path("data/model_lab/calibration_trials.json")
            report_path = Path("docs/model_learning.json")
            state = json.loads(state_path.read_text()) if state_path.exists() else {"trials": []}
            temp = Path(os.environ["RUNNER_TEMP"])
            with (temp / "observed-states.jsonl").open("a") as stream:
                stream.write(json.dumps(state) + "\\n")
            if "new-trial" not in state["trials"]:
                state["trials"].append("new-trial")
            state_path.write_text(json.dumps(state))
            report_path.write_text(json.dumps({"prediction_validation": state}))
            Path("docs/nba_model_persistence.json").write_text(json.dumps({"observed_trials": state["trials"]}))
            writer = os.environ.get("COMPETING_VALIDATION_WRITER")
            marker = temp / "competing-push-completed"
            if writer and not marker.exists():
                competing = {"trials": ["original-trial", "concurrent-trial"]}
                for path, value in ((state_path, competing),
                                    (report_path, {"prediction_validation": competing})):
                    (Path(writer) / path).write_text(json.dumps(value))
                def git(*args):
                    subprocess.run(["git", *args], cwd=writer, check=True, capture_output=True)
                git("add", str(state_path), str(report_path))
                git("commit", "-m", "newer validation state")
                git("push", "origin", "main")
                marker.touch()
            '''))

    def git(self, repo, *args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.PIPE)

    def write(self, repo, path, value):
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value))

    def run_loop(self, concurrent=False, terminal_storage_failure=False):
        if concurrent:
            self.write(self.writer, self.STATE, {"trials": ["original-trial"]})
        self.git(self.writer, "add", ".")
        self.git(self.writer, "commit", "-m", "initial source and evidence")
        self.git(self.root, "clone", "--bare", "writer", "origin")
        self.git(self.writer, "remote", "add", "origin", (self.root / "origin").as_uri())
        self.git(self.root, "clone", "--depth=1", (self.root / "origin").as_uri(), "bot")
        temp = self.root / "runner-temp"
        temp.mkdir()
        (temp / "observations").write_text("{}")
        env = {**os.environ, "RUNNER_TEMP": str(temp)}
        if concurrent:
            env["COMPETING_VALIDATION_WRITER"] = str(self.writer)
        if terminal_storage_failure:
            hook = self.root / "origin/hooks/pre-receive"
            hook.write_text("#!/bin/sh\necho 'GH001: Large files detected' >&2\nexit 1\n")
            hook.chmod(0o755)
        result = subprocess.run(["bash", "-c", self.loop], cwd=self.bot, env=env,
                                capture_output=True, text=True, timeout=40)
        if terminal_storage_failure:
            self.assertEqual(result.returncode, 76, result.stdout + result.stderr)
            self.assertEqual(len((temp / "observed-states.jsonl").read_text().splitlines()), 1)
            self.assertIn("GitHub file size limit", result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads(self.git(self.root / "origin", "show", "main:" + self.STATE))
        report = json.loads(self.git(self.root / "origin", "show", "main:" + self.REPORT))
        self.assertEqual(report["prediction_validation"], state)
        nba = json.loads(self.git(self.root / "origin", "show", "main:docs/nba_model_persistence.json"))
        self.assertEqual(nba["observed_trials"], state["trials"])
        self.assertEqual(json.loads(self.git(self.root / "origin", "show", "main:" + self.freeze_path)), self.frozen)
        goblin_state = json.loads(self.git(self.root / "origin", "show", "main:data/goblin/frozen_evidence.json"))
        goblin_report = json.loads(self.git(self.root / "origin", "show", "main:docs/goblin_candidates.json"))
        self.assertEqual(goblin_state, self.goblin_frozen)
        packed = subprocess.check_output(["git", "show", "main:data/goblin/frozen_evidence.json.gz"], cwd=self.root / "origin")
        self.assertEqual(json.loads(gzip.decompress(packed)), self.goblin_frozen)
        self.assertEqual(goblin_report["evidence"], goblin_state)
        goblin_browser = json.loads(self.git(self.root / "origin", "show", "main:docs/goblin_browser.json"))
        self.assertEqual(goblin_browser["evidence"], goblin_state)
        goblin_results = json.loads(self.git(self.root / "origin", "show", "main:docs/nba_goblin_results.json"))
        self.assertEqual(goblin_results["evidence"], goblin_state)
        shard = json.loads(self.git(self.root / "origin", "show", "main:data/goblin/combined_vectors/2026-12-20.json"))
        self.assertEqual(shard["source"], goblin_state)
        observations = [json.loads(line) for line in (temp / "observed-states.jsonl").read_text().splitlines()]
        return state, observations, result.stdout

    def test_terminal_storage_failure_does_not_repeat_learning(self):
        self.run_loop(terminal_storage_failure=True)

    def test_first_validation_state_is_published_with_its_report(self):
        state, observations, _ = self.run_loop()
        self.assertEqual(state, {"trials": ["new-trial"]})
        self.assertEqual(observations, [{"trials": []}])

    def test_competing_validation_update_is_reloaded_before_recomputation(self):
        state, observations, output = self.run_loop(concurrent=True)
        self.assertEqual(state, {"trials": ["original-trial", "concurrent-trial", "new-trial"]})
        self.assertEqual(observations, [{"trials": ["original-trial"]},
                                       {"trials": ["original-trial", "concurrent-trial"]}])
        self.assertIn("Publication requires recomputation from current main", output)
