"""Exercise the readiness publisher with actual competing git writers, no network."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import publish_sports_snapshot as pub


class ReadinessPublicationTests(unittest.TestCase):
    def test_replays_unrelated_commit_but_rejects_changed_inputs_and_outputs(self):
        for incoming, expected in (
            ("docs/model_learning.json", 0),
            ("docs/dames-picks/app_release_gate.json", 75),
            ("docs/nba_scoreboard_independent.json", 75),
            ("docs/nba_player_tracking_independent.json", 75),
            ("docs/dames-picks/browser_readiness.json", 75),
            ("docs/automatic_line_coverage.json", 75),
            ("docs/nba/standard-quotes/test.json", 75),
            ("docs/nfl/data/schedule_2026.json", 75),
            ("docs/current_form.json", 75),
            ("docs/ai_projection_form_evidence.json", 75),
            ("docs/ai_forecast_coverage_audit.json", 75),
            ("docs/ai_no_line_pregame_archive.json", 75),
            ("docs/nba/verified_historical_start_revisions.json", 75),
            ("data/nba/research/exact_line_model_comparisons.json", 75),
            ("docs/production_readiness.json", 75),
        ):
            with self.subTest(incoming=incoming), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                remote, worker, other = root/"remote", root/"worker", root/"other"
                def git(cwd, *args):
                    return subprocess.run(["git", *args], cwd=cwd, check=True,
                                          capture_output=True, text=True).stdout
                def write(repo, name, text):
                    p = repo/name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(text)
                    git(repo, "add", name)
                git(root, "init", "--bare", str(remote))
                git(root, "init", "-b", "main", str(worker))
                for k,v in (("user.name","Test"),("user.email","test@example.com")):
                    git(worker,"config",k,v)
                write(worker, "docs/production_readiness.json", "old")
                git(worker,"commit","-m","base")
                git(worker,"remote","add","origin",str(remote))
                git(worker,"push","-u","origin","main")
                git(root,"clone","-b","main",str(remote),str(other))
                git(other,"config","user.name","Test")
                git(other,"config","user.email","test@example.com")
                write(worker,"docs/production_readiness.json","new")
                git(worker,"commit","-m","generated receipt")
                write(other,incoming,"concurrent")
                git(other,"commit","-m","concurrent change")
                git(other,"push","origin","main")
                self.assertEqual(pub.publish("readiness",repo=worker),expected)
                git(other,"fetch","origin","main")
                self.assertEqual(git(other,"show","origin/main:docs/production_readiness.json"),
                                 "new" if expected==0 else "concurrent" if incoming=="docs/production_readiness.json" else "old")
                if expected==0:
                    self.assertEqual(git(other,"show","origin/main:"+incoming),"concurrent")

    def test_input_contract_covers_all_receipt_dependencies(self):
        patterns=pub.SHARED+pub.EXTRA["readiness"]+pub.OUTPUTS["readiness"]
        for path in (
            "docs/prizepicks_site.json",
            "docs/nightly_grade_health.json",
            "docs/live_player_tracking.json",
            "docs/data.json",
            "docs/ai_comparisons.json",
            "docs/verified_official_nba_fixtures.json",
            "docs/ai_prizepicks_quick_join_health.json",
            "docs/tonight_capture_gradeability.json",
            "docs/dames-picks/browser_readiness.json",
            "docs/dames-picks/published_pick_settlement.json",
            "docs/nba_schedule_horizon_audit.json",
            "docs/automatic_line_coverage.json",
            "docs/current_form.json",
            "docs/ai_projection_form_evidence.json",
            "docs/ai_no_line_pregame_archive.json",
            "docs/production_grading_reconciliation.json",
            "docs/nba/verified_historical_start_revisions.json",
            "docs/nba_prospective_comparison_audit.json",
            "docs/dames-picks/index.html",
            "docs/dames-picks/unified_readiness.json",
            "docs/ai_forecast_coverage_audit.json",
            "docs/nba/standard-quotes/example.json",
            "docs/nfl/data/grading_health_2026.json",
            "docs/nba_odds_github_board.json",
            "docs/nba_schedule.json",
            "docs/ai_projection_fallback.json",
            "docs/verified_final_player_cache.json",
            "docs/official_nba_game_ids.json",
            "docs/verified_nba_roster_departures.json",
            "docs/injury_context.json",
            "data/nba/research/exact_line_model_comparisons.json",
            "docs/production_readiness.json",
            "docs/dames-picks/app_release_gate.json",
            "docs/nba_scoreboard_independent.json",
            "docs/nba_player_tracking_independent.json",
        ):
            self.assertTrue(pub.matches(path,patterns),path)
        self.assertFalse(pub.matches("docs/model_learning.json",patterns))

    def test_lifecycle_pull_request_has_separate_concurrency_group(self):
        root=Path(__file__).resolve().parents[1]
        workflow=(root/".github/workflows/nba-full-game-lifecycle.yml").read_text()
        self.assertIn("group: nba-full-lifecycle-readiness-${{ github.event_name == 'pull_request' && github.ref || 'production' }}",workflow)
        self.assertIn("cancel-in-progress: false",workflow)
