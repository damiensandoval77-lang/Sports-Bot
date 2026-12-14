"""Read-only source classification for every unresolved standard player-game.

Do not infer DNP from roster/snap absence, or change any actuals. Persist an
independent report of source identities, participation flags and missing
components so an unavailable source cannot look like a completed grading job.
"""
import csv
import hashlib
import io
import json
import re
from collections import defaultdict,Counter
from datetime import datetime,timezone
from pathlib import Path

from nfl_verified_participation import REGISTRY_SOURCE,SNAP_SOURCE,download,integer
from export_nfl_verified_inactives import article_url,parse_report,normalized_name,SLUGS
from export_nfl_espn_finals import build_game,identities,validate_stored
from fetch_nfl_live import load,canonical_team,SUMMARY
from reconcile_nfl_picks import read_csv,verified_boxscores,write_json_if_changed

ROOT=Path("docs/nfl/data")
OUT="unresolved_standard_source_audit_2026.json"
ROSTERS="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"
SCHEMA="NFL_UNRESOLVED_STANDARD_SOURCE_AUDIT_V1"

def table(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))

def slim(row,fields):
    return {k:row[k] for k in fields if k in row}

def espn_evidence(payload,espn_id,team):
    # Preserve actual explicit flags and source paths only. Do not interpret
    # arbitrary text or a missing player row as did-not-play.
    out=[]
    aid=str(espn_id or "")
    if not aid.isdigit():return out
    def walk(value,path=(),side=None):
        if isinstance(value,list):
            for index,item in enumerate(value):walk(item,(*path,str(index)),side)
        elif isinstance(value,dict):
            team_obj=value.get("team")
            if isinstance(team_obj,dict) and team_obj.get("abbreviation"):
                side=canonical_team(team_obj["abbreviation"])
            athlete=value.get("athlete")
            if isinstance(athlete,dict) and str(athlete.get("id",""))==aid and side==canonical_team(team):
                flags=slim(value,("didNotPlay","active","starter","played","inactive","status","reason","reasonCode","position"))
                if flags:out.append({"path":"/".join(path),"flags":flags})
            for key,item in value.items():
                if key in ("athlete","team","headshot","links","description","text","shortText"):continue
                if isinstance(item,(dict,list)):walk(item,(*path,key),side)
    for key in ("rosters","boxscore","inactivePlayers","inactives","gameInfo"):
        if key in payload:walk(payload[key],(key,))
    return out[:30]

def audit(root=ROOT):
    root=Path(root)
    games={g["game_id"]:g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
    if len(games)!=272:raise ValueError("Incomplete season schedule")
    pending=[r for r in read_csv(root/"pp_grading_pending_2026.csv") if r.get("odds_type")=="standard"]
    grouped=defaultdict(list)
    for r in pending:grouped[r["game_id"],r["player_id"]].append(r)
    if not grouped:
        return {"schema":SCHEMA,"season":2026,"candidate_player_games":0,"candidate_props":0,"records":[],"source_errors":[]}
    errors=[];hashes={};raw={}
    for url in (REGISTRY_SOURCE,SNAP_SOURCE,ROSTERS):
        try:
            raw[url]=download(url)
            hashes[url]=hashlib.sha256(raw[url]).hexdigest()
        except Exception as e:errors.append({"source":url,"error":type(e).__name__})
    registry=table(raw[REGISTRY_SOURCE]) if REGISTRY_SOURCE in raw else []
    snaps=table(raw[SNAP_SOURCE]) if SNAP_SOURCE in raw else []
    rosters=table(raw[ROSTERS]) if ROSTERS in raw else []
    identities_by_id=defaultdict(list)
    for row in registry:
        if row.get("gsis_id"):identities_by_id[row["gsis_id"]].append(row)
    pfr_by_game=defaultdict(list)
    for row in snaps:pfr_by_game[row.get("game_id"),row.get("pfr_player_id")].append(row)
    roster_index=defaultdict(list)
    for row in rosters:roster_index[integer(row.get("week")),row.get("gsis_id")].append(row)
    boxes,invalid=verified_boxscores(games,root/"boxscores")
    supplements=json.loads((root/"boxscores/espn_verified_finals.json").read_text()).get("games",[])
    finals={g["game_id"]:g for g in supplements}
    espn={};reports={}
    ids=identities(raw[REGISTRY_SOURCE].decode("utf-8-sig")) if REGISTRY_SOURCE in raw else {}
    weeks=sorted({games[gid]["week"] for gid,pid in grouped})
    for week in weeks:
        try:reports[week]=parse_report(download(article_url(week)),week)
        except Exception as e:errors.append({"source":article_url(week),"error":type(e).__name__})
    for gid in sorted({gid for gid,pid in grouped}):
        final=finals.get(gid)
        if not final:continue
        try:
            validate_stored(final,games[gid])
            payload=load(SUMMARY.format(event=final["espn_event_id"]))
            # Same event, exact teams/kickoff/score and completed source.
            build_game(payload,games[gid],ids,datetime.now(timezone.utc).isoformat())
            espn[gid]=payload
        except Exception as e:errors.append({"source":"ESPN_FINAL","game_id":gid,"error":type(e).__name__})
    result=[]
    for (gid,pid),markets in sorted(grouped.items()):
        row=markets[0];team=row["team"];g=games[gid];matches=identities_by_id[pid]
        identity=matches[0] if len(matches)==1 else {}
        snap_rows=pfr_by_game[gid,identity.get("pfr_id")]
        roster_rows=roster_index[g["week"],pid]
        official=reports.get(g["week"])
        official_names=[];official_fixture=False
        if official:
            official_names=sorted(n for tm,n in official["entries"] if tm==team and normalized_name(n)==normalized_name(row["player"]))
            url=f"https://www.nfl.com/games/{SLUGS[g['away']]}-at-{SLUGS[g['home']]}-2026-reg-{g['week']}"
            official_fixture=url in official["game_links"]
        flags=espn_evidence(espn[gid],identity.get("espn_id"),team) if gid in espn else []
        current=boxes.get(gid,{}).get(pid)
        status="UNRESOLVED_NO_EXPLICIT_PARTICIPATION"
        if len(matches)!=1:status="MISSING_OR_AMBIGUOUS_GSIS_IDENTITY"
        elif any(canonical_team(x.get("team"))!=canonical_team(team) for x in roster_rows) and not any(canonical_team(x.get("team"))==canonical_team(team) for x in roster_rows):status="WEEKLY_ROSTER_TEAM_CONFLICT"
        elif any(integer(x.get("offense_snaps"))==0 and canonical_team(x.get("team"))==canonical_team(team) for x in snap_rows):status="EXPLICIT_ZERO_OFFENSIVE_SNAP_ROW_REQUIRES_RULE_PROOF"
        elif official_names and official_fixture:status="OFFICIAL_INACTIVE_LIST_MATCH"
        elif current:status="PLAYER_ROW_PRESENT_REQUIRES_STAT_COMPONENT"
        elif flags:status="ESPN_FINAL_PARTICIPATION_FLAGS_REQUIRE_REVIEW"
        elif roster_rows:status="WEEKLY_ROSTER_PRESENT_NO_FINAL_PARTICIPATION_PROOF"
        result.append(dict(game_id=gid,player_id=pid,player=row["player"],team=team,status=status,
            pending_markets=[m["target"] for m in markets],identity=slim(identity,("gsis_id","espn_id","pfr_id","display_name","position")),
            registry_match_count=len(matches),
            snap_rows=[slim(x,("game_id","week","team","opponent","pfr_player_id","player","position","offense_snaps","defense_snaps","st_snaps")) for x in snap_rows],
            weekly_roster_rows=[slim(x,("season","week","team","full_name","gsis_id","status","status_description_abbr","game_type","position")) for x in roster_rows],
            official_inactive_name_matches=official_names,official_exact_fixture_link=official_fixture,
            espn_final_flags=flags,espn_event_observed=gid in espn,
            current_player_stat_components=slim(current or {},("team","player","targets","receptions","receiving_yards","excluded_recovery_targets","standard_recovery_only"))))
    return {"schema":SCHEMA,"season":2026,"candidate_player_games":len(grouped),"candidate_props":len(pending),
        "source_sha256":hashes,"source_errors":errors,"by_status":dict(sorted(Counter(x["status"] for x in result).items())),
        "records":result,"note":"Diagnostics only. A roster status or absent snap is not an official DNP or settlement."}

def main():
    report=audit()
    dest=ROOT/OUT
    write_json_if_changed(dest,report)
    # Print exact compact per-player evidence for the production/PR audit.
    print("NFL_UNRESOLVED_AUDIT",json.dumps(report,sort_keys=True),flush=True)
if __name__=="__main__":main()
