"""Research-only NBA AST challenger with prior assisted-basket environment.

No provider requests, production writes, calibration or predicted probabilities.
The team box proxy is not player-tracking potential assists or position defense.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from hashlib import sha256
import json
import math
from pathlib import Path
import random
from statistics import mean

from iphone_bot.points_shot_trial import shot_row, team, name_key
from iphone_bot.workload_ablation import ET, identity, prepare_cache, stamp, verified_outcome, factors
from iphone_bot.reconcile_grading_production import observed_final
from iphone_bot.verified_final_cache import verified_row

MODEL = "AST_ASSISTED_BASKET_OPPORTUNITY_V1"
LINE_HOLDOUT = "2026-11-14"
MODEL_ONLY_HOLDOUT = "2026-12-07"
NBA_CUP_FINALS = {"401909456"}


def team_boxes(espn, schedule):
    """Retain only full reciprocal regular-season boxes with coherent totals."""
    events = defaultdict(list)
    for event in schedule:
        events[str(event["id"])].append(event)
    raw = defaultdict(lambda: defaultdict(dict))
    invalid = set()
    for r in espn:
        sid = r.get("game_id")
        if (not sid or len(events[sid]) != 1 or sid in NBA_CUP_FINALS
                or r.get("season_type") != "2" or r.get("did_not_play") == "true"):
            continue
        e = events[sid][0]
        own, opp = team(r.get("team_abbreviation")), team(r.get("opponent_team_abbreviation"))
        start = stamp(e.get("start"))
        x = shot_row(r)
        try:
            score, opp_score = int(r["team_score"]), int(r["opponent_team_score"])
        except (ValueError, TypeError, KeyError):
            invalid.add(sid)
            continue
        if (not start or stamp(r.get("game_date_time")) != start
                or e["date_eastern"] != start.astimezone(ET).date().isoformat()
                or r.get("game_date") != e["date_eastern"]
                or {own, opp} != {e["home_abbreviation"], e["away_abbreviation"]}
                or own == opp or not r.get("athlete_id") or not x):
            invalid.add(sid)
            continue
        minutes, makes, _, pts, reb, ast = x
        item = (name_key(r.get("athlete_display_name")), minutes, sum(makes[:2]), pts, reb, ast, score, opp_score)
        previous = raw[sid][own].setdefault(r["athlete_id"], item)
        if previous != item:
            invalid.add(sid)

    out = {}
    for sid, sides in raw.items():
        if sid in invalid or len(sides) != 2 or any(len(rows) < 7 for rows in sides.values()):
            continue
        duration, totals = [], {}
        for squad, rows in sides.items():
            vals = list(rows.values())
            expected = {(x[6], x[7]) for x in vals}
            minutes = sum(x[1] for x in vals)
            # Source minutes are whole-minute displays. Allow rounding, but
            # demand a plausible shared regulation/overtime team total.
            length = min(range(48, 79, 5), key=lambda m: abs(m * 5 - minutes))
            duration.append(length)
            fgm, ast, score = (sum(x[i] for x in vals) for i in (2, 5, 3))
            if (abs(minutes - length * 5) > 8 or len(expected) != 1
                    or next(iter(expected))[0] != score or not 0 <= ast <= fgm or fgm <= 0):
                break
            totals[squad] = (fgm, ast, score, next(iter(expected))[1])
        if len(totals) != 2 or len(set(duration)) != 1:
            continue
        a, b = totals.values()
        if (a[2], a[3]) != (b[3], b[2]) or a[2] == b[2]:
            continue
        out[sid] = (events[sid][0], duration[0], totals, sides)
    return out


def prepare(espn, schedule, cache, identity_forms=()):
    boxes = team_boxes(espn, schedule)
    history = defaultdict(lambda: defaultdict(set))
    official = defaultdict(set)
    matches = defaultdict(lambda: defaultdict(set))
    historical_roles = defaultdict(lambda: defaultdict(set))
    for r in cache:
        if not verified_row(r) or r.get("dnp_final_verified") or not r.get("nba_person_id"):
            continue
        player = str(r["nba_person_id"])
        history[(player, r["team"])][r["date"]].add((float(r["MIN"]), float(r["AST"])))
        official[(r["date"],r["team"],r["opponent"],name_key(r["player"]),
                  float(r["PTS"]),float(r["REB"]),float(r["AST"]))].add(player)
    for form in identity_forms:
        if form.get("log_fields")!=["date","opponent","PTS","REB","AST","PRA","MIN"]:
            continue
        for row in form.get("players",[]):
            for d, opp, pts, reb, ast, pra, minutes in row.get("log",[]):
                if row.get("player_id") and num(minutes) and minutes>0 and pts+reb+ast==pra:
                    official[(d,row["team"],opp,name_key(row["player"]),pts,reb,ast)].add(str(row["player_id"]))
    # Day cannot be relabelled to bypass the capture cutoff. Ignore ambiguous
    # same-team/day schedule meetings rather than treating them as independent.
    seen = Counter((e["date_eastern"], squad) for e, _, teams, _ in boxes.values() for squad in teams)
    clubs = defaultdict(list)
    for e, minutes, totals, sides in boxes.values():
        day = e["date_eastern"]
        if any(seen[(day, squad)] != 1 for squad in totals):
            continue
        for own, opp in (tuple(totals), tuple(reversed(totals))):
            clubs[own].append((day, minutes, totals[own][0], totals[own][1], totals[opp][0], totals[opp][1]))
            for espn_id, (name, player_minutes, _, pts, reb, ast, _, _) in sides[own].items():
                players=official[(day,own,opp,name,pts,reb,ast)]
                if len(players)==1:
                    matches[next(iter(players))][espn_id].add(day)
                historical_roles[(espn_id,own)][day].add((player_minutes,ast))
    return (history, matches, historical_roles), clubs, len(boxes)


def candidate(pid, own, opp, cutoff, baseline, history, clubs):
    official, matches, historical = history
    stable = [eid for eid, dates in matches.get(pid, {}).items() if sum(d<cutoff for d in dates)>=2]
    rows = dict(historical.get((stable[0],own), {})) if len(stable)==1 else {}
    rows.update(official.get((pid,own), {}))
    prior = [{"MIN": next(iter(v))[0], "AST": next(iter(v))[1]} for d,v in
             sorted(rows.items()) if d<cutoff and len(v)==1][-10:]
    role = factors(prior, "AST", baseline)
    # Six recent *completed historical dates*, never same day as capture.
    win = lambda team: sorted(row for row in clubs.get(team, []) if row[0] < cutoff)[-6:]
    own_games, opp_games = win(own), win(opp)
    if role is None or min(len(own_games), len(opp_games)) < 5:
        return None

    own_fgm = sum(r[2] for r in own_games)
    own_assisted_share = sum(r[3] for r in own_games) / own_fgm
    opp_fgm_allowed = sum(r[4] for r in opp_games)
    # Stabilize the opponent's assisted share around the player's own
    # historical team conversion using 160 made shots of prior weight.
    allowed_share = (sum(r[5] for r in opp_games) + 160 * own_assisted_share) / (opp_fgm_allowed + 160)
    own_fgm_pm = own_fgm / sum(r[1] for r in own_games)
    opp_fgm_pm = opp_fgm_allowed / sum(r[1] for r in opp_games)
    if own_assisted_share <= 0:
        return None
    factor = max(.9, min(1.1, math.sqrt((opp_fgm_pm * allowed_share) / (own_fgm_pm * own_assisted_share))))
    combined = role["combined"]
    return {"baseline":baseline, "workload_only":(2*baseline+combined)/3,
            "opportunity":(2*baseline+combined*factor)/3, "opponent_factor":factor,
            "player_prior_games":len(prior), "team_prior_games":len(own_games), "opponent_prior_games":len(opp_games)}


def event_index(schedule):
    out = defaultdict(list)
    for g in schedule:
        t = stamp(g.get("start"))
        if t:
            out[(g["game"], t.timestamp())].append(g)
    return out


def original(rows, exact_line):
    """Same earliest-timestamp forecast and line must agree across replays."""
    t = min(stamp(r["captured_at"]) for r in rows)
    first = [r for r in rows if stamp(r["captured_at"]) == t]
    def evidence(r):
        forecast = (str(r.get("opponent")), r.get("projection"))
        if not exact_line:
            return forecast
        return (*forecast, r.get("line"), (r.get("estimated_hit_chance") or {}).get("modeled_direction"),
                r.get("grade"), r.get("actual"), r.get("final_source"), r.get("source_game_id"))
    return first[0] if len({evidence(r) for r in first}) == 1 else None


def num(x):
    return type(x) in (float, int) and math.isfinite(x) and x >= 0


def summarize(rows):
    if not rows:
        return {"paired":0, "games":0, "dates":0}
    models = ("baseline", "workload_only", "opportunity")
    out = {"paired":len(rows), "games":len({x["game"] for x in rows}),
           "dates":len({x["day"] for x in rows}),
           "mae":{k:round(mean(abs(x["actual"]-x[k]) for x in rows), 5) for k in models}}
    if "line" in rows[0]:
        push = lambda r: r["actual"] == r["line"]
        abstain = lambda r: any(r[k] == r["line"] for k in models[1:])
        decisions = [r for r in rows if not push(r) and not abstain(r)]
        counts = lambda r: (r["baseline_more"] == (r["actual"] > r["line"]),
                             *((r[k] > r["line"]) == (r["actual"] > r["line"]) for k in models[1:]))
        wins = [counts(r) for r in decisions]
        out.update(decisions=len(decisions), pushes=sum(push(r) for r in rows),
                   challenger_abstentions=sum(not push(r) and abstain(r) for r in rows),
                   wins={k:sum(x[i] for x in wins) for i,k in enumerate(models)},
                   opportunity_gained=sum(not b and c for b,_,c in wins),
                   opportunity_lost=sum(b and not c for b,_,c in wins))
        # Dates may be few, and players within the date/game are dependent.
        # This descriptive range is not permission to promote the model.
        clusters = defaultdict(list)
        for r, (b,_,c) in zip(decisions, wins):
            clusters[r["game"]].append(int(c)-int(b))
        if len(clusters) >= 5:
            rng=random.Random(20261212)
            samples=list(clusters.values())
            effects=[]
            for _ in range(2000):
                draws=rng.choices(samples,k=len(samples))
                effects.append(sum(map(sum,draws))/sum(map(len,draws)))
            effects.sort()
            out["game_cluster_bootstrap_hit_delta_95_diagnostic"]=[round(effects[i],4) for i in (50,1949)]
    return out


def replay(schedule, archive, cache, history, clubs, forecast_snapshots=(), forecast_finals=()):
    event = event_index(schedule)
    sides, facts, _ = prepare_cache(cache)
    locked, excluded = defaultdict(list), Counter()
    for r in archive:
        if (r.get("stat")!="AST" or r.get("pickem_tier")!="standard"
                or r.get("standard_line_two_sided_verified") is not True):
            continue
        seen, cap, tip = (stamp(r.get(k)) for k in ("market_updated","captured_at","start"))
        if (not seen or not cap or not tip or not seen<=cap<tip or not num(r.get("line"))
                or not num(r.get("projection")) or not r.get("player_id")
                or (r.get("estimated_hit_chance") or {}).get("modeled_direction") not in ("More","Less")):
            excluded["bad_pretip_standard_quote"] += 1
            continue
        locked[identity(r)].append(r)
    lines = []
    for k, originals in locked.items():
        ee, r = event[(k[2],k[3])], original(originals, True)
        if len(ee)!=1 or not r or str(ee[0]["id"]) in NBA_CUP_FINALS:
            excluded["ambiguous_original_or_event"] += 1
            continue
        e = ee[0]
        day, actual = e["date_eastern"], r.get("actual")
        if r.get("grade")!="GRADED" or not num(actual):
            excluded["not_graded_or_not_played"] += 1
            continue
        if r.get("final_source")=="ESPN_FINAL" and str(e["id"])!=str(r.get("source_game_id")):
            excluded["unverified_final"] += 1
            continue
        if verified_outcome([r],k,e,sides,facts)!=actual:
            excluded["unverified_final"] += 1
            continue
        v = candidate(k[0],k[1],r["opponent"],stamp(r["captured_at"]).astimezone(ET).date().isoformat(),
                      r["projection"],history,clubs)
        if not v:
            excluded["insufficient_prior_player_or_team_history"] += 1
            continue
        lines.append({**v,"actual":actual,"line":r["line"],"game":str(e["id"]),"day":day,
                      "baseline_more":r["estimated_hit_chance"]["modeled_direction"]=="More"})
    finals, frozen = defaultdict(list), defaultdict(list)
    for r in forecast_finals:
        if r.get("stat")=="AST" and r.get("status")=="GRADED" and observed_final(r):
            finals[identity(r)].append(r)
    for published, rows in forecast_snapshots:
        for r in rows:
            cap, tip = stamp(r.get("captured_at")),stamp(r.get("start"))
            if (r.get("stat")=="AST" and r.get("line") is None and num(r.get("projection"))
                    and r.get("is_pregame_prediction") is True and cap and tip and cap<=published<tip):
                frozen[identity(r)].append(r)
    no_lines, model_excluded = [], Counter()
    for k, rows in frozen.items():
        ee,r = event[(k[2],k[3])],original(rows,False)
        if len(ee)!=1 or not r or str(ee[0]["id"]) in NBA_CUP_FINALS:
            model_excluded["ambiguous_event_or_excluded_cup_final"] += 1
            continue
        e=ee[0]
        candidates=[f for f in finals[k] if f.get("final_source")!="ESPN_FINAL"
                    or str(f.get("source_game_id"))==str(e["id"])]
        actual=verified_outcome(candidates,k,e,sides,facts)
        if actual is None:
            model_excluded["no_verified_played_final"] += 1
            continue
        own,away,home=k[1],e["away_abbreviation"],e["home_abbreviation"]
        if own not in (away,home):
            model_excluded["invalid_team"] += 1
            continue
        opp=home if own==away else away
        v=candidate(k[0],own,opp,stamp(r["captured_at"]).astimezone(ET).date().isoformat(),
                    r["projection"],history,clubs)
        if v is None:
            model_excluded["insufficient_prior_player_or_team_history"] += 1
            continue
        no_lines.append({**v,"actual":actual,"game":str(e["id"]),"day":e["date_eastern"]})

    def partition(rows, cutoff):
        return {"through_earlier_dates":summarize([r for r in rows if r["day"]<cutoff]),
                "later_chronological_slice":summarize([r for r in rows if r["day"]>=cutoff]),
                "later_slice_start":cutoff,"all":summarize(rows),
                "by_date":{d:summarize([r for r in rows if r["day"]==d]) for d in sorted({r["day"] for r in rows})}}
    return {"scope":"NBA_ASSIST_OPPORTUNITY_RESEARCH_REPLAY","model":MODEL,"production_changed":False,
            "promotion_eligible":False,"chronology":"All features use dates strictly before archived capture in ET. Saved inputs may contain later corrections; this is not prospective or proof of original availability.",
            "exact_standard_lines":{**partition(lines,LINE_HOLDOUT),"eligible_identity_groups":len(locked),
                                    "input_rows":sum(map(len,locked.values())),"exclusions":dict(excluded)},
            "model_only":{**partition(no_lines,MODEL_ONLY_HOLDOUT),"hit_rate":None,"exclusions":dict(model_excluded)}}


def freeze(schedule, forecasts, now, history, clubs):
    """Prepare an immutable model-only candidate before tip. Never invent a quote."""
    if now.tzinfo is None:
        raise ValueError("freeze time requires an offset")
    event, picked = event_index(schedule), defaultdict(list)
    for r in forecasts:
        cap,tip = stamp(r.get("captured_at")),stamp(r.get("start"))
        if (r.get("stat")=="AST" and r.get("line") is None and r.get("is_pregame_prediction") is True
                and num(r.get("projection")) and cap and tip and cap<=now<tip
                and now.astimezone(ET).date()==tip.astimezone(ET).date()):
            picked[identity(r)].append(r)
    out=[]
    for k,rows in picked.items():
        ee,r=event[k[2:4]],original(rows,False)
        if not r or len(ee)!=1 or str(ee[0]["id"]) in NBA_CUP_FINALS:
            continue
        e=ee[0]
        own,away,home=k[1],e["away_abbreviation"],e["home_abbreviation"]
        if own not in (away,home):
            continue
        opp=home if own==away else away
        v=candidate(k[0],own,opp,stamp(r["captured_at"]).astimezone(ET).date().isoformat(),
                    r["projection"],history,clubs)
        if v is None:
            continue
        out.append({"event_id":str(e["id"]),"game":k[2],"start":r["start"],"player_id":k[0],
                    "team":own,"opponent":opp,"stat":"AST","baseline_captured_at":r["captured_at"],
                    "forecast":v})
    return {"scope":"NBA_ASSIST_OPPORTUNITY_PRETIP_RESEARCH_ONLY","model":MODEL,
            "captured_at":now.isoformat(),"line_backed":False,"rows":sorted(out,key=lambda r:(r["start"],r["team"],r["player_id"]))}


def settle(snapshot, schedule, cache, grades):
    """Pair frozen AST outputs to verified final stats; never settle as a pick."""
    lock = stamp(snapshot.get("captured_at"))
    if (not lock or snapshot.get("scope")!="NBA_ASSIST_OPPORTUNITY_PRETIP_RESEARCH_ONLY"
            or snapshot.get("model")!=MODEL or snapshot.get("line_backed") is not False):
        raise ValueError("Not an assist research freeze")
    events, outcomes = event_index(schedule), defaultdict(list)
    sides,facts,_=prepare_cache(cache)
    for r in grades:
        if r.get("stat")=="AST" and r.get("status")=="GRADED" and observed_final(r):
            outcomes[identity(r)].append(r)
    paired, seen = [], set()
    for r in snapshot["rows"]:
        k=identity(r)
        cap,tip=stamp(r.get("baseline_captured_at")),stamp(r.get("start"))
        if (k in seen or k[-1]!="AST" or not cap or not tip or not cap<=lock<tip
                or any(not num(r["forecast"].get(k)) for k in ("baseline","workload_only","opportunity"))):
            raise ValueError("Ambiguous or non-pregame assist freeze")
        seen.add(k)
        ee=events[k[2:4]]
        if len(ee)!=1 or str(ee[0]["id"])!=r.get("event_id") or k[1] not in (
                ee[0]["away_abbreviation"],ee[0]["home_abbreviation"]):
            continue
        e=ee[0]
        match=[f for f in outcomes[k] if f.get("final_source")!="ESPN_FINAL"
               or str(f.get("source_game_id"))==str(e["id"])]
        actual=verified_outcome(match,k,e,sides,facts)
        if actual is not None:
            paired.append({**r["forecast"],"actual":actual,"game":str(e["id"]),"day":e["date_eastern"]})
    return {"scope":"PROSPECTIVE_PAIRED_ASSIST_FORECAST_ERROR_ONLY","model":MODEL,
            "frozen":len(seen),"unmatched_or_not_played":len(seen)-len(paired),
            "hit_rate":None,"summary":summarize(paired)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path,help="Saved input bundle only. This command never downloads or modifies inputs.")
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--freeze",action="store_true")
    mode.add_argument("--settle",type=Path)
    a=p.parse_args()
    digests={}
    def get(name):
        content=(a.root/name).read_bytes()
        digests[name]=sha256(content).hexdigest()
        return json.loads(content)
    sch,cache=get("full_schedule.json")["games"],get("full_cache.json")["rows"]
    if a.settle:
        snap=a.settle.read_bytes()
        digests["frozen_snapshot"]=sha256(snap).hexdigest()
        result=settle(json.loads(snap),sch,cache,get("full_actual.json")["records"])
        print(json.dumps({**result,"input_sha256":digests},indent=2))
        return
    espn=a.root/"espn_player_box_2027.csv"
    digests[espn.name]=sha256(espn.read_bytes()).hexdigest()
    with espn.open() as f:
        forms=[get(f"form_{d}.json") for d in ("1116","1117","1118") if (a.root/f"form_{d}.json").exists()]
        history,clubs,n=prepare(csv.DictReader(f),sch,cache,forms)
    if a.freeze:
        result=freeze(sch,get("current_pinned.json")["predictions"],datetime.now(ET),history,clubs)
    else:
        refs=get("refs_times.json")
        snaps=[(stamp(t),get(ref+".json")["predictions"]) for ref,t in refs.items() if stamp(t)]
        result=replay(sch,get("standard_archive.json")["records"],cache,history,clubs,snaps,get("full_actual.json")["records"])
    print(json.dumps({**result,"matched_complete_team_boxes":n,"input_sha256":digests},indent=2))


if __name__=="__main__":
    main()
