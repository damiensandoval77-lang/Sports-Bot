"""Audit explicit NFL side receipts from the existing private snapshot relay.

No new provider calls, odds inference, calibration, or wager selection.
"""
import csv
import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from iphone_bot.prizepicks_goblin_scope import designated_sides
from iphone_bot.nba_prospective_comparisons import moment

SCHEMA="NFL_GOBLIN_SOURCE_RECEIPT_V1"
FRESH=dt.timedelta(minutes=30)


def digest(row):
    return hashlib.sha256(json.dumps(row,sort_keys=True,separators=(",",":"),
        ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def num(value):
    try:
        x=float(value)
        return x if not isinstance(value,bool) and math.isfinite(x) else None
    except (TypeError,ValueError,OverflowError):
        return None


def validate(row, game, now):
    try:
        ev=json.loads(row.get("matchup_evidence",""))
        if not isinstance(ev,dict):return None,"no_side_receipt"
        p=ev.get("goblin_source_receipt")
        if not isinstance(p,dict):return None,"no_side_receipt"
        proof=p.get("source_proof")
        if not isinstance(proof,dict):return None,"invalid_source_proof"
        sides,reason=designated_sides(proof)
        if (reason or not sides or sides!=p.get("sides")
            or p.get("schema")!=SCHEMA or p.get("source")!="prizepicks_partner" or p.get("sport")!="NFL"
            or p.get("period")!="full_game" or p.get("scope")!=dict(single_player=True,pre_game=True,full_game=True,promo=False)
            or p.get("sha256")!=digest({k:v for k,v in p.items() if k!="sha256"})):
            return None,"invalid_source_proof"
        captured,observed,tip,updated=map(moment,(row.get("captured_at"),p.get("observed_at"),
            p.get("provider_start_time"),p.get("provider_updated_at")))
        if (not all((captured,observed,tip,updated))
            or not updated<=observed<=captured<=now<tip
            or captured-observed>FRESH
            or moment(game.get("kickoff_utc"))!=tip or game.get("status") not in ("scheduled","pre","upcoming")):
            return None,"not_current_pregame"
        if (row.get("odds_type")!="goblin" or not row.get("player_id") or not row.get("target")
            or not p.get("provider_player_id") or not p.get("provider_projection_id") or not p.get("provider_game_id")
            or row.get("projection_id")!=p["provider_projection_id"]
            or row.get("provider_game_id")!=p["provider_game_id"]
            or row.get("provider_team")!=p.get("provider_team") or row.get("team")!=p.get("provider_team")
            or moment(row.get("provider_start_time"))!=tip or row.get("stat")!=p.get("stat")
            or num(row.get("line")) is None or num(row.get("line"))!=num(p.get("line"))
            or {row.get("team"),row.get("opponent")}!={game.get("home"),game.get("away")}
            or ev.get("provider_game_id")!=p["provider_game_id"] or moment(ev.get("provider_start_time"))!=tip
            or moment(ev.get("captured_at"))!=captured
            or num(ev.get("original_line"))!=num(p.get("line"))
            or any(ev.get(k)!=row.get(k) for k in ("game_id","player_id","team","opponent","target"))):
            return None,"contract_mismatch"
        return dict(game_id=row["game_id"],player_id=row["player_id"],team=row["team"],stat=row["target"],
                    line=num(row["line"]),sides=sides,provider_projection_id=p["provider_projection_id"],
                    observed_at=observed.isoformat(),receipt_sha256=p["sha256"]),None
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return None,"invalid_source_proof"


def coverage(root, now, matched_rows=None):
    dest=Path(root)/"docs/nfl/data"
    empty=dict(status="no_verified_goblin_source",eligible=0,verified_sides=0,
        reason="No existing NFL capture supplies verified per-side Goblin metadata",additional_provider_requests=0)
    if not (dest/"latest_2026.json").exists():return empty
    try:
        manifest=json.loads((dest/"latest_2026.json").read_text())
        games={g["game_id"]:g for g in json.loads((dest/"schedule_2026.json").read_text())["games"]}
        files=manifest.get("files")
        capture=moment(manifest.get("captured_at"))
        if (manifest.get("season")!=2026 or not capture or capture>now or not isinstance(files,list)
            or not files or len(files)>40 or len(files)!=len(set(files))
            or any(not isinstance(p,str) or not re.fullmatch(r"latest_2026_\d{2}\.csv",p) for p in files)):
            raise ValueError("invalid snapshot")
        offers,original_rows,conflicts,holds={},{},set(),Counter()
        total=0
        for filename in files:
            with (dest/filename).open(newline="",encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    total+=1
                    if moment(row.get("captured_at"))!=capture:raise ValueError("snapshot capture mismatch")
                    if row.get("odds_type")!="goblin":continue
                    offer,reason=validate(row,games.get(row.get("game_id"),{}),now)
                    if offer is None:
                        holds[reason]+=1
                        continue
                    uid=offer["provider_projection_id"]
                    if uid in offers and (offers[uid]!=offer or original_rows[uid]!=row):
                        conflicts.add(uid)
                    offers[uid]=offer
                    original_rows[uid]=row
        if total!=manifest.get("rows"):raise ValueError("snapshot count mismatch")
        accepted=[p for uid,p in offers.items() if uid not in conflicts]
        holds["conflicting_contracts"]+=len(conflicts)
        fresh=[p for p in accepted if now-moment(p["observed_at"])<=FRESH]
        report={**empty,"checked_at":capture.isoformat(),"source":"existing_nfl_private_relay",
            "source_rows":total,"source_goblin_receipts":len(accepted),
            "rejections":dict(holds),"verified_sides":sum(len(p["sides"]) for p in fresh),
            "verified_offers":fresh}
        if fresh:
            if matched_rows is not None:
                matched_rows.extend((p,original_rows[p["provider_projection_id"]],games[p["game_id"]]) for p in fresh)
            report.update(status="verified_source_awaiting_nfl_model_evaluation",
                reason="Actual NFL offered directions retained. Separate exact-line NFL prediction and prospective grading enrollment still required.")
        elif accepted:
            report.update(status="stale",reason="Verified NFL side receipts exist but are not fresh")
        return report
    except (OSError,KeyError,TypeError,ValueError,AttributeError):
        return {**empty,"status":"source_unavailable","reason":"Current frozen NFL snapshot could not be reconciled; do not infer alternate lines"}
