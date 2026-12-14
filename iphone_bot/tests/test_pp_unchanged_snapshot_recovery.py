"""Recovery dispatch contracts independent of conditional spelling."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
QUICK_JOIN=ROOT/".github/workflows/publish_live_pp_ai_join.yml"
WF="nba-prizepicks-site-publish.yml"

class UnchangedSnapshotRecoveryTests(unittest.TestCase):
    def test_saved_source_replays_without_requiring_a_legacy_publish_diff(self):
        text=(ROOT/".github/workflows"/WF).read_text()
        self.assertIn("uses: ./.github/workflows/nba-current-exact-line-comparisons.yml",text)
        self.assertNotIn("steps.publish.outputs.changed",text)
        self.assertNotIn("gh workflow run",text)
    def test_paid_provider_refresh_not_run_in_downstream_join(self):
        text=QUICK_JOIN.read_text()
        self.assertIn("uses: ./.github/workflows/nba-current-exact-line-comparisons.yml",text)
        self.assertNotIn("PRIZEPICKS_API_KEY",text)
        self.assertNotIn("fetch_prizepicks",text)
    def test_legacy_model_dispatches_are_retired_from_saved_source_alias(self):
        text=(ROOT/".github/workflows"/WF).read_text()
        for old in ("nba-prizepicks-ai-board.yml","nba-new-ai-all-markets.yml",
                    "nba-prizepicks-ai-research.yml","publish_live_pp_ai_join.yml"):
            self.assertNotIn("gh workflow run "+old,text)
if __name__=="__main__":unittest.main()
