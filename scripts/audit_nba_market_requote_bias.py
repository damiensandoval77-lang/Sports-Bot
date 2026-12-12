from collections import Counter, defaultdict
from pathlib import Path
import argparse, hashlib, json, random

import audit_frozen_standard_cluster_calibration as audit

parser = argparse.ArgumentParser(description="Audit repeat-offer weighting in frozen NBA sides.")
parser.add_argument("ledger", type=Path)
path = parser.parse_args().ledger
raw = path.read_bytes()
rejected = Counter()
rows = list(audit.normalize_nba(json.loads(raw), rejected))
rows.sort(key=lambda x: (x["capture"], str(x["key"])))
first_per_offer = {}
for r in rows:
    first_per_offer.setdefault((r["key"],r["team"]),r)
uniq=list(first_per_offer.values())

# Freeze only the first offer per player/game/stat before looking at settlement.
# Ambiguous contemporaneous snapshot ties with different line/side are excluded.
groups = defaultdict(list)
for r in uniq:
    groups[(r["game"],r["team"],r["key"][1],r["market"])].append(r)
first_per_player_market=[]
ties=0
for entries in groups.values():
    earliest=entries[0]["capture"]
    earliest_rows=[r for r in entries if r["capture"]==earliest]
    if len(earliest_rows)==1:
        first_per_player_market.append(earliest_rows[0])
    else:
        ties+=1

def counts(rr):
    c=Counter(r["outcome"] for r in rr)
    n=c["win"]+c["loss"]
    return dict(n=n, win=c["win"], loss=c["loss"],push=c["push"], void=c["void"],pending=c["pending"],rate=round(c["win"]/n,5) if n else None)

def cluster_side(rr, market):
    by=defaultdict(Counter)
    for r in rr:
        if (market=="ALL" or r["market"]==market) and r["outcome"] in ("win","loss"):
            by[(r["day"],r["game"])][r["key"][-1],r["outcome"]]+=1
    gg=list(by.values())
    def spread(sample):
        c=Counter()
        for g in sample: c.update(g)
        a,b=c["MORE","win"]+c["MORE","loss"],c["LESS","win"]+c["LESS","loss"]
        return c["LESS","win"]/b-c["MORE","win"]/a if a and b else None
    rng=random.Random(1212)
    sims=[spread(rng.choices(gg,k=len(gg))) for _ in range(4000)] if len(gg)>=15 else []
    sims=sorted(v for v in sims if v is not None)
    actual=spread(gg)
    return {"games":len(gg),"less_minus_more_pp":round(100*actual,3) if actual is not None else None,
            "game_bootstrap_95_pp": [round(100*sims[int(frac*(len(sims)-1))],3) for frac in (.025,.975)] if sims else None}

days=sorted(set(r["day"] for r in first_per_player_market))
late=set(days[len(days)//2:])
out=dict(input_sha256=hashlib.sha256(raw).hexdigest(),accepted=len(rows),unique_exact=len(uniq),first_player_game_market=len(first_per_player_market),ambiguous_first=ties,dates=days, later_dates=sorted(late),excluded=rejected, metrics={})
for label,rr in [("all_exact_offers",uniq),("first_per_player_game_market",first_per_player_market),("first_per_market_later_dates",[r for r in first_per_player_market if r["day"] in late])]:
    out["metrics"][label]={}
    for m in ("ALL","PTS","AST","REB","PRA"):
        mr=[r for r in rr if m=="ALL" or r["market"]==m]
        out["metrics"][label][m]=dict(pooled=counts(mr),more=counts([r for r in mr if r["key"][-1]=="MORE"]),less=counts([r for r in mr if r["key"][-1]=="LESS"]),spread=cluster_side(rr,m))
print(json.dumps(out,indent=2,sort_keys=True))
