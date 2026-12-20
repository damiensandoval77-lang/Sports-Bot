"""Byte-accurate source-mode Pages release checks; never touch remote service."""
import hashlib
import importlib.util
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("legacy_pages_checker",ROOT/"scripts/verify_legacy_pages_release.py")
checker=importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

class PagesVerificationTests(unittest.TestCase):
    def test_checked_in_release_manifest_and_runtime_are_consistent(self):
        import json
        folder=ROOT/'docs/dames-picks'
        manifest=json.loads((folder/'release.json').read_text())
        release=manifest['release_id']
        self.assertEqual(manifest['runtime_bundle_id'],release)
        for name,digest in manifest['asset_blob_sha1'].items():
            data=(folder/name).read_bytes()
            self.assertEqual(checker.git_blob_sha(data),digest,name)
            self.assertIn(release.encode(),data,name)

    def test_cli_creates_nested_receipt_directory_in_fresh_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/"new"/"nested"/"receipt.json"
            with patch.object(checker.sys,"argv",["verify",str(output)]), patch.object(
                    checker,"verify_with_retry",return_value={"status":"PASS"}):
                self.assertEqual(checker.main(),0)
            self.assertTrue(output.is_file())

    def test_phone_e2e_waits_for_publication_and_surfaces_failed_convergence(self):
        workflow=(ROOT/".github/workflows/live-site-e2e.yml").read_text()
        self.assertLess(workflow.index("python scripts/verify_legacy_pages_release.py"),
                        workflow.index("python scripts/e2e_live_site.py"))
        self.assertIn("steps.deployment.outputs.code != '0'",workflow)
        self.assertIn("steps.verify.outputs.code != '0'",workflow)
        self.assertIn("ref: main",workflow)

    def test_unchanged_manifest_and_all_served_assets_pass(self):
        assets={name:(name+" real code").encode() for name in
                ("feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js","classic.html")}
        pins={name:checker.git_blob_sha(data) for name,data in assets.items()}
        manifest={"release_id":"dp-test-r1","asset_blob_sha1":pins}
        report=checker.evaluate(manifest,manifest,assets)
        self.assertEqual(report["status"],"PASS")
        self.assertTrue(all(c["pass"] for c in report["checks"]))

    def test_stale_bundle_cannot_fake_live_release(self):
        assets={name:(name+" latest").encode() for name in
                ("feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js","classic.html")}
        manifest={"release_id":"dp-test-r2","asset_blob_sha1":
                  {name:checker.git_blob_sha(data) for name,data in assets.items()}}
        stale={**assets,"feeds.js":b"old code"}
        self.assertEqual(checker.evaluate(manifest,manifest,stale)["status"],"FAIL")

    def test_old_release_id_cannot_pass_even_with_matching_assets(self):
        assets={name:bytes(name,"utf8") for name in
                ("feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js","classic.html")}
        manifest={"release_id":"dp-test-r3","asset_blob_sha1":
                  {name:checker.git_blob_sha(data) for name,data in assets.items()}}
        previous={**manifest,"release_id":"dp-test-r2"}
        self.assertEqual(checker.evaluate(manifest,previous,assets)["status"],"FAIL")

    def test_git_blob_hash_is_not_plain_sha1(self):
        data=b"real deployed asset"
        expected=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
        self.assertEqual(checker.git_blob_sha(data),expected)
        self.assertNotEqual(checker.git_blob_sha(data),hashlib.sha1(data).hexdigest())

class PublicationDataTests(unittest.TestCase):
    def test_actions_deployment_rejects_stale_public_nfl_manifest(self):
        import json
        path=ROOT/"scripts/verify_public_dames_release.py"
        release_spec=importlib.util.spec_from_file_location("actions_pages_checker",path)
        actions_checker=importlib.util.module_from_spec(release_spec)
        release_spec.loader.exec_module(actions_checker)
        manifest_path="../nfl/data/latest_2026.json"
        fixtures={name:b"test payload" for name in actions_checker.FILES}
        fixtures["classic.html"]=b"dp-test-r1 Hit estimate Not calibrated"
        fixtures["release.json"]=json.dumps({
            "release_id":"dp-test-r1","runtime_bundle_id":"dp-test-r1",
            "asset_blob_sha1":{name:actions_checker.git_blob_digest(fixtures[name])
                              for name in actions_checker.PINNED_FILES}}).encode()
        fixtures[manifest_path]=b'{"captured_at":"2026-12-20T20:30:50Z","rows":1716}'
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/"docs"/"dames-picks"
            root.mkdir(parents=True)
            for name,data in fixtures.items():
                file=root/name
                file.parent.mkdir(parents=True,exist_ok=True)
                file.write_bytes(data)
            for observed, result in ((b'{"captured_at":"2026-12-20T20:19:32Z","rows":1714}',2),
                                     (fixtures[manifest_path],0)):
                with self.subTest(observed=observed):
                    def pull(_base,_now,files):
                        self.assertIn(manifest_path,files)
                        return {**fixtures,manifest_path:observed,"folder-root.html":fixtures["index.html"]}
                    with patch.object(actions_checker,"fetch_public",side_effect=pull), patch("builtins.print"):
                        self.assertEqual(actions_checker.run(root,"https://example.test/",0,include_market_data=True),result)

    def test_stale_data_cannot_pass_with_current_frontend(self):
        assets={name:name.encode() for name in
                ("feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js","classic.html")}
        manifest={"release_id":"test","asset_blob_sha1":
                  {name:checker.git_blob_sha(blob) for name,blob in assets.items()}}
        expected_data={"nfl/data/latest_2026.json":checker.git_blob_sha(b"new")}
        report=checker.evaluate(manifest,manifest,assets,expected_data,
                                {"nfl/data/latest_2026.json":b"old"})
        self.assertEqual(report["status"],"FAIL")
        self.assertFalse(report["checks"][-1]["pass"])
        report=checker.evaluate(manifest,manifest,assets,expected_data,
                                {"nfl/data/latest_2026.json":b"new"})
        self.assertEqual(report["status"],"PASS")

    def test_missing_data_cannot_pass(self):
        expected={"nfl/data/latest_2026.json":checker.git_blob_sha(b"new")}
        report=checker.evaluate({}, {}, {}, expected, {})
        self.assertFalse(report["checks"][-1]["pass"])

    def test_legacy_job_requests_only_changed_docs_and_checks_data(self):
        workflow=(ROOT/".github/workflows/pages-controlled.yml").read_text()
        self.assertIn('queued|building)',workflow)
        self.assertIn('[ "$wanted" = "$published" ]',workflow)
        self.assertIn('gh api --method POST',workflow)
        self.assertIn('/pages/builds" --jq',workflow)
        self.assertIn(' --include-data',workflow)
        self.assertLess(workflow.index('gh api --method POST'),
                        workflow.index('python scripts/verify_legacy_pages_release.py "$RUNNER_TEMP'))


class WorkflowHandoffTests(unittest.TestCase):
    def test_free_live_publishers_wake_deployment(self):
        workflows=ROOT/".github/workflows"
        triggers=(workflows/"pages-controlled.yml").read_text().split("  workflow_run:",1)[1].split("    types:",1)[0]
        for source in ("independent_scoreboard_refresh.yml","independent_nba_player_boxscores.yml",
                       "nba-live-tracker-backup.yml","nfl-live-tracker.yml"):
            name=(workflows/source).read_text().splitlines()[0].removeprefix("name: ")
            self.assertIn(f'      - "{name}"',triggers)

    def test_rejected_deploy_and_browser_completion_cannot_occupy_production_lock(self):
        for name,job,prefix in (("pages-controlled.yml","deploy","sports-bot-pages-ignored-"),
                                ("live-site-e2e.yml","deployed-iphone","live-site-e2e-ignored-")):
            workflow=(ROOT/".github/workflows"/name).read_text()
            group=next(line for line in workflow.splitlines() if line.startswith("  group:"))
            self.assertIn(prefix,group)
            self.assertIn("github.run_id",group)
            self.assertIn("github.event.workflow_run.conclusion != 'success'",group)
            guard=next(line for line in workflow.split("  "+job+":",1)[1].splitlines() if line.startswith("    if:"))
            self.assertIn("github.event.workflow_run.conclusion == 'success'",guard)
            self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository",guard)
            self.assertIn("github.event.workflow_run.event != 'pull_request_target'",guard)
            self.assertIn("  cancel-in-progress: false",workflow)
            self.assertIn("  schedule:",workflow)

    def test_pages_handoff_filters_untrusted_or_failed_runs(self):
        workflow=(ROOT/".github/workflows/pages-controlled.yml").read_text()
        for name in ("Sync private NFL lines for public grading",
                     "Publish full NBA daily schedule (independent of sportsbook)",
                     "Publish lightweight PrizePicks site data and per-game coverage"):
            self.assertIn(name,workflow)
        for guard in ("github.event.workflow_run.conclusion == 'success'",
                      "github.event.workflow_run.head_branch == 'main'",
                      "github.event.workflow_run.head_repository.full_name == github.repository",
                      "github.event.workflow_run.event != 'pull_request'",
                      "github.event.workflow_run.event != 'pull_request_target'"):
            self.assertIn(guard,workflow)
        self.assertIn("ref: main",workflow)


class RetryBudgetTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.assets = {name: name.encode() for name in
                       ('feeds.js', 'live_direct.js', 'dames_take.js',
                        'provisional.js', 'short_history.js', 'classic.html')}
        self.manifest = {'release_id': 'test-exact', 'asset_blob_sha1':
                         {name: checker.git_blob_sha(data)
                          for name, data in self.assets.items()}}
        self.attempt = 0
        self.timeouts = []

    def sleep(self, seconds):
        self.now += seconds

    def run_checker(self, fetcher):
        return checker.verify_with_retry(self.manifest, fetcher=fetcher,
                                         clock=lambda: self.now, sleep=self.sleep)

    def fetch(self, name, timeout):
        import json
        self.timeouts.append(timeout)
        if name == 'release.json':
            self.attempt += 1
            return json.dumps(self.manifest).encode()
        return self.assets[name]

    def test_transient_404_then_stale_assets_eventually_pass(self):
        import urllib.error
        def fetch(name, timeout):
            data = self.fetch(name, timeout)
            if self.attempt < 3:
                raise urllib.error.HTTPError('https://example.invalid', 404, 'Not Found', {}, None)
            # Persist past the original three-attempt budget.
            if self.attempt < 8 and name == 'short_history.js':
                return b'superseded asset'
            return data
        report = self.run_checker(fetch)
        self.assertEqual(report['status'], 'PASS')
        self.assertEqual(report['attempt'], 8)
        self.assertEqual(report['elapsed_seconds'], 84)
        self.assertTrue(all(check['pass'] for check in report['checks']))

    def test_persistent_stale_bytes_never_pass(self):
        def fetch(name, timeout):
            data = self.fetch(name, timeout)
            return b'stale' if name == 'classic.html' else data
        report = self.run_checker(fetch)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['elapsed_seconds'], 360)
        self.assertEqual(report['attempt'], 30)
        self.assertFalse(next(c for c in report['checks'] if c['name'] == 'served_asset_classic.html')['pass'])

    def test_persistent_404_never_pass(self):
        import urllib.error
        def fetch(name, timeout):
            raise urllib.error.HTTPError('https://example.invalid', 404, 'Not Found', {}, None)
        report = self.run_checker(fetch)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['elapsed_seconds'], 360)
        self.assertIn('HTTPError', report['error'])

    def test_slow_requests_share_budget_and_timeout_is_capped(self):
        def fetch(name, timeout):
            self.timeouts.append(timeout)
            self.now += timeout
            raise TimeoutError('slow remote')
        report = self.run_checker(fetch)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['elapsed_seconds'], 360)
        self.assertTrue(all(0 < t <= 25 for t in self.timeouts))
        self.assertEqual(self.timeouts[-1], 25)
        self.now = 0
        self.timeouts = []
        report = checker.verify_with_retry(self.manifest, fetcher=fetch,
            clock=lambda: self.now, sleep=self.sleep, budget=45)
        self.assertEqual(report['status'], 'FAIL')
        self.assertEqual(report['elapsed_seconds'], 45)
        self.assertEqual(self.timeouts, [25, 8])

class PagesArtifactInventoryTests(unittest.TestCase):
    def test_upload_metadata_lag_retries_only_the_inventory(self):
        from scripts.wait_for_pages_artifact import wait
        name="github-pages-attempt-1"
        calls=[]; delays=[]
        def fetch():
            calls.append(1)
            if len(calls)==1:raise OSError("fixture network failure")
            if len(calls)==2:return {"artifacts":[]}
            return {"artifacts":[{"name":name,"id":100,"expired":False,"size_in_bytes":12345}]}
        self.assertTrue(wait(fetch,name,attempts=4,interval=5,sleep=delays.append))
        self.assertEqual(len(calls),3)
        self.assertEqual(delays,[5,5])

    def test_wrong_expired_duplicate_empty_and_invalid_receipts_cannot_deploy(self):
        from scripts.wait_for_pages_artifact import visible,wait
        name="github-pages-attempt-2"
        valid={"name":name,"id":100,"expired":False,"size_in_bytes":12345}
        for bad in ({"artifacts":[]},{"artifacts":[{**valid,"name":"github-pages-attempt-1"}]},
                    {"artifacts":[{**valid,"expired":True}]},{"artifacts":[valid,valid]},
                    {"artifacts":[{**valid,"size_in_bytes":0}]},{}):
            self.assertFalse(visible(bad,name))
            self.assertFalse(wait(lambda:bad,name,attempts=2,sleep=lambda _:None))
        self.assertTrue(visible({"artifacts":[valid]},name))

    def test_pages_waits_for_exact_run_artifact_before_deploying(self):
        workflow=(ROOT/".github/workflows/pages-controlled.yml").read_text()
        self.assertLess(workflow.index("name: Package existing NBA and NFL site"),workflow.index("python scripts/wait_for_pages_artifact.py"))
        self.assertLess(workflow.index("python scripts/wait_for_pages_artifact.py"),workflow.index("name: Publish snapshot to Pages"))
        self.assertIn("actions: read",workflow)

    def test_deployment_checks_runtime_not_only_rest(self):
        workflow=(ROOT/".github/workflows/pages-controlled.yml").read_text()
        guard=workflow.split("run: python scripts/wait_for_pages_artifact.py",1)[1].split("name: Publish snapshot to Pages",1)[0]
        self.assertEqual(guard.count("actions/download-artifact@"),2)
        self.assertEqual(guard.count("pattern: ${{ env.PAGES_ARTIFACT_NAME }}"),2)
        self.assertNotIn("github-token:",guard)
        self.assertIn("steps.inventory.outputs.ready == 'false'",guard)
        self.assertIn('test -s "$package"',guard)
        self.assertIn('cmp - docs/dames-picks/index.html',guard)
        self.assertNotIn("deploy-pages@",guard)
