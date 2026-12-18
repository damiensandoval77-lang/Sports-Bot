"""Refresh 2026-27 NBA player recent form from a public versioned CSV export.

Source: xtheredshirtx/fanduel-player-data, NBA/csv. The project states these
are third-party NBA box-score extracts; not associated with FanDuel.
Missing recent dates may be supplemented by complete, exact official final
boxscore receipts. The public CSV's source version is preserved separately.
This is observational player form, not AI probabilities or wagers.
"""
import csv
import datetime as dt
import io
import os
import json
import pathlib
import re
import statistics
import time
import urllib.error
import urllib.request
from collections import defaultdict

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"docs/current_form.json"
API="https://api.github.com/repos/xtheredshirtx/fanduel-player-data/contents/NBA/csv"
RAW="https://raw.githubusercontent.com/xtheredshirtx/fanduel-player-data/main/NBA/csv/"
PATTERN=re.compile(r"^NBA_players_game_log_2026-27_as_of_(\d{4}-\d{2}-\d{2})\.csv$")
HEADERS={"User-Agent":"Sports-Bot-NBA-Research/1.0","Accept":"application/vnd.github+json"}

def fetch(url):
    """Retry transient provider/network errors; never silently substitute old logs."""
    headers=dict(HEADERS)
    # GitHub Actions shares unauthenticated API limits across hosted runners.
    # Authenticate public metadata reads server-side when a workflow token exists.
    token=os.environ.get('GITHUB_TOKEN','').strip()
    if token and url.startswith('https://api.github.com/'):
        headers['Authorization']='Bearer '+token
    request=urllib.request.Request(url,headers=headers)
    last_error=None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request,timeout=30) as response:
                return response.read()
        except (urllib.error.URLError,TimeoutError,ConnectionError) as error:
            last_error=error
            if isinstance(error,urllib.error.HTTPError) and error.code not in (429,500,502,503,504):
                raise
            if attempt<2:
                time.sleep(2**attempt)
    raise RuntimeError(f"NBA public game-log source unavailable after three attempts: {last_error}")

def number(value):
    try:
        f=float(str(value).strip())
        return f if __import__("math").isfinite(f) and f>=0 else None
    except (ValueError,TypeError):
        return None

LOG_GAMES=20

def compact(value):
    return int(value) if float(value).is_integer() else round(value,2)

LOG_FIELDS=["date","opponent","PTS","REB","AST","PRA","MIN"]

def retry_receipts(previous, cached):
    """Reuse raw observations absent from current main, never old form claims.

    collect() revalidates every receipt against the latest independent inputs.
    Current published receipts take precedence and retain their original times.
    """
    def receipts(value):
        proof=value.get("official_form_supplement") if isinstance(value,dict) else None
        rows=proof.get("receipts") if isinstance(proof,dict) else None
        return rows if isinstance(rows,list) else []
    current=receipts(previous)
    ids={r.get("canonical_game_id") for r in current
         if isinstance(r,dict) and isinstance(r.get("canonical_game_id"),str)}
    extra=[r for r in receipts(cached) if isinstance(r,dict)
           and isinstance(r.get("canonical_game_id"),str) and r["canonical_game_id"] not in ids]
    return {"official_form_supplement":{"receipts":current+extra}}

def reconcile_official_form(games, cache):
    """Correct current inputs only from unique exact official final rows.

    The original source export and immutable pretip archives are never edited.
    DNPs, ambiguous identity and unverified rows cannot supply player stats.
    """
    from iphone_bot.verified_final_cache import verified_row
    from iphone_bot.nba_market_projection_join import name
    if not isinstance(cache, dict) or cache.get("version") != 1 or not isinstance(cache.get("rows"), list):
        return []
    indexed = defaultdict(list)
    for row in cache["rows"]:
        if isinstance(row, dict) and row.get("source") == "NBA_CDN_FINAL" and row.get("nba_person_id"):
            indexed[str(row["nba_person_id"]), row.get("date")].append(row)
    corrected = {}
    for game in games:
        candidates = indexed.get((game["id"], game["date"]), [])
        if len(candidates) != 1:
            continue
        row = candidates[0]
        if (not verified_row(row) or row.get("dnp_final_verified") is True
                or row["team"] != game["team"] or row["opponent"] != game["opponent"]
                or name(row["player"]) != name(game["player"])):
            continue
        keys = ("PTS", "REB", "AST", "PRA")
        values = {k: float(row[k]) for k in keys}
        if not all(v.is_integer() for v in values.values()):
            continue
        before = {k: game[k] for k in keys}
        if before == values:
            continue
        game.update(values)
        # Do not retain incompatible third-party opportunity components.
        if game.get("OREB") is not None and game.get("DREB") is not None and game["OREB"]+game["DREB"] != game["REB"]:
            game["OREB"] = game["DREB"] = None
        if all(game.get(k) is not None for k in ("FGM","FG3M","FTM")) and 2*game["FGM"]+game["FG3M"]+game["FTM"] != game["PTS"]:
            for k in ("FGM","FGA","FG3M","FG3A","FTM","FTA"):
                game[k] = None
        corrected[game["id"],game["date"]] = {
            "player_id": game["id"], "player": game["player"], "date": game["date"],
            "team": game["team"], "opponent": game["opponent"],
            "official_game_id": row["source_game_id"], "source": "NBA_CDN_FINAL",
            "before": before, "official": values}
    return [corrected[k] for k in sorted(corrected)]


def main():
    # Support the existing direct-script and module entrypoints.
    if __package__ in (None, ""):
        import sys
        sys.path.insert(0, str(ROOT))
    listing=json.loads(fetch(API))
    versions=[]
    for item in listing:
        match=PATTERN.fullmatch(item.get("name",""))
        if match:
            versions.append((dt.date.fromisoformat(match.group(1)),item["name"]))
    if not versions:
        raise ValueError("No 2026-27 public game logs found")
    version,filename=max(versions)
    today=dt.datetime.now(dt.timezone.utc).date()
    if (today-version).days>5:
        raise ValueError(f"Source export is stale: {version} (more than 5 days)")
    print("Downloading public NBA player logs:",filename,flush=True)
    csv_bytes=fetch(RAW+filename)
    reader=csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig")))
    required={"Date","Player","ID","Team","Opp","Season","Points","Rebounds","Assists","Minutes"}
    missing=required-set(reader.fieldnames or [])
    if missing:
        raise ValueError("CSV schema changed: missing "+str(sorted(missing)))
    by_player=defaultdict(dict)
    local_games=[]
    rejected=0
    latest=None
    for row in reader:
        try:
            date=dt.date.fromisoformat(str(row["Date"]).strip()[:10])
        except ValueError:
            rejected+=1
            continue
        if date>today or date<dt.date(2026,10,20):
            rejected+=1
            continue
        player=str(row.get("Player","")).strip()
        ident=str(row.get("ID","")).strip()
        team=str(row.get("Team","")).strip().upper()
        opponent=str(row.get("Opp","")).strip().upper()
        season=str(row.get("Season","")).strip()
        if not ident or not player or not team or not opponent or team==opponent or season not in ("2026-27","2026"):
            rejected+=1
            continue
        pts=number(row.get("Points"))
        reb=number(row.get("Rebounds"))
        ast=number(row.get("Assists"))
        mins=number(row.get("Minutes"))
        if any(v is None for v in (pts,reb,ast,mins)) or mins<1:
            rejected+=1
            continue
        game={"player":player,"id":ident,"team":team,"opponent":opponent,"date":date.isoformat(),
              "PTS":pts,"REB":reb,"AST":ast,"PRA":pts+reb+ast,"MIN":mins}
        # This dataset is one player per date; reject conflicting duplicate records.
        previous=by_player[ident].get(date)
        if previous and (previous["PTS"],previous["REB"],previous["AST"])!=(pts,reb,ast):
            raise ValueError(f"Conflicting duplicate for player id {ident} on {date}")
        by_player[ident][date]=game
        # The published source already contains the full opportunity box.
        # Keep its independently observable fields locally for model recovery.
        # Never fill absent source numbers with synthetic zeros.
        game["FGM"]=number(row.get("FGM"))
        game["FGA"]=number(row.get("FGA"))
        game["FG3M"]=number(row.get("3PM"))
        game["FG3A"]=number(row.get("3PA"))
        game["FTM"]=number(row.get("FTM"))
        game["FTA"]=number(row.get("FTA"))
        game["OREB"]=number(row.get("Off Reb"))
        game["DREB"]=number(row.get("Def Reb"))
        game["TOV"]=number(row.get("Turnovers"))
        game["position"]=str(row.get("Pos","")).strip()
        local_games.append(game)
        latest=max(latest,date) if latest else date
    if not latest or (today-latest).days>5:
        raise ValueError("Latest player game is too old for current dashboard")
    try:
        cache = json.loads((ROOT/"docs/verified_final_player_cache.json").read_text())
    except (OSError, ValueError):
        cache = {}
    corrections = reconcile_official_form(local_games, cache)
    # Missing newer games require complete official dated slates, not a newer
    # timestamp on an old CSV. Preserve the CSV version and explicit receipts.
    from iphone_bot.official_form_supplement import collect as supplement
    def saved(path):
        try:return json.loads(path.read_text())
        except (OSError,ValueError):return {}
    csv_latest=latest
    csv_count=sum(len(v) for v in by_player.values())
    previous=saved(OUT)
    retry_path=os.environ.get("NBA_FORM_RETRY_RECEIPTS")
    if retry_path:
        previous=retry_receipts(previous,saved(pathlib.Path(retry_path)))
    extra,official_supplement=supplement(local_games,version,
        saved(ROOT/"docs/nba_season_schedule_2026_27.json"),
        saved(ROOT/"docs/official_nba_game_ids.json"),previous,
        dt.datetime.now(dt.timezone.utc),
        revisions=saved(ROOT/"docs/nba/verified_historical_start_revisions.json"))
    for game in extra:
        date=dt.date.fromisoformat(game["date"])
        by_player[game["id"]][date]=game
        local_games.append(game)
        latest=max(latest,date)
    players=[]
    for ident,dates in by_player.items():
        games=[dates[k] for k in sorted(dates)]
        # Keep all players with at least one recorded current-season game for
        # roster discovery. Models still separately require >=5 prior games.
        if not games:
            continue
        recent=games[-1]
        result={"player":recent["player"],"player_id":ident,"team":recent["team"],
                "latest_game":recent["date"],"games":len(games),"metrics":{},
                "log":[[g["date"],g["opponent"]]+[compact(g[k]) for k in ("PTS","REB","AST","PRA","MIN")]
                       for g in games[-LOG_GAMES:]]}
        for stat in ("PTS","REB","AST","PRA","MIN"):
            values=[g[stat] for g in games]
            result["metrics"][stat]={
                "l3":round(statistics.mean(values[-3:]),2) if len(values)>=3 else None,
                "l5":round(statistics.mean(values[-5:]),2) if len(values)>=5 else None,
                "l10":round(statistics.mean(values[-10:]),2) if len(values)>=10 else None,
                "season":round(statistics.mean(values),2)}
        players.append(result)
    players.sort(key=lambda x:x["player"])
    # Local-only input to trained model inference; not published as a player-game database.
    local_path=ROOT/"data/nba/current/current_games.json"
    local_path.parent.mkdir(parents=True,exist_ok=True)
    local_path.write_text(json.dumps(local_games))
    total=sum(len(v) for v in by_player.values())
    if len(players)<80 or total<1000:
        raise ValueError(f"Insufficient observations: {len(players)} players, {total} player-games")
    payload={"updated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_version":str(version),"latest_game_date":str(latest),
        "csv_latest_game_date":str(csv_latest),"csv_observed_player_games":csv_count,
        "csv_source_sha256":__import__("hashlib").sha256(csv_bytes).hexdigest(),
        "season":"2026-27","completed_games":None,"box_score_games":None,
        "failed_game_count":rejected,"observed_player_games":total,
        "player_count":len(players),
        "source":("Public NBA player-game CSV published by xtheredshirtx/fanduel-player-data"
                  + ("; newer complete slates supplemented by verified official NBA final boxes" if extra else "")),
        "source_url":"https://github.com/xtheredshirtx/fanduel-player-data/tree/main/NBA/csv",
        "is_ai":False,"is_prizepicks":False,
        "log_fields":LOG_FIELDS,"log_games":LOG_GAMES,
        "disclaimer":"Observed completed-game statistics only. Public third-party data may lag official NBA corrections. L5/L10 need five/ten games. Not AI projections, PrizePicks lines, or calibrated betting probabilities.",
        "official_stat_reconciliations":corrections,
        "official_form_supplement":official_supplement,
        "players":players}
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(payload,separators=(",",":"))+"\n")
    print(f"Published {len(players)} players from {total} current-season player-games; latest game {latest}; rejected {rejected}",flush=True)

if __name__=="__main__":
    main()
