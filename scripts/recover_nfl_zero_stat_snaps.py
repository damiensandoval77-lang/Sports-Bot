"""Identify zero-receiving candidates without publishing settlements.

A missing player row plus a positive snap count establishes a review lead,
not an actual of zero. An independently checked complete final receiving table
is required for a new exact-scope grading receipt. Keep those receipts durable.
"""
import csv, io, json, urllib.request
from pathlib import Path

ROOT=Path("docs/nfl/data")
SOURCE="https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_2026.csv"
OUT=ROOT/"verified_zero_snap_stats_2026.json"
ELIGIBLE={"REC","REC_YDS","TGT"}

def normalize(name):
    return " ".join(str(name).casefold().replace(".","").replace("'","").split())

def build(pending, games, snap_records):
    by_game={}
    for entry in snap_records:
        if int(entry.get("season",0))!=2026 or str(entry.get("game_type",""))!="REG":continue
        if not entry.get("game_id"):continue
        by_game.setdefault(entry["game_id"],[]).append(entry)
    results=[]
    for r in pending:
        if r["target"] not in ELIGIBLE or r["grade_status"]!="player_not_in_verified_boxscore":
            continue
        gid=r["game_id"]
        g=games.get(gid)
        if not g or g.get("status")!="final" or g.get("home_score") is None or g.get("away_score") is None:
            continue
        peers=by_game.get(gid,[])
        # Refuse incomplete snap snapshots for the game; names are PFR IDs.
        if len(peers)<25 or len({p.get("pfr_player_id") for p in peers if p.get("pfr_player_id")})<25:
            continue
        match=[p for p in peers if p.get("team")==r["team"] and
               normalize(p.get("player"))==normalize(r["player"]) and
               float(p.get("offense_snaps") or 0)>0]
        if len(match)!=1 or not match[0].get("pfr_player_id"):continue
        results.append({"game_id":gid,"player_id":r["player_id"],"player":r["player"],
            "team":r["team"],"pfr_player_id":str(match[0]["pfr_player_id"]),
            "offense_snaps":int(float(match[0]["offense_snaps"])),
            "verified_zero_targets":True,
            "source_url":SOURCE})
    unique={(r["game_id"],r["player_id"]):r for r in results}
    return sorted(unique.values(),key=lambda r:(r["game_id"],r["player_id"]))

def review_queue(previous,candidates):
    """Settled players leave the pending CSV, never the reviewed evidence."""
    reviewed={(r["game_id"],r["player_id"]) for r in previous.get("zero_receiving_players",[])}
    return [r for r in candidates if (r["game_id"],r["player_id"]) not in reviewed]

def run(root=ROOT):
    from reconcile_nfl_picks import read_csv,verified_boxscores,verified_zero_snaps
    root=Path(root)
    schedule=json.loads((root/"schedule_2026.json").read_text())
    games={g["game_id"]:g for g in schedule["games"]}
    boxes,problems=verified_boxscores(games,root/"boxscores")
    req=urllib.request.Request(SOURCE,headers={"User-Agent":"SportsBot-NFLGradeVerifier"})
    with urllib.request.urlopen(req,timeout=75) as resp:
        snap_records=list(csv.DictReader(io.StringIO(resp.read().decode("utf-8"))))
    matches=build(read_csv(root/"pp_grading_pending_2026.csv"),games,snap_records)
    candidates=[r for r in matches if r["game_id"] in boxes and r["game_id"] not in problems
                and r["player_id"] not in boxes[r["game_id"]]]
    previous_path=root/OUT.name
    verified_zero_snaps(root,{})
    previous=json.loads(previous_path.read_text()) if previous_path.exists() else {}
    pending_review=review_queue(previous,candidates)
    print("NFL zero-receiving candidates requiring complete final-stat review:",len(pending_review))
    # Never overwrite reviewed data from mutable candidate evidence. Grading
    # consumes the checked-in reviewed artifact, not this candidate list.
    return pending_review

if __name__=="__main__":run()
