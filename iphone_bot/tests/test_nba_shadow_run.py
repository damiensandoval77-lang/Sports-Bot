from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from iphone_bot.nba_shadow_run import (
    ABLATION_VERSION, Blocked, ROLE_BLOCKER, capture, official_slate,
    protected_directory, pull_bundle, seal,
)


T = datetime.fromisoformat("2026-12-12T16:00:00+00:00")
REF = "b"*40
BASE = {
    "status": "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE",
    "coverage": "PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY",
    "source_url": "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/main/nba/schedules/parquet/nba_schedule_2027.parquet",
    "games": [{"id":"123", "game":"Away @ Home", "away_abbreviation":"NYK",
               "home_abbreviation":"BOS", "start":"2026-12-12T22:00:00Z", "date_eastern":"2026-12-12"}],
}


class PrivateShadowTests(unittest.TestCase):
    def test_public_ci_may_not_capture(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"GITHUB_ACTIONS":"true"}):
            with self.assertRaisesRegex(Blocked, "RAW_LOCK_FORBIDDEN"):
                protected_directory(Path(d), Path.cwd())

    def test_checkout_and_non_owner_permissions_are_rejected(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"GITHUB_ACTIONS":"false"}):
            p = Path(d)
            self.assertEqual(protected_directory(p, Path.cwd()), p)
            with self.assertRaisesRegex(Blocked,"OUTSIDE_CHECKOUT"):
                protected_directory(p, p)
            (p/".git").mkdir()
            self.assertEqual(protected_directory(p, Path.cwd()), p)
            (p/".git"/"HEAD").write_text("ref: refs/heads/main\n")
            with self.assertRaisesRegex(Blocked,"OUTSIDE_ANY_GIT_CHECKOUT"):
                protected_directory(p, Path.cwd())
            (p/".git"/"HEAD").unlink()
            (p/".git").rmdir()
            os.chmod(p,0o755)
            with self.assertRaisesRegex(Blocked,"OWNER_MODE_0700"):
                protected_directory(p, Path.cwd())

    def test_posttip_and_bad_schedule_are_not_treated_as_pregame(self):
        with self.assertRaisesRegex(Blocked,"ALREADY_STARTED"):
            official_slate({"schedule_doc":BASE}, datetime.fromisoformat("2026-12-12T22:00:00+00:00"))
        with self.assertRaisesRegex(Blocked,"PROVENANCE_UNAVAILABLE"):
            official_slate({"schedule_doc":{**BASE,"source_url":"https://unverified.test"}}, T)
        bad = {**BASE,"games":[*BASE["games"],BASE["games"][0]]}
        with self.assertRaisesRegex(Blocked,"AMBIGUOUS_OFFICIAL_SLATE"):
            official_slate({"schedule_doc":bad}, T)

    def test_seal_is_private_and_cannot_replace_prior_lock(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            seal(p, "2026-12-12", {"raw_fixture":"original"})
            first = p/"nba_opportunity_shadow_2026-12-12.json"
            self.assertEqual(first.stat().st_mode & 0o777, 0o600)
            with self.assertRaisesRegex(Blocked, "ALREADY_LOCKED"):
                seal(p, "2026-12-12", {"raw_fixture":"replacement"})
            self.assertEqual(json.loads(first.read_bytes()), {"raw_fixture":"original"})

    def test_pin_and_no_line_schema_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            p.joinpath("refs_times.json").write_text(json.dumps({REF:"2026-12-12T12:00:00Z"}))
            p.joinpath("current_pinned.json").write_text("{}")
            p.joinpath(REF+".json").write_text("[]")
            with self.assertRaisesRegex(Blocked,"EXACT_PIN"):
                pull_bundle(p,REF,T)
            blob=json.dumps({"status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
                             "predictions":[{"line":None,"calibrated_probability":0.9}]})
            p.joinpath("current_pinned.json").write_text(blob)
            p.joinpath(REF+".json").write_text(blob)
            with self.assertRaisesRegex(Blocked,"CONTAMINATION"):
                pull_bundle(p,REF,T)

    def test_lock_stays_private_and_drops_late_computation(self):
        fake = {"candidates":[{"event_id":"123", "player_id":"DoNotExpose", "locked_ablation_forecasts":{
                "minutes_only": [3], "recomposed_baseline_control":[1],
                "opportunity_only":[2], "workload_only_control":[1]}}],
                "line_backed":False,"promotion_eligible":False,"locked_ablation_version":ABLATION_VERSION}
        data = {"schedule_doc":BASE, "forecast":[], "official":{},"espn":[],"cache":[],"forms":[],
                "baseline_publication":"2026-12-12T12:00:00Z","injury_observed_at":None,
                "baseline_ref":REF, "files":{}}
        with tempfile.TemporaryDirectory() as d, patch("iphone_bot.nba_shadow_run.preparation"):
            with self.assertRaisesRegex(Blocked,"AFTER_FIRST_OFFICIAL_TIP"):
                capture(data, Path(d), T, builder=lambda *a, **k:fake,
                        clock=lambda: datetime.fromisoformat("2026-12-12T22:00:01+00:00"))
            self.assertFalse(list(Path(d).iterdir()))
            s = capture(data, Path(d), T, builder=lambda *a, **k:fake, clock=lambda:T)
            self.assertEqual(s["role_distribution_status"],ROLE_BLOCKER)
            self.assertNotIn("DoNotExpose",json.dumps(s))
            self.assertEqual(s["arm_counts"]["minutes_shifted"],1)
            self.assertEqual(len(list(Path(d).iterdir())),1)


if __name__ == "__main__":
    unittest.main()
