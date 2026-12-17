"""Reconcile exact old NBA comparison incidents using immutable pretip evidence."""
import datetime as dt
import json
import re
import subprocess
from hashlib import sha256
from iphone_bot.nba_standard_quote_archive import identity, moment, valid_quote, validate_archive
from iphone_bot.nba_prospective_comparisons import valid_comparison
from iphone_bot.nba_model_eligibility import short_history

# This is the exact readiness snapshot observed by the supervisor before
# its 23:10:37 UTC memory update. The following 23:10:35 main commit was
# published after the supervisor's checkout and has a different fingerprint.
OLD="d3539b1da1e5ca96a544ab9f44e604b910e85ef3"
OLD_REPORT_SHA256="90aee77d5480b3ab34889b39036b71214437283a023930d2ff0c5ac3255681cc"
LATER="5ee7549daa5df1604de3817c8736ae128afa3f41"
TARGETS={"401910119":6,"401910122":5,"401910126":6}
DAY="2026-12-16"
PROOF_INPUTS=("current_form.json","ai_projection_fallback.json","verified_nba_roster_departures.json",
              "verified_final_player_cache.json","ai_no_line_pregame_archive.json",
              "nba/standard-quotes/2026-12-16.json")
HEX=re.compile(r"[a-f0-9]{64}")

def historical_proof(old_report, board, later_report, schedule, inputs, now):
    """Only original exact source quotes; a newer quote at the same line is not proof."""
    before, after = moment(old_report["checked_at"]), moment(later_report["checked_at"])
    if not before or not after or not before < after <= now:
        return {}
    prior, later = old_report["active_standard_source"],later_report["active_standard_source"]
    if prior.get("errors") or later.get("errors"):
        return {}
    old_games={g["game_id"]:g for g in prior["games"]}
    new_games={g["game_id"]:g for g in later["games"]}
    fixtures={str(g["id"]):g for g in schedule["games"]}
    archive=validate_archive(inputs[f"nba/standard-quotes/{DAY}.json"],DAY)
    result={}
    for gid,count in TARGETS.items():
        g=old_games.get(gid,{}); n=new_games.get(gid,{}); fixture=fixtures.get(gid,{})
        tip=moment(g.get("start"))
        if (not tip or not before<after<tip or n.get("start")!=g.get("start")
                or moment(fixture.get("start"))!=tip or fixture.get("game_state")!="pre"
                or g.get("unresolved_quotes")!=count or g.get("verified_abstentions")
                or n.get("unresolved_quotes")!=0 or n.get("original_pretip_archive_proof") is not True
                or n.get("source_quotes",0)<count):
            continue
        seen=set(); unresolved=[]
        for q in board["quotes"]:
            captured=moment(q.get("captured_at"))
            if (q.get("canonical_game_id")!=gid or not captured or not captured<=before
                    or before-captured>dt.timedelta(hours=6) or moment(q.get("event_start"))!=tip
                    or q.get("matchup")!=g.get("game") or not valid_quote(q,captured)):
                continue
            k=(q["event_id"],q["player"],q["market_key"],float(q["line"]))
            if k in seen:
                continue
            seen.add(k)
            model=q.get("model_attachment") or {}
            attached=moment(model.get("attached_at"))
            if attached and attached<=before and valid_comparison(q,attached):
                continue
            unresolved.append(q)
        if len(seen)!=g.get("source_quotes") or len(unresolved)!=count:
            continue
        later_holds={h["quote_id"]:h for h in n.get("verified_abstentions",[])}
        proofs=[]
        for q in unresolved:
            uid=identity(q); saved=archive.get(uid,{})
            if saved.get("quote")!=q or not moment(saved.get("archived_at")) or moment(saved["archived_at"])>after:
                break
            proof=later_holds.get(uid)
            if proof is None:
                # Replay against only the later *pretip* commit's original model,
                # form and official final inputs; never use postgame data.
                proof=short_history(q,fixture,inputs,after)
            if (not proof or proof.get("quote_id")!=uid or proof.get("player")!=q["player"]
                    or proof.get("reason") not in ("INSUFFICIENT_SAME_TEAM_HISTORY","GAP_OVER_NINE_DAYS")):
                break
            proofs.append(proof)
        if len(proofs)==count:
            result["comparison:"+gid]={"kind":"EXACT_IMMUTABLE_PRETIP_ABSTENTION_REPLAY",
                "old_commit":OLD,"later_commit":LATER,"game_id":gid,"start":g["start"],
                "observed_at":after.isoformat(),"original_unresolved":count,"proofs":proofs}
    return result

def matching_legacy_incidents(pending, raw):
    """Require the same original report bytes and per-fixture count as memory."""
    digest=sha256(raw).hexdigest()
    if digest != OLD_REPORT_SHA256:
        return {}
    return {k:v for k,v in pending.items() if v.get("last_fingerprint")==digest
            and v.get("evidence",{}).get("unresolved_quotes")==TARGETS[k.split(":",1)[1]]}


def recover_legacy(root, previous, now):
    pending={k:v for k,v in previous.get("incidents",{}).items()
             if k.startswith("comparison:") and k.split(":",1)[1] in TARGETS
             and v.get("state") in ("OPEN","UNVERIFIED")}
    if not pending:
        return {}
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],stderr=subprocess.DEVNULL,timeout=90)
    try:
        for ref in (OLD,LATER):
            if subprocess.run(["git","-C",str(root),"cat-file","-e",ref+"^{commit}"],capture_output=True).returncode:
                git("fetch","--no-tags","--depth=1","origin",ref)
        def read(ref,name):
            obj=ref+":docs/"+name
            size=int(git("cat-file","-s",obj))
            if not 0<size<=48*1024*1024:
                raise ValueError("Historical comparison source size")
            raw=git("show",obj)
            if len(raw)!=size:
                raise ValueError("Historical comparison source size mismatch")
            return raw
        raw=read(OLD,"production_readiness.json")
        eligible=matching_legacy_incidents(pending,raw)
        if not eligible:
            print("Historical comparison replay: no exact original report fingerprint matched")
            return {}
        decode=lambda ref,name:json.loads(read(ref,name))
        proofs=historical_proof(json.loads(raw),decode(OLD,"nba_odds_github_board.json"),
            decode(LATER,"production_readiness.json"),decode(LATER,"nba_schedule.json"),
            {name:decode(LATER,name) for name in PROOF_INPUTS},now)
        verified={k:v for k,v in proofs.items() if k in eligible}
        print(f"Historical comparison replay: {len(verified)}/{len(eligible)} exact incident proofs verified")
        return verified
    except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as exc:
        print("Historical comparison replay could not verify original evidence:",type(exc).__name__)
        return {}

def recent_receipts(previous, report, now):
    """Persist exact resolved quote IDs before rolling slates remove a fixture."""
    old=previous.get("comparison_resolution_receipts",{})
    out={}
    if isinstance(old,dict):
        for gid,row in old.items():
            tip=moment(row.get("start")) if isinstance(row,dict) else None
            if tip and now-tip<=dt.timedelta(days=14):
                out[gid]=row
    board=report.get("active_standard_source") or {}
    if board.get("errors"):
        return out
    checked=moment(report.get("checked_at"))
    for g in board.get("games",[]):
        tip=moment(g.get("start"))
        ids=g.get("resolved_quote_ids")
        if (not checked or not tip or not checked<=now<tip or g.get("unresolved_quotes")!=0
                or g.get("original_pretip_archive_proof") is not True or not isinstance(ids,list)
                or len(ids)!=g.get("source_quotes") or not ids
                or len(set(ids))!=len(ids) or any(not isinstance(x,str) or not HEX.fullmatch(x) for x in ids)):
            continue
        out[str(g["game_id"])]={"game_id":str(g["game_id"]),"start":g["start"],"checked_at":report["checked_at"],
                                 "resolved_quote_ids":ids,"unresolved_quotes":0}
    return out

def receipt_closes(key, incident, report, now):
    evidence=incident.get("evidence",{})
    ids=evidence.get("unresolved_quote_ids")
    if not isinstance(ids,list) or not ids or len(ids)!=evidence.get("unresolved_quotes"):
        return False
    gid=key.split(":",1)[1]
    current=(report.get("active_standard_source") or {})
    records=report.get("comparison_resolution_receipts",{})
    receipt=records.get(gid,{}) if isinstance(records,dict) else {}
    candidates=[receipt]
    if not current.get("errors"):
        candidates.extend({**g,"checked_at":report.get("checked_at")} for g in current.get("games",[])
                          if str(g.get("game_id"))==gid and g.get("original_pretip_archive_proof") is True)
    since=moment(incident.get("last_seen"))
    for row in candidates:
        tip,checked=moment(row.get("start")),moment(row.get("checked_at"))
        resolved=row.get("resolved_quote_ids")
        if (tip and checked and since and since<=checked<tip and checked<=now
                and row.get("start")==evidence.get("start") and row.get("unresolved_quotes")==0
                and isinstance(resolved,list) and all(isinstance(x,str) and HEX.fullmatch(x) for x in resolved)
                and set(ids).issubset(resolved)):
            return True
    return False
