#!/usr/bin/env python3
"""Read-only redacted settlement of one private, checksum-pinned NFL shadow capture."""
import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import subprocess
import re

import nfl_receiving_prospective_shadow as shadow

MARKETS=shadow.chain.MARKETS
ARMS=tuple(shadow.LOCKED_ARMS)


def side_at(actual,line):
    return "More" if actual > line else "Less" if actual < line else "Push"


def identify(r):
    return (r["game_id"],r["player_id"],shadow.chain.pinned.team(r["team"]),
            shadow.chain.pinned.team(r["opponent"]),r["target"])


def sources(repo, ref):
    git=["git","-C",str(repo)]
    rev=subprocess.check_output(git+["rev-parse","--verify",ref+"^{commit}"],
                                 stderr=subprocess.DEVNULL,text=True).strip()
    def get(name):
        raw=subprocess.check_output(git+["show",f"{rev}:docs/nfl/data/{name}"],stderr=subprocess.DEVNULL)
        if not 0<len(raw)<=100*1024*1024:
            raise ValueError("invalid source size")
        return raw
    same_schedule=get("schedule_2026.json")
    graded=get("pp_graded_2026.csv")
    return rev,same_schedule,graded


def report(snapshot, schedule, ledger, at):
    captured=shadow.instant(snapshot["captured_at"])
    if (snapshot["scope"]!="NFL_RECEIVING_SHADOW_RESEARCH_ONLY"
            or snapshot["quote_scope"]!="ARCHIVED_STANDARD_NOT_CURRENT_ODDS"
            or not captured<at or schedule.get("season")!=2026):
        raise ValueError("invalid snapshot scope")
    games={g["game_id"]:g for g in schedule["games"]}
    if len(games)!=len(schedule["games"]):
        raise ValueError("duplicate schedule")
    observed=defaultdict(list)
    required={identify(x) for x in snapshot["forecasts"]}
    if len(required)!=len(snapshot["forecasts"]):
        raise ValueError("duplicate captured identity")
    for r in ledger:
        if (r.get("odds_type")=="standard" and r.get("season")=="2026" and r.get("target") in MARKETS
                and identify(r) in required):
            observed[identify(r)].append(r)
    counts=Counter()
    by_market=defaultdict(Counter)
    settled_games=set()
    market_games=defaultdict(set)
    for q in snapshot["forecasts"]:
        ident=identify(q)
        gid,_,team,opp,market=ident
        kick=shadow.instant(q["kickoff"])
        quote_at=shadow.instant(q["captured_at"])
        if (not (quote_at<=captured<kick) or q["odds_type"]!="standard" or market not in MARKETS
                or q["baseline_pick"] not in ("More","Less") or set(q["arms"])!=set(ARMS)):
            raise ValueError("invalid immutable capture row")
        line=Decimal(q["line"])
        proj=float(q["baseline_proj"])
        if not line.is_finite() or not math.isfinite(proj):
            raise ValueError("invalid immutable projection")
        for values in q["arms"].values():
            probs=tuple(values[k] for k in ("more_count","less_count","push_count"))
            if (values["side"] not in ("More","Less") or not math.isfinite(values["projected"])
                    or any(type(v) is not int or v<0 for v in probs) or sum(probs)!=snapshot["forecast_draws"]):
                raise ValueError("invalid captured arm")
        g=games.get(gid)
        if not g or {team,opp}!={shadow.chain.pinned.team(g["home"]),shadow.chain.pinned.team(g["away"])}:
            status="pending_unmatched_schedule"
        elif shadow.instant(g["kickoff_utc"])!=kick:
            status="pending_kickoff_changed"
        elif g["status"]!="final" or g.get("home_score") is None or g.get("away_score") is None or kick>=at:
            status="pending_not_final"
        else:
            exact=observed.get(ident,[])
            actual_set=set()
            void=False
            invalid=False
            for r in exact:
                if r.get("week")!=str(g["week"]) or shadow.instant(r["captured_at"])>=kick or r["pick"] not in ("More","Less"):
                    invalid=True
                    continue
                if r["grade_status"]=="void_verified_inactive":
                    void=True
                    continue
                if r["grade_status"]!="graded":
                    continue
                act, settled_line=Decimal(r["actual"]), Decimal(r["line"])
                if not act.is_finite() or not settled_line.is_finite():
                    invalid=True
                    continue
                marker=side_at(act,settled_line)
                expected="" if marker=="Push" else "1" if r["pick"]==marker else "0"
                if r["won"]!=expected or r["result"]!=marker:
                    invalid=True
                    continue
                actual_set.add(act)
            if invalid or len(actual_set)>1 or (void and actual_set):
                status="pending_conflicting_final"
            elif void:
                status="void"
            elif not actual_set:
                status="pending_no_verified_actual"
            else:
                # Canonical ledger may have graded a *different* threshold. Only exact
                # verified final stat is imported; never its side, line or W/L result.
                actual=next(iter(actual_set))
                d=by_market[market]
                truth=side_at(actual,line)
                status="push" if truth=="Push" else "decision"
                settled_games.add(gid)
                market_games[market].add(gid)
                for arm, val in (("baseline",{"side":q["baseline_pick"],"projected":proj}), *q["arms"].items()):
                    d[arm+"_abs_error"]+=abs(float(actual)-val["projected"])
                    if status=="decision":
                        d[arm+"_wins"]+=val["side"]==truth
                        d[arm+"_losses"]+=val["side"]!=truth
        counts[status]+=1
        by_market[market][status]+=1
    result={}
    for market,c in by_market.items():
        n=c["decision"]; n_actual=n+c["push"]
        result[market]={"games_with_verified_actuals":len(market_games[market]),
                        "statuses":{k:v for k,v in c.items() if k=="decision" or k=="push" or k=="void" or k.startswith("pending_")},
                        "models":{a:dict(wins=c[a+"_wins"],losses=c[a+"_losses"],
                                      hit_rate=c[a+"_wins"]/n if n else None,
                                      mae=c[a+"_abs_error"]/n_actual if n_actual else None)
                                  for a in ("baseline",*ARMS)}}
    return dict(scope="NFL_RECEIVING_SHADOW_REDACTED_SETTLEMENT",counts=dict(counts),
                games_with_verified_actuals=len(settled_games),markets=result,promotion_eligible=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--capture",type=Path,required=True)
    p.add_argument("--expect-sha256",required=True)
    p.add_argument("--ref",default="HEAD")
    args=p.parse_args()
    try:
        directory=shadow.private(args.capture.parent,args.repo)
        if args.capture.name!="shadow_capture.json" or not re.fullmatch(r"[a-f0-9]{64}",args.expect_sha256):
            raise ValueError("invalid capture descriptor")
        blob=shadow.bounded_read(directory/args.capture.name)
        if sha256(blob).hexdigest()!=args.expect_sha256:
            raise ValueError("capture digest mismatch")
        ref,schedule,graded=sources(args.repo,args.ref)
        result=report(json.loads(blob),json.loads(schedule),csv.DictReader(io.StringIO(graded.decode("utf-8-sig"))),shadow.now_utc())
        print(shadow.canonical({**result,"capture_sha256":args.expect_sha256,"grading_commit":ref}).decode().strip())
    except (shadow.ShadowBlocked, subprocess.SubprocessError, InvalidOperation, ValueError, TypeError, KeyError, OSError, OverflowError):
        print('{"status":"BLOCKED","reason":"invalid_capture_or_grade_inputs"}')
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main())
