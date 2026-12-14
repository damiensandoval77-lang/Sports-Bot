"""Automate the existing exact-scope zero-offense DNP rule; never infer absence.

Only final games with an independent verified boxscore, unique GSIS/PFR identity,
an explicit zero offensive snap count and positive special-teams participation
are eligible. Do not fabricate zero receiving, rushing, passing or fantasy stats.
Keep the original human-reviewed evidence separate and immutable.
"""
import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from nfl_verified_participation import REGISTRY_SOURCE, SNAP_SOURCE, download, integer
from nfl_reviewed_dnp import (AUTO_FILENAME, AUTO_SCHEMA, ELIGIBLE, FILENAME, SCHEMA,
                             row_digest, scope_key, timestamp, validate_document,
                             validate_record)
from nfl_fantasy_scoring import SCORING_REFERENCE

ROOT = Path("docs/nfl/data")


def source_rows(blob, required):
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8")))
    if not required.issubset(reader.fieldnames or ()):
        raise ValueError("Incomplete automatic DNP source schema")
    rows = list(reader)
    if not rows:
        raise ValueError("Empty automatic DNP source")
    return rows


def build(pending, schedule, boxes, invalid, registry_bytes, snap_bytes, previous,
          reviewed=(), now=None):
    now = now or datetime.now(timezone.utc)
    validate_document(previous, schedule, AUTO_SCHEMA)
    registry = source_rows(registry_bytes, {"gsis_id", "pfr_id", "display_name", "position"})
    snaps = source_rows(snap_bytes, {"game_id", "pfr_player_id", "player", "team", "opponent",
                                      "season", "week", "game_type", "position", "offense_snaps", "st_snaps"})
    by_gsis, by_pfr, by_game, by_pair = defaultdict(list), defaultdict(set), defaultdict(set), defaultdict(list)
    for item in registry:
        if item["gsis_id"] and item["pfr_id"]:
            by_gsis[item["gsis_id"]].append({k: item[k] for k in ("gsis_id", "pfr_id", "display_name", "position")})
            by_pfr[item["pfr_id"]].add(item["gsis_id"])
    for item in snaps:
        if integer(item["season"]) == 2026 and item["game_type"] == "REG":
            by_pair[(item["game_id"], item["pfr_player_id"])].append(item)
            if item["pfr_player_id"]:
                by_game[(item["game_id"], item["team"])].add(item["pfr_player_id"])
    seen = {(r["game_id"], r["player_id"]) for r in previous["records"]}
    seen.update((r["game_id"], r["player_id"]) for r in reviewed)
    grouped = defaultdict(list)
    for row in pending:
        game_id, player_id = row.get("game_id"), row.get("player_id")
        pair = game_id, player_id
        game = schedule.get(game_id)
        captured = timestamp(row.get("captured_at"))
        if (pair in seen or row.get("odds_type") != "standard"
                or row.get("grade_status") != "player_not_in_verified_boxscore"
                or row.get("target") not in ELIGIBLE or not scope_key(row)
                or row.get("pick") not in {"More", "Less"} or not game
                or game.get("status") != "final" or not captured
                or not timestamp(game.get("kickoff_utc"))
                or captured >= timestamp(game["kickoff_utc"])
                or game_id not in boxes or game_id in invalid
                or player_id in boxes[game_id]):
            continue
        grouped[pair].append(row)
    result = list(previous["records"])
    for (game_id, player_id), markets in sorted(grouped.items()):
        first = markets[0]
        game = schedule[game_id]
        team, player = first.get("team"), first.get("player")
        if team not in (game.get("home"), game.get("away")):
            continue
        if any(r.get("team") != team or r.get("player") != player for r in markets):
            continue
        opponent = game["away"] if team == game["home"] else game["home"]
        identities = {json.dumps(r, sort_keys=True) for r in by_gsis[player_id]}
        if len(identities) != 1:
            continue
        identity = json.loads(next(iter(identities)))
        if by_pfr[identity["pfr_id"]] != {player_id}:
            continue
        peers = by_pair[(game_id, identity["pfr_id"])]
        if (len(peers) != 1 or len(by_game[(game_id, team)]) < 25
                or len(by_game[(game_id, opponent)]) < 25):
            continue
        snap = peers[0]
        scoped = [{k: m[k] for k in ("target", "line", "pick", "captured_at")} for m in markets]
        record = dict(game_id=game_id, player_id=player_id, player=player, team=team,
                      away_score=game["away_score"], home_score=game["home_score"],
                      observed_at=now.isoformat(), reason="EXPLICIT_ZERO_OFFENSIVE_SNAPS",
                      source_url=SNAP_SOURCE, source_sha256=hashlib.sha256(snap_bytes).hexdigest(),
                      identity_source=REGISTRY_SOURCE, identity_sha256=hashlib.sha256(registry_bytes).hexdigest(),
                      scoring_reference=SCORING_REFERENCE, snap_row=snap, snap_row_sha256=row_digest(snap),
                      identity_row=identity, identity_row_sha256=row_digest(identity),
                      standard_markets=scoped)
        if validate_record(record, game):
            result.append(record)
    document = {"schema": AUTO_SCHEMA, "season": 2026, "records": result}
    validate_document(document, schedule, AUTO_SCHEMA)
    return document


def run(root=ROOT):
    from reconcile_nfl_picks import read_csv, verified_boxscores
    root = Path(root)
    schedule = {g["game_id"]: g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
    if len(schedule) != 272:
        raise ValueError("Incomplete schedule for automatic DNP verification")
    target = root/AUTO_FILENAME
    previous = json.loads(target.read_text()) if target.exists() else {"schema": AUTO_SCHEMA, "season": 2026, "records": []}
    reviewed_path = root/FILENAME
    reviewed = json.loads(reviewed_path.read_text()) if reviewed_path.exists() else {"schema": SCHEMA, "season": 2026, "records": []}
    validate_document(reviewed, schedule)
    validate_document(previous, schedule, AUTO_SCHEMA)
    pending = read_csv(root/"pp_grading_pending_2026.csv")
    if not any(r.get("odds_type") == "standard" and r.get("target") in ELIGIBLE
               and r.get("grade_status") == "player_not_in_verified_boxscore" for r in pending):
        print("No eligible missing-player standard props for explicit DNP verification")
        return
    boxes, invalid = verified_boxscores(schedule, root/"boxscores")
    # Fetch both original source bytes before constructing any durable receipt.
    result = build(pending, schedule, boxes, invalid, download(REGISTRY_SOURCE),
                   download(SNAP_SOURCE), previous, reviewed["records"])
    added = len(result["records"]) - len(previous["records"])
    if added:
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
        temp.replace(target)
    print("Automatic exact-zero-offense player-game DNP receipts added:", added,
          "total:", len(result["records"]))


if __name__ == "__main__":
    run()
