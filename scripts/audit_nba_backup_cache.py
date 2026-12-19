"""Read-only independent NBA backup-cache audit. It cannot initiate any provider call."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

MAX_QUOTE_AGE=timedelta(minutes=30)
MARKETS={"PTS","REB","AST","PRA"}
ET=ZoneInfo("America/New_York")


def stamp(v):
    try:
        t=datetime.fromisoformat(v.replace("Z","+00:00"))
        return t if t.utcoffset() is not None else None
    except (AttributeError,ValueError,TypeError):
        return None


def number(v):
    return type(v) in (int,float) and math.isfinite(v)


def audit(board, schedule, receipt, now, advisory_status=None):
    """Ignore any provider status/304 for cached row age and fetch permission."""
    fresh, blocked = {}, Counter()
    conflicts=set()
    keyed={}
    slate=now.astimezone(ET).date().isoformat()
    for g in schedule.get("games",[]):
        start=stamp(g.get("start"))
        gid=str(g.get("id") or "")
        if not gid or not start or start<=now or start.astimezone(ET).date().isoformat()!=slate:
            continue
        pair=(g.get("away_abbreviation"),g.get("home_abbreviation"),start)
        if not all(isinstance(x,str) and x for x in pair[:2]) or pair[0]==pair[1]:
            continue
        if gid in keyed and keyed[gid]!=pair:
            conflicts.add(gid)
        keyed[gid]=pair
    for gid in conflicts:
        keyed.pop(gid,None)
    published=stamp(board.get("publishedAt"))
    rows=board.get("rows",[])
    if (not published or published>now or board.get("date")!=slate
            or board.get("status")!="VERIFIED_BACKUP_COMPARISONS"
            or board.get("calibrated") is not False
            or not isinstance(rows,list)):
        rows=[]
        blocked["MISSING_OR_INVALID_SAMPLE"]+=1
    invalid_markets=set()
    seen=set()
    for r in rows:
        if not isinstance(r,dict):
            blocked["INVALID_ROW"]+=1
            continue
        gid=str(r.get("gameId") or "")
        game=keyed.get(gid)
        key=(gid,r.get("stat"))
        start=stamp(r.get("start"))
        when=stamp(r.get("observed"))
        if not game or game!=(r.get("away"),r.get("home"),start) or r.get("team") not in game[:2]:
            blocked["NOT_AN_EXACT_UPCOMING_FIXTURE"]+=1
            continue
        if (key[1] not in MARKETS or not isinstance(r.get("player"),str) or not r["player"].strip()
                or not number(r.get("line")) or r["line"]<0 or not number(r.get("projection"))):
            blocked["INVALID_ROW"]+=1
            continue
        if key in seen:
            invalid_markets.add(key)
        seen.add(key)
        if not when or when>published or when>=start or when>now:
            blocked["INVALID_AUTHORITATIVE_OBSERVED_TIME"]+=1
        elif now-when>MAX_QUOTE_AGE:
            blocked["STALE_SOURCE_OBSERVATION"]+=1
        else:
            fresh[key]=when
    for key in invalid_markets:
        fresh.pop(key,None)
        blocked["DUPLICATE_GAME_MARKET"]+=1
    return dict(scope="NBA_BACKUP_CACHE_AUDIT_OUTPUT_ONLY",checked_at=now.isoformat(),
                state="FRESH_COMPARISON_SAMPLE_ONLY" if fresh else "NO_FRESH_VERIFIED_BACKUP_QUOTES",
                input_is_sample=True,never_ranked_top_5=True,expected_unstarted_games=len(keyed),
                fresh_coverage_games=len({gid for gid,_ in fresh}),fresh_sample_rows=len(fresh),
                quote_observation_max_age_minutes=30,rejected=dict(blocked),
                receipt_consumed=receipt.get("status") in ("CLAIMED_NO_RETRY","PUBLISHED_SAMPLE",
                                                         "FAILED_PRIOR_BOARD_PRESERVED"),
                data_endpoint_allowed=False, monthly_only_bucket_hard_cap_verified=False,
                authority="REQUIRE_PROVIDER_ENFORCED_MONTHLY_ONLY_LIMIT_AND_EXPLICIT_AUTHORIZATION",
                status_or_304_can_authorize_new_rows=False, advisory_http_status=advisory_status)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--schedule",type=Path,required=True)
    p.add_argument("--receipt",type=Path,required=True)
    p.add_argument("--advisory-http-status",type=int,choices=[200,304,403,429,503])
    a=p.parse_args()
    raw=[x.read_bytes() for x in (a.cache,a.schedule,a.receipt)]
    result=audit(*(json.loads(x) for x in raw),datetime.now(timezone.utc),a.advisory_http_status)
    result["cache_sha256"]=sha256(raw[0]).hexdigest()
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
