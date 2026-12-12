"use strict";
// Research only. Never updates production grade, forecast or odds files.
const fs=require("node:fs"),vm=require("node:vm");
const VERSION="DS5_FORWARD_PASS_V1";
const STANDARD="NORMALIZED_EXACT_STANDARD_PRETIP_QUOTES_V1";
const FINALS="NORMALIZED_VERIFIED_FINALS_V1";
const trusted=new Set(["NBA_CDN_FINAL","ESPN_FINAL","NFL_OFFICIAL_FINAL","NFL_GAMEBOOK_FINAL"]);
const stamp=x=>typeof x==="string"&&/([zZ]|[+-]\d\d:?\d\d)$/.test(x)?Date.parse(x):NaN;
const key=r=>[r.sport,r.eventId,r.playerId,r.team,r.stat].join("|");
const num=x=>typeof x==="number"&&Number.isFinite(x);
const id=x=>typeof x==="string"&&x.length>0&&!x.includes("|");
function loadPolicy(bytes){
 const sandbox=vm.createContext({});
 vm.runInContext(bytes,sandbox,{timeout:1000});
 const p=sandbox.DamesPickPolicy;
 if(p?.version!==VERSION||typeof p.decision!=="function")throw Error("Unrecognized Pass policy");
 return p;
}
function eligible(q,now){
 const end=stamp(q.start),seen=stamp(q.quoteObservedAt),captured=stamp(q.captured);
 return ["NBA","NFL"].includes(q.sport)&&[q.eventId,q.providerEventId,q.quoteId,q.playerId,q.team,q.stat].every(id)&&
   q.source==="PrizePicks"&&q.marketTier==="standard"&&q.originalVerified===true&&q.eventMatched===true&&
   q.quoteOnly!==true&&num(q.line)&&num(q.projection)&&["MORE","LESS"].includes(q.direction)&&
   seen<=captured&&captured<=now&&now<end&&now-seen<=90*60000;
}
function freeze(feed,policy,now=new Date().toISOString()){
 if(feed?.scope!==STANDARD||!Array.isArray(feed.rows))throw Error("Missing exact standard quote contract");
 if(policy?.version!==VERSION||!Number.isFinite(stamp(now)))throw Error("Missing deployed policy or pretip capture time");
 const epoch=stamp(now),found=new Map(),conflicts=new Set(),excluded={unavailableOrStale:0,conflictingLatest:0};
 for(const r of feed.rows){
  if(!eligible(r,epoch)){excluded.unavailableOrStale++;continue}
  const k=key(r),p=found.get(k),q=stamp(r.quoteObservedAt),c=stamp(r.captured);
  if(!p||q>stamp(p.quoteObservedAt)||(q===stamp(p.quoteObservedAt)&&c>stamp(p.captured))){
   found.set(k,r);conflicts.delete(k);
  }else if(q===stamp(p.quoteObservedAt)&&c===stamp(p.captured)&&
    (r.quoteId!==p.quoteId||r.line!==p.line||r.direction!==p.direction||r.projection!==p.projection||
     r.providerEventId!==p.providerEventId||stamp(r.start)!==stamp(p.start)))conflicts.add(k);
 }
 excluded.conflictingLatest=conflicts.size;
 const rows=[];
 for(const [k,r] of found){
  if(conflicts.has(k))continue;
  const d=policy.decision(r,{now:epoch});
  if(!["lean","pass"].includes(d?.status))throw Error("Verified row has no decision");
  const hit=r.estimate;
  const topEligible=d.status==="lean"&&hit?.calibrated===true&&hit?.opponentAwareVerified===true&&
    num(hit.rate)&&hit.rate>=0&&hit.rate<=1&&hit.originalQuoteId===r.quoteId&&hit.side===r.direction&&hit.line===r.line;
  rows.push({sport:r.sport,eventId:r.eventId,providerEventId:r.providerEventId,quoteId:r.quoteId,
   playerId:r.playerId,team:r.team,stat:r.stat,start:r.start,captured:r.captured,quoteObservedAt:r.quoteObservedAt,
   line:r.line,projection:r.projection,direction:r.direction,policyDecision:d.status,passReason:d.code||null,topEligible});
 }
 rows.sort((a,b)=>key(a).localeCompare(key(b)));
 return {scope:"ORIGINAL_FROZEN_PASS_DECISIONS_V1",policy:VERSION,frozenAt:now,excluded,rows};
}
const empty=()=>({rows:0,wins:0,losses:0,pushes:0,voids:0,pending:0});
function add(bucket,outcome){bucket.rows++;bucket[outcome]++}
function rate(group){return group.wins+group.losses?group.wins/(group.wins+group.losses):null}
function settlement(r,candidates){
 if(!candidates?.length)return "pending";
 const sig=new Set(), idsBySource=new Map();
 for(const f of candidates){
  if(f.eventMapped!==true||f.finalVerified!==true||!trusted.has(f.source)||!id(f.sourceEventId)||
      !Number.isFinite(stamp(f.start))||stamp(f.start)!==stamp(r.start))continue;
  // Fantasy scores cannot be independently recovered from a partial box.
  if(r.sport==="NFL"&&/FANTASY|FPTS|FANTASY_SCORE/.test(r.stat)&&f.completeScoringVerified!==true)continue;
  let observed;
  if(f.status==="VOID"&&f.voidVerified===true&&f.actual==null)observed="void";
  else if(f.status==="PLAYED"&&num(f.actual)&&f.actual>=0)observed="actual:"+f.actual;
  if(!observed)continue;
  if(!idsBySource.has(f.source))idsBySource.set(f.source,new Set());
  idsBySource.get(f.source).add(f.sourceEventId);
  sig.add(observed);
 }
 if(sig.size!==1||[...idsBySource.values()].some(x=>x.size!==1))return "pending";
 const [x]=sig;
 if(x==="void")return "voids";
 const actual=Number(x.slice(7));
 if(actual===r.line)return "pushes";
 return (r.direction==="MORE"?actual>r.line:actual<r.line)?"wins":"losses";
}
function grade(snapshot,feed){
 if(snapshot?.scope!=="ORIGINAL_FROZEN_PASS_DECISIONS_V1"||snapshot.policy!==VERSION||
    !Array.isArray(snapshot.rows)||!Number.isFinite(stamp(snapshot.frozenAt))||
    feed?.scope!==FINALS||!Array.isArray(feed.rows))throw Error("Wrong or missing pretip/final contracts");
 const byKey=new Map(),found=new Set(),result={};
 for(const r of feed.rows){const k=key(r);if(!byKey.has(k))byKey.set(k,[]);byKey.get(k).push(r)}
 for(const r of snapshot.rows){
  const k=key(r),frozen=stamp(snapshot.frozenAt),cap=stamp(r.captured),seen=stamp(r.quoteObservedAt),tip=stamp(r.start);
  if(found.has(k)||!["lean","pass"].includes(r.policyDecision)||!id(r.quoteId)||!num(r.line)||
    !["MORE","LESS"].includes(r.direction)||!(seen<=cap&&cap<=frozen&&frozen<tip))throw Error("Invalid or repeated frozen record");
  found.add(k);
  const out=settlement(r,byKey.get(k));
  const addRow=label=>{
   const a=result[label]??={all:empty(),retained:empty(),passed:empty(),rankEligible:empty(),passReasons:{}};
   add(a.all,out);
   add(r.policyDecision==="pass"?a.passed:a.retained,out);
   if(r.topEligible===true)add(a.rankEligible,out);
   if(r.policyDecision==="pass"){
    const reason=["thin","stale","context"].includes(r.passReason)?r.passReason:"unknown";
    add(a.passReasons[reason]??=empty(),out);
   }
  };
  addRow(r.sport);addRow(r.sport+"|"+r.stat);
 }
 for(const a of Object.values(result)){
  for(const x of [a.all,a.retained,a.passed,a.rankEligible,...Object.values(a.passReasons)])x.hitRate=rate(x);
  a.retainedCoverage=a.retained.rows/a.all.rows;
  const denom=a.all.wins+a.all.losses;
  a.settledDecisionCoverage=denom?(a.retained.wins+a.retained.losses)/denom:null;
 }
 return {scope:"PAIRED_PASS_COVERAGE_RESEARCH_ONLY",policy:VERSION,frozen:found.size,
    originallyExcluded:snapshot.excluded,groups:result,productionGradingChanged:false};
}
if(require.main===module){
 const [mode,a,b]=process.argv.slice(2),read=f=>JSON.parse(fs.readFileSync(f,"utf8"));
 if(mode==="freeze"&&a&&b)console.log(JSON.stringify(freeze(read(a),loadPolicy(fs.readFileSync(b,"utf8"))),null,2));
 else if(mode==="grade"&&a&&b)console.log(JSON.stringify(grade(read(a),read(b)),null,2));
 else {console.error("Use freeze exact-quote-feed.json verified-live-dames_take.js or grade snapshot.json verified-finals.json");process.exitCode=2}
}
module.exports={freeze,grade,loadPolicy,VERSION,STANDARD,FINALS};
