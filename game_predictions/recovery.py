"""Recover original public observations after a rejected publication lease.

The newly fetched main branch remains authoritative for frozen forecasts and
evidence. Only observation receipts are merged, without changing their times,
dropping a newer receipt, or requesting any upstream data.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PATH = "data/game_predictions/observations.json"
SCHEMA = "DAMES_GAME_OBSERVATIONS_V1"
UTC = dt.timezone.utc


def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("Observation receipt has no timestamp")
    try:
        result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Malformed observation timestamp") from error
    if result.tzinfo is None:
        raise ValueError("Observation timestamp must include a timezone")
    return result.astimezone(UTC)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def _checked(report, now):
    if not isinstance(report, dict) or report.get("schema") != SCHEMA:
        raise ValueError("Unrecognized full-game observation state")
    if report.get("paid_requests", 0) != 0:
        raise ValueError("Observation recovery accepts free public receipts only")
    for key in ("games", "requests"):
        if not isinstance(report.get(key, {}), dict):
            raise ValueError("Invalid observation " + key)
    for key in ("quotes", "errors", "rejected"):
        if not isinstance(report.get(key, []), list):
            raise ValueError("Invalid observation " + key)
    if report.get("generated") is not None and _stamp(report["generated"]) > now:
        raise ValueError("Observation state was generated in the future")
    for key, game in report.get("games", {}).items():
        if not isinstance(game, dict) or game.get("sport") not in {"NBA", "NFL"}:
            raise ValueError("Invalid observed game")
        if key != game["sport"] + ":" + str(game.get("game_id", "")) or not game.get("game_id"):
            raise ValueError("Observed game identity differs from its key")
    rows = [(g, "observed_at") for g in report.get("games", {}).values()]
    rows += [(q, "observed_at") for q in report.get("quotes", [])]
    rows += [(r, "at") for r in report.get("requests", {}).values()]
    for row, field in rows:
        if not isinstance(row, dict) or _stamp(row.get(field)) > now:
            raise ValueError("Invalid or future observation receipt")
    _digest(report)  # Reject nonfinite/non-JSON state before any write.
    return report


def _latest(current, original, field):
    merged = deepcopy(current)
    for key, row in original.items():
        previous = merged.get(key)
        if previous is None or _stamp(previous[field]) < _stamp(row[field]):
            merged[key] = deepcopy(row)
        elif _stamp(previous[field]) == _stamp(row[field]) and previous != row:
            # Equal-time disagreement is not resolved by which runner won a
            # race. In particular, two different final scores must not settle.
            raise ValueError("Conflicting equal-time observation: " + str(key))
    return merged


def merge_observations(current, original, *, now=None):
    """Union receipts while retaining the most recent game/request verbatim."""
    now = now or dt.datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Recovery time must include a timezone")
    current = _checked(current, now)
    original = _checked(original, now)
    minimum = dt.datetime.min.replace(tzinfo=UTC)
    current_time = _stamp(current["generated"]) if current.get("generated") else minimum
    original_time = _stamp(original["generated"]) if original.get("generated") else minimum
    merged = deepcopy(original if original_time > current_time else current)
    merged["games"] = _latest(current.get("games", {}), original.get("games", {}), "observed_at")
    merged["requests"] = _latest(current.get("requests", {}), original.get("requests", {}), "at")
    for field in ("quotes", "errors", "rejected"):
        rows = {_digest(row): deepcopy(row) for row in current.get(field, []) + original.get(field, [])}
        merged[field] = [rows[key] for key in sorted(rows)]
    merged["paid_requests"] = 0
    return merged


def recover(original_path, root=ROOT, *, now=None):
    root = Path(root)
    target = root / PATH
    original = json.loads(Path(original_path).read_text())
    current = json.loads(target.read_text()) if target.exists() else {"schema": SCHEMA}
    merged = merge_observations(current, original, now=now)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".observations-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(merged, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return merged


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original_observations", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    report = recover(args.original_observations, args.root)
    print("Recovered original full-game receipts:", len(report["games"]), "games,",
          len(report["quotes"]), "quotes; receipt timestamps preserved")


if __name__ == "__main__":
    main()
