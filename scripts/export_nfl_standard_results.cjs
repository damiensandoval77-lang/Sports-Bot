/* The browser reads this public summary instead of transferring full CSV evidence. */
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
const {nflRows,nflGradeBuckets,nflDecisionScope}=require("../docs/dames-picks/results-watchlist.js");
require("../docs/dames-picks/feeds.js");
const {nflRequiresProviderEvent,nflFutureEvidenceVerified}=globalThis.DamesPicksModel;
function proofGroup(row,start){
 if(!nflRequiresProviderEvent(start))return "legacy";
 return nflFutureEvidenceVerified(row,start)?"supported":"withheld";
}
const dir=path.join(__dirname,"../docs/nfl/data");
const {readBytes}=require("./nfl_csv_storage.cjs");
const read=name=>readBytes(path.join(dir,name)).toString("utf8");
const base={schema:"NFL_FROZEN_STANDARD_DAY_STAT_V1",season:2026};
function build(){
 const names=["pp_graded_2026.csv","pp_grading_pending_2026.csv","schedule_2026.json","grading_health_2026.json"];
 const data=names.map(read);
 const buckets=new Map();
 for(const {day,stat,result,proof} of nflRows(data[0],data[1],JSON.parse(data[2]),proofGroup)){
  const key=JSON.stringify([day,stat,result]);
  if(!buckets.has(key))buckets.set(key,{day,stat,result,count:0,...(proof?{supported:0,withheld:0,legacy:0}:{})});
  if(proof)buckets.get(key)[proof]++;
  buckets.get(key).count++;
 }
 const snapshot={...base,status:"verified",input_sha256:Object.fromEntries(names.map((n,i)=>[n,crypto.createHash("sha256").update(data[i]).digest("hex")])),
  rows:[...buckets.keys()].sort().map(k=>buckets.get(k))};
 nflGradeBuckets(snapshot,JSON.parse(data[3]));
 if(!nflDecisionScope(snapshot.rows))throw Error("Invalid NFL evidence counts");
 return snapshot;
}
function output(){
 let snapshot;
 try{snapshot=build();}
 catch(e){
  // Do not block or modify the authoritative grade publisher. Explicitly
  // disable detail rather than carrying forward potentially stale filters.
  console.error("NFL grading detail unavailable:", e.message);
  snapshot={...base,status:"unavailable",rows:[]};
 }
 fs.writeFileSync(path.join(dir,"standard_results_breakdown_2026.json"),JSON.stringify(snapshot)+"\n");
}
if(require.main===module)output();
module.exports={build,proofGroup};
