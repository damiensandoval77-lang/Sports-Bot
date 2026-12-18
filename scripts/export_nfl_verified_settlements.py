"""Export existing reviewed NFL final evidence for the private grader.

This makes no provider request and creates no forecast. Explicit inactives
retain their original source receipts; reviewed actuals remain tied to each
original public standard quote. An absent player never becomes a zero.
"""
import argparse
import csv
import gzip
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import reconcile_nfl_picks as reconcile
import verified_nfl_gamebook as gamebook
import recover_nfl_pbp_actuals as pbp
import nfl_reviewed_dnp as no_offense
import recover_nfl_final_lineup_dnps as lineup_dnp
from nfl_reviewed_dnp import scope_key

SCHEMA = "NFL_VERIFIED_SETTLEMENT_BRIDGE_V1"
FILENAME = "verified_settlement_bridge_2026.json"
MAX_BYTES = 20 * 1024 * 1024
SCOPE_FIELDS = ("captured_at", "game_id", "player_id", "player", "team",
                "opponent", "target", "odds_type", "line", "pick")
# These pre-existing official-attribution receipts predate the structured
# inactive parser. Pin the reviewed records; a new legacy row needs review.
LEGACY_INACTIVE_SHA256 = frozenset({
    "47825f0ad1ba5e565e4b54eb2b426a1b54bc09d500190fd8808df7f5c9811ea0",
    "33db4d1c87569d56ef492bc0ea011c04b182fc3d040e5d0e8087ad4d8d115e1c",
    "e8f053ee6881467371e9d933b4e0cd7ef707a016a87d375581417e4d64a007e2",
    "d5c0c359e414be4a9e14ebea9fb77b90fce1bd6c8f8b7de17753d4f31c7d8f0d",
    "124bf6d37ac46e2cf28101739fa3ed49149f20f55c6967e8948292975b7590db",
    "f599fd001d3f2c8a974c6df2034e9ca32fcc205867e20a82b4361a02166ff70b",
    "499643687951c8103652ac79de7afdbba284a4c8cab8b6a2d5beade0fd16140f",
    "589d211254bd9680dc729ae7e715dd05bc23e01dd1d2e74629890f1fca20198c",
    "85addcd11f4b044c366449fb3cf4658ca5c5f769313d900ee20cba1cfebea44d",
    "4319d1909528a8ba7c50b66a6c3e1c026fab162a037698676cca1787d96093e3",
    "ac812dae3a9018da59bcec9fd7a29f6d5fd0fbcf6bc5ded3cb9b765280b84795",
    "bc8fc7b06469f6e9cb15688ad7694a8c69ee1c599bc3d16d83d7465069a6d401",
    "221d3d8677fa090963fd683935024b1b7386f4ddd637478dd869490b9806644e",
})


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def final_fixture(game, boxes, invalid, now):
    if not isinstance(game, dict):
        return False
    tip = reconcile.utc(game.get("kickoff_utc"))
    return bool(game.get("status") == "final" and game.get("game_id") in boxes
        and game["game_id"] not in invalid and tip and tip < now
        and game.get("home") and game.get("away") and game["home"] != game["away"]
        and all(type(game.get(k)) is int and game[k] >= 0 for k in ("home_score", "away_score")))


def fixture_fields(game, now):
    return {**{k: game[k] for k in ("game_id", "home", "away", "home_score", "away_score", "kickoff_utc")},
            "verified_final": True, "final_verified_at": now.isoformat()}


def original_rows(root):
    """Stream immutable observations; never use a generated result as a quote."""
    plain = Path(root) / reconcile.ARCHIVE.name
    zipped = plain.with_suffix(plain.suffix + ".gz")
    if plain.exists() == zipped.exists():
        raise ValueError("Missing or ambiguous original NFL frozen archive")
    opener, path = (gzip.open, zipped) if zipped.exists() else (open, plain)
    with opener(path, "rt", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not set(reconcile.FIELDS).issubset(reader.fieldnames or ()):
            raise ValueError("Incomplete original NFL frozen archive fields")
        yield from reader


def exact_scope(row, game):
    if (row.get("odds_type") != "standard" or not reconcile.valid_frozen(row, {game["game_id"]: game})
            or not re.fullmatch(r"00-\d+", str(row.get("player_id", "")))
            or row.get("team") not in {game["away"], game["home"]}):
        return None
    opponent = game["home"] if row["team"] == game["away"] else game["away"]
    if row.get("opponent") != opponent:
        return None
    return {k: row[k] for k in SCOPE_FIELDS}


def build(root=reconcile.ROOT, now=None):
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("A timezone-aware verification time is required")
    now = now.astimezone(timezone.utc)
    schedule_document = read(root / "schedule_2026.json")
    games = schedule_document.get("games")
    if (schedule_document.get("season") != 2026 or not isinstance(games, list)
            or schedule_document.get("game_count") != len(games)):
        raise ValueError("Invalid independent NFL schedule")
    schedule = {g["game_id"]: g for g in games}
    if len(schedule) != len(games):
        raise ValueError("Duplicate NFL fixture identity")
    boxes, invalid = reconcile.verified_boxscores(schedule, root / "boxscores")
    verified_inactives = reconcile.verified_inactives(root)
    inactive_document = read(root / reconcile.INACTIVES.name)
    documents, records = {}, []

    def remember(path, document):
        sha = digest(document)
        documents[sha] = {"path": path, "sha256": sha, "document": document}
        return sha

    for receipt in inactive_document["inactives"]:
        gid, pid = receipt["game_id"], receipt["player_id"]
        game = schedule.get(gid)
        if (gid, pid) not in verified_inactives or not final_fixture(game, boxes, invalid, now):
            continue
        sha = digest(receipt)
        structured = receipt.get("evidence") is not None
        if not structured and sha not in LEGACY_INACTIVE_SHA256:
            raise ValueError("Unreviewed legacy inactive receipt")
        at = reconcile.utc(receipt.get("published_at"))
        publication_past = bool(at and at <= now)
        # One pinned legacy source records a calendar date, not a clock. Keep
        # that precision and accept only a date entirely before verification.
        if (not structured and at is None
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(receipt.get("published_at")))):
            publication_past = date.fromisoformat(receipt["published_at"]) < now.date()
        if (receipt.get("team") not in {game["away"], game["home"]}
                or not re.fullmatch(r"00-\d+", str(pid)) or not publication_past
                or not str(receipt.get("source_url", "")).startswith("https://")):
            raise ValueError("Inactive identity or source clock mismatch")
        if pid in boxes[gid]:
            raise ValueError("Verified inactive conflicts with offensive boxscore")
        record = {**fixture_fields(game, now), "player_id": pid, "player": receipt["player"],
            "team": receipt["team"], "void": True, "actuals": {}, "scope": None,
            "source_urls": [receipt["source_url"]], "evidence": {
                "kind": "official_inactive", "receipt": receipt, "receipt_sha256": sha,
                "proof_policy": "structured_official_inactive" if structured else "pinned_legacy_official_attribution",
                "offensive_player_ids": sorted(boxes[gid]), "final_box_sha256": digest(boxes[gid])}}
        record["record_sha256"] = digest(record)
        records.append(record)

    books = {}
    for gid in (gamebook.GAME, *gamebook.REVIEWED_GAMES):
        path = root / "boxscores" / ("verified_gamebook_" + gid + ".json")
        if path.exists():
            document = read(path)
            gamebook.validate(document, schedule.get(gid))
            books[gid] = document
    pbp_document = read(root / pbp.FILE) if (root / pbp.FILE).exists() else {
        "schema": pbp.SCHEMA, "season": 2026, "records": []}
    pbp_actuals = pbp.validate_document(pbp_document, schedule)
    pbp_receipts = {}
    for receipt in pbp_document["records"]:
        for key in pbp.verify_record(receipt, schedule.get(receipt["game_id"])):
            pbp_receipts[key] = receipt
    dnp_receipts = {}
    for filename, schema, validator in (
        (no_offense.FILENAME, no_offense.SCHEMA, no_offense.validate_document),
        (no_offense.AUTO_FILENAME, no_offense.AUTO_SCHEMA, no_offense.validate_document),
        (lineup_dnp.OUT, lineup_dnp.SCHEMA, lineup_dnp.validate_document),
    ):
        path = root / filename
        if not path.exists():
            continue
        document = read(path)
        verified = (validator(document, schedule, schema) if validator is no_offense.validate_document
                    else validator(document, schedule))
        for receipt in document["records"]:
            for market in receipt["standard_markets"]:
                key = scope_key({**market, **{k: receipt[k] for k in ("game_id", "player_id", "team")}})
                if key not in verified or key in dnp_receipts:
                    raise ValueError("Conflicting reviewed no-offense scope")
                dnp_receipts[key] = (receipt, filename)
    scoped_zeros = {}
    legacy_zeros = reconcile.verified_zero_snaps(root, scoped_zeros)
    scoring = reconcile.verified_full_game_scoring(root)
    conflicts = reconcile.conflict_scopes(root, schedule)
    seen = {}
    for source_row in original_rows(root):
        if source_row.get("odds_type") != "standard":
            continue
        gid, pid = source_row.get("game_id"), source_row.get("player_id")
        key = scope_key(source_row)
        if gid not in books and key not in pbp_actuals and key not in dnp_receipts:
            continue
        game = schedule.get(gid)
        if not final_fixture(game, boxes, invalid, now):
            continue
        scope = exact_scope(source_row, game)
        if scope is None:
            continue
        row = reconcile.normalize(source_row)
        proof, proof_path, kind, urls = None, None, None, None
        if key in dnp_receipts:
            candidate, proof_path = dnp_receipts[key]
            if candidate["player"] != row["player"] or candidate["team"] != row["team"]:
                raise ValueError("Frozen no-offense player identity conflict")
            proof, kind = candidate, "reviewed_no_offense"
            urls = sorted(set(candidate.get("sources", {})) | {
                url for url in (candidate.get("source_url"), candidate.get("identity_source"),
                                candidate.get("gamebook", {}).get("source_url")) if url})
        elif key in pbp_receipts:
            candidate = pbp_receipts[key]
            if candidate["player"] != row["player"] or candidate["team"] != row["team"]:
                raise ValueError("Frozen PBP player identity conflict")
            proof, proof_path, kind = candidate, pbp.FILE, "reviewed_pbp"
            urls = sorted(candidate["source_sha256"])
        if proof is None and gid in books:
            p = boxes[gid].get(pid)
            spec = gamebook.reviewed_spec(gid)
            if (not p or p.get("verified_gamebook_sha256") != spec["sha"]
                    or row["target"] in p.get("excluded_recovery_targets", [])):
                continue
            if p["player"] != row["player"] or p["team"] != row["team"]:
                raise ValueError("Frozen gamebook player identity conflict")
            proof = books[gid]
            proof_path, kind = "boxscores/verified_gamebook_" + gid + ".json", "reviewed_gamebook"
            urls = [proof["source_url"]]
        if proof is None:
            continue
        # Replay the existing settlement implementation on this original scope;
        # its original tier/target exclusions and contradiction checks remain.
        graded, pending, expected = reconcile.grade_finals([row], schedule, boxes, invalid,
            verified_inactives, legacy_zeros, scoring, scoped_zeros,
            no_offense_dnp=set(dnp_receipts), pbp_actuals=pbp_actuals, conflicts=conflicts)
        status = graded[0]["grade_status"] if len(graded) == 1 else None
        scoped_void = kind == "reviewed_no_offense" and status == "void_verified_no_offensive_snap"
        if expected != 1 or pending or len(graded) != 1 or (status != "graded" and not scoped_void):
            continue
        actual = None if scoped_void else reconcile.number(graded[0]["actual"])
        if not scoped_void and actual is None:
            raise ValueError("Nonfinite reviewed actual")
        scope_sha, original_sha = digest(scope), digest(row)
        if scope_sha in seen:
            if seen[scope_sha] != original_sha:
                raise ValueError("Conflicting original frozen NFL forecasts")
            continue
        seen[scope_sha] = original_sha
        record = {**fixture_fields(game, now), "player_id": pid, "player": row["player"],
            "team": row["team"], "void": scoped_void,
            "actuals": {} if scoped_void else {row["target"]: actual}, "scope": scope,
            "source_urls": urls, "evidence": {"kind": kind,
                "document_sha256": remember(proof_path, proof), "frozen_scope_sha256": scope_sha,
                "frozen_row_sha256": original_sha, "proof_policy": "exact_original_standard_quote"}}
        record["record_sha256"] = digest(record)
        records.append(record)
    records.sort(key=lambda r: (r["game_id"], r["player_id"], r["record_sha256"]))
    result = {"schema": SCHEMA, "season": 2026, "generated_at": now.isoformat(),
        "scope": "Existing reviewed finals and original frozen standard quotes; no forecast reconstruction",
        "inactive_document_sha256": digest(inactive_document), "schedule_sha256": digest(schedule_document),
        "evidence_documents": documents, "records": records,
        "counts": {"inactive_facts": sum(r["void"] and r["scope"] is None for r in records),
                   "exact_standard_void_scopes": sum(r["void"] and r["scope"] is not None for r in records),
                   "exact_standard_actual_scopes": sum(not r["void"] for r in records)}}
    if len(packed(result).encode()) > MAX_BYTES:
        raise ValueError("Verified NFL bridge exceeds bounded transport size")
    return result


def preserve_verification_times(document, previous):
    """Reuse a timestamp only after current source validation proves same facts."""
    if not isinstance(previous, dict) or previous.get("schema") != SCHEMA or previous.get("season") != 2026:
        return document
    before, now = reconcile.utc(previous.get("generated_at")), reconcile.utc(document["generated_at"])
    if not before or before > now or not isinstance(previous.get("records"), list):
        return document
    stable = {}
    for record in previous["records"]:
        if not isinstance(record, dict):
            continue
        body = {k: v for k, v in record.items() if k != "record_sha256"}
        checked, tip = reconcile.utc(record.get("final_verified_at")), reconcile.utc(record.get("kickoff_utc"))
        if (not checked or not tip or not tip < checked <= before
                or digest(body) != record.get("record_sha256")):
            continue
        stable[digest({k: v for k, v in body.items() if k != "final_verified_at"})] = record
    records = []
    for record in document["records"]:
        key = digest({k: v for k, v in record.items() if k not in {"record_sha256", "final_verified_at"}})
        records.append(stable.get(key, record))
    document = {**document, "records": sorted(records, key=lambda r: (r["game_id"], r["player_id"], r["record_sha256"]))}
    if {k: v for k, v in document.items() if k != "generated_at"} == {
        k: v for k, v in previous.items() if k != "generated_at"}:
        return previous
    return document


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=reconcile.ROOT)
    args = parser.parse_args()
    document = build(args.root)
    target = args.root / FILENAME
    if target.exists():
        try:
            previous = read(target)
        except (OSError, ValueError):
            previous = None
        document = preserve_verification_times(document, previous)
        if previous == document:
            print("NFL_VERIFIED_SETTLEMENT_BRIDGE unchanged", json.dumps(document["counts"], sort_keys=True))
            return
    temporary = target.with_suffix(".tmp")
    temporary.write_text(packed(document) + "\n", encoding="utf-8")
    temporary.replace(target)
    print("NFL_VERIFIED_SETTLEMENT_BRIDGE", json.dumps(document["counts"], sort_keys=True))


if __name__ == "__main__":
    main()
