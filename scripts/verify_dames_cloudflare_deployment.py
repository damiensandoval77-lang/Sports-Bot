"""Verify the built staging UI and runtime after an authenticated deployment.

This reads public endpoints only. It never changes D1, polls a paid provider,
submits entries, or treats a skipped deployment as a successful release.
"""
from hashlib import sha256
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://dames-picks-staging.damiensandoval77.workers.dev"
ASSETS = ["index.html", "simple-app.js", "simple-app.css", "simple-today.js",
          "slip-builder.js", "slip-builder.css", "goblin-lines.js", "goblin-lines.css", "results-watchlist.js",
          "concept-3-connected.js", "model-card-evidence.js", "game-lines.js",
          "game-predictions.js", "game-predictions.css",
          "live-odds-bridge.js"]


def fetch(path):
    request = Request(BASE + path, headers={
        "User-Agent": "DamesPicksDeploymentVerifier/1.0",
        "Cache-Control": "no-cache",
    })
    with urlopen(request, timeout=15) as response:
        return response.read()


def validate_health(health):
    expected = {"service": "dames-picks-staging", "stage": "staging",
                "worker_reachable": True, "database_binding_present": True,
                "paid_provider_calls": "disabled", "provider_collection_configured": False,
                "scheduler_mode": "cloudflare_cron_github_actions"}
    if any(health.get(key) != value for key, value in expected.items()):
        raise ValueError("The deployed Worker did not preserve the required staging configuration")
    handoff, wake = health.get("github_handoff", {}), health.get("github_actions_wake", {})
    if handoff.get("enabled") is not True or handoff.get("credit_caps") != {"monthly": 450, "daily": 12}:
        raise ValueError("The existing 450/month and 12/day collection caps were not verified")
    if wake.get("configured") is not True:
        raise ValueError("The existing independent GitHub scheduler configuration was not preserved")
    return expected


def main():
    built = ROOT / "cloudflare/dames-picks/dist"
    paths = ["dames-picks/" + name for name in ASSETS]
    # Source deployment may precede the first automatic report. Once present,
    # the actual served report must match the data included in this build.
    for report in ("game_predictions.json", "goblin_candidates.json"):
        if (built / report).is_file():
            paths.append(report)
    for name in paths:
        expected = sha256((built / name).read_bytes()).hexdigest()
        failure = "deployment propagation"
        for attempt in range(8):
            try:
                if sha256(fetch("/" + name)).hexdigest() == expected:
                    print("VERIFIED", name)
                    break
                failure = "older or mismatched deployed bytes"
            except Exception as exc:
                failure = type(exc).__name__
            if attempt < 7:
                time.sleep(6)
        else:
            raise SystemExit(f"Staging verification failed for {name}: {failure}")
    health = json.loads(fetch("/healthz"))
    # The exact running configuration is inspected independently of build success.
    verified = validate_health(health)
    print("VERIFIED runtime configuration:", json.dumps(verified, sort_keys=True))
    print("VERIFIED caps: 450/month and 12/day; scheduler configuration preserved.")


if __name__ == "__main__":
    main()
