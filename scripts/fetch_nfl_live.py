"""Public, read-only ESPN NFL live player boxscore snapshot.

Writes a separate live_2026.json. Never modifies frozen picks or finalized
nflverse grades. Fail safely and retain prior non-stale snapshot on HTTP errors.
"""
import argparse
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"docs/nfl/data"
SCOREBOARD="https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={date}&limit=100"
CURRENT_SCOREBOARD="https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
WEEK_SCOREBOARD="https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={season}&seasontype=2&week={week}&limit=100"
SUMMARY="https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={event}"
STAT_KEYS={
 "passing":{"YDS":"PASS_YDS","TD":"PASS_TD","INT":"PASS_INT","C/ATT":"PASS_CMP_ATT"},
 "rushing":{"YDS":"RUSH_YDS","CAR":"RUSH_ATT","ATT":"RUSH_ATT","TD":"RUSH_TD"},
 "receiving":{"YDS":"REC_YDS","REC":"REC","TGTS":"TGT","TAR":"TGT","TD":"REC_TD"}
}
def load(url):
    req=Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; NFLScoreboard/1.0; +https://github.com/)","Accept":"application/json, text/plain, */*","Referer":"https://www.espn.com/","Origin":"https://www.espn.com"})
    try:
        with urlopen(req,timeout=15) as rsp:return json.load(rsp)
    except HTTPError as exc:
        raise RuntimeError(f"ESPN_HTTP_{exc.code}") from exc

def num(value):
    try:
        if value is None or str(value).strip() in ("","--","-"):return None
        v=float(str(value).replace(",",""))
        return v if v==v and abs(v)!=float("inf") else None
    except (ValueError,TypeError):return None

def canonical_team(value):
    value=str(value or "").upper()
    return {"WSH":"WAS","JAC":"JAX","LA":"LAR"}.get(value,value)

def instant(value):
    try:
        result=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (TypeError,ValueError):
        return None

def contest_teams(contest):
    sides=contest.get("competitors") if isinstance(contest,dict) else None
    if not isinstance(sides,list) or len(sides)!=2 or not all(isinstance(side,dict) for side in sides):return None
    if {side.get("homeAway") for side in sides}!={"away","home"}:return None
    teams={side["homeAway"]:canonical_team((side.get("team") or {}).get("abbreviation")) for side in sides}
    if not teams["away"] or not teams["home"] or teams["away"]==teams["home"]:return None
    return teams

def parse_summary(payload,away,home):
    away,home=canonical_team(away),canonical_team(home)
    players={}
    for side in (payload.get("boxscore") or {}).get("players",[]):
        team=canonical_team((side.get("team") or {}).get("abbreviation"))
        if team not in (away,home):continue
        for statgroup in side.get("statistics",[]):
            group=str(statgroup.get("name","")).lower()
            mapper=STAT_KEYS.get(group)
            if not mapper:continue
            labels=statgroup.get("labels",[])
            for entry in statgroup.get("athletes",[]):
                athlete=entry.get("athlete") or {}
                name=athlete.get("displayName") or athlete.get("fullName")
                aid=str(athlete.get("id") or "")
                if not name or not aid:continue
                key=(team,aid)
                record=players.setdefault(key,{"player":name,"team":team,"espn_id":aid,"stats":{}})
                for label,raw in zip(labels,entry.get("stats") or []):
                    target=mapper.get(str(label).upper())
                    if not target:continue
                    if target=="PASS_CMP_ATT":
                        parts=str(raw).split("/")
                        if len(parts)==2:
                            c,a=num(parts[0]),num(parts[1])
                            if c is not None:record["stats"]["PASS_CMP"]=c
                            if a is not None:record["stats"]["PASS_ATT"]=a
                    else:
                        value=num(raw)
                        if value is not None:record["stats"][target]=value
    for record in players.values():
        stats=record["stats"]
        if "RUSH_YDS" in stats and "REC_YDS" in stats:stats["RUSH_REC_YDS"]=stats["RUSH_YDS"]+stats["REC_YDS"]
        if "PASS_YDS" in stats and "RUSH_YDS" in stats:stats["PASS_RUSH_YDS"]=stats["PASS_YDS"]+stats["RUSH_YDS"]
        if "RUSH_TD" in stats and "REC_TD" in stats:stats["ANY_TD"]=stats["RUSH_TD"]+stats["REC_TD"]
    return list(players.values())

def parse_scoreboard(board,schedule):
    result={};games={};conflicts=set()
    counts={}
    for g in schedule:
        if isinstance(g,dict):counts[g.get("game_id")]=counts.get(g.get("game_id"),0)+1
    for g in schedule:
        if not isinstance(g,dict) or not g.get("game_id") or counts[g["game_id"]]!=1:continue
        start=instant(g.get("kickoff_utc"))
        if start is None:continue
        key=(canonical_team(g.get("away")),canonical_team(g.get("home")),start)
        games[key]=None if key in games else g
    for event in board.get("events",[]):
        if not isinstance(event,dict) or not str(event.get("id") or "").isdecimal():continue
        contests=event.get("competitions")
        if not isinstance(contests,list) or len(contests)!=1:continue
        contest=contests[0];teams=contest_teams(contest)
        if not teams:continue
        sides=contest["competitors"]
        away,home=teams["away"],teams["home"]
        start=instant(event.get("date"))
        if start is None or (contest.get("date") is not None and instant(contest["date"])!=start):continue
        if contest.get("id") is not None and str(contest["id"])!=str(event["id"]):continue
        game=games.get((away,home,start))
        if not game:continue
        status=((event.get("status") or {}).get("type") or {})
        state=status.get("state","pre")
        if state=="post" and status.get("completed") is not True:continue
        score=lambda side: next((num(x.get("score")) for x in sides if x.get("homeAway")==side),None)
        clock=(event.get("status") or {}).get("displayClock")
        period=(event.get("status") or {}).get("period")
        row={
            "game_id":game["game_id"],"espn_event_id":str(event.get("id","")),
            "kickoff_utc":start.isoformat(),
            "status":state if state in ("pre","in","post") else "unknown",
            "status_text":status.get("shortDetail") or status.get("description") or "Unverified",
            "period":period,"clock":clock,"away":away,"home":home,
            "away_score":score("away"),"home_score":score("home"),"players":[]
        }
        previous=result.get(game["game_id"])
        if previous is not None and previous!=row:conflicts.add(game["game_id"])
        else:result[game["game_id"]]=row
    return {key:row for key,row in result.items() if key not in conflicts}

def summary_observation(payload,game):
    """Bind live totals to their own exact event, fixture, kickoff and state."""
    header=payload.get("header") if isinstance(payload,dict) else None
    contests=header.get("competitions") if isinstance(header,dict) else None
    ident=game["espn_event_id"]
    if not isinstance(contests,list) or len(contests)!=1 or str(header.get("id"))!=ident:
        raise ValueError("WRONG_SUMMARY_EVENT")
    contest=contests[0]
    if not isinstance(contest,dict) or str(contest.get("id"))!=ident:raise ValueError("WRONG_SUMMARY_EVENT")
    if contest_teams(contest)!={"away":game["away"],"home":game["home"]}:raise ValueError("WRONG_SUMMARY_FIXTURE")
    if instant(contest.get("date"))!=instant(game.get("kickoff_utc")) or instant(contest.get("date")) is None:
        raise ValueError("WRONG_SUMMARY_START")
    status=contest.get("status") or {};kind=status.get("type") or {};state=kind.get("state")
    if state not in ("in","post"):raise ValueError("NON_LIVE_SUMMARY")
    if state=="post" and kind.get("completed") is not True:raise ValueError("UNCONFIRMED_FINAL_SUMMARY")
    if game["status"]=="post" and state!="post":raise ValueError("FINAL_STATE_REGRESSION")
    scores={side["homeAway"]:num(side.get("score")) for side in contest["competitors"]}
    if any(value is None or not 0<=value<=200 or value!=int(value) for value in scores.values()):
        raise ValueError("INVALID_SUMMARY_SCORES")
    return {"status":state,"status_text":kind.get("shortDetail") or kind.get("description") or state,
            "period":status.get("period"),"clock":status.get("displayClock"),
            "away_score":scores["away"],"home_score":scores["home"]}

def snapshot(now=None,fetch=load,data_dir=DATA):
    now=now or datetime.now(timezone.utc)
    manifest=json.loads((data_dir/"schedule_2026.json").read_text())
    games=[g for g in manifest["games"] if
           now-timedelta(hours=20)<=datetime.fromisoformat(g["kickoff_utc"].replace("Z","+00:00"))<=now+timedelta(hours=4)]
    if not games:return {"season":2026,"checked_at":now.isoformat(),"source":"espn_public_scoreboard",
                         "games":[],"status":"no_active_window"}
    # Query source gameday and current UTC day to cover ET evening games.
    # ESPN scoreboard date filters can be keyed to the US game day rather
    # than the UTC calendar day. Monday 8:15pm ET is Tuesday 01:15 UTC.
    ny=ZoneInfo("America/New_York")
    dates=set()
    for game in games:
        kickoff=datetime.fromisoformat(game["kickoff_utc"].replace("Z","+00:00"))
        dates.add(kickoff.strftime("%Y%m%d"))
        dates.add(kickoff.astimezone(ny).strftime("%Y%m%d"))
    dates.add(now.strftime("%Y%m%d"))
    dates.add(now.astimezone(ny).strftime("%Y%m%d"))
    found={}
    errors=[]
    for date in sorted(dates):
        try:
            returned=parse_scoreboard(fetch(SCOREBOARD.format(date=date)),games)
            found.update(returned)
        except Exception as exc:
            errors.append(f"scoreboard {date}: {str(exc)[:70]}")
    # ESPN's NFL date query may return zero events even while the unfiltered
    # current-week endpoint reports a real active game. Fallbacks use the same
    # strict matchup + kickoff timestamp verifier (parse_scoreboard).
    if not found:
        lookup_urls=[CURRENT_SCOREBOARD]
        for season,week in sorted({(int(g["season"]),int(g["week"])) for g in games}):
            lookup_urls.append(WEEK_SCOREBOARD.format(season=season,week=week))
        for url in lookup_urls:
            try:
                matches=parse_scoreboard(fetch(url),games)
                found.update(matches)
                if found:break
            except Exception as exc:
                errors.append(f"scoreboard fallback: {str(exc)[:70]}")
    if not found:
        errors.append(f"no_matching_scheduled_game: {len(games)} nearby scheduled games")
    for game in found.values():
        if game["status"] not in ("in","post") or not game["espn_event_id"]:continue
        try:
            data=fetch(SUMMARY.format(event=game["espn_event_id"]))
            game.update(summary_observation(data,game))
            game["players"]=parse_summary(data,game["away"],game["home"])
            game["player_stats_status"]="available" if game["players"] else "not_published"
        except Exception as exc:
            game["player_stats_status"]="source_unavailable"
            errors.append("summary "+game["game_id"]+": "+str(exc)[:70])
    return {"season":2026,"checked_at":now.isoformat(),"source":"espn_public_scoreboard",
            "status":"ok" if found and not errors else "partial_or_unavailable",
            "errors":errors,"games":list(found.values())}

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--output",type=Path,default=DATA/"live_2026.json")
    args=a.parse_args()
    result=snapshot()
    if result["status"]=="partial_or_unavailable" and not result["games"]:
        raise SystemExit("ESPN NFL live provider unavailable: "+", ".join(result["errors"])+"; refusing empty overwrite")
    args.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.output.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result,indent=2)+"\n")
    os.replace(tmp,args.output)
    print("NFL LIVE SNAPSHOT:",result["status"],len(result["games"]),
          "games",sum(len(g["players"]) for g in result["games"]),"player records")
if __name__=="__main__":main()
