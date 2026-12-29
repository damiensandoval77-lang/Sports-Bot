"""A reachable staging Worker must not hide lost bindings or spending changes."""
import copy
import datetime as dt
import json
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import patch
from scripts import verify_dames_cloudflare_deployment as verifier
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

    def test_deployed_game_interface_and_report_must_match_the_actual_build(self):
        self.assertIn('game-predictions.js', verifier.ASSETS)
        self.assertIn('game-predictions.css', verifier.ASSETS)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            built = root / 'cloudflare/dames-picks/dist'
            responses = {'/healthz': json.dumps(self.health).encode()}
            for path in ['dames-picks/' + name for name in verifier.ASSETS] + ['game_predictions.json', 'goblin_candidates.json']:
                target = built / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(('current: ' + path).encode())
                responses['/' + path] = target.read_bytes()
            with patch.object(verifier, 'ROOT', root), patch.object(verifier, 'fetch', side_effect=responses.__getitem__), \
                    patch.object(verifier.time, 'sleep'), patch('builtins.print'):
                verifier.main()
                for path in ('/dames-picks/game-predictions.js', '/dames-picks/game-predictions.css', '/game_predictions.json',
                             '/dames-picks/goblin-lines.js', '/dames-picks/goblin-lines.css', '/goblin_candidates.json'):
                    before = responses[path]
                    responses[path] = b'older deployed version'
                    with self.subTest(path=path), self.assertRaisesRegex(SystemExit, 'Staging verification failed'):
                        verifier.main()
                    responses[path] = before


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
                                  'data/goblin/frozen_evidence.json',
                                  'data/goblin/frozen_evidence.json.gz',
                                  'data/goblin/combined_vectors/2026-12-21.json',
                                  'docs/goblin_candidates.json',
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

    def test_concurrent_exact_line_ledger_publication_preserves_checked_source(self):
        ledger = 'data/nba/research/exact_line_model_comparisons.json'
        worker = self.repo / 'cloudflare/dames-picks/src/worker.js'
        original = worker.read_bytes()
        self.write(ledger, '{"original_forecasts": [1]}\n')
        self.git('add', ledger)
        self.git('commit', '-qm', 'existing research ledger')
        self.checked = self.git('rev-parse', 'HEAD').strip()
        published = self.publish([ledger, 'docs/nba_current_comparison_status.json',
                                  'docs/nba_prospective_comparison_audit.json'])
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), published)
        self.assertEqual(worker.read_bytes(), original)
        self.assertEqual((self.repo / ledger).read_text(), '{}\n')

    def test_concurrent_full_game_publication_preserves_checked_source(self):
        worker = self.repo / 'cloudflare/dames-picks/src/worker.js'
        original = worker.read_bytes()
        published = self.publish(['data/game_predictions/observations.json',
                                  'data/game_predictions/evidence.json',
                                  'docs/game_predictions.json'])
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git('rev-parse', 'HEAD').strip(), published)
        self.assertEqual(worker.read_bytes(), original)
        self.assertTrue((self.repo / 'docs/game_predictions.json').is_file())

    def test_private_research_and_game_ledgers_do_not_change_actual_staging_build(self):
        root = Path(__file__).resolve().parents[1]
        builder = 'cloudflare/dames-picks/scripts/build-assets.mjs'
        source = (root / builder).read_text()
        self.write(builder, source)
        required = re.search(r'const required = \[(.*?)\];', source, re.S)
        self.assertIsNotNone(required)
        for name in re.findall(r'["\']([^"\']+)["\']', required.group(1)):
            self.write('docs/' + name, '<html><head></head><body></body></html>\n'
                       if name.endswith('.html') else '{}\n')
        for name in ('market-explorer.html', 'market-explorer.js'):
            path = 'cloudflare/dames-picks/static/' + name
            self.write(path, (root / path).read_text())
        ledgers = ('data/nba/research/exact_line_model_comparisons.json',
                   'data/game_predictions/observations.json', 'data/game_predictions/evidence.json',
                   'data/goblin/frozen_evidence.json.gz',
                   'data/goblin/combined_vectors/2026-12-21.json')
        # The public report is a build input, while private receipts are not.
        self.write('docs/game_predictions.json', '{"research_only":true}\n')
        output = self.repo / 'cloudflare/dames-picks/dist'
        snapshots = []
        for contents in ('{"private_ledger": "before"}\n', 'changed research ledger; not a build input\n'):
            for ledger in ledgers:
                self.write(ledger, contents)
            result = subprocess.run(['node', builder], cwd=self.repo, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            snapshots.append({str(path.relative_to(output)): path.read_bytes()
                              for path in output.rglob('*') if path.is_file()})
        self.assertEqual(snapshots[0], snapshots[1])
        for ledger in ledgers:
            self.assertFalse((output / ledger).exists())
        self.assertEqual((output / 'game_predictions.json').read_text(), '{"research_only":true}\n')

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
                   'game_predictions/pipeline.py',
                   'game_predictions/recovery.py',
                   'data/game_predictions/settings.json',
                   'data/game_predictions/observations.js',
                   'data/game_predictions/evidence.json.backup',
                   'data/game_predictions/nested/evidence.json',
                   'data/model_lab/settings.json',
                   'data/model_lab/calibration_trials.js',
                   'data/model_lab/calibration_trials.json.backup',
                   'data/model_lab/calibration_trials/nested.json',
                   'data/nba/research/settings.json',
                   'data/nba/research/another_ledger.json',
                   'data/nba/research/exact_line_model_comparisons.js',
                   'data/nba/research/exact_line_model_comparisons.json.backup',
                   'data/nba/research/nested/exact_line_model_comparisons.json',
                   'data/model_lab/market_quotes.js',
                   'data/model_lab/market_quote_receipts/config.json',
                   'data/model_lab/market_quote_receipts/2026-12-18/config.json',
                   'data/model_lab/market_quote_receipts/2026-12-18/' + 'a' * 64 + '.js',
                   'data/model_lab/market_quote_receipts/2026-12-18/nested/' + 'a' * 64 + '.json',
                   'data/model_lab/frozen_v2/config.json',
                   'data/model_lab/frozen_v2/2026-12-18.js',
                   'data/model_lab/frozen_v2/nested/2026-12-18.json',
                   'data/goblin/frozen_evidence.json.gz.backup',
                   'data/goblin/nested/frozen_evidence.json.gz',
                   'data/goblin/config.json.gz',
                   'data/goblin/combined_vectors/config.json',
                   'data/goblin/combined_vectors/2026-12-21.js',
                   'data/goblin/combined_vectors/2026-12-21.json.bak',
                   'data/goblin/combined_vectors/nested/2026-12-21.json']
        for path in blocked:
            with self.subTest(path=path):
                self.publish([path, 'docs/model_learning.json'])
                result = self.run_guard()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Superseded source', result.stderr)
                self.assertEqual(self.git('rev-parse', 'HEAD').strip(), self.checked)

    def test_source_renamed_into_allowed_data_still_blocks_deployment(self):
        worker = 'cloudflare/dames-picks/src/worker.js'
        for target in ('data/model_lab/slips.json', 'data/nba/research/exact_line_model_comparisons.json',
                       'data/game_predictions/observations.json', 'data/game_predictions/evidence.json'):
            with self.subTest(target=target):
                (self.repo / target).parent.mkdir(parents=True, exist_ok=True)
                self.git('mv', worker, target)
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
