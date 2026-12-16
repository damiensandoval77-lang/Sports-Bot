"""Recheck missing NBA IDs only for histories that affect active quote verification."""
import argparse
import datetime as dt
import json
import re
from collections import defaultdict
from pathlib import Path

from iphone_bot.fetch_final_boxscores import NBA_BOX, local_date, nba_boxscore_rows, request_json, team
from iphone_bot.nba_market_projection_join import name
from iphone_bot.nba_standard_quote_archive import moment, valid_quote
from iphone_bot.verified_final_cache import row_key, verified_row


def needed(board, forecasts, now):
    active = {(q["canonical_game_id"], moment(q["event_start"]), name(q["player"]), q.get("provider_team"))
              for q in board["quotes"] if not q.get("model_attachment") and valid_quote(q, now)}
    targets = defaultdict(set)
    for r in forecasts.get("history_exclusions", []):
        label = name(r["player"])
        key = (r["game_id"], moment(r["start"]), label)
        if (*key,r["team"]) in active or (*key,None) in active:
            targets[label,r["team"]].add(str(r["player_id"]))
    return {k:next(iter(ids)) for k,ids in targets.items() if len(ids)==1}


def repair(cache, targets, fetch=request_json):
    """Never insert or delete rows. Only an exact official re-read can add an ID."""
    pending = defaultdict(list)
    for row in cache["rows"]:
        gid = row.get("source_game_id")
        key = (name(row.get("player")),row.get("team"))
        if (key in targets and row.get("source")=="NBA_CDN_FINAL" and "nba_person_id" not in row
                and verified_row(row) and re.fullmatch(r"002[0-9]{7}",str(gid))):
            pending[gid].append((row, targets[key]))
    added = 0
    for gid, items in sorted(pending.items())[:8]:
        try:
            box = fetch(NBA_BOX.format(gid))
            game = box["game"]
            if (str(game["gameId"])!=gid or game["gameStatus"]!=3
                    or {local_date(game["gameTimeUTC"])}!={row["date"] for row,_ in items}):
                raise ValueError("game identity")
            sides = {team(game[side]["teamTricode"]) for side in ("awayTeam","homeTeam")}
            fresh = nba_boxscore_rows(game,box)
        except (OSError, TypeError, AttributeError, KeyError, ValueError) as exc:
            print("NBA_REVIEW_UNAVAILABLE",gid,type(exc).__name__)
            continue
        for row,pid in items:
            if {row["team"],row["opponent"]}!=sides or not re.fullmatch(r"[1-9][0-9]{1,9}",pid):
                continue
            matches = [r for r in fresh if row_key(r)==row_key(row)]
            if len(matches)!=1 or matches[0]!={**row,"nba_person_id":pid}:
                continue
            if sum(str(r.get("nba_person_id"))==pid for r in fresh)!=1:
                continue
            row["nba_person_id"]=pid
            added+=1
            print("NBA_CONFIRMED_ID",gid,row["team"],pid)
    return added, sum(map(len,pending.values()))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    root=Path("docs")
    def read(file):
        return json.loads((root/file).read_text())
    path=root/"verified_final_player_cache.json"
    cache=read(path.name)
    if cache.get("version")!=1:
        raise ValueError("Unknown final cache")
    targets=needed(read("nba_odds_github_board.json"),read("ai_projection_fallback.json"),
                   dt.datetime.now(dt.timezone.utc))
    added,requested=repair(cache,targets)
    print("NBA_FINAL_HISTORY",added,"verified of",requested,"missing IDs")
    if requested>added:
        print("::warning::Some original finals still lack verified player identity")
    if args.apply and added:
        path.write_text(json.dumps(cache,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    main()
