"""Coverage gate tests: synthetic evidence verifies behavior, not projection skill."""
from pathlib import Path
import runpy
import unittest

try:
    assess
except NameError:
    assess = runpy.run_path(str(Path(__file__).with_name("audit_opportunity_evidence.py")))["assess"]


class TestEvidenceGate(unittest.TestCase):
    def fixture(self, sport="NBA", metric="potential_assists"):
        common = dict(sport=sport, player_id="official-player-id", team="TEAM")
        target = dict(common, event_id="target", capture_at="2026-12-10T21:00:00Z",
                      start="2026-12-10T22:00:00Z")
        finals = [dict(common, event_id=f"prior-{i}", final_at=f"2026-12-0{i}T12:00:00Z")
                  for i in range(1, 7)]
        observations = [dict(common, event_id=f"prior-{i}", observed_at=f"2026-12-0{i}T13:00:00Z",
                             metric=metric, source_id="permitted", record_sha256="a" * 64, count=i)
                        for i in range(1, 7)]
        sources = {"permitted": dict(origin="licensed_example", permission_reference="synthetic",
                    data_class="TRUE_PER_PLAYER_GAME_COUNT", metric_scopes=[metric],
                    usage_review="PERMITTED_FOR_PROP_MODEL")}
        return target, observations, finals, sources

    def test_matched_window(self):
        target, obs, finals, sources = self.fixture()
        result = assess([target], obs, finals, sources)
        self.assertFalse(result["model_evaluated"])
        self.assertEqual(result["by_metric"]["potential_assists"]["usable_targets"], 1)

    def test_missing_recent_row_does_not_use_older_row(self):
        target, obs, finals, sources = self.fixture()
        row = assess([target], obs[:-1], finals, sources)["by_metric"]["potential_assists"]
        self.assertEqual(row["usable_targets"], 0)
        self.assertEqual(row["usable_prior_games"], 4)

    def test_revision_on_or_after_capture_excluded(self):
        target, obs, finals, sources = self.fixture()
        obs[-1]["observed_at"] = target["capture_at"]
        row = assess([target], obs, finals, sources)["by_metric"]["potential_assists"]
        self.assertEqual(row["usable_targets"], 0)
        self.assertEqual(row["reasons"]["NO_POINT_IN_TIME_EVIDENCE"], 1)

    def test_restricted_primary_receiver_route_cannot_be_relabelled(self):
        target, obs, finals, sources = self.fixture("NFL", "routes_run")
        sources["permitted"]["origin"] = "nflverse_participation"
        row = assess([target], obs, finals, sources)["by_metric"]["routes_run"]
        self.assertEqual(row["usable_targets"], 0)
        self.assertEqual(row["reasons"]["RESTRICTED_OR_WRONG_SCOPE_SOURCE"], 5)

    def test_only_exact_same_team_history(self):
        target, obs, finals, sources = self.fixture()
        obs[-1]["team"] = "OTHER"
        row = assess([target], obs, finals, sources)["by_metric"]["potential_assists"]
        self.assertEqual(row["usable_prior_games"], 4)

    def test_conflict_is_not_an_observation(self):
        target, obs, finals, sources = self.fixture()
        obs.append(dict(obs[-1], count=15))
        row = assess([target], obs, finals, sources)["by_metric"]["potential_assists"]
        self.assertEqual(row["usable_targets"], 0)
        self.assertGreater(row["reasons"]["CONFLICTING_ELIGIBLE_COUNTS"], 0)

    def test_verified_zero_valid_bool_invalid(self):
        target, obs, finals, sources = self.fixture()
        obs[-1]["count"] = 0
        self.assertEqual(assess([target], obs, finals, sources)["by_metric"]["potential_assists"]["usable_targets"], 1)
        obs[-1]["count"] = False
        self.assertEqual(assess([target], obs, finals, sources)["by_metric"]["potential_assists"]["usable_targets"], 0)

    def test_time_zone_required(self):
        target, obs, finals, sources = self.fixture()
        target["capture_at"] = "2026-12-10T21:00:00"
        with self.assertRaises(ValueError):
            assess([target], obs, finals, sources)


if __name__ == "__main__":
    unittest.main()
