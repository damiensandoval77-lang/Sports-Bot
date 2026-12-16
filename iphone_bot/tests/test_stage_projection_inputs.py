import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from iphone_bot.stage_projection_inputs import stage, newer


class TestPublication(unittest.TestCase):
    def test_racing_publication(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            now = datetime(2026, 12, 15, 20, tzinfo=timezone.utc)
            old = "2026-12-15T18:00:00Z"
            recent = "2026-12-15T19:00:00Z"
            def save(name, **values):
                (root/name).write_text(json.dumps(values))
            save("nba-form.json", updated_at=recent, latest_game_date="2026-12-12", players=[1])
            save("current_form.json", updated_at=old, latest_game_date="2026-12-14")
            save("nba-schedule.json", generated_at=old, coverage_complete=True, games=[1])
            save("nba_schedule.json", generated_at=recent)
            save("no-line-ai.json", generated_at=old, predictions=[])
            save("ai_projection_fallback.json", generated_at=recent, predictions=[1])
            stage(root, root, now)
            self.assertEqual(json.loads((root/"ai_projection_fallback.json").read_text())["predictions"], [1])
            self.assertEqual(json.loads((root/"nba_schedule.json").read_text())["generated_at"], recent)
            self.assertEqual(json.loads((root/"current_form.json").read_text())["latest_game_date"], "2026-12-14")
            with self.assertRaises(ValueError):
                newer({"time":"2026-12-16T01:00:00Z"}, {}, "time", now)
            save("ai_projection_fallback.json", generated_at=old)
            save("no-line-ai.json", generated_at=recent,status="PREGAME_PROJECTIONS_NO_LINES",
                 predictions=[dict(player_id="7",team="SAC",game="A @ B",start="2026-12-16T01:00:00Z")])
            save("injury_context.json",status="OFFICIAL_NBA_REPORT_VERIFIED",
                 report_issued_at="2026-12-15T19:30:00Z",injury_data_verified=True,
                 players=[dict(player_id="7",team="SAC",game_date="2026-12-15",status="Out")])
            stage(root, root, now)
            view=json.loads((root/"ai_projection_fallback.json").read_text())
            self.assertEqual(view["generated_at"], recent)
            self.assertEqual(view["official_out_rows_withheld"],1)
            self.assertEqual(view["predictions"],[])

    def test_history_evidence_survives_newer_form_publication(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)
            now=datetime(2026,12,15,20,tzinfo=timezone.utc)
            old="2026-12-15T18:00:00Z"
            latest="2026-12-15T19:00:00Z"
            def save(name, **values):
                (root/name).write_text(json.dumps(values))
            save("nba-form.json",updated_at=old,latest_game_date="2026-12-14",players=[{"id":"7"}])
            save("current_form.json",updated_at=latest,latest_game_date="2026-12-14",players=[{"id":"7"}])
            save("nba-schedule.json",generated_at=old,coverage_complete=True,games=[1])
            save("nba_schedule.json",generated_at=latest)
            save("ai_projection_fallback.json",generated_at=old)
            save("no-line-ai.json",generated_at=latest,status="PREGAME_PROJECTIONS_NO_LINES",
                 predictions=[{"player_id":"7"}],history_exclusions=[{"form_at":old}])
            stage(root,root,now)
            self.assertEqual(json.loads((root/"current_form.json").read_text())["updated_at"],latest)
            self.assertEqual(json.loads((root/"ai_projection_form_evidence.json").read_text())["updated_at"],old)
            save("ai_projection_fallback.json",generated_at=old)
            save("no-line-ai.json",generated_at=latest,status="PREGAME_PROJECTIONS_NO_LINES",
                 predictions=[{"player_id":"7"}],history_exclusions=[{"form_at":latest}])
            with self.assertRaises(ValueError):
                stage(root,root,now)
