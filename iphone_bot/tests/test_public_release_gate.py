import http.client
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from html.parser import HTMLParser
from urllib.parse import parse_qs,urljoin,urlsplit

from scripts.verify_public_dames_release import FILES,PINNED_FILES,inspect,evaluate,git_blob_digest,validate_manifest,run


class PublicReleaseGateTest(unittest.TestCase):
    def files(self):
        html=b'<meta name="dames-release" content="dp-hit-est-20261111-r1"> Hit estimate Not calibrated'
        data={name:b"verified asset" for name in FILES}
        data["index.html"]=html
        data["classic.html"]=html
        data["release.json"]=json.dumps({
            "release_id":"dp-hit-est-20261111-r1",
            "runtime_bundle_id":"dp-hit-est-20261111-r1",
            "asset_blob_sha1":{p:git_blob_digest(data[p]) for p in PINNED_FILES}
        }).encode()
        return data

    def test_current_local_manifest_pins_all_exact_source_files(self):
        local=self.files()
        self.assertEqual(validate_manifest(local),[])

    def test_manifests_must_change_with_updated_ui(self):
        local=self.files()
        local["classic.html"]=local["classic.html"]+b" updated"
        self.assertIn("classic.html: LOCAL_MANIFEST_FILE_HASH_MISMATCH",
                      validate_manifest(local))

    def test_homepage_bytes_remain_required_outside_classic_manifest_scope(self):
        local=self.files()
        local["index.html"]=b"updated DS5 branded homepage"
        self.assertEqual(validate_manifest(local),[])
        remote={**local,"index.html":b"old homepage","folder-root.html":b"old homepage"}
        self.assertIn("index.html: PUBLIC_FILE_DIFFERS_FROM_CHECKED_OUT_MAIN",evaluate(local,remote))
        self.assertIn("PUBLIC_FOLDER_ROOT_IS_STALE",evaluate(local,remote))

    def test_incomplete_manifest_or_runtime_version_mismatch_fails_closed(self):
        local=self.files()
        manifest=json.loads(local["release.json"])
        del manifest["asset_blob_sha1"]["classic.html"]
        manifest["runtime_bundle_id"]="old"
        local["release.json"]=json.dumps(manifest).encode()
        self.assertIn("LOCAL_MANIFEST_ASSET_SCOPE_MISMATCH",validate_manifest(local))
        self.assertIn("classic.html: LOCAL_MANIFEST_FILE_HASH_MISMATCH",validate_manifest(local))
        self.assertIn("LOCAL_RUNTIME_BUNDLE_ID_MISMATCH",validate_manifest(local))

    def test_truncated_public_asset_retries_then_checks_complete_bytes(self):
        local=self.files()
        remote={**local,"folder-root.html":local["index.html"]}
        cut=http.client.IncompleteRead(b"partial public asset",9)
        with TemporaryDirectory() as directory:
            root=Path(directory)
            for name,value in local.items():
                (root/name).write_bytes(value)
            with patch("scripts.verify_public_dames_release.fetch_public",side_effect=[cut,remote]) as fetch:
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(run(root,"https://example.test/",timeout_seconds=10,interval_seconds=0),0)
        self.assertEqual(fetch.call_count,2)
        self.assertIn("PUBLIC_FETCH_FAILED",output.getvalue())
        self.assertIn("DEPLOYED_BYTES_VERIFIED",output.getvalue())

    def test_persistent_truncation_never_verifies_partial_bytes(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            for name,value in self.files().items():
                (root/name).write_bytes(value)
            with patch("scripts.verify_public_dames_release.fetch_public",
                       side_effect=http.client.IncompleteRead(b"partial",9)):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(run(root,"https://example.test/",timeout_seconds=0),2)
        report=json.loads(output.getvalue())
        self.assertEqual(report["state"],"BLOCKED")
        self.assertEqual(report["attempts"],1)
        self.assertTrue(report["reasons"][0].startswith("PUBLIC_FETCH_FAILED:IncompleteRead"))
        self.assertNotIn("public_files",report)

    def test_current_public_bytes_are_verified(self):
        local=self.files()
        actual={**local,"folder-root.html":local["index.html"]}
        self.assertEqual(evaluate(local,actual),[])

    def test_current_ui_cannot_hide_a_stale_generated_market_report(self):
        local=self.files()
        local["../market_intelligence.json"]=b'{"schema":"DAMES_MARKET_INTELLIGENCE_V1","generated":"new"}'
        remote={**local,"folder-root.html":local["index.html"]}
        remote["../market_intelligence.json"]=b'{"generated":"old"}'
        self.assertIn("../market_intelligence.json: PUBLIC_FILE_DIFFERS_FROM_CHECKED_OUT_MAIN",evaluate(local,remote))
        del remote["../market_intelligence.json"]
        self.assertIn("../market_intelligence.json: PUBLIC_FILE_UNAVAILABLE",evaluate(local,remote))

    def test_stale_phone_page_cannot_pass_repository_only_unit_test(self):
        local=self.files()
        remote={**local,"classic.html":b"Sim est. SIM EST. old deployment"}
        reasons=inspect(local,remote)
        self.assertIn("classic.html: PUBLIC_FILE_DIFFERS_FROM_CHECKED_OUT_MAIN",reasons)
        self.assertIn("PUBLIC_OLD_SIM_ESTIMATE_LABEL",reasons)

    def test_css_and_js_file_changes_are_hard_failures(self):
        local=self.files()
        for name in FILES:
            if not name.endswith((".js",".css")):
                continue
            remote=dict(local)
            remote[name]=b"old cached JavaScript"
            self.assertIn(name+": PUBLIC_FILE_DIFFERS_FROM_CHECKED_OUT_MAIN",
                          inspect(local,remote))

    def test_every_current_homepage_script_and_stylesheet_is_verified(self):
        from pathlib import Path
        class Resources(HTMLParser):
            def __init__(self):
                super().__init__()
                self.paths=set()
            def handle_starttag(self,tag,attrs):
                attrs=dict(attrs)
                value=(attrs.get("src") if tag=="script" else
                       attrs.get("href") if tag=="link" and
                       attrs.get("rel")=="stylesheet" else None)
                if value:
                    url=urlsplit(value)
                    if not url.scheme and not url.netloc:
                        self.paths.add(url.path)
        parser=Resources()
        root=Path(__file__).resolve().parents[2]/"docs/dames-picks"
        parser.feed((root/"index.html").read_text())
        self.assertTrue({"simple-app.js","simple-app.css","simple-today.js",
                         "player-detail.css"}.issubset(parser.paths))
        self.assertEqual(parser.paths-set(FILES),set(),
                         "A homepage dependency is missing from public byte verification")

    def test_mismatched_release_manifest_fails(self):
        local=self.files()
        remote=dict(local)
        remote["release.json"]=json.dumps({"release_id":"old"}).encode()
        self.assertIn("RELEASE_ID_MISMATCH",inspect(local,remote))

    def test_cached_folder_root_fails_even_when_explicit_index_is_current(self):
        local=self.files()
        remote={**local,"folder-root.html":b"stale cached index"}
        self.assertIn("PUBLIC_FOLDER_ROOT_IS_STALE",evaluate(local,remote))

    def test_missing_files_fail_closed(self):
        local=self.files()
        remote={k:v for k,v in local.items() if k!="feeds.js"}
        self.assertIn("feeds.js: PUBLIC_FILE_UNAVAILABLE",inspect(local,remote))


class PhoneRuntimeBundleTests(unittest.TestCase):
    """Static release contract; a real mobile browser deployment gate is still required."""

    def test_executing_asset_identity_and_cache_key_for_every_bundle(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2] / "docs" / "dames-picks"
        manifest = json.loads((root / "release.json").read_text())
        version = manifest["release_id"]
        self.assertEqual(version, manifest["runtime_bundle_id"])
        # DS5 is the only public homepage; the original signed player-card
        # runtime is the same-origin classic.html workspace reached by its
        # unified shell. Validate its exact release pins instead of requiring
        # the legacy runtime to execute in the branded homepage itself.
        parent = (root / "index.html").read_text()
        shell = (root / "unified-shell.js").read_text()
        self.assertIn("DS5 Sports Media", parent)
        self.assertIn("unified-shell.js", parent)
        self.assertIn('new URL("classic.html"', shell)
        html = (root / "classic.html").read_text()
        self.assertIn("activeScriptsCorrect", html)
        self.assertIn("runtime[name]===RELEASE_ID", html)
        self.assertIn("latest?.runtime_bundle_id===RELEASE_ID", html)
        class Scripts(HTMLParser):
            def __init__(self):
                super().__init__()
                self.urls=[]
            def handle_starttag(self,tag,attrs):
                if tag=="script" and dict(attrs).get("src"):
                    self.urls.append(dict(attrs)["src"])
        scripts=Scripts()
        scripts.feed(html)
        base="https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/"
        for filename in PINNED_FILES[1:]:
            expected=urlsplit(urljoin(base,filename))
            matches=[urlsplit(urljoin(base,url)) for url in scripts.urls]
            self.assertTrue(any(url.netloc==expected.netloc and url.path==expected.path
                and not url.fragment and parse_qs(url.query).get("bundle")==[version]
                for url in matches),filename+": missing exact runtime bundle version")
            source = (root / filename).read_text()
            self.assertIn('globalThis.__damesRunningAssets[' + json.dumps(filename) + ']=' + json.dumps(version), source)

    def test_phone_verifier_fails_closed_when_runtime_bundle_missing_or_stale(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[2] / "docs" / "dames-picks"
        version = json.loads((root / "release.json").read_text())["release_id"]
        html=(root/"classic.html").read_text()
        # Execute the actual phone URL helper and runtime predicate, rather
        # than a test-side reimplementation that can drift from production.
        helper="function runtimeScriptMatches"+html.split("function runtimeScriptMatches",1)[1].split('$("verify-app").onclick',1)[0]
        predicate=html.split("const activeScriptsCorrect=",1)[1].split(";\n",1)[0]
        program="""
        const assert=require('node:assert/strict');
        globalThis.window={location:{href:'https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/classic.html'}};
        const RELEASE_ID=VERSION,bundles=BUNDLES;
        HELPER
        function matches(runtime,urls){
          const scripts=urls.map(src=>({getAttribute:()=>src}));
          return PREDICATE;
        }
        const urls=bundles.map(name=>name+'?bundle='+RELEASE_ID),runtime=Object.fromEntries(bundles.map(name=>[name,RELEASE_ID]));
        assert.ok(matches(runtime,urls));
        const withPolicy=urls.map(src=>src.startsWith('dames_take.js?')?src+'&policy=pass-v1':src);
        assert.ok(matches(runtime,withPolicy),'valid additional cache key must not flag an outdated phone');
        for(const name of bundles){
          assert.equal(matches({...runtime,[name]:'old-release'},urls),false);
          const missing={...runtime};delete missing[name];assert.equal(matches(missing,urls),false);
          assert.equal(matches(runtime,urls.filter(src=>!src.startsWith(name+'?'))),false);
          for(const bad of [name,name+'?bundle=old',name+'?bundle='+RELEASE_ID+'&bundle=old',
              name+'?bundle='+RELEASE_ID+'&bundle='+RELEASE_ID,name+'?bundle='+RELEASE_ID+'#other',
              'https://untrusted.example/'+name+'?bundle='+RELEASE_ID,
              '../'+name+'?bundle='+RELEASE_ID]){
            assert.equal(matches(runtime,urls.map(src=>src.startsWith(name+'?')?bad:src)),false,bad);
          }
        }
        """.replace("VERSION",json.dumps(version)).replace("BUNDLES",json.dumps(PINNED_FILES[1:])).replace("HELPER",helper).replace("PREDICATE",predicate)
        subprocess.run(["node","-e",program],check=True,capture_output=True,text=True)


if __name__=="__main__":
    unittest.main()
