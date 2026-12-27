"""Read-only NFL calibration export using the existing frozen evidence verifier.
Run from repo root: python -m research.forecast_validation_20261226.nfl_export > /tmp/nfl-prob.json
No network, no production writes. Exact final-settlement receipt not available in
the legacy CSV, so downstream evaluation remains retrospective only.
"""
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from scripts.audit_nfl_prospective_calibration import observation

def ms(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("naive timestamp")
    return int(d.timestamp()*1000)

def main():
    base=Path("docs/nfl/data")
    games={g["game_id"]:g for g in json.loads((base/"schedule_2026.json").read_text())["games"]}
    accepted={}
    conflicts=set()
    excluded=Counter()
    with (base/"pp_graded_2026.csv").open(newline="") as f:
        for raw in csv.DictReader(f):
            item,why=observation(raw,games)
            if why:
                excluded[why]+=1
                continue
            g=games[item["game"]]
            start=g["kickoff_utc"]
            # Separate incompatible model/cohort populations. Use selected-side
            # unconditional win (push is a non-win), never complement across a push.
            r=dict(market=item["market"]+"|"+item["evidence_cohort"]+"|"+item["model"],
                   game=item["game"],player=item["player"],start=ms(start),
                   capture=ms(item["capture"]),settled=None,
                   day=datetime.fromisoformat(start.replace("Z","+00:00")).date().isoformat(),
                   p=item["p"],y=item["win"],side="MORE")
            k=(r["market"],r["game"],r["player"])
            old=accepted.get(k)
            if old is None or r["capture"]<old["capture"]:
                accepted[k]=r
                conflicts.discard(k)
            elif r["capture"]==old["capture"] and r!=old:
                conflicts.add(k)
    print(json.dumps([v for k,v in accepted.items() if k not in conflicts],allow_nan=False))

if __name__=="__main__":
    main()
