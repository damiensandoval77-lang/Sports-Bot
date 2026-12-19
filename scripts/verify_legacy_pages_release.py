"""Read-only byte-for-byte proof of the actual legacy GitHub Pages release.

Never changes Pages settings. Native Pages source should be allowed to deploy
from main; the runner verifies the served release ID and every pinned asset.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import sys
import time
import urllib.request
from urllib.parse import urljoin
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE="https://damiensandoval77-lang.github.io/Sports-Bot/dames-picks/"
MANIFEST=ROOT/"docs/dames-picks/release.json"
# Publication parity is separate from whether the underlying provider is fresh.
DATA_PATHS=("nba_schedule.json", "nfl/data/latest_2026.json", "prizepicks_site.json", "nba_odds_github_board.json", "dames-picks/live-odds-bridge.js")
MARKET_SHELL_PATHS=("dames-picks/index.html", "dames-picks/model-learning.js", "dames-picks/model-learning.css",
                    "dames-picks/slip-value.js", "dames-picks/slip-value.css",
                    "dames-picks/slip-builder.js", "dames-picks/slip-builder.css",
                    "dames-picks/goblin-lines.js", "dames-picks/goblin-lines.css",
                    "dames-picks/market-intelligence.js", "dames-picks/market-intelligence.css",
                    "dames-picks/game-predictions.js", "dames-picks/game-predictions.css")
GENERATED_MARKET_PATHS=("model_learning.json", "slip_value.json", "market_intelligence.json", "market_quote_collection.json", "game_predictions.json", "goblin_candidates.json")

def git_blob_sha(content):
    return hashlib.sha1(b"blob "+str(len(content)).encode()+b"\0"+content).hexdigest()

RETRY_BUDGET_SECONDS = 360
RETRY_INTERVAL_SECONDS = 12
REQUEST_TIMEOUT_SECONDS = 25

def fetch(name, timeout=REQUEST_TIMEOUT_SECONDS):
    # A unique query avoids a stale intermediary cache while using normal
    # GitHub Pages read-only HTTPS endpoints.
    stamp=int(dt.datetime.now(dt.timezone.utc).timestamp())
    req=urllib.request.Request(urljoin(BASE,name)+"?release_audit="+str(stamp),
       headers={"Cache-Control":"no-cache","User-Agent":"DamesPicks-SourceModeVerifier"})
    with urllib.request.urlopen(req,timeout=timeout) as response:return response.read()

def evaluate(expected,served,assets,expected_data=None,served_data=None):
    checks=[{"name":"release_id_matches_main",
             "pass":served.get("release_id")==expected.get("release_id")},
            {"name":"release_manifest_exact_match",
             "pass":served==expected}]
    for filename,digest in expected.get("asset_blob_sha1",{}).items():
        blob=assets.get(filename)
        checks.append({"name":"served_asset_"+filename,
                       "pass":bool(blob is not None and git_blob_sha(blob)==digest),
                       "expected":digest,"actual":git_blob_sha(blob) if blob is not None else None})
    checks.append({"name":"all_pinned_assets_listed",
                   "pass":set(expected.get("asset_blob_sha1",{}))==
                   {"feeds.js","live_direct.js","dames_take.js","provisional.js","short_history.js","classic.html"}})
    for name,digest in (expected_data or {}).items():
        blob=(served_data or {}).get(name)
        actual=git_blob_sha(blob) if blob is not None else None
        checks.append({"name":"served_data_"+name,"pass":actual==digest,
                       "expected":digest,"actual":actual})
    return {"expected_release":expected.get("release_id"),
            "served_release":served.get("release_id"),
            "checks":checks,"status":"PASS" if all(x["pass"] for x in checks) else "FAIL"}

def verify_with_retry(expected, *, fetcher=fetch, clock=time.monotonic,
                      sleep=time.sleep, budget=RETRY_BUDGET_SECONDS,
                      interval=RETRY_INTERVAL_SECONDS, expected_data=None):
    """Wait for native Pages convergence, never relax release or byte checks.

    Use elapsed time rather than attempt count: six real asset HTTP requests must
    share the same six-minute budget. Each request receives only time remaining.
    """
    started = clock()
    deadline = started + budget
    evidence = {"status": "FAIL", "error": "Verification budget exhausted"}
    attempts = 0
    while clock() < deadline:
        attempts += 1
        try:
            def get(name):
                remaining = deadline - clock()
                if remaining <= 0:
                    raise TimeoutError("Verification budget exhausted")
                return fetcher(name, timeout=min(REQUEST_TIMEOUT_SECONDS, remaining))
            served = json.loads(get("release.json"))
            assets = {name: get(name) for name in expected.get("asset_blob_sha1", {})}
            served_data = {name: get('../'+name) for name in (expected_data or {})}
            evidence = evaluate(expected, served, assets, expected_data, served_data)
        except Exception as err:
            evidence = {"status": "FAIL",
                        "error": type(err).__name__ + ": " + str(err)[:250]}
        evidence["attempt"] = attempts
        if evidence["status"] == "PASS":
            break
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(interval, remaining))
    evidence["elapsed_seconds"] = round(clock() - started, 3)
    evidence["retry_budget_seconds"] = budget
    return evidence

def main():
    out=Path(sys.argv[1] if len(sys.argv)>1 else "pages-release-verification.json")
    expected=json.loads(MANIFEST.read_text())
    # These modules are outside the historical Live bundle pins. Always verify
    # their actual bytes; a matching old release manifest cannot prove them live.
    expected_data = {name: git_blob_sha((ROOT/'docs'/name).read_bytes()) for name in MARKET_SHELL_PATHS}
    if '--include-data' in sys.argv[2:]:
        expected_data.update({name: git_blob_sha((ROOT/'docs'/name).read_bytes()) for name in DATA_PATHS})
        # The first source deployment can precede the first automatic report.
        # Once an output exists in the deployed checkout, exact parity is required.
        expected_data.update({name: git_blob_sha((ROOT/'docs'/name).read_bytes())
                              for name in GENERATED_MARKET_PATHS if (ROOT/'docs'/name).is_file()})
    evidence=verify_with_retry(expected, expected_data=expected_data)
    evidence["checked_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
    evidence["source_mode"]="legacy_branch"
    evidence["verified_market_paths"]=[name for name in expected_data if name in GENERATED_MARKET_PATHS]
    evidence["note"]="Verifies native Pages deployment; does NOT claim GitHub Actions deploy-pages was run or provider data is fresh."
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(evidence,indent=2)+"\n")
    print(json.dumps(evidence,indent=2))
    return 0 if evidence["status"]=="PASS" else 1

if __name__=="__main__":sys.exit(main())
