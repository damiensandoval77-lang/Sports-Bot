"""Conservative exact fantasy extension for independently reconciled PBP.

Require positive offensive snaps separately in the enclosing PBP receipt.
Team and all-player weekly totals come from the same nflverse stats lineage;
only an exhausted nonnegative total proves that a missing player has no extra
scoring events. Nonzero candidate extras and incomplete identities stay pending.
No assumption about the real provider's injury/Reboot settlement is made.
"""
import re
from decimal import Decimal
from nfl_fantasy_scoring import BASE_FIELDS, EXTRA_FIELDS, SCORING_REFERENCE
from nfl_verified_participation import integer

PLAYER_SOURCE="https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2026.csv"
FANTASY_EXTRA_FIELDS=tuple(EXTRA_FIELDS)
PLAYER_COLUMNS={"game_id","season","season_type","week","team","player_id"}|set(BASE_FIELDS)|set(EXTRA_FIELDS)
SCHEMA="NFLVERSE_RECONCILED_ZERO_FANTASY_EXTRAS_V1"

def nonnegative_vector(row):
    values=[integer(row.get(f)) for f in FANTASY_EXTRA_FIELDS]
    return values if all(v is not None and v>=0 for v in values) else None

def verified_zero_extra_score(proof,base,candidate):
    if not isinstance(proof,dict) or proof.get("schema")!=SCHEMA or proof.get("source_url")!=PLAYER_SOURCE or proof.get("scoring_reference")!=SCORING_REFERENCE:
        return None
    if not re.fullmatch(r"[a-f0-9]{64}",str(proof.get("source_sha256",""))) or proof.get("fields")!=list(FANTASY_EXTRA_FIELDS):
        return None
    totals,peers=proof.get("team_totals"),proof.get("all_player_vectors")
    n=len(FANTASY_EXTRA_FIELDS)
    good=lambda x:isinstance(x,list) and len(x)==n and all(type(v) is int and v>=0 for v in x)
    if not good(totals) or not isinstance(peers,dict) or len(peers)<20:
        return None
    if any(not re.fullmatch(r"00-\d+",str(pid)) or not good(v) for pid,v in peers.items()):
        return None
    if any(sum(v[i] for v in peers.values())!=totals[i] for i in range(n)):
        return None
    if any(peers.get(candidate,[0]*n)):
        return None
    if not all(type(base.get(k)) is int and (k.endswith("_yards") or base[k]>=0) for k in BASE_FIELDS):
        return None
    v={k:Decimal(base[k]) for k in BASE_FIELDS}
    return float(Decimal("0.04")*v["passing_yards"]+4*v["passing_tds"]-v["passing_interceptions"]
                 +Decimal("0.1")*v["rushing_yards"]+6*v["rushing_tds"]+v["receptions"]
                 +Decimal("0.1")*v["receiving_yards"]+6*v["receiving_tds"])

def prove_zero_extras(rows,team_row,game,team,candidate,base,source_sha256):
    totals=nonnegative_vector(team_row)
    if totals is None or not rows:return None
    peers={}
    for row in rows:
        if (row.get("game_id")!=game["game_id"] or row.get("team")!=team or
            integer(row.get("season"))!=2026 or row.get("season_type")!="REG" or integer(row.get("week"))!=game["week"]):
            return None
        values=nonnegative_vector(row)
        if values is None:return None
        pid=row.get("player_id")
        if not isinstance(pid,str) or not re.fullmatch(r"00-\d+",pid):
            # Unattributed zero components do not allocate an extra event;
            # any positive unknown identity invalidates the whole proof.
            if any(values):return None
            continue
        if pid in peers:return None
        peers[pid]=values
        if pid==candidate and any(integer(row.get(k))!=base.get(k) for k in BASE_FIELDS):
            return None
    proof={"schema":SCHEMA,"source_url":PLAYER_SOURCE,"source_sha256":source_sha256,
           "scoring_reference":SCORING_REFERENCE,"fields":list(FANTASY_EXTRA_FIELDS),
           "team_totals":totals,"all_player_vectors":peers}
    return proof if verified_zero_extra_score(proof,base,candidate) is not None else None
