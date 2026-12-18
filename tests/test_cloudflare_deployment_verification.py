"""A reachable staging Worker must not hide lost bindings or spending changes."""
import copy
import datetime as dt
from pathlib import Path
import subprocess
import tempfile
import textwrap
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


class DeploymentSourceGuard(unittest.TestCase):
    """Exercise the workflow's actual Git guard against concurrent publications."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Deployment guard test')
        self.git('config', 'user.email', 'deployment-test@example.invalid')
        self.write('cloudflare/dames-picks/src/worker.js', 'export default {};\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'checked source')
        self.checked = self.git('rev-parse', 'HEAD').strip()
        workflow = (Path(__file__).resolve().parents[1] /
                    '.github/workflows/dames-cloudflare-staging.yml').read_text()
        step = workflow.split('      - name: Reject superseded source and refresh only published data\n', 1)[1]
        self.guard = textwrap.dedent(step.split("          python - <<'PY'\n", 1)[1]
                                    .split('          PY\n', 1)[0])

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, text=True,
                                       stderr=subprocess.PIPE)

    def write(self, path, content='{}\n'):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def publish(self, paths):
        for path in paths:
            self.write(path)
        self.git('add', '.')
        self.git('commit', '-qm', 'concurrent publication')
        published = self.git('rev-parse', 'HEAD').strip()
        self.git('update-ref', 'refs/remotes/origin/main', published)
        self.git('checkout', '-q', '--detach', self.checked)
        return published

    def run_guard(self):
        return subprocess.run(['python', '-c', self.guard], cwd=self.repo,
                              capture_output=True, text=True)

    def test_actual_concurrent_learning_update_refreshes_without_source_change(self):
        worker = 'cloudflare/dames-picks/src/worker.js'
        original = (self.repo / worker).read_bytes()
        published = self.publish(['data/model_lab/slips.json',
                                  'data/model_lab/feeds.json',
                                  'data/model_lab/market_learning.json',
                                  'data/model_lab/calibration_trials.json',
                                  'data/model_lab/frozen_v2/2026-12-18.json',
                                  'docs/model_learning.json',
                                  'docs/nfl/data/current.csv'])
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), published)
        self.assertEqual((self.repo / worker).read_bytes(), original)
        self.assertTrue((self.repo / 'docs/model_learning.json').exists())
        self.assertTrue((self.repo / 'data/model_lab/calibration_trials.json').exists())

    def test_actual_market_producer_outputs_and_retention_do_not_supersede_source(self):
        from iphone_bot import market_quote_producer as producer

        worker = self.repo / 'cloudflare/dames-picks/src/worker.js'
        original = worker.read_bytes()
        now = dt.datetime(2026, 12, 18, 9, 47, tzinfo=dt.timezone.utc)
        receipt = dict(schema=producer.RECEIPT_SCHEMA, captured_at=now.isoformat(),
                       source='deployment-guard-test')
        receipt['receipt_id'] = producer.digest(receipt)
        state = {'_market_reference_batches': [{'receipt': receipt, 'quotes': []}]}
        producer.save_collections(self.repo, state, now)
        raw = self.repo / producer.RAW_FOLDER / now.date().isoformat() / (receipt['receipt_id'] + '.json')
        self.assertTrue(raw.is_file())
        for step in ('publication', 'retention'):
            with self.subTest(step=step):
                if step == 'retention':
                    producer.save_collections(self.repo, state, now + dt.timedelta(days=producer.RETENTION_DAYS + 1))
                    self.assertFalse(raw.exists())
                self.git('add', '.')
                self.git('commit', '-qm', 'concurrent market ' + step)
                published = self.git('rev-parse', 'HEAD').strip()
                self.git('update-ref', 'refs/remotes/origin/main', published)
                self.git('checkout', '-q', '--detach', self.checked)
                result = self.run_guard()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.git('rev-parse', 'HEAD').strip(), published)
                self.assertEqual(worker.read_bytes(), original)
                self.assertTrue((self.repo / producer.QUOTE_PATH).is_file())
                self.checked = published

    def test_new_source_or_unrecognized_data_never_replaces_checked_source(self):
        blocked = ['cloudflare/dames-picks/src/worker.js',
                   'cloudflare/dames-picks/wrangler.jsonc',
                   'cloudflare/dames-picks/package.json',
                   'docs/dames-picks/simple-app.js',
                   'docs/dames-picks/index.html',
                   '.github/workflows/dames-cloudflare-staging.yml',
                   'tests/test_cloudflare_deployment_verification.py',
                   'scripts/export_nfl_schedule.py',
                   'learning/validation.py',
                   'data/model_lab/settings.json',
                   'data/model_lab/calibration_trials.js',
                   'data/model_lab/calibration_trials.json.backup',
                   'data/model_lab/calibration_trials/nested.json',
                   'data/model_lab/market_quotes.js',
                   'data/model_lab/market_quote_receipts/config.json',
                   'data/model_lab/market_quote_receipts/2026-12-18/config.json',
                   'data/model_lab/market_quote_receipts/2026-12-18/' + 'a' * 64 + '.js',
                   'data/model_lab/market_quote_receipts/2026-12-18/nested/' + 'a' * 64 + '.json',
                   'data/model_lab/frozen_v2/config.json',
                   'data/model_lab/frozen_v2/2026-12-18.js',
                   'data/model_lab/frozen_v2/nested/2026-12-18.json']
        for path in blocked:
            with self.subTest(path=path):
                self.publish([path, 'docs/model_learning.json'])
                result = self.run_guard()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Superseded source', result.stderr)
                self.assertEqual(self.git('rev-parse', 'HEAD').strip(), self.checked)

    def test_source_renamed_into_allowed_data_still_blocks_deployment(self):
        worker = 'cloudflare/dames-picks/src/worker.js'
        (self.repo / 'data/model_lab').mkdir(parents=True)
        self.git('mv', worker, 'data/model_lab/slips.json')
        self.git('commit', '-qm', 'rename source into allowed data')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('checkout', '-q', '--detach', self.checked)
        result = self.run_guard()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(worker, result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), self.checked)
        self.assertTrue((self.repo / worker).is_file())


if __name__ == "__main__":
    unittest.main()
