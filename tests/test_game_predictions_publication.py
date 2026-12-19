"""Run real Git publication races and the production workflow retry loop."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

from scripts import publish_sports_snapshot as publisher

ROOT = Path(__file__).resolve().parents[1]
OBSERVATIONS = "data/game_predictions/observations.json"
EVIDENCE = "data/game_predictions/evidence.json"
REPORT = "docs/game_predictions.json"
WORKFLOW = ROOT / ".github/workflows/full-game-predictions.yml"


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.PIPE)


def write(repo, path, value):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value))


def configure(repo):
    git(repo, "config", "user.name", "test")
    git(repo, "config", "user.email", "test@example.invalid")


class FullGamePublication(unittest.TestCase):
    def test_snapshot_contract_covers_inputs_and_only_three_outputs(self):
        self.assertEqual(set(publisher.OUTPUTS["game_predictions"]), {OBSERVATIONS, EVIDENCE, REPORT})
        dependencies = publisher.SHARED + publisher.EXTRA["game_predictions"] + publisher.OUTPUTS["game_predictions"]
        for path in (OBSERVATIONS, EVIDENCE, REPORT, "game_predictions/pipeline.py", "game_predictions/nba.py",
                     "game_predictions/nfl.py", "game_predictions/recovery.py", "data/model_lab/feeds.json",
                     "docs/nba_schedule.json", "docs/nba_season_schedule_2026_27.json",
                     "docs/injury_context.json", "docs/official_nba_game_ids.json",
                     "docs/verified_nba_roster_departures.json", "docs/nfl/data/schedule_2026.json",
                     "docs/nfl/data/verified_inactives_2026.json", "docs/nfl/data/game_availability_2026.json",
                     "learning/nfl_passing_finals.py", "learning/feeds.py"):
            self.assertTrue(publisher.matches(path, dependencies), path)
        self.assertFalse(publisher.matches("docs/production_readiness.json", dependencies))

    def test_real_competing_writers_require_recompute_for_every_state_file(self):
        for incoming, status in ((OBSERVATIONS, 75), (EVIDENCE, 75), (REPORT, 75),
                                 ("data/model_lab/feeds.json", 75), ("game_predictions/pipeline.py", 75),
                                 ("docs/nfl/data/game_availability_2026.json", 75),
                                 ("docs/nba_season_schedule_2026_27.json", 75),
                                 ("docs/production_readiness.json", 0)):
            with self.subTest(incoming=incoming), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                git(root, "init", "-b", "main", "writer")
                writer, bot = root / "writer", root / "bot"
                configure(writer)
                for path in (OBSERVATIONS, EVIDENCE, REPORT):
                    write(writer, path, {"original": True})
                git(writer, "add", "."); git(writer, "commit", "-m", "base")
                git(root, "clone", "--bare", "writer", "origin")
                git(writer, "remote", "add", "origin", (root / "origin").as_uri())
                git(root, "clone", "--depth=1", (root / "origin").as_uri(), "bot")
                configure(bot)
                for path in (OBSERVATIONS, EVIDENCE, REPORT):
                    write(bot, path, {"generated": True})
                git(bot, "add", "."); git(bot, "commit", "-m", "snapshot")
                write(writer, incoming, {"concurrent": True})
                git(writer, "add", incoming); git(writer, "commit", "-m", "concurrent")
                git(writer, "push", "origin", "main")
                self.assertEqual(publisher.publish("game_predictions", bot), status)
                self.assertEqual(json.loads(git(root / "origin", "show", "main:" + incoming)), {"concurrent": True})
                for path in (OBSERVATIONS, EVIDENCE, REPORT):
                    expected = {"generated": True} if status == 0 else {"concurrent": True} if path == incoming else {"original": True}
                    self.assertEqual(json.loads(git(root / "origin", "show", "main:" + path)), expected)

    def test_scheduled_publishing_and_both_site_handoffs_are_trusted_main_only(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("cron: '*/30 * * * *'", workflow)
        self.assertIn("'Learn from verified sports finals'", workflow)
        self.assertIn("OPENBLAS_NUM_THREADS: '1'", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        publish = workflow.split("  publish:\n", 1)[1]
        gates = ("github.ref == 'refs/heads/main'", "github.event_name != 'pull_request'",
                 "github.event.workflow_run.head_repository.full_name == github.repository",
                 "github.event.workflow_run.head_branch == 'main'", "github.event.workflow_run.conclusion == 'success'",
                 "github.event.workflow_run.event != 'pull_request'", "github.event.workflow_run.event != 'pull_request_target'")
        for gate in gates:
            self.assertIn(gate, publish)
        self.assertNotIn("secrets.", workflow)
        for path in ("pages-controlled.yml", "dames-cloudflare-staging.yml"):
            handoff = (ROOT / ".github/workflows" / path).read_text()
            self.assertIn('"Publish independent NBA and NFL full-game predictions"', handoff)
            for gate in gates[2:]:
                self.assertIn(gate, handoff)
        from scripts.verify_public_dames_release import SHELL_FILES, MARKET_DATA_FILES
        from scripts.verify_legacy_pages_release import MARKET_SHELL_PATHS, GENERATED_MARKET_PATHS
        for filename in ("game-predictions.js", "game-predictions.css"):
            self.assertIn(filename, SHELL_FILES)
            self.assertIn("dames-picks/" + filename, MARKET_SHELL_PATHS)
        self.assertIn("../game_predictions.json", MARKET_DATA_FILES)
        self.assertIn("game_predictions.json", GENERATED_MARKET_PATHS)


class ActualWorkflowRecovery(unittest.TestCase):
    """Only model fitting is stubbed; Git, merge logic, and shell steps are real."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.writer, self.bot = self.root / "writer", self.root / "bot"
        git(self.root, "init", "-b", "main", "writer")
        configure(self.writer)
        self.frozen = {"original": {"forecast": {"p": 0.61, "saved_at": "2000-01-01T00:00:00Z"}}}
        write(self.writer, EVIDENCE, {"entries": self.frozen})
        write(self.writer, REPORT, {})
        for path in ("scripts/publish_sports_snapshot.py", "game_predictions/recovery.py"):
            target = self.writer / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / path).read_bytes())
        (self.writer / "game_predictions/__init__.py").write_text("")
        (self.writer / "game_predictions/feeds.py").write_text(textwrap.dedent('''\
            import json, os
            from pathlib import Path
            when = "2000-01-01T01:00:00Z"
            report = {"schema":"DAMES_GAME_OBSERVATIONS_V1", "generated":when, "paid_requests":0,
                "games":{"NFL:game-1":{"sport":"NFL", "game_id":"game-1", "observed_at":when,
                    "status":"final", "home_score":20, "away_score":17}},
                "quotes":[{"observed_at":when, "line":43.5}],
                "requests":{"NFL:2000-01-01":{"at":when, "status":"observed"}},
                "request_count":1, "errors":[], "rejected":[]}
            target = Path("data/game_predictions/observations.json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(report))
            with (Path(os.environ["RUNNER_TEMP"]) / "collection-calls").open("a") as stream:
                stream.write("one bounded collection\\n")
            '''))
        (self.writer / "game_predictions/pipeline.py").write_text(textwrap.dedent('''\
            import json, os, subprocess, sys
            from pathlib import Path
            assert sys.argv[1:] == ["--refresh"]
            temp = Path(os.environ["RUNNER_TEMP"])
            state_path = Path("data/game_predictions/evidence.json")
            observations_path = Path("data/game_predictions/observations.json")
            report_path = Path("docs/game_predictions.json")
            state = json.loads(state_path.read_text())
            observations = json.loads(observations_path.read_text())
            if os.environ.get("PIPELINE_REFRESH_RECEIPT") and "NFL:2000-01-02" not in observations["requests"]:
                # Model a collection window expiring between initial capture
                # and pipeline refresh. A retry must retain this spent receipt.
                when = "2000-01-01T01:30:00Z"
                observations["generated"] = max(observations["generated"], when)
                observations["requests"]["NFL:2000-01-02"] = {"at":when,"status":"observed"}
                observations["quotes"].append({"observed_at":when,"line":42.5})
                observations_path.write_text(json.dumps(observations))
                with (temp / "pipeline-collection-calls").open("a") as stream:
                    stream.write("new pipeline collection\\n")
            with (temp / "reloaded.jsonl").open("a") as stream:
                stream.write(json.dumps({"state":state,"observations":observations}) + "\\n")
            state["entries"].setdefault("new", {"forecast":{"p":0.57}})
            state_path.write_text(json.dumps(state))
            report_path.write_text(json.dumps({"evidence":state,"observations":observations}))
            writer = os.environ.get("COMPETING_GAME_WRITER")
            marker = temp / "competing-completed"
            if writer and not marker.exists():
                writer = Path(writer)
                concurrent = json.loads((writer / state_path).read_text())
                concurrent["entries"]["concurrent"] = {"forecast":{"p":0.72}}
                newer = json.loads((temp / "game-observations.json").read_text())
                when = "2000-01-01T02:00:00Z"
                newer["generated"] = when
                newer["games"]["NFL:game-1"].update(observed_at=when, home_score=24)
                newer["requests"]["NFL:2000-01-01"]["at"] = when
                newer["quotes"] = [{"observed_at":when,"line":44.5}]
                (writer / observations_path).write_text(json.dumps(newer))
                (writer / state_path).write_text(json.dumps(concurrent))
                (writer / report_path).write_text(json.dumps({"evidence":concurrent}))
                def git(*args):
                    subprocess.run(["git", *args], cwd=writer, check=True, capture_output=True)
                git("add", str(observations_path), str(state_path), str(report_path))
                git("commit", "-m", "newer observation and evidence")
                git("push", "origin", "main")
                marker.touch()
            '''))

    def run_workflow(self, concurrent=False, refresh_during_pipeline=False):
        git(self.writer, "add", "."); git(self.writer, "commit", "-m", "existing evidence and source")
        git(self.root, "clone", "--bare", "writer", "origin")
        git(self.writer, "remote", "add", "origin", (self.root / "origin").as_uri())
        git(self.root, "clone", "--depth=1", (self.root / "origin").as_uri(), "bot")
        runner = self.root / "runner-temp"; runner.mkdir()
        env = {**os.environ, "RUNNER_TEMP": str(runner)}
        if concurrent:
            env["COMPETING_GAME_WRITER"] = str(self.writer)
        if refresh_during_pipeline:
            env["PIPELINE_REFRESH_RECEIPT"] = "1"
        workflow = WORKFLOW.read_text()
        for name in ("Observe bounded free scoreboards", "Publish forecasts and grade verified finals"):
            step = workflow.split("      - name: " + name + "\n", 1)[1]
            code = textwrap.dedent(step.split("        run: |\n", 1)[1].split("      - name:", 1)[0])
            result = subprocess.run(["bash", "-c", code], cwd=self.bot, env=env,
                                    capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = json.loads(git(self.root / "origin", "show", "main:" + EVIDENCE))
        report = json.loads(git(self.root / "origin", "show", "main:" + REPORT))
        observations = json.loads(git(self.root / "origin", "show", "main:" + OBSERVATIONS))
        self.assertEqual(state, report["evidence"])
        self.assertEqual(observations, report["observations"])
        self.assertEqual(state["entries"]["original"], self.frozen["original"])
        self.assertEqual((runner / "collection-calls").read_text(), "one bounded collection\n")
        captured = json.loads((runner / "game-observations.json").read_text())
        self.assertEqual(captured["games"]["NFL:game-1"]["observed_at"], "2000-01-01T01:00:00Z")
        if refresh_during_pipeline:
            self.assertEqual((runner / "pipeline-collection-calls").read_text(), "new pipeline collection\n")
        reloaded = [json.loads(line) for line in (runner / "reloaded.jsonl").read_text().splitlines()]
        return state, observations, reloaded, result.stdout

    def test_first_publication_commits_all_outputs_and_preserves_original_forecasts(self):
        state, observations, reloaded, _ = self.run_workflow()
        self.assertEqual(set(state["entries"]), {"original", "new"})
        self.assertEqual(len(reloaded), 1)
        self.assertEqual(observations["games"]["NFL:game-1"]["home_score"], 20)

    def test_retry_reloads_newer_evidence_and_merges_original_receipts(self):
        state, observations, reloaded, stdout = self.run_workflow(concurrent=True)
        self.assertEqual(set(state["entries"]), {"original", "concurrent", "new"})
        self.assertEqual([set(row["state"]["entries"]) for row in reloaded],
                         [{"original"}, {"original", "concurrent"}])
        self.assertEqual(observations["games"]["NFL:game-1"]["home_score"], 24)
        self.assertEqual(observations["requests"]["NFL:2000-01-01"]["at"], "2000-01-01T02:00:00Z")
        self.assertEqual({q["observed_at"] for q in observations["quotes"]},
                         {"2000-01-01T01:00:00Z", "2000-01-01T02:00:00Z"})
        self.assertIn("Publication requires recomputation from current main", stdout)

    def test_retry_preserves_new_requests_made_after_initial_collection(self):
        state, observations, reloaded, _ = self.run_workflow(concurrent=True, refresh_during_pipeline=True)
        self.assertEqual(set(state["entries"]), {"original", "concurrent", "new"})
        self.assertEqual(len(reloaded), 2)
        self.assertEqual(observations["requests"]["NFL:2000-01-02"]["at"], "2000-01-01T01:30:00Z")
        self.assertEqual({q["observed_at"] for q in observations["quotes"]},
                         {"2000-01-01T01:00:00Z", "2000-01-01T01:30:00Z", "2000-01-01T02:00:00Z"})


if __name__ == "__main__":
    unittest.main()
