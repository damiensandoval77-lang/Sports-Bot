"""Publish one validated NFL data commit despite unrelated main-branch writers.

Exit 75 asks the workflow to regenerate and revalidate against current main.
Overlapping NFL data or validation dependencies are never automatically merged.
"""
from pathlib import Path
import subprocess


DATA_PREFIX = "docs/nfl/data/"
# Display-only scoreboard written by fetch_nfl_live.py; never grading evidence.
LIVE_DISPLAY_PATH = DATA_PREFIX + "live_2026.json"
PROTECTED_PREFIXES = ("docs/nfl/", "scripts/", "requirements", "package")
PROTECTED_FILES = {
    ".github/workflows/nfl-private-sync.yml",
    "docs/dames-picks/feeds.js",
    "docs/dames-picks/results-watchlist.js",
    "pyproject.toml",
    "uv.lock",
}


def publish(repo=Path("."), attempts=4):
    def git(*args, check=True):
        return subprocess.run(["git", *args], cwd=repo, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=check)

    def paths(before, after):
        # A protected file renamed elsewhere must still appear as a deletion.
        return set(filter(None, git("diff", "--no-renames", "--name-only", "-z", before, after).stdout.split("\0")))

    try:
        if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
            print("NFL publish requires a clean committed data snapshot; regenerate")
            return 75
        parents = git("rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
        if len(parents) != 2:
            print("NFL publish requires one non-merge data commit; regenerate")
            return 75
        if git("rev-list", "--count", "origin/main..HEAD").stdout.strip() != "1":
            print("NFL publish requires exactly one local commit; regenerate")
            return 75
        own = paths("HEAD^", "HEAD")
        if not own or any(not path.startswith(DATA_PREFIX) for path in own):
            print("NFL publish commit contains changes outside NFL data; regenerate")
            return 75
        def validated_data(ref):
            # Compare modes, object IDs, and paths for every data blob except the
            # independently refreshed display feed. Preserve it from the incoming
            # main separately, and do not permit overlap with our own commit.
            rows = git("ls-tree", "-r", "-z", ref, "--", DATA_PREFIX).stdout.split("\0")
            return tuple(row for row in rows if row and row.split("\t", 1)[1] != LIVE_DISPLAY_PATH)

        def live_entry(ref):
            return git("ls-tree", "-z", ref, "--", LIVE_DISPLAY_PATH).stdout

        validated_tree = validated_data("HEAD")
        original_live = live_entry("HEAD")
        for attempt in range(attempts):
            if git("push", "origin", "HEAD:main", check=False).returncode == 0:
                print("Validated NFL data commit published")
                return 0
            if attempt + 1 == attempts:
                break
            git("fetch", "origin", "main")
            base = git("merge-base", "HEAD", "origin/main").stdout.strip()
            if git("rev-list", "--count", f"{base}..HEAD").stdout.strip() != "1":
                print("NFL publish has more than one local commit; regenerate")
                return 75
            incoming = paths(base, "origin/main")
            display_only = incoming.intersection({LIVE_DISPLAY_PATH})
            if display_only.intersection(own):
                print("Concurrent NFL display feed overlap; regenerate")
                return 75
            remaining = incoming - display_only
            if not incoming or any(path in PROTECTED_FILES or path.startswith(PROTECTED_PREFIXES)
                                   for path in remaining):
                print("Incoming main changed NFL data or validation dependencies; regenerate")
                return 75
            # Only one generated commit is replayed, after proving no grading
            # evidence or validation dependency changed. Never reuse conflicts.
            expected_live = original_live if LIVE_DISPLAY_PATH in own else live_entry("origin/main")
            if git("-c", "rerere.enabled=false", "rebase", "--onto", "origin/main", base,
                   check=False).returncode:
                git("rebase", "--abort", check=False)
                print("NFL publish rebase could not preserve the commit; regenerate")
                return 75
            if (validated_data("HEAD") != validated_tree or
                    live_entry("HEAD") != expected_live or
                    paths("HEAD^", "HEAD") != own):
                print("NFL data tree changed during rebase; regenerate")
                return 75
            print("Preserved validated NFL data across unrelated main changes")
    except (subprocess.CalledProcessError, OSError):
        # Never print subprocess output that could contain authenticated URLs.
        print("NFL publish could not safely advance main; regenerate")
        return 75
    print("NFL publish exhausted bounded concurrent-write retries; regenerate")
    return 75


if __name__ == "__main__":
    raise SystemExit(publish())
