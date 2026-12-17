"""Exercise the lifecycle publisher with actual competing git writers, no network."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import publish_sports_snapshot as pub


class LifecyclePublicationTests(unittest.TestCase):
    def test_replays_unrelated_commit_but_rejects_changed_inputs_and_outputs(self):
        for incoming, expected in (
            ("docs/production_readiness.json", 0),
            ("docs/nba_season_schedule_2026_27.json", 75),
            ("docs/nba/standard-quotes/test.json", 75),
            ("docs/nfl/data/schedule_2026.json", 75),
            ("docs/current_form.json", 75),
            ("docs/ai_projection_form_evidence.json", 75),
            ("docs/ai_forecast_actual_ledger.json", 75),
            ("docs/ai_no_line_pregame_archive.json", 75),
            ("docs/nba/verified_historical_start_revisions.json", 75),
            ("data/nba/research/exact_line_model_comparisons.json", 75),
            ("docs/pregame_lifecycle_readiness.json", 75),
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
                write(worker, "docs/pregame_lifecycle_readiness.json", "old")
                git(worker,"commit","-m","base")
                git(worker,"remote","add","origin",str(remote))
                git(worker,"push","-u","origin","main")
                git(root,"clone","-b","main",str(remote),str(other))
                git(other,"config","user.name","Test")
                git(other,"config","user.email","test@example.com")
                write(worker,"docs/pregame_lifecycle_readiness.json","new")
                git(worker,"commit","-m","generated receipt")
                write(other,incoming,"concurrent")
                git(other,"commit","-m","concurrent change")
                git(other,"push","origin","main")
                self.assertEqual(pub.publish("lifecycle",repo=worker),expected)
                git(other,"fetch","origin","main")
                self.assertEqual(git(other,"show","origin/main:docs/pregame_lifecycle_readiness.json"),
                                 "new" if expected==0 else "concurrent" if incoming=="docs/pregame_lifecycle_readiness.json" else "old")
                if expected==0:
                    self.assertEqual(git(other,"show","origin/main:"+incoming),"concurrent")

    def test_input_contract_covers_all_receipt_dependencies(self):
        patterns=pub.SHARED+pub.EXTRA["lifecycle"]
        for path in ("docs/nba_odds_github_board.json","docs/nba_schedule.json",
                     "docs/nba_season_schedule_2026_27.json","docs/verified_official_nba_fixtures.json",
                     "docs/nba/standard-quotes/a.json","docs/nfl/data/latest_2026.csv",
                     "docs/nfl/data/frozen_pick_history_2026.csv.gz","docs/current_form.json",
                     "docs/ai_projection_form_evidence.json","docs/ai_no_line_pregame_archive.json",
                     "docs/ai_forecast_actual_ledger.json","docs/nba/verified_historical_start_revisions.json",
                     "data/nba/research/exact_line_model_comparisons.json",
                     "iphone_bot/automatic_line_coverage.py","scripts/reconcile_nfl_picks.py"):
            self.assertTrue(pub.matches(path,patterns),path)
        self.assertFalse(pub.matches("docs/production_readiness.json",patterns))
