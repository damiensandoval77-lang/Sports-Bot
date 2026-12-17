"""Capture health uses the same checked publication lease as other reports."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts import publish_sports_snapshot as pub


class CapturePublicationTests(unittest.TestCase):
    def test_capture_inputs_include_all_immutable_dependencies(self):
        patterns=pub.SHARED+pub.EXTRA["capture"]+pub.OUTPUTS["capture"]
        for name in (
                "docs/tonight_capture_gradeability.json", "docs/primary_model_missing_diagnostics.json",
                "docs/nba_odds_github_board.json", "docs/nba/standard-quotes/today.json",
                "docs/nba/reviewed_prequote_forecasts.json", "docs/nba/verified_historical_start_revisions.json",
                "docs/nfl/data/frozen_pick_history_2026.csv.gz",
                "docs/nba_schedule.json", "docs/nba_season_schedule_2026_27.json",
                "docs/verified_official_nba_fixtures.json", "docs/official_nba_game_ids.json",
                "docs/verified_nba_roster_departures.json", "docs/verified_final_player_cache.json",
                "docs/current_form.json", "docs/ai_projection_form_evidence.json",
                "docs/ai_projection_fallback.json", "docs/ai_no_line_pregame_archive.json",
                "docs/ai_forecast_actual_ledger.json", "docs/prizepicks_pregame_line_archive.json",
                "docs/lagged_matchup_all_market_ledger.json", "docs/lagged_matchup_live_all_markets.json",
                "docs/standard_quote_ai_research_archive.json", "data/nba/research/exact_line_model_comparisons.json"):
            self.assertTrue(pub.matches(name,patterns),name)
        self.assertFalse(pub.matches("docs/model_learning.json",patterns))

    def test_real_git_preserves_unrelated_updates_and_rejects_changed_evidence(self):
        report="docs/tonight_capture_gradeability.json"
        for incoming, expected in (("docs/model_learning.json",0),
                ("docs/nba/standard-quotes/today.json",75),
                ("docs/nfl/data/schedule_2026.json",75),
                ("docs/ai_projection_form_evidence.json",75),(report,75)):
            with self.subTest(incoming=incoming), tempfile.TemporaryDirectory() as d:
                root=Path(d)
                def git(cwd,*args):
                    return subprocess.run(["git",*args],cwd=cwd,check=True,capture_output=True,text=True).stdout
                remote=root/"remote"; worker=root/"worker"; other=root/"other"
                git(root,"init","--bare",str(remote))
                git(root,"init","-b","main",str(worker))
                def config(repo):
                    git(repo,"config","user.name","Test")
                    git(repo,"config","user.email","test@example.com")
                def write(repo,name,value):
                    p=repo/name
                    p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_text(value)
                    git(repo,"add",name)
                config(worker)
                write(worker,report,"old")
                git(worker,"commit","-m","base")
                git(worker,"remote","add","origin",str(remote))
                git(worker,"push","-u","origin","main")
                git(root,"clone","-b","main",str(remote),str(other))
                config(other)
                write(worker,report,"new receipt")
                write(worker,"docs/primary_model_missing_diagnostics.json","diagnostic")
                git(worker,"commit","-m","receipt")
                write(other,incoming,"concurrent")
                git(other,"commit","-m","other publisher")
                git(other,"push","origin","main")
                self.assertEqual(pub.publish("capture",repo=worker),expected)
                git(other,"fetch","origin","main")
                self.assertEqual(git(other,"show","origin/main:"+report),
                    "new receipt" if expected==0 else "concurrent" if incoming==report else "old")
                self.assertEqual(git(other,"show","origin/main:"+incoming),"concurrent")
                if expected==0:
                    self.assertEqual(git(other,"show","origin/main:docs/primary_model_missing_diagnostics.json"),"diagnostic")
