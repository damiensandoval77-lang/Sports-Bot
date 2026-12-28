"""Explicit reviewer-pinned final evidence for a bounded research-only hold.
No numerical outcomes, provider voids, or Standard grades are created.
"""
import hashlib,json,re
from .feeds import DOCS,read,stamp
from .nfl_final_markets import source_volume,integer

FILE="reviewed_extended_research_exclusions_2026.json"
SCHEMA="NFL_REVIEWED_EXTENDED_RESEARCH_EXCLUSIONS_V1"
REVIEWED_SHA256="5cebee4e9738473a891d04df7b4b5f7b45f8179c366e707db686274717856609"
REASONS={"NFL_VERIFIED_INACTIVE","EXCLUDED_VERIFIED_NONPARTICIPANT","VERIFIED_NO_QUALIFYING_PLAY"}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def complete_receiving_allocation(record,scheduled,now,root):
    """An official gamebook-listed participant had no qualifying reception;
    independently require the full published team catches/yards to reconcile.
    """
    manifest=read(root/"manifest.json",{})
    if (not isinstance(manifest,dict) or manifest.get("season")!=2026
            or manifest.get("source")!="nflverse stats_player_week_2026.parquet"
            or not isinstance(manifest.get("game_ids"),list)
            or manifest["game_ids"].count(record["game_id"])!=1):
        return False
    observed=stamp(manifest.get("updated_at"))
    start=stamp(record["kickoff_utc"])
    if not observed or not start or not start<observed<=now:return False
    week=record["week"]
    doc=read(root/f"week_{week:02d}.json",{})
    if (not isinstance(doc,dict) or doc.get("season")!=2026 or doc.get("week")!=week
            or not isinstance(doc.get("games"),list)):return False
    matching=[g for g in doc["games"] if isinstance(g,dict) and g.get("game_id")==record["game_id"]]
    if len(matching)!=1:return False
    box=matching[0]
    if any(box.get(k)!=scheduled.get(k) for k in ("game_id","week","away","home","away_score","home_score")):return False
    players=box.get("players")
    if (not isinstance(players,list) or not players or any(not isinstance(p,dict)
            or not re.fullmatch(r"00-\d+",str(p.get("player_id"))) or p.get("team") not in (scheduled["away"],scheduled["home"])
            for p in players) or len({p["player_id"] for p in players})!=len(players)):
        return False
    candidate=next((p for p in players if p["player_id"]==record["player_id"]),None)
    if candidate is not None and (candidate.get("team")!=record["team"]
            or source_volume(candidate.get("receptions"))!=0
            or integer(candidate.get("receiving_yards"),low=-1000)!=0
            or source_volume(candidate.get("receiving_tds"))!=0):return False
    rows=[p for p in players if p["team"]==record["team"]]
    if not rows:return False
    catches=[source_volume(p.get("receptions")) for p in rows]
    completions=[source_volume(p.get("completions")) for p in rows]
    receiving=[integer(p.get("receiving_yards"),low=-1000) for p in rows]
    passing=[integer(p.get("passing_yards"),low=-1000) for p in rows]
    return (not any(v is None for v in catches+completions)
            and sum(catches)==sum(completions)==record["team_receptions"]
            and sum(receiving)==sum(passing)==record["team_receiving_yards"])

def reviewed_exclusions(games,now,root=None):
    root=DOCS/"nfl/data/boxscores" if root is None else root
    try:
        doc=read(root/FILE,{})
        if (not isinstance(doc,dict) or doc.get("schema")!=SCHEMA or doc.get("season")!=2026
                or digest(doc)!=REVIEWED_SHA256):return {}
    except (OSError,ValueError,TypeError):return {}
    result={}
    for r in doc["records"]:
        scheduled=games.get(r["game_id"])
        start=stamp(r["kickoff_utc"])
        if (not isinstance(scheduled,dict) or scheduled.get("status")!="final" or not start or now<=start
                or any(r[k]!=scheduled.get(k) for k in ("game_id","week","away","home","away_score","home_score","kickoff_utc"))
                or r["team"] not in (scheduled["away"],scheduled["home"])
                or r["reason"] not in REASONS
                or not re.fullmatch(r"[a-f0-9]{32}",r["record_id"]) or not re.fullmatch(r"00-\d+",r["player_id"])):
            continue
        if r["reason"]=="VERIFIED_NO_QUALIFYING_PLAY":
            if r["market"]!="Longest Reception":continue
            try:
                if not complete_receiving_allocation(r,scheduled,now,root):continue
            except (OSError,ValueError,TypeError,KeyError):continue
        elif r["market"] not in ("FG Made","Kicking Points"):
            continue
        key=("NFL",r["game_id"],start,r["team"],r["player_id"],r["market"])
        if key in result:return {}
        result[key]=r["reason"]
    return result
