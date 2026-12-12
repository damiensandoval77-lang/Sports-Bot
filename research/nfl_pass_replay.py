"""Fixed, offline retrospective NFL PASS replay; never mutates frozen records."""
import argparse, collections as cc, csv, datetime as dt, hashlib, json, math, random, statistics as st
from pathlib import Path

VERSION = "nfl-pass-original-win-probability-v1"
PIN = "4d347a7cb09fe7513571c11821086ee691129306"
WEEKS = {12,13,14}
P_MIN = 0.55  # 5pp margin above even unconditional chance, fixed before this replay.
EDGE_MIN = 0.25 # secondary sensitivity only: quarter of pre-capture target median absolute model error.
ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("data",type=Path); a=ap.parse_args()
root=a.data
schedule={g["game_id"]:g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
sources=[root/"pp_graded_2026.csv",root/"pp_grading_pending_2026.csv"]
def ts(v):
 x=dt.datetime.fromisoformat(v.replace("Z","+00:00"))
 if x.tzinfo is None:raise ValueError("Clock not verified")
 return x
def fmt(x):return x.upper().strip()
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def finite(*x):return all(math.isfinite(y) for y in x)
def approx(a,b,tol=1e-8):return abs(a-b)<=tol
def exact_prob(r):
 try:
  e=json.loads(r["matchup_evidence"])
  pmo,ple,ppu=map(float,(r["p_more"],r["p_less"],r["p_push"]))
  selected={"MORE":pmo,"LESS":ple}[fmt(r["pick"])]
  kickoff=r["kickoff"]; cap=r["cap"]
  if not all(0<=p<=1 for p in (pmo,ple,ppu,selected)) or not approx(pmo+ple+ppu,1):return None
  if (e.get("schema")!="NFL_OPPONENT_FEATURES_V2" or e.get("method")!="NFL_MATCHUP_RESIDUAL_V2"
      or e.get("training_support",{}).get("verified") is not True
      or not e.get("provider_game_id") or e.get("provider_team")!=r["team"]
      or ts(e["provider_start_time"])!=kickoff or ts(e["captured_at"])!=cap
      or not ts(e["observed_at"])<=cap or fmt(e["direction"])!=fmt(r["pick"])
      or any(e.get(k)!=r[k] for k in ("game_id","player_id","target","team","opponent"))
      or not approx(float(e["original_line"]),r["ln"])
      or not all(approx(float(e[k]),v) for k,v in (
       ("modeled_more_probability",pmo),("modeled_less_probability",ple),("modeled_push_probability",ppu),("selected_probability",selected)))):
   return None
  return selected
 except (ValueError,AttributeError,IndexError,KeyError,TypeError):
  return None
rows=[];seen=set();skipped=cc.Counter()
for file in sources:
 for r in csv.DictReader(file.open()):
  g=schedule.get(r.get("game_id"),{})
  if r["odds_type"]!="standard" or g.get("status")!="final" or g.get("home_score") is None or g.get("away_score") is None:continue
  try:
   cap,kick=ts(r["captured_at"]),ts(g["kickoff_utc"])
   p,ln=float(r["proj"]),float(r["line"])
   if not finite(p,ln) or not cap<kick or r["pick"] not in ("More","Less"):raise ValueError("Invalid frozen row")
  except (ValueError,KeyError,TypeError):skipped["invalid_frozen_row"]+=1; continue
  key=tuple(r[k] for k in ("game_id","player_id","target"))
  if key in seen:raise ValueError("Duplicate closing standard observation "+repr(key))
  seen.add(key)
  status="PENDING"
  if r["grade_status"].startswith("void"):status="VOID"
  if r["grade_status"]=="graded":
   actual=float(r["actual"])
   if not finite(actual):raise ValueError("Invalid final actual")
   status="PUSH" if actual==ln else "WIN" if ("More" if actual>ln else "Less")==r["pick"] else "LOSS"
   assert r["won"]=={"PUSH":"","WIN":"1","LOSS":"0"}[status]
  rows.append({**r,"w":int(g["week"]),"cap":cap,"kickoff":kick,"p":p,"ln":ln,"outcome":status})
train=[r for r in rows if r["w"]<=11 and r["outcome"] in {"WIN","LOSS","PUSH"}]
out=[r for r in rows if r["w"] in WEEKS]
for r in out:
 p=exact_prob(r)
 signed_gap=r["p"]-r["ln"] if r["pick"]=="More" else r["ln"]-r["p"]
 r["ui_gap_policy"]="RETAIN" if signed_gap>max(.25,.04*abs(r["ln"])) else "PASS_TOO_CLOSE"
 r["ui_opposite_gap"]=signed_gap<0
 r["absolute_quarter_policy"]="RETAIN" if abs(signed_gap)>0.25 else "PASS_TOO_CLOSE"
 r["absolute_broad_policy"]="RETAIN" if abs(signed_gap)>max(.25,.04*abs(r["ln"])) else "PASS_TOO_CLOSE"
 r["prob"]=p
 r["policy"]="RETAIN" if p is not None and p>=P_MIN else "PASS_TOO_CLOSE" if p is not None else "PASS_UNVERIFIED"
 era=[q for q in train if q["target"]==r["target"] and q["kickoff"]+dt.timedelta(hours=8)<r["cap"]]
 scale=st.median(abs(float(q["actual"])-q["p"]) for q in era) if len(era)>=25 else 0
 r["edge_policy"]="RETAIN" if scale>0 and abs(r["p"]-r["ln"])/scale>=EDGE_MIN else "PASS_TOO_CLOSE" if scale>0 else "PASS_UNVERIFIED"
 if p is not None and r["pick"]=="Less":
  r["wrong_complement_retains"]=p<P_MIN<=1-float(r["p_more"])
 else:r["wrong_complement_retains"]=False
GROUPS={"PASS_ATT":"QB passing","PASS_CMP":"QB passing","PASS_YDS":"QB passing","PASS_TD":"QB passing","PASS_INT":"QB passing","RUSH_ATT":"Rushing","RUSH_YDS":"Rushing","REC":"Receiving","REC_YDS":"Receiving","TGT":"Receiving","RUSH_REC_YDS":"Combined","PASS_RUSH_YDS":"Combined","FPTS":"Fantasy/TD","ANY_TD":"Fantasy/TD"}
def tally(rr):
 c=cc.Counter(q["outcome"] for q in rr)
 n=c["WIN"]+c["LOSS"]
 return {"frozen_final":len(rr),"decisions":n,"wins":c["WIN"],"losses":c["LOSS"],
         "pushes":c["PUSH"],"voids":c["VOID"],"pending":c["PENDING"],"distinct_games":len({x["game_id"] for x in rr}),
         "hit_rate":c["WIN"]/n if n else None}
def disp(rr,k):
 return {x:tally([q for q in rr if q[k]==x]) for x in ["RETAIN","PASS_TOO_CLOSE","PASS_UNVERIFIED"]}
def cluster_interval(rr, key="policy"):
 groups=cc.defaultdict(lambda:cc.defaultdict(list))
 for r in rr:groups[r["w"]][r["game_id"]].append(r)
 week_groups=[list(g.values()) for g in groups.values()]; rng=random.Random(20261212); vals=[]
 for _ in range(5000):
  sample=[q for week in week_groups for _i in week for q in week[rng.randrange(len(week))] if q["outcome"] in {"WIN","LOSS"}]
  retained=[q for q in sample if q[key]=="RETAIN"]
  if retained and sample:vals.append(sum(q["outcome"]=="WIN" for q in retained)/len(retained)-sum(q["outcome"]=="WIN" for q in sample)/len(sample))
 vals.sort()
 return [vals[int(.025*len(vals))],vals[int(.975*len(vals))-1]]
bad=[r for r in out if r["wrong_complement_retains"]]
print(json.dumps({"version":VERSION,"research_only":True,"data_commit":PIN,"input_sha256":{p.name:digest(p) for p in [*sources,root/"schedule_2026.json"]},
 "parameters":{"holdout_weeks":sorted(WEEKS),"unconditional_original_side_win_threshold":P_MIN,"reverse_incorrect_1_minus_p_more_retains":len(bad),"normalized_edge_sensitivity_threshold":EDGE_MIN},
 "all":tally(out),"p_policy":disp(out,"policy"),"edge_sensitivity_not_selected":disp(out,"edge_policy"),
 "fixed_ui_gap_policy":disp(out,"ui_gap_policy"),
 "opposing_direction_subset_passed":tally([r for r in out if r["ui_opposite_gap"]]),
 "absolute_quarter_policy":disp(out,"absolute_quarter_policy"),
 "absolute_broad_policy":disp(out,"absolute_broad_policy"),
 "absolute_quarter_cluster_interval":cluster_interval(out,"absolute_quarter_policy"),
 "absolute_broad_cluster_interval":cluster_interval(out,"absolute_broad_policy"),
 "cluster_95_interval_policy_rate_minus_all_rate":cluster_interval(out),
 "cluster_95_interval_ui_gap_rate_minus_all_rate":cluster_interval(out,"ui_gap_policy"),
 "wrong_complement_misclassified":tally(bad),
 "groups":{g:{"all":tally(rr),"policy":disp(rr,"policy"),"fixed_ui_gap_policy":disp(rr,"ui_gap_policy")} for g in sorted(set(GROUPS.values())) if (rr:=[r for r in out if GROUPS.get(r["target"])==g])},
 "outcomes_excluded_by_identity_validation":dict(skipped)},indent=2))
