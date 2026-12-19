// Descriptive NBA probability rank audit. No network, wagers, or production changes.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

function summarizeBand(bins,lo,hi) {
  const chosen=bins.filter(b=>b.lower>=lo&&b.upper<=hi);
  const samples=chosen.reduce((s,b)=>s+b.samples,0);
  if(!samples)return {samples:0,mean_probability:null,observed_hit_rate:null,overconfidence_gap:null,bins:[]};
  const weighted=key=>chosen.reduce((s,b)=>s+b.samples*b[key],0)/samples;
  const mean=weighted("mean_probability"),hit=weighted("observed_hit_rate");
  const round=x=>Math.round(x*1e6)/1e6;
  return {samples,mean_probability:round(mean),observed_hit_rate:round(hit),overconfidence_gap:round(mean-hit),bins:chosen.map(b=>({lower:b.lower,upper:b.upper,samples:b.samples,games:b.games}))};
}

function audit(report) {
  const keys=["AST","PRA","PTS","REB"].map(s=>`v1|NBA ${s}|A`);
  const rows=keys.map(key=>{
    const c=report?.calibration?.[key],r=c?.retrospective?.reliability;
    const bins=r?.bins;
    const unavailable=reason=>({cohort:key,status:"unavailable",reason});
    if(!r||r.diagnostic_only!==true||!Array.isArray(bins)||!bins.length)return unavailable("missing retrospective reliability evidence");
    if(!Number.isInteger(r.samples)||r.samples<=0||bins.some(b=>!b||![b.lower,b.upper,b.mean_probability,b.observed_hit_rate].every(x=>typeof x==="number"&&Number.isFinite(x)&&x>=0&&x<=1)||b.lower>=b.upper||!Number.isInteger(b.samples)||b.samples<=0||!Number.isInteger(b.games)||b.games<=0||b.games>b.samples||b.mean_probability<b.lower-1e-6||b.mean_probability>b.upper+1e-6))return unavailable("invalid reliability evidence");
    const sorted=[...bins].sort((a,b)=>a.lower-b.lower);
    if(sorted.some((b,i)=>i>0&&b.lower<sorted[i-1].upper-1e-8)||sorted.reduce((s,b)=>s+b.samples,0)!==r.samples)return unavailable("overlap or incomplete sample accounting");
    if(sorted.some(b=>[.5,.7].some(x=>b.lower<x-1e-8&&b.upper>x+1e-8)))return unavailable("band threshold crosses a saved bin");
    const moderate=summarizeBand(sorted,.5,.7),high=summarizeBand(sorted,.7,1);
    const comparable=moderate.samples>0&&high.samples>0;
    return {cohort:key,status:comparable?"observed":"insufficient_band_evidence",historical_samples:r.samples,historical_games:r.games,prospective_status:c.status,moderate,high,high_minus_moderate_hit_rate:comparable?Math.round((high.observed_hit_rate-moderate.observed_hit_rate)*1e6)/1e6:null,observed_rank_inversion:comparable?high.observed_hit_rate<moderate.observed_hit_rate:null};
  });
  return {schema:"NBA_PROBABILITY_RANK_AUDIT_V1",source_generated_at:report?.generated??null,research_only:true,applied_to_picks:false,provider_requests:0,notes:["Descriptive retrospective exact-cohort bins only; not daily top-k or Goblin results.","Shared games and repeated players reduce independence. Bin game counts cannot be summed.","Do not use this audit to choose a live probability threshold, change frozen records, or promote a method."],rows};
}

function selfTest() {
  const assert=(ok,msg)=>{if(!ok)throw new Error(msg)};
  const bin=(lower,upper,samples,mean_probability,observed_hit_rate)=>({lower,upper,samples,mean_probability,observed_hit_rate,games:1});
  const make=bins=>({calibration:{"v1|NBA PTS|A":{status:"collecting_future_decisions",retrospective:{reliability:{diagnostic_only:true,samples:bins.reduce((s,b)=>s+b.samples,0),games:3,bins}}}}});
  const bins=[bin(.5,.6,10,.55,.6),bin(.6,.7,30,.65,.8),bin(.7,.8,20,.75,.4),bin(.8,.9,10,.85,.3)];
  let row=audit(make(bins)).rows.find(r=>r.cohort.includes("PTS"));
  assert(row.moderate.samples===40&&row.high.samples===30,"band counts");
  assert(row.moderate.observed_hit_rate===.75&&row.high.observed_hit_rate===.366667,"weighted hit rates");
  assert(row.high.overconfidence_gap===.416667&&row.observed_rank_inversion===true,"gap and inversion");
  assert(audit(make([...bins,bins[0]])).rows.find(r=>r.cohort.includes("PTS")).status==="unavailable","overlap");
  assert(audit(make([bin(.6,.8,10,.7,.6)])).rows.find(r=>r.cohort.includes("PTS")).status==="unavailable","split bin");
  assert(audit(make([bins[0]])).rows.find(r=>r.cohort.includes("PTS")).observed_rank_inversion===null,"missing high band");
  assert(audit({}).rows.every(r=>r.status==="unavailable"),"missing evidence");
  const bad=make(bins);bad.calibration["v1|NBA PTS|A"].retrospective.reliability.samples++;
  assert(audit(bad).rows.find(r=>r.cohort.includes("PTS")).status==="unavailable","sample reconciliation");
  return "8 assertions passed";
}

export { audit, selfTest };
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv[2] === "--self-test") console.log(selfTest());
  else console.log(JSON.stringify(audit(JSON.parse(readFileSync(process.argv[2] || new URL("../docs/model_learning.json", import.meta.url), "utf8"))), null, 2));
}
