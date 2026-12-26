"""Independent bounded ESPN history review, never a settlement writer."""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from export_nfl_espn_finals import (
    ROOT, REGISTRY, WEEK_SCOREBOARD, SUMMARY, canonical_team, utc,
    load, identities, build_game, validate_stored,
)

def collect(team, limit=18, root=ROOT, now=None, fetch=load, registry_text=None):
    if not isinstance(team,str) or not re.fullmatch(r"[A-Z]{2,3}",team) or not 1<=limit<=18:
        raise ValueError("Enter an NFL team abbreviation and a limit from 1 to 18.")
    root=Path(root)
    now=now or datetime.now(timezone.utc)
    schedule=json.loads((root/"schedule_2026.json").read_text())
    rows=schedule.get("games",[])
    if schedule.get("season")!=2026 or len(rows)!=272 or len({g["game_id"] for g in rows})!=272:
        raise ValueError("Incomplete or duplicate official schedule")
    club=canonical_team(team)
    scheduled={g["game_id"]:g for g in rows}
    out=root/"boxscores"/"espn_review_finals.json"
    saved=json.loads(out.read_text()) if out.exists() else {"season":2026,"games":[]}
    if saved.get("season")!=2026 or not isinstance(saved.get("games"),list):
        raise ValueError("Review archive identity invalid")
    games={g["game_id"]:g for g in saved["games"]}
    if len(games)!=len(saved["games"]):raise ValueError("Duplicate review archive")
    for gid,g in games.items():validate_stored(g,scheduled.get(gid))
    # Use the independent published settlement supplement as read-only evidence;
    # don't re-download verified final games just to fill another archive.
    existing=root/"boxscores"/"espn_verified_finals.json"
    observed=set(games)
    if existing.exists():
        prior=json.loads(existing.read_text())
        if prior.get("season")!=2026:raise ValueError("Wrong published ESPN archive season")
        for g in prior["games"]:
            validate_stored(g,scheduled.get(g["game_id"]))
            observed.add(g["game_id"])
    needed=sorted((g for g in rows if g.get("status")=="final"
        and g["game_id"] not in observed and utc(g["kickoff_utc"])<now
        and club in {canonical_team(g["home"]),canonical_team(g["away"])}),
        key=lambda g:utc(g["kickoff_utc"]),reverse=True)[:limit]
    if not needed:return {"status":"no_missing_games","review_games":len(games),"errors":[]}
    if registry_text is None:
        with urlopen(Request(REGISTRY,headers={"User-Agent":"DamesPicks-FinalVerification"}),timeout=30) as r:
            registry_text=r.read().decode()
    registry=identities(registry_text)
    errors=[]
    for week in sorted({g["week"] for g in needed}):
        try:
            board=fetch(WEEK_SCOREBOARD.format(season=2026,week=week))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            errors.append(f"week {week}: {type(exc).__name__}");continue
        for game in (g for g in needed if g["week"]==week):
            try:
                candidates=[e for e in board.get("events",[])
                    if abs((utc(e["date"])-utc(game["kickoff_utc"])).total_seconds())<=60
                    and {canonical_team((s.get("team") or {}).get("abbreviation"))
                         for s in (e.get("competitions") or [{}])[0].get("competitors",[])}
                        =={canonical_team(game["home"]),canonical_team(game["away"])}]
                if len(candidates)!=1:raise ValueError("No unique scheduled event")
                g=build_game(fetch(SUMMARY.format(event=candidates[0]["id"])),game,registry,now.isoformat())
                validate_stored(g,game)
                games[g["game_id"]]=g
            except (OSError,ValueError,KeyError,TypeError) as exc:
                errors.append(game["game_id"]+": "+type(exc).__name__)
    content=json.dumps({"season":2026,"scope":"PARTIAL_EXPLICIT_FINAL_STATS_NO_ZERO_INFERENCE",
        "games":sorted(games.values(),key=lambda g:g["game_id"])},sort_keys=True,indent=2)+"\n"
    if not out.exists() or out.read_text()!=content:
        out.parent.mkdir(parents=True,exist_ok=True)
        tmp=out.with_suffix(".tmp")
        tmp.write_text(content);tmp.replace(out)
    return {"status":"partial" if errors else "review_observed","review_games":len(games),"errors":errors}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--team",required=True);p.add_argument("--limit",type=int,default=18)
    a=p.parse_args();r=collect(a.team,a.limit);print(json.dumps(r))
    if r["errors"]:raise SystemExit(1)
