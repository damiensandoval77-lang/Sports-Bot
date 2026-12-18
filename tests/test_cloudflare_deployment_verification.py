"""A reachable staging Worker must not hide lost bindings or spending changes."""
import copy
import unittest
from scripts.verify_dames_cloudflare_deployment import validate_health


class DeploymentVerification(unittest.TestCase):
    def setUp(self):
        self.health = {"service": "dames-picks-staging", "stage": "staging",
                       "worker_reachable": True, "database_binding_present": True,
                       "paid_provider_calls": "disabled", "provider_collection_configured": False,
                       "scheduler_mode": "cloudflare_cron_github_actions",
                       "github_handoff": {"enabled": True, "credit_caps": {"monthly": 450, "daily": 12}},
                       "github_actions_wake": {"configured": True}}

    def test_expected_running_configuration(self):
        validate_health(self.health)

    def test_reachable_but_unsafe_or_incomplete_configuration_is_rejected(self):
        for key, value in [("paid_provider_calls", "enabled"), ("database_binding_present", False),
                           ("stage", "preview"), ("github_actions_wake", {"configured": False}),
                           ("github_handoff", {"enabled": True, "credit_caps": {"monthly": 500, "daily": 12}}),
                           ("github_handoff", {"enabled": True})]:
            changed = copy.deepcopy(self.health)
            changed[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_health(changed)

    def test_missing_report_cannot_pass(self):
        with self.assertRaises(ValueError):
            validate_health({})


if __name__ == "__main__":
    unittest.main()
