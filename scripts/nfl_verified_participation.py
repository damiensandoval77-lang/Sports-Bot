"""Join actual offensive snaps to weekly stat rows through stable player IDs.

An absent player stat row is never a zero. These receipts only let the
boxscore exporter retain an existing complete stat row whose values are zero.
"""
import csv
import hashlib
import io
import math
import re
import urllib.request

YEAR = 2026
SCHEMA = "NFLVERSE_GSIS_PFR_OFFENSIVE_PARTICIPATION_V1"
REGISTRY_SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/players/players.csv"
SNAP_SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_2026.csv"


def integer(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return int(number) if math.isfinite(number) and number.is_integer() else None
    except (ValueError, TypeError):
        return None


def build_receipts(registry_bytes, snap_bytes):
    registry = list(csv.DictReader(io.StringIO(registry_bytes.decode("utf-8"))))
    snaps = list(csv.DictReader(io.StringIO(snap_bytes.decode("utf-8"))))
    if not registry or not {"gsis_id", "pfr_id"}.issubset(registry[0]):
        raise ValueError("Incomplete stable player identity registry")
    required = {"game_id", "pfr_player_id", "season", "game_type", "week", "team", "opponent", "offense_snaps"}
    if not snaps or not required.issubset(snaps[0]):
        raise ValueError("Incomplete player participation source")
    identities = {}
    for row in registry:
        gsis, pfr = row.get("gsis_id"), row.get("pfr_id")
        if gsis and pfr:
            identities.setdefault(pfr, set()).add(gsis)
    registry_hash = hashlib.sha256(registry_bytes).hexdigest()
    snap_hash = hashlib.sha256(snap_bytes).hexdigest()
    result = {}
    for row in snaps:
        if integer(row.get("season")) != YEAR or row.get("game_type") != "REG":
            continue
        pfr = row.get("pfr_player_id")
        ids = identities.get(pfr, set())
        count = integer(row.get("offense_snaps"))
        if len(ids) != 1 or count is None or count < 1:
            continue
        pid = next(iter(ids))
        proof = {"schema": SCHEMA, "season": YEAR, "week": integer(row.get("week")),
                 "game_id": row["game_id"], "player_id": pid, "pfr_player_id": pfr,
                 "team": row["team"], "opponent": row["opponent"], "offense_snaps": count,
                 "identity_source": REGISTRY_SOURCE, "identity_sha256": registry_hash,
                 "snap_source": SNAP_SOURCE, "snap_sha256": snap_hash}
        player = {"player_id": pid, "team": row["team"], "offensive_participation": proof}
        if not verified_offensive_snaps(player, row["game_id"]):
            raise ValueError("Invalid exact-game offensive participation")
        key = (row["game_id"], pid)
        if key in result:
            raise ValueError("Duplicate offensive player-game participation")
        result[key] = proof
    return result


def verified_offensive_snaps(player, game_id):
    proof = player.get("offensive_participation")
    match = re.fullmatch(r"2026_(\d{2})_([A-Z]+)_([A-Z]+)", str(game_id))
    if not isinstance(proof, dict) or not match:
        return False
    week, away, home = int(match[1]), match[2], match[3]
    team = player.get("team")
    return (1 <= week <= 18 and team in {away, home}
            and proof.get("schema") == SCHEMA and proof.get("season") == YEAR
            and proof.get("week") == week and proof.get("game_id") == game_id
            and bool(player.get("player_id")) and proof.get("player_id") == player["player_id"]
            and proof.get("team") == team and proof.get("opponent") == (home if team == away else away)
            and bool(proof.get("pfr_player_id"))
            and type(proof.get("offense_snaps")) is int and proof["offense_snaps"] > 0
            and proof.get("identity_source") == REGISTRY_SOURCE and proof.get("snap_source") == SNAP_SOURCE
            and all(re.fullmatch(r"[a-f0-9]{64}", str(proof.get(key, "")))
                    for key in ("identity_sha256", "snap_sha256")))


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "DamesPicks-NFLParticipationVerifier"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return response.read()


def fetch_receipts():
    return build_receipts(download(REGISTRY_SOURCE), download(SNAP_SOURCE))
