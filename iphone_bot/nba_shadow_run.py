"""Capture the isolated six-arm NBA challenger before the earliest official tip.

Reads cached inputs only. Raw research locks must stay outside the checkout
and outside GitHub Actions; this entry point never reads odds or writes docs.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import csv
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from iphone_bot.nba_joint_opportunity import ABLATION_VERSION, build, preparation
from iphone_bot.workload_ablation import ET, stamp

VERSION = "PRIVATE_NBA_OPPORTUNITY_SHADOW_V1"
HISTORY_FILES = ("espn_player_box_2027.csv", "full_schedule.json", "full_cache.json")
FORMS = ("form_1116.json", "form_1117.json", "form_1118.json")
ROLE_BLOCKER = "NO_MATCHING_ROLE_ATTESTED_RESIDUAL_REFERENCE; ROLE_DISTRIBUTION_NOT_APPLIED"


class Blocked(ValueError):
    pass


def immutable_blob(repo, ref, path):
    try:
        return subprocess.run(("git", "-C", str(repo), "show", ref+":"+path),
            check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        raise Blocked("IMMUTABLE_SOURCE_OBJECT_NOT_AVAILABLE") from None


def pull_bundle(folder, baseline_ref, now, injury_receipt=None, source_repo=None):
    """Bind the exact already-observed baseline and every model input to hashes."""
    if not re.fullmatch(r"[0-9a-f]{40}", baseline_ref):
        raise Blocked("INVALID_IMMUTABLE_BASELINE_REFERENCE")
    read_at = now.isoformat()
    files = {}
    def read(name):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise Blocked("REQUIRED_INPUT_NOT_AVAILABLE")
        raw = path.read_bytes()
        files[name] = {"sha256": sha256(raw).hexdigest(), "read_at": read_at}
        return raw

    refs = json.loads(read("refs_times.json"))
    published = stamp(refs.get(baseline_ref))
    if (not published or not timedelta(0) <= now-published <= timedelta(hours=18)):
        raise Blocked("BASELINE_PUBLICATION_NOT_FRESH_OR_NOT_OBSERVED")
    baseline_raw = read("current_pinned.json")
    if baseline_raw != read(baseline_ref+".json") or (
            source_repo is not None and baseline_raw != immutable_blob(
                source_repo, baseline_ref, "docs/ai_no_line_pregame_archive.json")):
        raise Blocked("BASELINE_DOES_NOT_MATCH_EXACT_PIN")
    baseline_doc = json.loads(baseline_raw)
    if baseline_doc.get("status") != "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE":
        raise Blocked("INVALID_NO_LINE_BASELINE")
    forecast = baseline_doc["predictions"]
    if any(not isinstance(row, dict) or row.get("line") is not None
           or row.get("direction") is not None or row.get("calibrated_probability") is not None
           for row in forecast):
        raise Blocked("LINE_OR_CONFIDENCE_CONTAMINATION")

    espn = list(csv.DictReader(io.StringIO(read(HISTORY_FILES[0]).decode("utf-8-sig"))))
    schedule_doc = json.loads(read(HISTORY_FILES[1]))
    cache = json.loads(read(HISTORY_FILES[2]))
    for doc, required in ((schedule_doc, "games"),(cache, "rows")):
        if not isinstance(doc.get(required), list) or not doc[required]:
            raise Blocked("INVALID_EMPTY_VERIFIED_HISTORY")
    forms = [json.loads(read(name)) for name in FORMS if (folder/name).is_file()]
    official = {}
    observed = None
    if injury_receipt:
        # The receipt attests when an upstream immutable copy was actually
        # observed by an independent collector; file modification time is not proof.
        receipt = json.loads(read("official_injury_receipt.json"))
        official_raw = read("injury_context.json")
        official = json.loads(official_raw)
        observed = stamp(receipt.get("published_at"))
        if (receipt.get("sha256") != files["injury_context.json"]["sha256"]
                or not re.fullmatch(r"[0-9a-f]{40}", str(receipt.get("source_ref") or ""))
                or not observed or observed > now):
            raise Blocked("OFFICIAL_INJURY_ATTESTATION_INVALID")
        if source_repo is not None and official_raw != immutable_blob(
                source_repo, receipt["source_ref"], "docs/injury_context.json"):
            raise Blocked("OFFICIAL_INJURY_DOES_NOT_MATCH_EXACT_PIN")
        files["injury_context.json"]["source_ref"] = receipt["source_ref"]
    files["current_pinned.json"]["source_ref"] = baseline_ref
    return {
        "forecast":forecast, "schedule_doc":schedule_doc, "cache":cache["rows"], "espn":espn,
        "forms":forms, "official":official, "injury_observed_at":observed.isoformat() if observed else None,
        "baseline_ref":baseline_ref, "baseline_publication":published.isoformat(), "files":files,
    }


def official_slate(data, now):
    doc = data["schedule_doc"]
    if (doc.get("status") != "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"
            or doc.get("coverage") != "PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY"
            or doc.get("source_url") != "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/main/nba/schedules/parquet/nba_schedule_2027.parquet"):
        raise Blocked("EXACT_SEASON_SCHEDULE_PROVENANCE_UNAVAILABLE")
    day = now.astimezone(ET).date().isoformat()
    expected = [r for r in doc["games"] if r.get("date_eastern") == day]
    ids, tips, teams = set(), [], set()
    for row in expected:
        tip = stamp(row.get("start"))
        a,h = row.get("away_abbreviation"), row.get("home_abbreviation")
        event = str(row.get("id") or "")
        if (not tip or tip.astimezone(ET).date().isoformat() != day or not event.isdecimal()
                or event in ids or not a or not h or a==h or a in teams or h in teams
                or not row.get("game")):
            raise Blocked("AMBIGUOUS_OFFICIAL_SLATE")
        ids.add(event); teams.update((a,h)); tips.append(tip)
    if not tips:
        raise Blocked("NO_OFFICIAL_GAMES_IN_ET_SLATE")
    if now >= min(tips):
        raise Blocked("FIRST_OFFICIAL_TIP_ALREADY_STARTED")
    return day, min(tips), ids


def protected_directory(path, checkout):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise Blocked("RAW_LOCK_FORBIDDEN_ON_PUBLIC_ACTIONS")
    if not path.is_absolute() or path.is_symlink():
        raise Blocked("PRIVATE_DIRECTORY_MUST_BE_ABSOLUTE_NON_SYMLINK")
    safe = path.resolve(strict=True)
    if safe == checkout or checkout in safe.parents or not safe.is_dir():
        raise Blocked("PRIVATE_DIRECTORY_MUST_BE_OUTSIDE_CHECKOUT")
    for parent in (safe, *safe.parents):
        marker = parent/".git"
        # Some sandbox roots contain an empty synthetic ".git" directory.
        # Refuse real repositories/worktrees, including symlink/proxy markers.
        if marker.is_symlink() or marker.is_file() or (marker/"HEAD").is_file():
            raise Blocked("PRIVATE_DIRECTORY_MUST_BE_OUTSIDE_ANY_GIT_CHECKOUT")
    info = safe.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Blocked("PRIVATE_DIRECTORY_MUST_BE_OWNER_MODE_0700")
    return safe


def seal(directory, day, snapshot):
    path = directory / f"nba_opportunity_shadow_{day}.json"
    raw = (json.dumps(snapshot, sort_keys=True, separators=(",",":"), allow_nan=False)+"\n").encode()
    fd, tmp = tempfile.mkstemp(prefix=".nba-shadow-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            # Atomic without overwriting an existing same-day lock.
            os.link(tmp, path)
        except FileExistsError:
            raise Blocked("TODAYS_FULL_SLATE_ALREADY_LOCKED") from None
    finally:
        os.unlink(tmp)
    return sha256(raw).hexdigest()


def capture(data, directory, now, *, clock=lambda:datetime.now(timezone.utc), builder=build):
    day, first_tip, ids = official_slate(data, now)
    result = builder(data["schedule_doc"]["games"], data["forecast"], data["official"],
        preparation(data["espn"], data["schedule_doc"]["games"], data["cache"], data["forms"]),
        now, data["baseline_publication"], data["injury_observed_at"], freeze_ablations=True)
    if (not result.get("candidates") or result.get("line_backed") is not False
            or result.get("promotion_eligible") is not False
            or result.get("locked_ablation_version") != ABLATION_VERSION):
        raise Blocked("NO_VALID_PAIRED_SHADOW_CANDIDATES")
    finished = clock()
    if not now <= finished < first_tip:
        raise Blocked("LOCK_FINISHED_AT_OR_AFTER_FIRST_OFFICIAL_TIP")
    events = {r["event_id"] for r in result["candidates"]}
    if not events <= ids:
        raise Blocked("CANDIDATE_EVENT_NOT_IN_OFFICIAL_SLATE")
    counts = Counter()
    for r in result["candidates"]:
        arms = r["locked_ablation_forecasts"]
        counts["minutes_shifted"] += arms["minutes_only"] != arms["recomposed_baseline_control"]
        counts["opportunity_shifted"] += arms["opportunity_only"] != arms["workload_only_control"]
        counts["alternate_teammate_scenario"] += "if_relevant_questionable_or_doubtful_teammates_sit" in r
    # Full metadata is retained in the private file; no caller may log its rows.
    result["shadow_capture"] = {
        "version": VERSION, "completed_at": finished.isoformat(), "first_official_tip": first_tip.isoformat(),
        "slate": day, "baseline_git_ref": data["baseline_ref"], "sources": data["files"],
        "implementation_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "engine_sha256": sha256((Path(__file__).with_name("nba_joint_opportunity.py")).read_bytes()).hexdigest(),
        "arm_counts": dict(counts), "role_distribution_status": ROLE_BLOCKER,
        "no_provider_calls": True, "official_grades_untouched": True,
    }
    digest = seal(directory, day, result)
    return {"status": "PRIVATE_SHADOW_LOCKED", "date_eastern": day, "first_tip": first_tip.isoformat(),
            "candidates": len(result["candidates"]), "games_matched": len(events),
            "official_games": len(ids), "arm_counts": dict(counts),
            "injury_input_status": result.get("injury_context_status"), "input_digests":
            {k:v["sha256"] for k,v in data["files"].items()}, "lock_sha256": digest,
            "role_distribution_status": ROLE_BLOCKER, "line_backed": False, "promotion_eligible": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cached_bundle", type=Path)
    p.add_argument("--baseline-ref", required=True)
    p.add_argument("--source-repo", required=True, type=Path,
                   help="Read-only source checkout with the exact committed inputs present")
    p.add_argument("--private-dir", required=True, type=Path)
    p.add_argument("--include-attested-injuries", action="store_true")
    args = p.parse_args()
    try:
        directory = protected_directory(args.private_dir, Path(__file__).resolve().parents[1])
        now = datetime.now(timezone.utc)
        data = pull_bundle(args.cached_bundle, args.baseline_ref, now, args.include_attested_injuries,
                           source_repo=args.source_repo)
        summary = capture(data, directory, now)
    except Blocked as e:
        print(json.dumps({"status": "SHADOW_NOT_LOCKED", "reason": str(e), "promotion_eligible": False}))
        return 2
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        # Do not print raw input/paths in diagnostics.
        print(json.dumps({"status":"SHADOW_NOT_LOCKED", "reason":"INVALID_OR_UNREADABLE_CACHED_INPUT",
                          "promotion_eligible": False}))
        return 2
    print(json.dumps(summary, separators=(",",":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
