"""Documented historical pretip trade exclusion for AI-only forecast accuracy.

Never infer a DNP, win/loss, or zero actual; confirm exact final game
against trusted NBA/ESPN results and source-linked transaction before kickoff.
"""
import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urlparse
from collections import defaultdict
from zoneinfo import ZoneInfo

from iphone_bot.paper_pick_pipeline import expected_opponents, strict_player_name
from iphone_bot.verified_final_cache import verified_row
from iphone_bot.verified_roster_departures import merge_departures, valid_departure, when

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/"docs/verified_pretip_trade_2026-11-08.json"
SOURCE="NBA_OFFICIAL_PRETIP_TRADE_CROSSCHECKED"
ROSTER_FIXTURE=ROOT/"docs/verified_nba_roster_departures.json"

def verified_trade_rows(final_rows,fixture):
    required={
       "status":"OFFICIALLY_CONFIRMED_PRETIP_TRADE_2026_11_08",
       "date_eastern":"2026-11-08","game_id":"0022600202",
       "game":"Miami Heat @ Sacramento Kings","player":"Nique Clifford",
       "team":"SAC","opponent":"MIA",
       "original_team_release":"https://www.nba.com/kings/news/sacramento-kings-complete-trade",
       "receiving_team_release":"https://www.nba.com/thunder/news/nique-clifford-261108",
       "official_game_url":"https://www.nba.com/game/0022600202",
       "reason":"VERIFIED_PRETIP_TRADE_NOT_AVAILABLE_FOR_ORIGINAL_TEAM",
    }
    if any(fixture.get(k)!=v for k,v in required.items()):
        raise ValueError("Trade evidence fixture not exact and source-linked")
    try:
        t=dt.datetime.fromisoformat(fixture["trade_announced_at"])
        tip=dt.datetime.fromisoformat(fixture["tipoff_at"])
        if t.tzinfo is None or tip.tzinfo is None or not t<tip or (tip-t).total_seconds()>86400:
            raise ValueError("Transaction not proven before tipoff")
    except (TypeError,KeyError,ValueError) as e:
        raise ValueError("Invalid pretip transaction chronology") from e
    trusted=[r for r in final_rows if r.get("final_confirmed") is True
             and r.get("source") in ("NBA_CDN_FINAL","ESPN_FINAL")
             and str(r.get("source_game_id"))=="0022600202"
             and r.get("date")=="2026-11-08"
             and r.get("team")=="SAC" and r.get("opponent")=="MIA"]
    if not trusted:return []
    if any(str(r.get("player","")).casefold()=="nique clifford" and
           not r.get("dnp_final_verified") for r in trusted):
        raise ValueError("Verified player performance conflicts with trade exclusion")
    return [{"player":"Nique Clifford","team":"SAC","opponent":"MIA","date":"2026-11-08",
             "source_game_id":"0022600202","source":SOURCE,"final_confirmed":True,
             "nonparticipant_final_verified":True,"reason":fixture["reason"],
             "trade_announced_at":fixture["trade_announced_at"],
             "original_team_release":fixture["original_team_release"],
             "receiving_team_release":fixture["receiving_team_release"]}]

def verified_trade_subset(final_rows,path=FIXTURE):
    if not path.exists():return []
    fixture=json.loads(path.read_text())
    original=verified_trade_rows(final_rows,fixture)
    # The same documented trade also invalidates the stale SAC assignment
    # two days later. Require his verified OKC appearance that same night.
    played = [r for r in final_rows if r.get("date")=="2026-11-10"
              and r.get("final_confirmed") is True and r.get("source")=="NBA_CDN_FINAL"
              and r.get("dnp_final_verified") is not True]
    if original and any(r.get("team")=="OKC" and r.get("opponent")=="POR"
                        and str(r.get("source_game_id"))=="0022600216"
                        and r.get("player")=="Nique Clifford" for r in played):
        kings = [r for r in played if r.get("team")=="SAC" and r.get("opponent")=="ORL"
                 and str(r.get("source_game_id"))=="0022600215"]
        if len(kings)>=3 and not any(r.get("player")=="Nique Clifford" for r in kings):
            original.append({**original[0],"date":"2026-11-10","opponent":"ORL",
                             "source_game_id":"0022600215"})
    return original


def verified_roster_departure_rows(predictions,final_rows,evidence,now=None):
    """Exclude a documented former-team forecast, never grade another team's stats.

    The official trade must precede the immutable original tip. Its separately
    recorded observation time may be later. A completed exact matchup must have
    at least five verified played identities on each team, and any played/DNP
    evidence for this player on the original team blocks the exclusion.
    """
    now=now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(evidence,dict) or evidence.get("status")!="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED":
        return []
    # merge_departures keeps the earliest observed duplicate. Detect conflicting
    # names before that merge so input ordering cannot authorize an exclusion.
    names=defaultdict(set)
    raw=evidence.get("roster_departures",[])
    for r in raw if isinstance(raw,list) else []:
        if valid_departure(r,now):
            names[(r["player_id"],when(r["effective_at"]))].add(strict_player_name(r["player"]))
    receipts=merge_departures(evidence,now=now)
    confirmed=[r for r in final_rows if isinstance(r,dict)
               and r.get("final_confirmed") is True
               and r.get("source") in ("NBA_CDN_FINAL","ESPN_FINAL")
               and r.get("source_game_id")]
    result={}
    for p in predictions:
        if not isinstance(p,dict):continue
        tip,captured=when(p.get("start")),when(p.get("captured_at"))
        if (not tip or not captured or not captured<tip<now
            or p.get("is_pregame_prediction") is not True or p.get("line") is not None):continue
        player_id=str(p.get("player_id") or "")
        name=strict_player_name(p.get("player"))
        team=p.get("team")
        opponents=expected_opponents(p.get("game"),team)
        if not player_id.isdigit() or not name or len(opponents)!=1:continue
        opponent=next(iter(opponents))
        moves=[r for r in receipts if r["player_id"]==player_id
               and when(r["effective_at"])<tip]
        if not moves:continue
        latest=max(when(r["effective_at"]) for r in moves)
        if len(names[(player_id,latest)])!=1:continue
        latest_moves=[r for r in moves if when(r["effective_at"])==latest]
        # Ambiguous destinations, returns, or a different named player never
        # authorize a historical exclusion, even though they can block a preview.
        if (len(latest_moves)!=1 or latest_moves[0]["departed_team"]!=team
            or strict_player_name(latest_moves[0]["player"])!=name):continue
        receipt=latest_moves[0]
        day=tip.astimezone(ZoneInfo("America/New_York")).date().isoformat()
        matchup=[r for r in confirmed if r.get("date")==day and
                 (r.get("team"),r.get("opponent")) in ((team,opponent),(opponent,team))]
        former_team=[r for r in matchup if r.get("team")==team]
        if any(strict_player_name(r.get("player"))==name or
               str(r.get("nba_person_id") or "")==player_id for r in former_team):continue
        games=defaultdict(list)
        for r in matchup:
            pattern=r"00\d{8}" if r["source"]=="NBA_CDN_FINAL" else r"4\d{8}"
            if verified_row(r) and re.fullmatch(pattern,str(r["source_game_id"])):
                games[(r["source"],str(r["source_game_id"]))].append(r)
        # Distinct event IDs in one provider for the same fixture are ambiguous.
        if any(len({gid for source,gid in games if source==provider})>1
               for provider in ("NBA_CDN_FINAL","ESPN_FINAL")):continue
        complete=[]
        for (source,gid),rows in games.items():
            counts={code:len({strict_player_name(r["player"]) for r in rows
                    if r["team"]==code and r.get("dnp_final_verified") is not True})
                    for code in (team,opponent)}
            if min(counts.values())>=5:complete.append((source,gid,counts))
        if not complete:continue
        source,gid,counts=sorted(complete,key=lambda x:(x[0]!="NBA_CDN_FINAL",x[1]))[0]
        key=(player_id,team,day,opponent,p["start"])
        result[key]={"player":p["player"],"player_id":player_id,"team":team,
            "opponent":opponent,"date":day,"source_game_id":gid,"source":SOURCE,
            "final_confirmed":True,"nonparticipant_final_verified":True,
            "reason":"VERIFIED_PRETIP_TRADE_NOT_AVAILABLE_FOR_ORIGINAL_TEAM",
            "verified_nonparticipation_evidence":{
                "effective_at":receipt["effective_at"],
                "observed_at":receipt["observed_at"],
                "departed_team":team,"destination_team":receipt["destination_team"],
                "sources":receipt["sources"],"original_start":p["start"],
                "final_source":source,"source_game_id":gid,
                "verified_played_identities_by_team":counts}}
    return list(result.values())


def verified_roster_departure_subset(predictions,final_rows,path=ROSTER_FIXTURE,now=None):
    if not path.exists():return []
    return verified_roster_departure_rows(predictions,final_rows,
        json.loads(path.read_text()),now=now)
