"""Retrospective NBA workload challenger for assists and rebounds.

Use frozen no-line forecasts and exact, independently verified final outcomes.
Build the candidate only from verified, same-team games before the baseline
capture date. This is a box-score rate proxy, not player tracking or live odds.
"""
from collections import defaultdict
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from iphone_bot.reconcile_grading_production import observed_final
from iphone_bot.verified_final_cache import verified_row

ET = ZoneInfo("America/New_York")
MARKETS = ("AST", "REB")

def stamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except (ValueError, TypeError):
        return None

def identity(row):
    start = stamp(row.get("start"))
    return (str(row.get("player_id") or ""), row.get("team"), row.get("game"),
            start.timestamp() if start else None, row.get("stat"))

def candidate(recent, stat):
    if len(recent) < 8 or stat not in MARKETS:
        return None
    last = recent[-5:]
    previous = recent[-10:-5]
    minutes = 0.7 * mean(float(x["MIN"]) for x in last) + 0.3 * mean(float(x["MIN"]) for x in previous)
    short_minutes = sum(float(x["MIN"]) for x in last)
    prior_rate = sum(float(x[stat]) for x in previous) / sum(float(x["MIN"]) for x in previous)
    # Shrink the recent per-minute rate toward the preceding role sample.
    rate = (sum(float(x[stat]) for x in last) + 60 * prior_rate) / (short_minutes + 60)
    return minutes * rate

def evaluate(archive, actual, cache, days):
    history = defaultdict(lambda: defaultdict(set))
    for r in cache:
        if not verified_row(r) or r.get("dnp_final_verified") or not r.get("nba_person_id"):
            continue
        history[(str(r["nba_person_id"]), r["team"])][r["date"]].add(
            (float(r["MIN"]), float(r["AST"]), float(r["REB"])))
    outcomes = defaultdict(set)
    for r in actual:
        if r.get("status") == "GRADED" and observed_final(r):
            outcomes[identity(r)].add(float(r["actual"]))
    obs = defaultdict(list)
    unique = defaultdict(list)
    for baseline in archive:
        tip = stamp(baseline.get("start"))
        captured = stamp(baseline.get("captured_at"))
        if (not tip or not captured or not captured < tip or tip.astimezone(ET).date().isoformat() not in days
                or baseline.get("stat") not in MARKETS or baseline.get("line") is not None
                or baseline.get("is_pregame_prediction") is not True):
            continue
        unique[identity(baseline)].append(baseline)
    unavailable = defaultdict(int)
    for key, records in unique.items():
        r = records[0]
        tip, captured = stamp(r["start"]), stamp(r["captured_at"])
        day, cutoff = tip.astimezone(ET).date().isoformat(), captured.astimezone(ET).date().isoformat()
        if len({(x.get("captured_at"), x.get("projection")) for x in records}) != 1 or len(outcomes[key]) != 1:
            unavailable["no_unique_played_final_or_baseline"] += 1
            continue
        if type(r.get("projection")) not in (int,float) or not math.isfinite(r["projection"]):
            unavailable["invalid_baseline"] += 1
            continue
        before = history[(str(r["player_id"]),r["team"])]
        prior = [dict(zip(("MIN","AST","REB"),next(iter(values))))
                 for when,values in sorted(before.items()) if when < cutoff and len(values)==1]
        stat = r["stat"]
        pred = candidate(prior, stat)
        if pred is None:
            unavailable["insufficient_verified_prior_games"] += 1
            continue
        observed = next(iter(outcomes[key]))
        obs[stat].append((day, r["game"], observed, r["projection"],
                          mean(x[stat] for x in prior[-5:]), pred))

    def stats(rows):
        out = {"pairs":len(rows),"distinct_dates":len({x[0] for x in rows}),
               "distinct_games":len({(x[0],x[1]) for x in rows})}
        for col,name in enumerate(("frozen","last_five","workload_proxy"),3):
            out[name+"_mae"] = round(mean(abs(x[2]-x[col]) for x in rows),4) if rows else None
        return out

    return {"scope":"RETROSPECTIVE_NO_LINE_FORECASTS", "production_changed":False,
            "hit_rate":None, "markets":{key:{"all":stats(obs[key]),"by_date":{
                day:stats([x for x in obs[key] if x[0]==day]) for day in sorted(days)}}
                for key in MARKETS}, "excluded":dict(unavailable),
            "notice":"Same-game paired MAE only. No line was captured, no win rate is inferred, and no candidate is promoted."}

def freeze(archive, cache, schedule, now):
    if now.tzinfo is None:
        raise ValueError("Snapshot time must include a timezone")
    # Pick only the current Eastern slate. The baseline and challenger are
    # distinct research records; a challenger is never stamped retroactively.
    day=now.astimezone(ET).date().isoformat()
    games=defaultdict(set)
    for g in schedule:
        t=stamp(g.get("start"))
        if t and t>now and g.get("id") and g.get("date_eastern")==day:
            games[(g.get("game"),t.timestamp())].add(str(g["id"]))
    history=defaultdict(lambda:defaultdict(set))
    for r in cache:
        if (verified_row(r) and not r.get("dnp_final_verified") and r.get("nba_person_id")
                and r["date"]<day):
            history[(str(r["nba_person_id"]),r["team"])][r["date"]].add(
                (float(r["MIN"]),float(r["AST"]),float(r["REB"])))
    eligible=defaultdict(list)
    for r in archive:
        if (r.get("stat") not in MARKETS or r.get("is_pregame_prediction") is not True
                or r.get("line") is not None or type(r.get("projection")) not in (int,float)
                or not math.isfinite(r["projection"])):
            continue
        t=stamp(r.get("start")); b=stamp(r.get("captured_at"))
        if not t or not b or not b<=now<t or len(games[(r.get("game"),t.timestamp())])!=1:
            continue
        eligible[identity(r)].append(r)
    rows=[]
    for k, records in eligible.items():
        r=records[0]; t=stamp(r["start"])
        if len({(x.get("captured_at"),x["projection"]) for x in records})!=1:
            continue
        before=history[(k[0],k[1])]
        clean=[(when,dict(zip(("MIN","AST","REB"),next(iter(values)))))
               for when,values in sorted(before.items()) if len(values)==1]
        pred=candidate([v for _,v in clean],k[-1])
        if pred is not None:
            rows.append({"event_id":next(iter(games[(r["game"],t.timestamp())])),
                         "game":r["game"],"start":r["start"],"player_id":k[0],
                         "player":r.get("player"),"team":k[1],"stat":k[-1],
                         "baseline_captured_at":r["captured_at"],"baseline_projection":r["projection"],
                         "workload_proxy":round(pred,4),"latest_prior_date":clean[-1][0],
                         "prior_games":len(clean)})
    return {"scope":"FROZEN_PRETIP_RESEARCH_ONLY_NO_LINES","captured_at":now.isoformat(),
            "date_eastern":day,"production_changed":False,"rows":sorted(rows,key=lambda r:(
             r["start"],r["event_id"],r["team"],r["player_id"],r["stat"]))}

def grade_shadow(snapshot, actual):
    captured=stamp(snapshot.get("captured_at"))
    outcomes=defaultdict(set)
    for r in actual:
        if observed_final(r):
            outcomes[identity(r)].add((r["status"],r.get("actual")))
    scored=defaultdict(list)
    counts=defaultdict(int)
    seen=set()
    for r in snapshot["rows"]:
        key=identity(r)
        start=stamp(r.get("start")); baseline_time=stamp(r.get("baseline_captured_at"))
        if not captured or not start or not baseline_time or not baseline_time<=captured<start or key in seen:
            raise ValueError("Snapshot row is duplicated or lacks original pretip evidence")
        seen.add(key)
        matches=outcomes[key]
        if len(matches)!=1:
            counts["unresolved_or_conflicting"]+=1
            continue
        status, total=next(iter(matches))
        if status!="GRADED":
            counts["verified_exclusion"]+=1
            continue
        scored[r["stat"]].append((abs(total-r["baseline_projection"]),abs(total-r["workload_proxy"])))
    return {"scope":"PROSPECTIVE_FROZEN_MODEL_ONLY_MAE", "frozen":len(seen),
            "markets":{k:{"graded":len(scored[k]),
                          "baseline_mae":round(mean(x[0] for x in scored[k]),4) if scored[k] else None,
                          "workload_proxy_mae":round(mean(x[1] for x in scored[k]),4) if scored[k] else None}
                       for k in MARKETS}, "verified_exclusions":counts["verified_exclusion"],
            "unresolved_or_conflicting":counts["unresolved_or_conflicting"],
            "hit_rate":None,"production_changed":False}

def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--archive", type=Path)
    p.add_argument("--frozen-shadow", type=Path)
    p.add_argument("--actual", type=Path)
    p.add_argument("--schedule", type=Path)
    p.add_argument("--cache", type=Path)
    p.add_argument("--day", action="append")
    a=p.parse_args()
    load=lambda path,key: json.loads(path.read_text())[key]
    if a.frozen_shadow and a.actual:
        result=grade_shadow(json.loads(a.frozen_shadow.read_text()),load(a.actual,"records"))
    elif a.archive and a.cache and a.schedule:
        result=freeze(load(a.archive,"predictions"),load(a.cache,"rows"),
                      load(a.schedule,"games"),datetime.now(ET))
    elif a.archive and a.cache and a.actual and a.day:
        result=evaluate(load(a.archive,"predictions"),load(a.actual,"records"),
                        load(a.cache,"rows"),set(a.day))
    else:
        p.error("Supply --archive/--cache/--schedule to freeze, --frozen-shadow/--actual to settle, or --archive/--cache/--actual/--day to backtest.")
    print(json.dumps(result,indent=2))

if __name__ == "__main__":
    main()
