"""Prevent legacy dispatch URLs from reviving providers or writable PR jobs."""
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".github/workflows"
ALIASES = ("nba-prizepicks-site-publish.yml", "publish_live_pp_ai_join.yml")
TARGET = "nba-current-exact-line-comparisons.yml"


def load(name):
    return yaml.safe_load((WORK/name).read_text())


def triggers(workflow):
    return workflow.get("on", workflow.get(True, {}))


class CurrentPublisherAliasTests(unittest.TestCase):
    def test_manual_and_scheduled_aliases_have_one_production_path(self):
        for name in ALIASES:
            with self.subTest(workflow=name):
                workflow = load(name)
                self.assertIn("workflow_dispatch", triggers(workflow))
                self.assertIn("schedule", triggers(workflow))
                self.assertEqual(workflow["permissions"], {"contents": "read"})
                production = workflow["jobs"]["current-comparisons"]
                self.assertEqual(production["uses"], "./.github/workflows/"+TARGET)
                self.assertEqual(production["if"], "github.event_name != 'pull_request'")
                self.assertEqual(production["permissions"], {"contents": "write"})
                self.assertNotIn("steps", production)
                self.assertNotIn("secrets", production)
                self.assertFalse(workflow["concurrency"]["cancel-in-progress"])
                self.assertIn("github.event.pull_request.number", workflow["concurrency"]["group"])

    def test_pr_jobs_only_validate_candidate_contracts_with_read_permissions(self):
        for name in ALIASES:
            with self.subTest(workflow=name):
                workflow = load(name)
                self.assertEqual(set(workflow["jobs"]), {"current-comparisons", "legacy-contracts"})
                tests = workflow["jobs"]["legacy-contracts"]
                self.assertEqual(tests["if"], "github.event_name == 'pull_request'")
                self.assertNotIn("permissions", tests)
                checkout = next(s for s in tests["steps"] if s.get("uses", "").startswith("actions/checkout@"))
                self.assertNotIn("ref", checkout.get("with", {}), "PR checks must not read main instead of the candidate")
                commands = "\n".join(s.get("run", "") for s in tests["steps"])
                self.assertIn("test_current_publisher_aliases", commands)
                self.assertIn("python -m unittest", commands)
                for forbidden in ("gh workflow", "git push", "ODDS_API_KEY", "PRIZEPICKS_API_KEY",
                                  "python -m iphone_bot.publish_", "python -u -m iphone_bot.publish_"):
                    self.assertNotIn(forbidden, commands)

    def test_target_publication_requires_main_and_trusted_successful_upstream(self):
        workflow = load(TARGET)
        self.assertIn("workflow_call", triggers(workflow))
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        publish = workflow["jobs"]["publish"]
        condition = publish["if"]
        for guard in ("github.ref == 'refs/heads/main'", "github.event_name != 'pull_request'",
                      "github.event.workflow_run.conclusion == 'success'",
                      "github.event.workflow_run.head_branch == 'main'",
                      "github.event.workflow_run.head_repository.full_name == github.repository",
                      "github.event.workflow_run.event != 'pull_request'",
                      "github.event.workflow_run.event != 'pull_request_target'"):
            self.assertIn(guard, condition)
        checkout = next(s for s in publish["steps"] if s.get("uses", "").startswith("actions/checkout@"))
        self.assertEqual(checkout["with"]["ref"], "main")
        commands = "\n".join(s.get("run", "") for s in publish["steps"])
        self.assertIn("python -m iphone_bot.publish_current_nba_comparisons --publish", commands)
        self.assertNotIn("gh workflow", commands)
        for old_output in ("docs/prizepicks_site.json", "docs/ai_prizepicks_quick_join.json",
                           "docs/ai_prizepicks_quick_join_health.json"):
            self.assertNotIn(old_output, commands)

    def test_alias_handoff_has_no_reusable_or_workflow_run_cycle(self):
        workflows = {p.name: yaml.safe_load(p.read_text()) for p in WORK.glob("*.yml")}
        by_name = {w.get("name"): name for name, w in workflows.items() if isinstance(w, dict)}
        edges = {name: set() for name in workflows}
        for name, workflow in workflows.items():
            for job in workflow.get("jobs", {}).values():
                called = job.get("uses", "")
                if called.startswith("./.github/workflows/"):
                    edges[name].add(called.rsplit("/", 1)[-1])
                for step in job.get("steps", []):
                    edges[name].update(re.findall(r"gh workflow run ([A-Za-z0-9_.-]+\.yml)", step.get("run", "")))
            for upstream in (triggers(workflow).get("workflow_run") or {}).get("workflows", []):
                if upstream in by_name:
                    edges[by_name[upstream]].add(name)
        for alias in ALIASES:
            seen, pending = set(), list(edges[alias])
            while pending:
                current = pending.pop()
                self.assertNotEqual(current, alias, "Alias is reachable from its own publication handoff")
                if current not in seen:
                    seen.add(current)
                    pending.extend(edges.get(current, ()))


if __name__ == "__main__":
    unittest.main()
