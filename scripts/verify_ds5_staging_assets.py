"""Wait for exact built DS5 staging assets under one bounded deadline.

Only public static assets are read. The separate deployment verifier continues
to check the running Worker configuration and collection limits.
"""
from hashlib import sha256
from pathlib import Path
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://dames-picks-staging.damiensandoval77.workers.dev/dames-picks/"
ASSETS = ("index.html", "simple-app.js", "simple-app.css", "simple-today.js",
          "slip-builder.js", "slip-builder.css", "nfl-pregame-review.js", "partner-research.js", "goblin-lines.js", "goblin-lines.css", "player-detail.css")
WAIT_SECONDS = 8 * 60


def fetch_asset(path, timeout):
    request = Request(BASE + path, headers={
        "User-Agent": "DamesPicksDeploymentVerifier/1.0 (+https://github.com/damiensandoval77-lang/Sports-Bot)",
        "Cache-Control": "no-cache",
    })
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def wait_for_assets(expected, *, wait_seconds=WAIT_SECONDS, fetch=fetch_asset,
                    clock=time.monotonic, sleep=time.sleep, report=print):
    """Every asset must match before the same deadline; no per-asset reset."""
    deadline = clock() + wait_seconds
    for path, digest in expected.items():
        failure = "shared propagation deadline reached before verification"
        while (remaining := deadline - clock()) > 0:
            try:
                raw = fetch(path, min(12, remaining))
                # A late response cannot turn an expired verification into PASS.
                if clock() >= deadline:
                    failure = "response completed after the shared propagation deadline"
                    break
                if sha256(raw).hexdigest() == digest:
                    report("STAGING VERIFIED " + BASE + path)
                    break
                failure = "deployed asset bytes do not match the built snapshot"
            except Exception as exc:
                failure = f"{type(exc).__name__}: {exc}"
            remaining = deadline - clock()
            if remaining <= 0:
                break
            report(f"Waiting for staging {path}: {failure}; {remaining:.0f}s remain")
            sleep(min(6, remaining))
        else:
            raise SystemExit(f"Cloudflare staging verification deadline for {path}: {failure}")
        if clock() >= deadline:
            raise SystemExit(f"Cloudflare staging verification deadline for {path}: {failure}")


def main():
    folder = ROOT / "cloudflare/dames-picks/dist/dames-picks"
    expected = {name: sha256((folder / name).read_bytes()).hexdigest() for name in ASSETS}
    wait_for_assets(expected)


if __name__ == "__main__":
    main()
