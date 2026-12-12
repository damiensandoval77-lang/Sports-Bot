"""Offline snapshot-only NFL direction challenger. Writes no production state."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import random
import statistics as st
from collections import Counter,defaultdict
from pathlib import Path
VERSION = "nfl-direction-median-residual-v1"
INPUT_REF = "4d347a7cb09fe7513571c11821086ee691129306"
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("data", type=Path)
ap.add_argument("--shadow-csv", type=Path, help="Unmodified frozen standard quote/projection CSV from an approved authorized original capture")
ap.add_argument("--as-of", help="Timestamp of the shadow evaluation, recorded without using any target-game outcome")
arg = ap.parse_args()
if bool(arg.shadow_csv) != bool(arg.as_of):
    ap.error("--shadow-csv and --as-of must be supplied together")
root = arg.data
s = {g["game_id"]: g for g in json.loads((root / "schedule_2026.json").read_text())["games"]}

def ts(v):
    stamp = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Timestamp has no time zone")
    return stamp

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def role(p): return {'HB':'RB','FB':'RB'}.get(p,p or 'unknown')
groups={'PASS_ATT':'QB passing','PASS_CMP':'QB passing','PASS_YDS':'QB passing','PASS_TD':'QB passing','PASS_INT':'QB passing','RUSH_ATT':'Rushing','RUSH_YDS':'Rushing','REC':'Receiving','REC_YDS':'Receiving','TGT':'Receiving','RUSH_REC_YDS':'Combined','PASS_RUSH_YDS':'Combined','FPTS':'Fantasy/TD','ANY_TD':'Fantasy/TD'}
rows=[]; full=Counter(); invalid=Counter(); unique=set()
for r in csv.DictReader((root/'pp_graded_2026.csv').open()):
 if r['odds_type']!='standard':continue
 full['standard ledger rows']+=1
 if r['grade_status']!='graded':full[r['grade_status']]+=1;continue
 g=s.get(r['game_id'])
 if not g or g.get('status')!='final' or g.get('away_score') is None or g.get('home_score') is None:invalid['unverified final']+=1;continue
 try:
  captured=ts(r['captured_at']); kickoff=ts(g['kickoff_utc'])
  if not captured<kickoff:invalid['not frozen pretip']+=1;continue
  if r['pick'] not in ('More','Less'):invalid['missing original direction']+=1;continue
  a,l,p=map(float,(r['actual'],r['line'],r['proj']))
 except (ValueError,TypeError):invalid['invalid or missing fields']+=1;continue
 if not all(math.isfinite(x) for x in (a,l,p)):
  invalid['nonfinite numeric field']+=1;continue
 key=(r['game_id'],r['player_id'],r['target'])
 if key in unique:
  raise ValueError("More than one closing standard row for " + repr(key))
 unique.add(key)
 if a==l:
  assert r['result']=='Push';full['pushes']+=1;continue
 actual='More' if a>l else 'Less'
 assert r['won']==str(int(actual==r['pick']))
 rows.append({'game':r['game_id'],'captured':captured,'kick':kickoff,'week':int(g['week']),'p':p,'l':l,'r':a-p,'side':r['pick'],'actual':actual,'target':r['target'],'pos':role(r['position'])})
# Fixed challenger: robust location correction by target, then target-role residual.
# Never flip an original side that does not match raw projection direction. A
# stable positive count shrinkage keeps sparse groups near their parent offset.
def correction(train,t,pos):
 trows=[r for r in train if r['target']==t]
 if len(trows)<25:return 0
 cent=st.median(r['r'] for r in trows)*len(trows)/(len(trows)+100)
 prows=[r for r in trows if r['pos']==pos]
 if len(prows)<25:return cent
 raw=st.median(r['r'] for r in prows)
 return cent+(raw-cent)*len(prows)/(len(prows)+100)
# Holdout starts after Weeks 9-11 development. Training for any test row
# uses only earlier observed captures after allowing a full 8h for prior
# games to settle (proxy; no historical final-publication timestamp). No labels
# from the holdout weeks are used to tune the method.
test=[r for r in rows if r['week'] in (12,13,14)]
out=[]
for r in test:
 train=[q for q in rows if q['week']<=11 and q['kick']+dt.timedelta(hours=8)<r['captured']]
 off=correction(train,r['target'],r['pos'])
 raw='More' if r['p']>r['l'] else 'Less' if r['p']<r['l'] else None
 newp=r['p']+off
 cand='More' if newp>r['l'] else 'Less' if newp<r['l'] else r['side']
 if raw!=r['side']:cand=r['side']
 out.append({**r,'train_n':len(train),'cand':cand,'baseline_win':int(r['side']==r['actual']),'candidate_win':int(cand==r['actual'])})
def stat(a):
 n=len(a)
 return [n,sum(x['baseline_win'] for x in a),sum(x['candidate_win'] for x in a),sum(x['side']!=x['cand'] for x in a), len({x['game'] for x in a})]
def summary(k):
 d=defaultdict(list)
 for x in out:d[k(x)].append(x)
 return {g:stat(a) for g,a in sorted(d.items())}
rng=random.Random(20261212)
cluster=defaultdict(list)
for x in out:cluster[x['week'],x['game']].append(x)
wg=defaultdict(list)
for (week,game),rl in cluster.items():
 wg[week].append((len(rl),sum(x['candidate_win']-x['baseline_win'] for x in rl)))
boot=[]
for _ in range(5000):
 samples=[a[rng.randrange(len(a))] for a in wg.values() for __ in a]
 boot.append(sum(d for _,d in samples)/sum(n for n,_ in samples))
boot.sort()
def get_shadow(training, schedule, path, as_of):
    """Never act on a stale offer, a tipped game, or ambiguous event attribution."""
    rows = list(csv.DictReader(path.open()))
    candidates, rejected = [], Counter()
    event_links, reverse_links = defaultdict(set), defaultdict(set)
    for row in rows:
        provider_id, game_id = row.get("provider_game_id"), row.get("game_id")
        if provider_id and game_id:
            event_links[provider_id].add(game_id)
            reverse_links[game_id].add(provider_id)
    for row in rows:
        game = schedule.get(row.get("game_id"), {})
        if row.get("odds_type") != "standard":
            rejected["not_standard"] += 1
            continue
        try:
            captured = ts(row["captured_at"])
            kickoff = ts(game["kickoff_utc"])
            line, projection = float(row["line"]), float(row["proj"])
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected["missing_frozen_quote_fields"] += 1
            continue
        if (game.get("status") != "scheduled" or game.get("week") not in (15,16,17,18)
                or not captured <= as_of < kickoff):
            rejected["not_upcoming_pretip"] += 1
            continue
        if not as_of - captured <= dt.timedelta(minutes=90):
            rejected["capture_older_than_90_minutes"] += 1
            continue
        try:
            provider_start = ts(row["provider_start_time"])
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected["original_provider_event_unverified"] += 1
            continue
        provider_id = row.get("provider_game_id")
        if (not provider_id or event_links[provider_id] != {row["game_id"]}
                or reverse_links[row["game_id"]] != {provider_id}
                or provider_start != kickoff
                or (row.get("team"),row.get("opponent")) not in {
                    (game.get("home"),game.get("away")), (game.get("away"),game.get("home"))}
                or row.get("provider_team") != row.get("team")
                or not all(row.get(k) for k in ("player_id","projection_id","target"))
                or not all(map(math.isfinite, (line, projection)))
                or row.get("pick") not in ("More","Less")):
            rejected["original_provider_event_unverified"] += 1
            continue
        candidates.append((captured, row, line, projection))
    # Refuse conflicting records at the freshest same capture instead of using
    # CSV order to choose a line, a frozen projection, or a side.
    latest = defaultdict(list)
    for captured, row, line, projection in candidates:
        key = row["game_id"], row["player_id"], row["target"]
        latest[key].append((captured,row,line,projection))
    output = []
    for key, pool in sorted(latest.items()):
        newest = max(x[0] for x in pool)
        pool = [(r,l,p) for c,r,l,p in pool if c == newest]
        if len({(r["projection_id"],r["pick"],l,p,r.get("position")) for r,l,p in pool}) != 1:
            rejected["ambiguous_latest_original"] += len(pool)
            continue
        row, line, projection = pool[0]
        fit = [q for q in training if q["week"] <= 11 and q["kick"]+dt.timedelta(hours=8)<newest]
        offset = correction(fit,row["target"],role(row.get("position")))
        raw = "More" if projection>line else "Less" if projection<line else None
        adjusted = projection+offset
        proposed = "More" if adjusted>line else "Less" if adjusted<line else row["pick"]
        if raw != row["pick"]:
            proposed = row["pick"]
        output.append({"game_id":key[0], "player_id":key[1], "target":key[2],
                       "projection_id":row["projection_id"],"provider_game_id":row["provider_game_id"],
                       "captured_at":newest.isoformat(),"original_line":line,"original_direction":row["pick"],
                       "original_projection":projection,"challenger_projection":adjusted,
                       "challenger_direction":proposed,"training_count":len(fit)})
    return {"status":"VERIFIED_INPUT_SHADOW_ONLY" if output else "NO_FRESH_VERIFIED_ORIGINAL_QUOTES",
            "as_of":as_of.isoformat(), "source_sha256":digest(path),
            "rejections":dict(rejected), "frozen_observations":output}

result = {"version":VERSION, "research_only":True, "eligible_for_production":False,
          "historic_input_ref":INPUT_REF,
          "graded_csv_sha256":digest(root/"pp_graded_2026.csv"),
          "schedule_sha256":digest(root/"schedule_2026.json"),
          "parameters":{"training_weeks":[9,10,11],"holdout_weeks":[12,13,14],
                        "completion_lag_hours":8,"minimum_group_n":25,"shrinkage_n":100,
                        "bootstrap_draws":5000,"bootstrap_seed":20261212,"shadow_quote_max_minutes":90,
                        "prospective_weeks":[15,16,17,18]},
          "overall_ledger":full,"invalids":invalid,"rows_by_week":Counter(x["week"] for x in rows),
          "table_fields":["decisions","original_wins","challenger_wins","flipped",
                          "distinct_games"],"test":stat(out),
          "min_and_max_training_rows":[min(x["train_n"] for x in out),max(x["train_n"] for x in out)],
          "week":summary(lambda x:x["week"]),
          "market_groups":summary(lambda x:groups.get(x["target"],"Other")),
          "roles":summary(lambda x:x["pos"]),"targets":summary(lambda x:x["target"]),
          "paired_cluster_95_percentile_ci":[boot[125],boot[4874]]}
if arg.shadow_csv:
    result["shadow"] = get_shadow(rows,s,arg.shadow_csv,ts(arg.as_of))
print(json.dumps(result,indent=2))
