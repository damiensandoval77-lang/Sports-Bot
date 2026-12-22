"""Independent public NFL frozen-pick archive and verified final grading.

Use only snapshots published before each game's scheduled kickoff. Keep
append-only pregame history, grade only verified final player game statistics,
and make unsupported markets/pending stat rows explicit rather than losses.
No connection to private GitHub credentials or live PrizePicks is required.
"""
import csv
import gzip
import hashlib
import io
import json
import math
import os
import tempfile
import subprocess
import re
from datetime import datetime,timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path("docs/nfl/data")
ARCHIVE_COMPRESS_BYTES=80*1024*1024
ARCHIVE=ROOT/"frozen_pick_history_2026.csv"
GRADES=ROOT/"pp_graded_2026.csv"
PENDING=ROOT/"pp_grading_pending_2026.csv"
HEALTH=ROOT/"grading_health_2026.json"
INACTIVES=ROOT/"verified_inactives_2026.json"
ZERO_SNAPS=ROOT/"verified_zero_snap_stats_2026.json"
FULL_SCORING=ROOT/"verified_full_scoring_2026_09_BUF_MIN.json"
SUPPLEMENTAL_SNAPS=ROOT/"verified_supplemental_snaps_2026.json"
FIELDS=["captured_at","season","week","game_id","player_id","player",
        "position","team","opponent","stat","target","line","odds_type",
        "proj","pick","model_pct"]
EVIDENCE_FIELDS=["p_more","p_less","p_push","matchup_evidence"]
FIELDS+=EVIDENCE_FIELDS
KEY=["captured_at","game_id","player_id","target","odds_type","line"]
MARKET={
 "PASS_YDS":"passing_yards","PASS_ATT":"attempts","PASS_CMP":"completions",
 "PASS_TD":"passing_tds","PASS_INT":"passing_interceptions",
 "RUSH_YDS":"rushing_yards","RUSH_ATT":"carries",
 "REC_YDS":"receiving_yards","REC":"receptions","TGT":"targets"
}
OUTPUT_FIELDS=FIELDS+["actual","result","won","grade_status"]
VOID_STATUSES={"void_verified_inactive", "void_verified_no_offensive_snap"}

def read_csv(path):
    path=Path(path)
    compressed=path.with_suffix(path.suffix+".gz")
    if path.name==ARCHIVE.name and compressed.exists():
        if path.exists():raise ValueError("Ambiguous NFL archive: both CSV and gzip exist")
        with gzip.open(compressed,"rt",newline="",encoding="utf-8") as file:
            return list(csv.DictReader(file))
    if not path.exists():return []
    with path.open(newline="",encoding="utf-8") as file:
        return list(csv.DictReader(file))

def utc(value):
    try:
        t=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (TypeError,ValueError):return None

def number(value):
    try:
        n=float(value)
        return n if math.isfinite(n) else None
    except (ValueError,TypeError):return None

def read_published_snapshot(root=ROOT):
    manifest=Path(root)/"latest_2026.json"
    if not manifest.exists():return [],"snapshot_missing"
    m=json.loads(manifest.read_text(encoding="utf-8"))
    files=m.get("files",[])
    if m.get("season")!=2026 or not files or len(files)>100:
        return [],"snapshot_manifest_invalid"
    rows=[]
    for filename in files:
        if Path(filename).name!=filename or not filename.startswith("latest_2026_") or not filename.endswith(".csv"):
            return [],"invalid_chunk_name"
        if not (Path(root)/filename).exists():return [],"snapshot_chunk_missing"
        rows.extend(read_csv(Path(root)/filename))
    if len(rows)!=m.get("rows"):
        return [],"snapshot_chunk_count_mismatch"
    if any(x.get("captured_at")!=m.get("captured_at") for x in rows):
        return [],"snapshot_timestamp_mismatch"
    return rows,None

def valid_frozen(row,schedule):
    game=schedule.get(str(row.get("game_id") or ""))
    if not game:return False
    captured=utc(row.get("captured_at"))
    kickoff=utc(game.get("kickoff_utc"))
    if not captured or not kickoff or captured>=kickoff:
        return False
    if not row.get("player_id") or not row.get("target") or not row.get("player"):
        return False
    if row.get("pick") not in ("More","Less") or number(row.get("line")) is None:
        return False
    if row.get("odds_type") not in ("standard","goblin","demon",""):
        return False
    return True

def normalize(row):
    out={field:str(row.get(field,"") if row.get(field) is not None else "") for field in FIELDS}
    if not out["odds_type"]:out["odds_type"]="standard"
    return out

def verified_goblin_listing(row,game):
    # Different provider listing IDs can describe the exact same model quote.
    # Keep the original receipt itself unchanged; compare only its economics
    # and model context. The pinned source chunks retain every provider listing.
    if row.get("odds_type")!="goblin" or not game:
        return None
    try:
        evidence=json.loads(row["matchup_evidence"])
        receipt=evidence["goblin_source_receipt"]
        body={k:v for k,v in receipt.items() if k!="sha256"}
        digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",",":"),
            ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        capture=utc(row["captured_at"])
        updated=utc(receipt["provider_updated_at"])
        observed=utc(receipt["observed_at"])
        tip=utc(receipt["provider_start_time"])
        listing=str(receipt["provider_projection_id"])
        sides=receipt["sides"]
        if (evidence.get("research_only") is not True or receipt.get("sha256")!=digest
            or receipt.get("schema")!="NFL_GOBLIN_SOURCE_RECEIPT_V1"
            or receipt.get("source")!="prizepicks_partner" or receipt.get("sport")!="NFL"
            or receipt.get("period")!="full_game" or receipt.get("scope")!=dict(single_player=True,pre_game=True,full_game=True,promo=False)
            or not re.fullmatch(r"[0-9]+",listing) or not receipt.get("provider_game_id")
            or not receipt.get("provider_player_id") or receipt.get("provider_team")!=row.get("team")
            or receipt.get("stat")!=row.get("stat") or number(receipt.get("line"))!=number(row.get("line"))
            or not isinstance(sides,list) or not sides or any(s not in ("More","Less") for s in sides)
            or not all((capture,updated,observed,tip)) or not updated<=observed<=capture<tip
            or tip!=utc(game.get("kickoff_utc"))):
            return None
        return (listing,{**evidence,"goblin_source_receipt":{k:v for k,v in body.items()
                            if k not in ("provider_projection_id","provider_updated_at")}})
    except (KeyError,TypeError,ValueError,AttributeError):
        return None


def is_equivalent_goblin_listing(prior,row,game):
    a,b=verified_goblin_listing(prior,game),verified_goblin_listing(row,game)
    return bool(a and b and a[0]!=b[0] and a[1]==b[1])


def collect_history(existing,snapshot,schedule):
    rows={}
    rejected=0
    for row in list(existing)+list(snapshot):
        if not valid_frozen(row,schedule):
            rejected+=1
            continue
        r=normalize(row)
        key=tuple(r[k] for k in KEY)
        prior=rows.get(key)
        if prior:
            # Evidence can be restored only from the exact same original
            # snapshot identity AND unchanged frozen model values.
            if any(prior[k]!=r[k] for k in FIELDS if k not in EVIDENCE_FIELDS):
                raise ValueError("NFL_FROZEN_FORECAST_CONFLICT")
            for field in EVIDENCE_FIELDS:
                if prior[field] and r[field] and prior[field]!=r[field]:
                    if field!="matchup_evidence" or not is_equivalent_goblin_listing(prior,r,schedule.get(r["game_id"])):
                        raise ValueError("NFL_FROZEN_EVIDENCE_CONFLICT")
                r[field]=prior[field] or r[field]
        rows[key]=r
    ordered=sorted(rows.values(),key=lambda r:(r["captured_at"],r["game_id"],r["player_id"],r["target"],r["odds_type"],float(r["line"])))
    return ordered,rejected

def standard_pregame_archive_coverage(history, schedule, now):
    """Count original archived Standard projections directly, not rendered tiles.

    A capture version is one unique ledger row. Contracts may recur across
    versions; the closing-grade policy is unchanged. Missing model metadata
    is counted separately and never guessed from a current model version.
    """
    fixtures = {}
    for game_id, game in schedule.items():
        kickoff = utc(game.get("kickoff_utc"))
        if kickoff is None or not -48*3600 <= (kickoff-now).total_seconds() <= 72*3600:
            continue
        fixtures[game_id] = {"kickoff_utc": kickoff.isoformat(),
                             "game_status": game.get("status"),
                             "archive_versions": 0, "latest_capture_at": None,
                             "unattributed_versions": 0, "by_model": {},
                             "standard_contracts": 0}
    keys = {gid: set() for gid in fixtures}
    for row in history:
        gid = row["game_id"]
        if gid not in fixtures or row.get("odds_type") != "standard":
            continue
        captured = utc(row.get("captured_at"))
        if not captured or captured > now or captured >= utc(fixtures[gid]["kickoff_utc"]):
            continue
        # The history input has already been reconciled and deduplicated.
        out = fixtures[gid]
        out["archive_versions"] += 1
        keys[gid].add((row["player_id"], row["team"], row["target"], number(row["line"])))
        if out["latest_capture_at"] is None or captured > utc(out["latest_capture_at"]):
            out["latest_capture_at"] = captured.isoformat()
        try:
            evidence = json.loads(row.get("matchup_evidence") or "{}")
        except (ValueError, TypeError):
            evidence = {}
        name = evidence.get("model_id") if isinstance(evidence, dict) else None
        if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name):
            out["by_model"][name] = out["by_model"].get(name, 0) + 1
        else:
            out["unattributed_versions"] += 1
    for gid, out in fixtures.items():
        out["standard_contracts"] = len(keys[gid])
    return {"scope": "DURABLE_STANDARD_PREGAME_ARCHIVE", "lookback_hours": 48,
            "lookahead_hours": 72, "games": fixtures}


def dashboard_archive_game_ids(schedule, now):
    """Keep started games plus today's completed games on the same ET slate."""
    eastern = ZoneInfo("America/New_York")
    today = now.astimezone(eastern).date()
    ids = set()
    for gid, game in schedule.items():
        kickoff = utc(game.get("kickoff_utc"))
        if kickoff and kickoff <= now and (game.get("status") != "final"
                or kickoff.astimezone(eastern).date() == today):
            ids.add(gid)
    return ids


def closing(history,final_games):
    # Keep the last pre-kickoff standard line per game/player/market.
    # Goblin/demon lines have different payouts; each distinct quoted line is
    # frozen separately and excluded from standard-only hit-rate claims.
    standard={}
    alternatives={}
    for row in sorted(history,key=lambda r:r["captured_at"]):
        if row["game_id"] not in final_games:continue
        if row["odds_type"]=="standard":
            standard[(row["game_id"],row["player_id"],row["target"])]=row
        else:
            alternatives[(row["game_id"],row["player_id"],row["target"],row["odds_type"],row["line"])]=row
    return sorted(list(standard.values())+list(alternatives.values()),
        key=lambda r:(r["game_id"],r["player_id"],r["target"],r["odds_type"],float(r["line"])))

def verified_boxscores(schedule,boxroot=ROOT/"boxscores"):
    manifest=Path(boxroot)/"manifest.json"
    if not manifest.exists():return {},set()
    m=json.loads(manifest.read_text(encoding="utf-8"))
    if m.get("season")!=2026:return {},set()
    boxes={}
    problems=set()
    for week in range(1,19):
        file=Path(boxroot)/f"week_{week:02d}.json"
        if not file.exists():continue
        data=json.loads(file.read_text(encoding="utf-8"))
        if data.get("season")!=2026 or data.get("week")!=week:
            raise ValueError(f"Invalid NFL boxscore week {week}")
        for game in data.get("games",[]):
            gid=game.get("game_id")
            scheduled=schedule.get(gid)
            if gid in boxes or not scheduled or int(scheduled["week"])!=week:
                problems.add(gid)
                continue
            if scheduled.get("status")!="final" or any(game.get(x)!=scheduled.get(x)
                 for x in ("away","home","away_score","home_score")):
                problems.add(gid)
                continue
            players=game.get("players",[])
            if not players or len({p.get("player_id") for p in players})!=len(players):
                problems.add(gid)
                continue
            if any(not p.get("player_id") or not str(p.get("player","")).strip() or
                   p.get("team") not in (scheduled["home"],scheduled["away"])
                   for p in players):
                problems.add(gid)
                continue
            boxes[gid]={p["player_id"]:p for p in players}
    supplement=Path(boxroot)/"espn_verified_finals.json"
    if supplement.exists():

        from export_nfl_espn_finals import validate_stored, explicit_offensive_activity
        from collections import Counter
        extra=json.loads(supplement.read_text())
        if extra.get("season")!=2026: raise ValueError("Wrong supplement season")
        official=set(boxes)
        counts=Counter(g.get("game_id") for g in extra.get("games",[]))
        recovered=0
        for game in extra.get("games",[]):
            gid=game.get("game_id")
            try:
                if counts[gid]!=1: raise ValueError("Duplicate final supplement")
                validate_stored(game,schedule.get(gid))
                if gid in official:
                    # The full source wins for every existing player, not just
                    # every game. An independent exact final may contain a
                    # positively participating player absent from nflverse.
                    # Never overwrite existing stats or infer absent fields.
                    for player in game["players"]:
                        pid=player["player_id"]
                        if pid not in boxes[gid] and explicit_offensive_activity(player):
                            boxes[gid][pid]={**player,"explicit_final_supplement":True}
                            recovered+=1
                else:
                    boxes[gid]={p["player_id"]:p for p in game["players"]}
            except (ValueError,KeyError,TypeError):
                if gid not in official: problems.add(gid)
                else: print("WARNING: rejected player-level supplement; full verified boxscore retained",gid)
        print("NFL explicit missing player rows recovered:",recovered)
    from verified_nfl_gamebook import supplement
    supplement(boxroot,schedule,boxes)
    # An invalid source never counts as a verified outcome.
    for gid in problems:boxes.pop(gid,None)
    return boxes,problems

def actual_for(target,player):
    if target in MARKET:
        return number(player.get(MARKET[target]))
    if target=="RUSH_REC_YDS":
        values=[number(player.get("rushing_yards")),number(player.get("receiving_yards"))]
        return sum(values) if None not in values else None
    if target=="PASS_RUSH_YDS":
        values=[number(player.get("passing_yards")),number(player.get("rushing_yards"))]
        return sum(values) if None not in values else None
    if target=="ANY_TD":
        values=[number(player.get("rushing_tds")),number(player.get("receiving_tds"))]
        return sum(values) if None not in values else None
    # This feed does NOT include every two-point conversion and fumble
    # component necessary for an exact Fantasy Score. Refuse to guess.
    return None

def verified_inactives(root=ROOT):
    """Only explicit, source-attributed inactive rows may void a frozen prop.

    Missing from a box score is NOT proof that a player did not play.
    """
    path=Path(root)/INACTIVES.name
    if not path.exists():return set()
    data=json.loads(path.read_text(encoding="utf-8"))
    if data.get("season")!=2026:raise ValueError("Wrong verified inactive season")
    schedule_path=Path(root)/"schedule_2026.json"
    games={g["game_id"]:g for g in json.loads(schedule_path.read_text()).get("games",[])} if schedule_path.exists() else {}
    result=set()
    for r in data.get("inactives",[]):
        if not all(str(r.get(key) or "").strip() for key in ("game_id","player_id","player","source_url","published_at")):
            raise ValueError("Unattributed NFL inactive; refusing void")
        if r.get("evidence") is not None:
            from export_nfl_verified_inactives import validate_record
            if not validate_record(r,games.get(r["game_id"])):
                raise ValueError("Invalid exact-game NFL inactive evidence")
        pair=(r["game_id"],r["player_id"])
        if pair in result:raise ValueError("Duplicate verified inactive")
        result.add(pair)
    return result

def zero_receiving_key(r):
    return (r["game_id"],r["player_id"],r["team"],r["target"],number(r["line"]),r["pick"])

def verified_zero_snaps(root=ROOT,scoped=None):
    path=Path(root)/ZERO_SNAPS.name
    if not path.exists():return set()
    data=json.loads(path.read_text(encoding="utf-8"))
    if data.get("season")!=2026:raise ValueError("Wrong zero-snap season")
    seen=set()
    reviewed_players=set()
    for r in data.get("zero_receiving_players",[]):
        if not all(str(r.get(k) or "").strip() for k in
                   ("game_id","player_id","player","team","pfr_player_id","source_url")):
            raise ValueError("Unverified zero receiving evidence")
        if r.get("verified_zero_targets") is not True or int(r.get("offense_snaps") or 0)<1:
            raise ValueError("Zero receiving evidence without offense participation")
        key=(r["game_id"],r["player_id"])
        if key in reviewed_players:raise ValueError("Duplicate zero receiving evidence")
        reviewed_players.add(key)
        receipt=r.get("complete_receiving_receipt")
        if receipt is None:
            if key not in {("2026_09_BUF_MIN","00-0040154"),("2026_09_BUF_MIN","00-0040509")}:
                raise ValueError("New zero receiving evidence requires a complete final-stat receipt")
            seen.add(key)
            continue
        if (not isinstance(receipt,dict) or not str(receipt.get("official_final_url","")).startswith("https://static.clubs.nfl.com/")
                or receipt.get("unlisted_player_zero_targets_receptions_yards") is not True
                or not isinstance(receipt.get("standard_markets"),list) or not receipt["standard_markets"]
                or not all(type(receipt.get(f)) is int and receipt[f]>=0 for f in
                           ("home_score","away_score","team_targets","team_receptions","team_receiving_yards"))):
            raise ValueError("Incomplete official final zero receiving evidence")
        marks=set()
        for m in receipt["standard_markets"]:
            if (not isinstance(m,dict) or m.get("target") not in ("REC","REC_YDS","TGT")
                    or number(m.get("line")) is None or m.get("pick") not in ("More","Less")):
                raise ValueError("Invalid exact standard zero receiving market")
            mark=zero_receiving_key({**r,**{f:m[f] for f in ("target","line","pick")}})
            if mark in marks:raise ValueError("Duplicate exact standard zero receiving market")
            marks.add(mark)
            if scoped is not None:scoped[mark]=receipt
    # Receiving-yard-only evidence is deliberately distinct from zero targets.
    # The official gamebook's complete receiving totals and participation are
    # reviewed for this exact Standard contract; no other market is inferred.
    for r in data.get("zero_receiving_yards_only_players",[]):
        digest=hashlib.sha256(json.dumps(r,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        if digest!="d3ddec3e0060e32d6737a6b11f4251da52d60e833b39df920660d8bba1cc819d":
            raise ValueError("Unreviewed receiving-yards-only evidence")
        if (r.get("scope")!="EXACT_STANDARD_RECEIVING_YARDS_ONLY" or r.get("target")!="REC_YDS"
                or r.get("verified_zero_receiving_yards") is not True or r.get("offense_snaps",0)<1):
            raise ValueError("Invalid receiving-yards-only evidence")
        key=(r["game_id"],r["player_id"])
        if key in reviewed_players:raise ValueError("Duplicate zero receiving evidence")
        reviewed_players.add(key)
        if scoped is not None:
            mark=zero_receiving_key(r)
            if mark in scoped:raise ValueError("Duplicate exact standard zero receiving market")
            scoped[mark]=r
    supplemental=Path(root)/SUPPLEMENTAL_SNAPS.name
    if supplemental.exists():
        extra=json.loads(supplemental.read_text(encoding="utf-8"))
        if extra.get("season")!=2026:raise ValueError("Wrong supplemental snap season")
        allowed={("2026_09_BUF_MIN","00-0040215","Gavin Bartholomew","MIN","BUF",6)}
        for r in extra.get("records",[]):
            identity=(r.get("game_id"),r.get("player_id"),r.get("player"),
                      r.get("team"),r.get("opponent"),r.get("offense_snaps"))
            if identity not in allowed or not str(r.get("source_url","")).startswith(
                    "https://nfl-depth-charts.com/games/"):
                raise ValueError("Unverified supplemental participation evidence")
            key=(r["game_id"],r["player_id"])
            if key in seen or key in reviewed_players:raise ValueError("Duplicate supplemental snap record")
            seen.add(key)
    return seen

def verified_full_game_scoring(root=ROOT):
    """Only a source-attributed complete game scoring record is accepted.

    Conflicting boxscore TDs/team scores or mismatched fumble attributions
    stop grading instead of making up a zero.
    """
    path=Path(root)/FULL_SCORING.name
    if not path.exists():return {}
    data=json.loads(path.read_text(encoding="utf-8"))
    if (data.get("season")!=2026 or data.get("week")!=9 or
        data.get("game_id")!="2026_09_BUF_MIN" or
        data.get("away")!="BUF" or data.get("home")!="MIN" or
        (data.get("away_score"),data.get("home_score"))!=(23,6) or
        data.get("verified_final") is not True):
        raise ValueError("Unverified full NFL game scoring evidence")
    if len(data.get("source_urls",[]))<2 or not data.get("prizepicks_scoring_reference"):
        raise ValueError("Full NFL scoring source references missing")
    scoring=data["verified_game_scoring"]
    tds=scoring.get("touchdowns",[])
    if {(r.get("player_id"),r.get("type")) for r in tds}!={
        ("00-0040363","receiving"),("00-0037248","rushing")}:
        raise ValueError("Unexpected verified NFL touchdown ledger")
    for k in ("two_point_conversions","return_touchdowns","offensive_fumble_recovery_touchdowns"):
        if scoring.get(k)!=[]:raise ValueError("Unresolved extra NFL scoring event")
    fumbles=data["verified_fumbles_lost"]
    if (fumbles.get("BUF",{}).get("team_lost")!=0 or
        fumbles.get("BUF",{}).get("player_lost")!=[] or
        fumbles.get("MIN",{}).get("team_lost")!=1 or
        fumbles.get("MIN",{}).get("player_lost")!=[
         {"player_id":"00-0032950","player":"Carson Wentz","lost":1}]):
        raise ValueError("Unverified team fumble attribution")
    return {data["game_id"]:data}

def exact_fantasy_score(player,game_scoring,game_id=None):
    """PrizePicks offensive full-PPR, only when all components are proven."""
    from verified_nfl_gamebook import verified_fantasy
    reviewed=verified_fantasy(player)
    if reviewed is not None:
        return number(reviewed)
    if not game_scoring or player.get("team") not in ("BUF","MIN"):
        from nfl_fantasy_scoring import exact_score
        return exact_score(player,game_id)
    game_id=str(player.get("player_id") or "")
    # Confirm the boxscore matches the only two final-game touchdown scorers.
    tds=game_scoring["verified_game_scoring"]["touchdowns"]
    rush=sum(r["player_id"]==game_id and r["type"]=="rushing" for r in tds)
    rec=sum(r["player_id"]==game_id and r["type"]=="receiving" for r in tds)
    if (number(player.get("rushing_tds"))!=rush or
        number(player.get("receiving_tds"))!=rec):
        return None
    fields=("passing_yards","passing_tds","passing_interceptions",
            "rushing_yards","rushing_tds","receptions",
            "receiving_yards","receiving_tds")
    values={k:number(player.get(k)) for k in fields}
    if any(v is None for v in values.values()):return None
    # Source attributes the game's only lost fumble to Carson Wentz, who is
    # not an eligible fantasy pick in this frozen game; all others lost zero.
    lost=1 if game_id=="00-0032950" else 0
    return (0.04*values["passing_yards"]+4*values["passing_tds"]
            -values["passing_interceptions"]+0.1*values["rushing_yards"]
            +6*values["rushing_tds"]+values["receptions"]
            +0.1*values["receiving_yards"]+6*values["receiving_tds"]-lost)

def verified_zero_anytime_td(row,scoring,zero_snaps):
    """Zero TD requires complete game scoring AND independently verified snap."""
    key=(row["game_id"],row["player_id"])
    game=scoring.get(row["game_id"])
    if not game or key not in zero_snaps:return None
    all_td_ids={x["player_id"] for x in game["verified_game_scoring"]["touchdowns"]}
    return 0.0 if row["player_id"] not in all_td_ids else None

def verified_scoped_receiving_zero(row,schedule,boxes,scoped):
    if row.get("odds_type")!="standard":return False
    receipt=scoped.get(zero_receiving_key(row))
    if not receipt:return False
    game=schedule.get(row["game_id"],{})
    if (game.get("away_score"),game.get("home_score"))!=(receipt["away_score"],receipt["home_score"]):
        return False
    peers=[p for p in boxes.get(row["game_id"],{}).values() if p.get("team")==row["team"]]
    if receipt.get("scope")=="EXACT_STANDARD_RECEIVING_YARDS_ONLY":
        # Bind the observed zero to the original capture and verified fixture.
        if (game.get("status")!="final" or game.get("kickoff_utc")!=receipt["kickoff_utc"]
                or any(row.get(k)!=receipt[k] for k in ("captured_at","player","position","opponent"))
                or utc(row["captured_at"]) is None or utc(row["captured_at"])>=utc(game["kickoff_utc"])):
            return False
        fields=(("receptions","team_receptions"),("receiving_yards","team_receiving_yards"))
        return bool(peers) and all(
            all(number(p.get(field)) is not None for p in peers)
            and sum(number(p[field]) for p in peers)==receipt[total] for field,total in fields)
    # A positive offensive snap cannot make a missing player into a zero when
    # any receiving observations are missing. Reconcile all three team totals
    # to the independently reviewed final receiving table.
    if not peers:return False
    for field,total in (("targets","team_targets"),("receptions","team_receptions"),("receiving_yards","team_receiving_yards")):
        values=[number(p.get(field)) for p in peers]
        if any(x is None for x in values) or sum(values)!=receipt[total]:return False
    return True

CONFLICT = "quarantined_team_conflict"


def conflict_scopes(root,schedule):
    """Reject only reviewed exact frozen identities. Never transfer a line or award a void."""
    from nfl_reviewed_dnp import scope_key
    path=Path(root)/"reviewed_team_conflicts_2026.json"
    if not path.exists():return {}
    data=json.loads(path.read_text())
    if (data.get("sha256")!="7ae7febea23bf535ca9a01f7d26eff4f283940934826c30e13af314ac6cd6b25"
        or data.get("source")!="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"):
        raise ValueError("Unreviewed weekly roster")
    scopes={}
    for r in data["records"]:
        game=schedule.get(r["game_id"])
        if not game:continue
        if (r["week"]!=game["week"] or r["team"] not in (game["home"],game["away"])
            or not r["weekly_team"] or r["weekly_team"]==r["team"]):
            raise ValueError("Roster conflict fixture mismatch")
        for m in r["markets"]:
            k=scope_key({**r,**m})
            if not k or k in scopes:raise ValueError("Invalid reviewed scope")
            scopes[k]=(r["player"],r["weekly_team"])
    return scopes


def confirmed_misassignments(pending, scopes, schedule, boxes, invalid):
    """Close only identity investigations. Never move a pick or import another game's stats."""
    from nfl_reviewed_dnp import scope_key
    confirmed=[]
    seen=set()
    for row in pending:
        key=scope_key(row)
        proof=scopes.get(key)
        if row.get("grade_status")!=CONFLICT or row.get("odds_type")!="standard" or not proof:
            continue
        gid,pid,team,target,line,pick,at=key
        game=schedule.get(gid,{})
        player,actual_team=proof
        if key in seen or any(row.get(k) for k in ("actual","result","won")):
            raise ValueError("Duplicate or settled identity conflict")
        seen.add(key)
        if (gid not in boxes or gid in invalid or pid in boxes[gid] or player!=row.get("player")
                or game.get("status")!="final" or str(game.get("week"))!=str(row.get("week"))
                or {team,row.get("opponent")}!={game.get("home"),game.get("away")}
                or actual_team in (team,row.get("opponent")) or not utc(at) or not utc(game.get("kickoff_utc"))
                or utc(at)>=utc(game["kickoff_utc"])):
            continue
        appearances=[(other,players[pid]) for other,players in boxes.items() if pid in players
                     and schedule.get(other,{}).get("week")==game["week"]]
        if len(appearances)!=1:
            continue
        other,box=appearances[0]
        alt=schedule[other]
        if (other==gid or other in invalid or alt.get("status")!="final"
                or None in (alt.get("home_score"),alt.get("away_score"))
                or box.get("player_id")!=pid or box.get("player")!=player or box.get("team")!=actual_team
                or actual_team not in (alt.get("home"),alt.get("away"))):
            continue
        confirmed.append(dict(game_id=gid,player_id=pid,player=player,team=team,week=game["week"],
            target=target,line=line,pick=pick,captured_at=at,weekly_team=actual_team,verified_game_id=other,
            decision="EXCLUDE_INVALID_FIXTURE"))
    return confirmed


def grade_finals(history,schedule,boxes,box_problems,inactives=None,zero_snaps=None,full_scoring=None,scoped_zero_snaps=None,no_offense_dnp=None,pbp_actuals=None,conflicts=None):
    from nfl_reviewed_dnp import scope_key
    finals={g for g,s in schedule.items() if s.get("status")=="final" and
            s.get("home_score") is not None and s.get("away_score") is not None}
    expected=closing(history,finals)
    grades=[]
    pending=[]
    inactives=inactives or set()
    zero_snaps=zero_snaps or set()
    full_scoring=full_scoring or {}
    scoped_zero_snaps=scoped_zero_snaps or {}
    no_offense_dnp=no_offense_dnp or set()
    pbp_actuals=pbp_actuals or {}
    for r in expected:
        out=dict(r)
        gid=r["game_id"]
        conflict=(conflicts or {}).get(scope_key(r)) if r["odds_type"]=="standard" else None
        if conflict:
            if conflict[0]!=r["player"]:raise ValueError("Conflict identity changed")
            out.update(actual="",result="",won="",grade_status=CONFLICT)
            pending.append(out)
            continue
        p=boxes.get(gid,{}).get(r["player_id"])
        if p and p.get("standard_recovery_only") and (r.get("odds_type")!="standard" or
                r.get("target") in p.get("excluded_recovery_targets",[])):
            p=p.get("prior_verified_boxscore")
        reason=None
        if (gid,r["player_id"]) in inactives and gid in boxes and gid not in box_problems:
            # Exact player ID and game must match the published inactive report;
            # void is not counted in hit rate, even for More/Less lines.
            if p:raise ValueError("Verified inactive has offensive boxscore stats: "+gid)
            out.update(actual="",result="Void",won="",grade_status="void_verified_inactive")
            grades.append(out)
            continue
        if (r.get("odds_type")=="standard" and scope_key(r) in no_offense_dnp
                and gid in boxes and gid not in box_problems):
            if p:raise ValueError("Verified zero-offense DNP conflicts with offensive boxscore: "+gid)
            out.update(actual="",result="Void",won="",grade_status="void_verified_no_offensive_snap")
            grades.append(out)
            continue
        known_zero=(gid,r["player_id"]) in zero_snaps and r["target"] in ("REC","REC_YDS","TGT")
        reviewed_yards=scoped_zero_snaps.get(zero_receiving_key(r),{}) if r.get("odds_type")=="standard" else {}
        if (p and reviewed_yards.get("scope")=="EXACT_STANDARD_RECEIVING_YARDS_ONLY"
                and r.get("captured_at")==reviewed_yards.get("captured_at")
                and number(p.get("receiving_yards")) not in (None,0)):
            raise ValueError("Verified receiving-yards-only receipt conflicts with later final stat: "+gid)
        scoped_zero=p is None and verified_scoped_receiving_zero(r,schedule,boxes,scoped_zero_snaps)
        if (known_zero or scoped_zero) and gid in boxes and gid not in box_problems:
            # A later complete source row may corroborate a reviewed zero.
            # Preserve that result, but stop on a nonzero or missing component.
            if p and any(number(p.get(field)) != 0 for field in
                         ("targets", "receptions", "receiving_yards")):
                raise ValueError("Zero-receiving evidence conflicts with boxscore: "+gid)
            actual=0.0
            line=number(r["line"])
            side="More" if actual>line else "Less" if actual<line else "Push"
            out.update(actual="0",result=side,
                       won="" if side=="Push" else "1" if side==r["pick"] else "0",
                       grade_status="graded")
            grades.append(out)
            continue
        if gid in box_problems:reason="boxscore_unverified"
        elif gid not in boxes:reason="boxscore_not_yet_published"
        elif not p:
            scoped_pbp=pbp_actuals.get(scope_key(r)) if r.get("odds_type")=="standard" else None
            if scoped_pbp is not None:
                actual=scoped_pbp
            elif r["target"]=="ANY_TD":
                actual=verified_zero_anytime_td(r,full_scoring,zero_snaps)
                if actual is None:reason="player_not_in_verified_boxscore"
            else:reason="player_not_in_verified_boxscore"
        elif r["target"]=="FPTS":
            actual=exact_fantasy_score(p,full_scoring.get(gid),gid)
            if actual is None:reason="unsupported_exact_fantasy_scoring"
        elif r["target"] not in MARKET and r["target"] not in ("RUSH_REC_YDS","PASS_RUSH_YDS","ANY_TD"):
            reason="unsupported_market"
        else:
            actual=actual_for(r["target"],p)
            if actual is None:reason="missing_required_player_stat"
        # A partial but verified player row can lack an exact component.
        # Only a separately reconciled, frozen-scope recovery may fill it.
        if reason in ("missing_required_player_stat","unsupported_exact_fantasy_scoring") and r.get("odds_type")=="standard":
            supplemental=pbp_actuals.get(scope_key(r))
            if supplemental is not None:
                actual=supplemental
                reason=None
        if reason:
            out.update(actual="",result="",won="",grade_status=reason)
            pending.append(out)
            continue
        frozen_pbp=pbp_actuals.get(scope_key(r)) if r.get("odds_type")=="standard" else None
        if frozen_pbp is not None and frozen_pbp!=actual:
            raise ValueError("Published PBP recovery conflicts with later final player stat: "+gid)
        line=number(r["line"])
        side="More" if actual>line else "Less" if actual<line else "Push"
        win="" if side=="Push" else "1" if side==r["pick"] else "0"
        out.update(actual=str(int(actual) if actual.is_integer() else actual),
                   result=side,won=win,grade_status="graded")
        grades.append(out)
    return grades,pending,len(expected)

def write_csv_if_changed(path,rows,fields):
    file=Path(path)
    buf=io.StringIO(newline="")
    w=csv.DictWriter(buf,fieldnames=fields,extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    content=buf.getvalue()
    # Keep the append-only history losslessly while avoiding GitHub's 100 MiB
    # blob limit. Once migrated, remain compressed even if input size changes.
    compressed=file.with_suffix(file.suffix+".gz")
    if file.name==ARCHIVE.name and (compressed.exists() or len(content.encode("utf-8")) >= ARCHIVE_COMPRESS_BYTES):
        payload=gzip.compress(content.encode("utf-8"),mtime=0)
        if len(payload)>=90*1024*1024:
            raise ValueError("Compressed NFL archive requires partitioning before publication")
        if gzip.decompress(payload).decode("utf-8")!=content:
            raise ValueError("NFL archive compression verification failed")
        if compressed.exists() and compressed.read_bytes()==payload and not file.exists():return False
        file.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile("wb",dir=str(file.parent),delete=False) as tmp:
            tmp.write(payload)
            name=tmp.name
        os.replace(name,compressed)
        # Verify the durable equivalent before removing the legacy working copy.
        if gzip.decompress(compressed.read_bytes()).decode("utf-8")!=content:
            raise ValueError("Persisted NFL archive failed lossless verification")
        file.unlink(missing_ok=True)
        return True
    if file.exists() and file.read_text(encoding="utf-8")==content:return False
    file.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",dir=str(file.parent),delete=False,encoding="utf-8",newline="") as tmp:
        tmp.write(content)
        name=tmp.name
    os.replace(name,file)
    return True

def write_json_if_changed(path,object):
    content=json.dumps(object,sort_keys=True,indent=2)+"\n"
    file=Path(path)
    if file.exists() and file.read_text(encoding="utf-8")==content:return False
    file.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",dir=str(file.parent),delete=False,encoding="utf-8") as tmp:
        tmp.write(content)
        name=tmp.name
    os.replace(name,file)
    return True

def historic_snapshot(ref):
    if not re.fullmatch(r"[0-9a-f]{40}",ref):
        raise ValueError("NFL recovery requires exact immutable commit")
    def read(name):
        return subprocess.check_output(["git","show",f"{ref}:docs/nfl/data/{name}"])
    manifest=json.loads(read("latest_2026.json"))
    with tempfile.TemporaryDirectory(prefix="nfl-original-recovery-") as folder:
        path=Path(folder)
        (path/"latest_2026.json").write_text(json.dumps(manifest))
        for name in manifest.get("files",[]):
            if not isinstance(name,str) or not re.fullmatch(r"latest_2026_[0-9]{2}\.csv",name):
                raise ValueError("Invalid historical snapshot filename")
            (path/name).write_bytes(read(name))
        rows,issue=read_published_snapshot(path)
        if issue:raise ValueError(issue)
    return rows,manifest

def pending_counts(pending):
    standard=[p for p in pending if p.get("odds_type")=="standard"]
    return {"standard_pending_picks":len(standard),
            "alternative_tier_pending_excluded":sum(p.get("odds_type") in ("demon","goblin") for p in pending),
            "standard_pending_reasons":{reason:sum(p["grade_status"]==reason for p in standard)
                for reason in sorted({p["grade_status"] for p in standard})}}

def run(root=ROOT,recovery_ref=None):
    schedule_data=json.loads((Path(root)/"schedule_2026.json").read_text(encoding="utf-8"))
    if schedule_data.get("game_count")!=272:
        raise ValueError("Incomplete season schedule; refusing grade update")
    schedule={g["game_id"]:g for g in schedule_data["games"]}
    if len(schedule)!=272:raise ValueError("Duplicated scheduled games")
    snapshot,source_issue=read_published_snapshot(root)
    archive_path=Path(root)/ARCHIVE.name
    prior_history=read_csv(archive_path)
    prior_health_path=Path(root)/HEALTH.name
    prior_health=json.loads(prior_health_path.read_text(encoding="utf-8")) if prior_health_path.exists() else {}
    recovery_receipt=None
    receipt_path=Path(root)/"original_evidence_recovery_2026.json"
    if recovery_ref and (not receipt_path.exists() or
          json.loads(receipt_path.read_text()).get("source_commit")!=recovery_ref):
        original,original_manifest=historic_snapshot(recovery_ref)
        prior_history,_=collect_history(prior_history,original,schedule)
        recovery_receipt={"source_commit":recovery_ref,
            "captured_at":original_manifest["captured_at"],
            "source_rows":len(original),
            "source_rows_with_exact_evidence":sum(bool(r.get("matchup_evidence")) for r in original),
            "method":"IDENTICAL_FROZEN_SOURCE_BYTES_NO_RETROACTIVE_MODEL"}
    history,rejected=collect_history(prior_history,snapshot,schedule)
    # An API outage, corrupted archive or invalid snapshot may not silently
    # reduce the number of durable valid frozen pregame observations.
    prior_reported=prior_health.get("archived_pregame_lines",0)
    if not isinstance(prior_reported,int) or prior_reported<0:
        raise ValueError("Invalid previous NFL grading coverage")
    if len(history)<max(len(prior_history),prior_reported):
        raise ValueError(
            "NFL_FROZEN_ARCHIVE_REGRESSION: prior history or published "
            "coverage exceeds recoverable source records; no grades overwritten")
    boxscores,invalid=verified_boxscores(schedule,Path(root)/"boxscores")
    final_ids={gid for gid,game in schedule.items()
               if game.get("status")=="final" and game.get("home_score") is not None
               and game.get("away_score") is not None}
    frozen_final_ids={r["game_id"] for r in history if r["game_id"] in final_ids}
    expected_independent=len(closing(history,final_ids))
    reviewed_zeros={}
    legacy_zeros=verified_zero_snaps(root,reviewed_zeros)
    from nfl_reviewed_dnp import load_reviewed_dnp, AUTO_FILENAME, AUTO_SCHEMA
    reviewed_dnps=load_reviewed_dnp(root,schedule) | load_reviewed_dnp(root,schedule,AUTO_FILENAME,AUTO_SCHEMA)
    from recover_nfl_final_lineup_dnps import load as load_lineup_dnps
    reviewed_dnps |= load_lineup_dnps(root,schedule)
    from recover_nfl_pbp_actuals import load as load_pbp_actuals
    pbp_actuals=load_pbp_actuals(root,schedule)
    scopes=conflict_scopes(root,schedule)
    graded,pending,expected=grade_finals(history,schedule,boxscores,invalid,verified_inactives(root),legacy_zeros,verified_full_game_scoring(root),reviewed_zeros,reviewed_dnps,pbp_actuals,scopes)
    if expected!=expected_independent or expected!=len(graded)+len(pending):
        raise ValueError("NFL_FINAL_GRADE_COVERAGE_MISMATCH: no records written")
    # Only original frozen standard quotes enter official model hit rates.
    # Goblin/demon lines remain gradeable historical research, never votes
    # in the main hit-rate denominator or independent-pick count.
    standard=[g for g in graded if g["odds_type"]=="standard" and g["won"] in ("0","1")]
    official_standard=[g for g in graded if g["odds_type"]=="standard"
                       and g["grade_status"]=="graded"]
    alternative_graded=[g for g in graded if g["odds_type"] in ("goblin","demon")
                        and g["grade_status"]=="graded"]
    genuine_grades=sum(g["grade_status"]=="graded" for g in graded)
    voids=sum(g["grade_status"] in VOID_STATUSES for g in graded)
    from collections import Counter
    std_pending=[p for p in pending if p["odds_type"]=="standard"]
    std_void=sum(r["odds_type"]=="standard" and r["grade_status"] in VOID_STATUSES for r in graded)
    now=datetime.now(timezone.utc)
    quarantined=[p for p in std_pending if p["grade_status"]==CONFLICT]
    retryable=[p for p in std_pending if p["grade_status"]!=CONFLICT]
    overdue=[p for p in retryable if (tip:=utc(schedule[p["game_id"]].get("kickoff_utc"))) and
             (now-tip).total_seconds()>=12*3600]
    exclusions=confirmed_misassignments(quarantined,scopes,schedule,boxscores,invalid)
    metrics={"standard_invalid_fixture_records":exclusions,
             "standard_invalid_fixtures":len(exclusions),
             "standard_unresolved_excluding_invalid":len(std_pending)-len(exclusions),
             "season":2026,"archived_pregame_lines":len(history),
             "standard_pregame_archive_coverage":standard_pregame_archive_coverage(history,schedule,now),
             "standard_expected_final_picks":len(official_standard)+std_void+len(std_pending),
             "standard_void_picks":std_void,
             "standard_final_pick_game_ids":sorted({r["game_id"] for r in graded+pending if r["odds_type"]=="standard"}),
             "standard_overdue_pending_picks":len(overdue),
             "standard_overdue_by_game":dict(sorted(Counter(p["game_id"] for p in overdue).items())),
             "standard_quarantined_team_conflicts":len(quarantined),
             "standard_retryable_pending":len(retryable),
             "standard_settlement_status":"COMPLETE" if not std_pending else "OVERDUE" if overdue else "AWAITING_VERIFIED_STATS" if retryable else "QUARANTINED",
             "standard_pending_player_games":len({(p["game_id"],p["player_id"]) for p in std_pending}),
             "standard_pending_by_game":dict(sorted(Counter(p["game_id"] for p in std_pending).items())),
             "standard_pending_by_market":dict(sorted(Counter(p["target"] for p in std_pending).items())),
             "rejected_non_pregame_or_invalid_lines":rejected,
             "final_games_with_frozen_picks":len(frozen_final_ids),
             "frozen_final_pick_candidates":expected_independent,
             "expected_final_picks":expected,"graded_picks":genuine_grades,
             "void_picks":voids,
             "pending_picks":len(pending),
             **pending_counts(pending),
             "pushes":sum(x["result"]=="Push" for x in graded),
             "official_grading_scope":"FROZEN_STANDARD_LINE_ONLY",
             "standard_graded_picks_including_pushes":len(official_standard),
             "alternative_tier_historical_grades_excluded":len(alternative_graded),
             "standard_settled":len(standard),
             "standard_wins":sum(g["won"]=="1" for g in standard),
             "standard_hit_rate":round(100*sum(g["won"]=="1" for g in standard)/len(standard),2) if standard else None,
             "pending_reasons":dict(sorted({reason:sum(p["grade_status"]==reason for p in pending)
                                   for reason in {p["grade_status"] for p in pending}}.items())),
             "invalid_boxscore_games":sorted(str(x) for x in invalid),
             "source_snapshot_status":source_issue or "verified"}
    if metrics["final_games_with_frozen_picks"] and not metrics["expected_final_picks"]:
        raise ValueError("NFL_FINAL_GAME_WITH_FROZEN_PICKS_NOT_RECONCILED")
    # Fail closed on a bad new snapshot while still grading already archived
    # predictions; never destroy previous frozen history.
    write_csv_if_changed(archive_path,history,FIELDS)
    # Keep today's saved pregame cards even after official finals arrive.
    # Only the display feed changes; official final grading uses final_ids.
    now=datetime.now(timezone.utc)
    active=closing(history,dashboard_archive_game_ids(schedule,now))
    active=[r for r in active if r["odds_type"]=="standard"]
    write_json_if_changed(Path(root)/"active_frozen_2026.json",
                          {"season":2026,"scope":"EXACT_ARCHIVED_PREGAME_ROWS","records":active})
    write_csv_if_changed(Path(root)/GRADES.name,graded,OUTPUT_FIELDS)
    write_csv_if_changed(Path(root)/PENDING.name,pending,OUTPUT_FIELDS)
    write_json_if_changed(Path(root)/HEALTH.name,metrics)
    if recovery_receipt:write_json_if_changed(receipt_path,recovery_receipt)
    print("NFL public grading:",json.dumps(metrics,sort_keys=True))
    return metrics

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--recover-snapshot-ref")
    args=parser.parse_args()
    run(recovery_ref=args.recover_snapshot_ref)
