"""Review-scoped DNPs from explicit final zero-offense snap rows.

Only the recorded standard yardage/count props are eligible. No absent row
is a zero, and Fantasy Score's return-touchdown exception is outside scope.
"""
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from nfl_fantasy_scoring import SCORING_REFERENCE
from nfl_verified_participation import REGISTRY_SOURCE, SNAP_SOURCE, integer

SCHEMA = "NFL_REVIEWED_ZERO_OFFENSE_STANDARD_PROPS_V1"
FILENAME = "verified_no_offensive_snap_2026.json"
ELIGIBLE = {"RUSH_ATT", "RUSH_YDS", "REC_YDS"}


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else None
    except ValueError:
        return None


def row_digest(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def scope_key(row):
    try:
        line = float(row["line"])
        if not math.isfinite(line):
            return None
        return tuple(row.get(k) for k in ("game_id", "player_id", "team", "target")) + (
            line, row.get("pick"), row.get("captured_at"))
    except (KeyError, TypeError, ValueError):
        return None


def validate_record(record, game):
    if not isinstance(game, dict) or game.get("status") != "final":
        return False
    source = record.get("snap_row", {})
    identity = record.get("identity_row", {})
    if not isinstance(source, dict) or not isinstance(identity, dict):
        return False
    kickoff = timestamp(game.get("kickoff_utc"))
    observed = timestamp(record.get("observed_at"))
    team = record.get("team")
    if (not kickoff or not observed or observed <= kickoff or observed > datetime.now(timezone.utc)
            or team not in {game.get("away"), game.get("home")}
            or game.get("away_score") is None or game.get("home_score") is None):
        return False
    opponent = game["home"] if team == game["away"] else game["away"]
    return (record.get("game_id") == game.get("game_id")
            and record.get("away_score") == game["away_score"]
            and record.get("home_score") == game["home_score"]
            and record.get("source_url") == SNAP_SOURCE
            and record.get("identity_source") == REGISTRY_SOURCE
            and record.get("scoring_reference") == SCORING_REFERENCE
            and record.get("reason") == "EXPLICIT_ZERO_OFFENSIVE_SNAPS"
            and source.get("game_id") == game["game_id"]
            and integer(source.get("season")) == 2026 and source.get("game_type") == "REG"
            and integer(source.get("week")) == game.get("week")
            and source.get("team") == team and source.get("opponent") == opponent
            and source.get("position") in {"QB", "RB", "FB", "WR", "TE"}
            and integer(source.get("offense_snaps")) == 0
            # Positive special-teams participation proves this is an actual
            # listed player row, not an inferred absence from a snap table.
            and (integer(source.get("st_snaps")) or 0) > 0
            and bool(record.get("player_id")) and identity.get("gsis_id") == record["player_id"]
            and bool(source.get("pfr_player_id")) and identity.get("pfr_id") == source["pfr_player_id"]
            and bool(record.get("player")) and identity.get("display_name") == record["player"]
            and source.get("player") == record["player"]
            and identity.get("position") == source["position"]
            and record.get("snap_row_sha256") == row_digest(source)
            and record.get("identity_row_sha256") == row_digest(identity)
            and all(re.fullmatch(r"[a-f0-9]{64}", str(record.get(k, "")))
                    for k in ("source_sha256", "identity_sha256")))


AUTO_SCHEMA = "NFL_AUTOMATIC_ZERO_OFFENSE_STANDARD_PROPS_V1"
AUTO_FILENAME = "verified_automatic_no_offensive_snap_2026.json"


def load_reviewed_dnp(root, schedule, filename=FILENAME, schema=SCHEMA):
    path = Path(root) / filename
    if not path.exists():
        return set()
    return validate_document(json.loads(path.read_text()), schedule, schema)


def validate_document(data, schedule, schema=SCHEMA):
    if data.get("schema") != schema or data.get("season") != 2026:
        raise ValueError("Unverified zero-offense DNP receipt schema")
    scopes = set()
    seen = set()
    for record in data.get("records", []):
        game = schedule.get(record.get("game_id"))
        if not validate_record(record, game):
            raise ValueError("Unverified exact-game zero-offense DNP receipt")
        pair = (record["game_id"], record["player_id"])
        if pair in seen:
            raise ValueError("Duplicate zero-offense DNP receipt")
        seen.add(pair)
        markets = record.get("standard_markets")
        if not isinstance(markets, list) or not markets:
            raise ValueError("Zero-offense DNP receipt has no reviewed standard props")
        for market in markets:
            row = {**market, **{k: record[k] for k in ("game_id", "player_id", "team")}}
            captured = timestamp(row.get("captured_at"))
            key = scope_key(row)
            if (not key or key in scopes or row.get("target") not in ELIGIBLE
                    or row.get("pick") not in {"More", "Less"}
                    or not captured or captured >= timestamp(game["kickoff_utc"])):
                raise ValueError("Invalid exact standard prop scope for zero-offense DNP")
            scopes.add(key)
    return scopes
