"""Recover exact source quotes from their original pretip Git commits.

This explicit, offline repair does not create a backdated capture, rerun a model,
grade a pick, or contact a provider. Each original blob and commit is checked
against repository history before a separate recovery receipt is written.
"""
import argparse
import datetime as dt
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from iphone_bot.nba_standard_quote_archive import (
    ET, FOLDER, ROOT, UTC, digest, identity, moment, valid_quote)

BOARD_PATH = "docs/nba_odds_github_board.json"
SCHEMA = "NBA_ORIGINAL_PRETIP_QUOTE_RECOVERY_V1"
REPOSITORY = "damiensandoval77-lang/Sports-Bot"


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True,
                                   stderr=subprocess.PIPE).strip()


def verified_snapshot(source, root):
    commit = source.get("commit_sha")
    if not re.fullmatch(r"[a-f0-9]{40}", str(commit)) or source.get("path") != BOARD_PATH:
        raise ValueError("Invalid original quote source reference")
    # The recovery cannot import an unrelated branch or a made-up blob receipt.
    git(root, "merge-base", "--is-ancestor", commit, "HEAD")
    actual_time = git(root, "show", "-s", "--format=%cI", commit)
    committed = moment(actual_time)
    blob = git(root, "rev-parse", commit + ":" + BOARD_PATH)
    if committed != moment(source.get("committed_at")) or blob != source.get("blob_sha"):
        raise ValueError("Original commit or blob receipt differs from repository history")
    document = json.loads(git(root, "show", commit + ":" + BOARD_PATH))
    if document.get("schema") != 1 or document.get("source") != "the_odds_api":
        raise ValueError("Original source is not the shared NBA collector")
    rows = [q for q in document.get("quotes", []) if q.get("event_id") == source.get("event_id")]
    supplied = source.get("quotes")
    if (not rows or not isinstance(supplied, list)
            or not all(valid_quote(q, committed) for q in rows)
            or sorted(map(digest, rows)) != sorted(map(digest, supplied))):
        raise ValueError("Quote objects are changed, missing, or were not committed before tip")
    evidence = {"commit_sha": commit, "committed_at": actual_time, "blob_sha": blob,
                "path": BOARD_PATH, "event_id": source["event_id"], "quote_count": len(rows),
                "commit_url": "https://github.com/" + REPOSITORY + "/commit/" + commit}
    return evidence, rows


def manifest_sources(value):
    """Permit replay from the permanent receipt, without a scratch manifest."""
    if isinstance(value, list):
        return value
    if (not isinstance(value, dict) or value.get("schema") != SCHEMA
            or not isinstance(value.get("records"), list)
            or not isinstance(value.get("original_snapshots"), list)):
        raise ValueError("An explicit source manifest or original recovery receipt is required")
    records = value["records"]
    if value.get("quote_count") != len(records):
        raise ValueError("Recovery receipt quote count differs")
    seen = set()
    for record in records:
        quote = record.get("quote") if isinstance(record, dict) else None
        if (not isinstance(quote, dict) or record.get("quote_id") != identity(quote)
                or record.get("source_sha256") != digest(quote)
                or record["quote_id"] in seen):
            raise ValueError("Recovery receipt contains altered or duplicate quotes")
        seen.add(record["quote_id"])
    sources = []
    consumed = 0
    for source in value["original_snapshots"]:
        if not isinstance(source, dict):
            raise ValueError("Invalid original snapshot receipt")
        quotes = [r["quote"] for r in records
                  if r.get("original_commit_sha") == source.get("commit_sha")
                  and r["quote"].get("event_id") == source.get("event_id")]
        if source.get("quote_count") != len(quotes):
            raise ValueError("Original snapshot quote count differs")
        sources.append({**source, "quotes": quotes})
        consumed += len(quotes)
    if consumed != len(records):
        raise ValueError("Recovery receipt has unbound source records")
    return sources


def recover(sources, now, root=ROOT, write_board=False):
    sources = manifest_sources(sources)
    if not isinstance(sources, list) or not sources or now.tzinfo is None:
        raise ValueError("An explicit source manifest and current recovery time are required")
    by_day = defaultdict(dict)
    evidence_by_day = defaultdict(dict)
    for source in sources:
        evidence, quotes = verified_snapshot(source, root)
        if moment(evidence["committed_at"]) > now:
            raise ValueError("Recovery cannot precede its source commit")
        for quote in quotes:
            day = moment(quote["event_start"]).astimezone(ET).date().isoformat()
            key = identity(quote)
            record = {"quote_id": key, "source_sha256": digest(quote),
                      "original_commit_sha": evidence["commit_sha"], "quote": quote}
            previous = by_day[day].get(key)
            if previous is not None and previous != record:
                raise ValueError("Conflicting original source receipts")
            by_day[day][key] = record
            evidence_by_day[day][evidence["commit_sha"]] = evidence

    documents = {}
    for day, records in sorted(by_day.items()):
        path = root / FOLDER / ("recovered-" + day + ".json")
        document = {"schema": SCHEMA, "date_eastern": day, "recovered_at": now.isoformat(),
            "source": "the_odds_api", "quote_count": len(records),
            "original_snapshots": sorted(evidence_by_day[day].values(), key=lambda e: e["committed_at"]),
            "records": sorted(records.values(), key=lambda r: (r["quote"]["event_start"], r["quote_id"])),
            "provider_board_complete": False,
            "note": "Recovered exact quote objects from their original pretip Git commits. "
                    "Recovery happened at recovered_at, not before the game. Original observation and capture "
                    "times are unchanged. No model attachments, probabilities, or grades were recomputed."}
        if path.exists():
            previous = json.loads(path.read_text())
            if ({k: v for k, v in previous.items() if k != "recovered_at"}
                    != {k: v for k, v in document.items() if k != "recovered_at"}):
                raise ValueError("Existing immutable source recovery receipt differs")
            document = previous
        documents[path] = document

    board = None
    if write_board:
        board = json.loads((root / BOARD_PATH).read_text())
        if board.get("schema") != 1 or board.get("source") != "the_odds_api" or not isinstance(board.get("quotes"), list):
            raise ValueError("Invalid current board; refusing replacement")
        saved = {}
        for quote in board["quotes"]:
            if not valid_quote(quote, moment(quote.get("captured_at"))):
                raise ValueError("Current board contains an unverified source quote")
            saved[identity(quote)] = quote
        old_count = len(saved)
        for records in by_day.values():
            for key, record in records.items():
                # Keep existing independently produced model attachments intact.
                saved.setdefault(key, record["quote"])
        board["quotes"] = sorted(saved.values(), key=lambda q: (q["event_start"], q["player"], q["market_key"]))
        files = [str(p.relative_to(root / "docs")) for p in documents]
        if board.get("quote_recovery", {}).get("archive_files") != files:
            board["quote_recovery"] = {"recovered_at": now.isoformat(), "archive_files": files,
                "verified_original_quotes": sum(len(r) for r in by_day.values()),
                "added_to_board": len(saved) - old_count,
                "source_observation_times_unchanged": True,
                "model_attachments_recomputed": False, "grades_recomputed": False}

    for path, document in documents.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
            temporary.replace(path)
    if board is not None:
        path = root / BOARD_PATH
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(board, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        temporary.replace(path)
    return list(documents)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--write-board", action="store_true")
    args = parser.parse_args()
    paths = recover(json.loads(args.manifest.read_text()), dt.datetime.now(UTC), args.root, args.write_board)
    print(json.dumps({"archive_files": [str(p.relative_to(args.root)) for p in paths],
                      "provider_requests": 0, "models_or_grades_recomputed": False}))


if __name__ == "__main__":
    main()
