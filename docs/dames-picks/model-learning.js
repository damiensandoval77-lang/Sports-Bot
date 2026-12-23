/* Attach only to the same player, event and captured threshold. Never edit saved grades. */
((root)=>{
"use strict";
const labels={A:"Base",B:"Form",C:"Matchup",D:"Role",E:"Blend"};
const valid=Number.isFinite,when=Date.parse;
const norm=s=>String(s||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
const num=n=>valid(n)?Number(n.toFixed(2)).toString():"—";
const pct=n=>valid(n)?Math.round(100*n)+"%":"—";
const stamp=s=>new Date(s).toLocaleString("en-US",{month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:"America/New_York"})+" ET";
function ok(q,now){
 return q&&labels[q.chosen]&&q.context&&Array.isArray(q.reasons)&&Object.keys(labels).every(k=>valid(q.models?.[k]))
  &&when(q.capture)<=when(q.saved)&&when(q.saved)<=now&&now<when(q.start)&&now<when(q.provider_start||q.start);
}
function matches(q,r,league,now){
 return ok(q,now)&&q.sport===league&&String(q.game)===String(r.game.id)&&when(q.start)===when(r.game.start)&&
 !["live","final"].includes(r.game.state)&&q.team===r.team&&
 (r.playerId?String(q.pid)===String(r.playerId):league==="NFL"&&!q.source_model&&norm(r.player)&&norm(r.player)===norm(q.player))&&
 [q.stat,q.label].includes(r.stat)&&r.line===q.line&&
 (r.line==null?valid(r.projection)&&Math.abs(r.projection-q.models.A)<.0001:when(r.capturedAt)===when(q.capture));
}
function decision(q,now,sourceContext=null){
 if(q.line==null)return "Projection only";
 const original=when(q.observed??q.capture),proof=root.DS5ModelCards?.learningLineObservation?.(q,sourceContext,now),
  observed=proof?.status==="current"?when(proof.observedAt):original,windowMs=q.sport==="NBA"?30*60000:12*3600000;
 if(proof?.status==="saved_only"||!(original<=when(q.capture)&&when(q.capture)<=now&&observed<=now&&now-observed<windowMs))return "Stale line";
 if(q.research_only===true||q.sport==="NBA"&&q.provider_start)return "Research only · not certified";
 if(q.reasons.length){const label=q.reasons.includes("availability")?"Availability hold":q.reasons.includes("calibration pending")?"Calibration pending":q.reasons.includes("experimental market")?"Experimental market":"PASS";return [label,...q.reasons.filter(r=>r!=="calibration pending")].join(" · ");}
 if(!valid(q.calibrated)||q.calibrated>1||q.calibrated<0)return "Calibration pending";
 if(q.calibrated<.56||![1,-1].includes(q.side))return "PASS · insufficient edge";
 return (q.side===1?"More":"Less")+" · "+pct(q.calibrated)+" calibrated";
}
// A display label must never control eligibility. Keep the full gate explicit.
function qualified(q,now,sourceContext=null){
 if(!ok(q,now)||!valid(q.line)||q.research_only===true||(q.sport==="NBA"&&q.provider_start)||q.reasons.length)return false;
 const observed=when(q.observed??q.capture),windowMs=q.sport==="NBA"?30*60000:12*3600000;
 return observed<=when(q.capture)&&when(q.capture)<=now&&now-observed<windowMs&&
  valid(q.calibrated)&&q.calibrated>=.56&&q.calibrated<=1&&[1,-1].includes(q.side);
}
function passedValidation(group){
 return group?.active===true&&group.validated===true&&group.status==="passed"&&
  group.protocol==="frozen_prospective_calibration_v1"&&
  [group.trial_id,group.mapping_digest].every(value=>typeof value==="string"&&/^[a-f0-9]{64}$/.test(value));
}
function validationProgress(q,report){
 if(report?.schema!=="DAMES_PREDICTION_VALIDATION_V1"||typeof q?.cohort!=="string")return null;
 const group=report.cohorts?.[q.cohort];
 if(!group||group.active!==true)return null;
 if(passedValidation(group))return "Validation passed on a frozen test of later games.";
 if(group.validated===true)return null;
 if(![group.train,group.train_games,group.holdout,group.holdout_games].every(n=>Number.isInteger(n)&&n>=0))return null;
 if(group.train<200||group.train_games<20)
  return "Validation: "+group.train+"/200 results and "+group.train_games+"/20 games saved. A separate future test follows.";
 const next=group.lifecycle?.next_action_detail;
 if(typeof next==="string"&&next.length>0&&next.length<=800)
  return "Validation: "+next+" "+group.holdout+" test predictions across "+group.holdout_games+" games.";
 return "Validation: "+(group.reason||"Waiting for the frozen test")+". "+group.holdout+" test predictions across "+group.holdout_games+" games.";
}
function evidenceSummary(report,market){
 const audit=report?.evidence_audit,row=audit?.markets?.[market],count=n=>Number.isInteger(n)&&n>=0;
 if(audit?.schema!=="DAMES_PREDICTION_EVIDENCE_AUDIT_V1"||audit.generated!==report.generated||
    audit.reconciliation?.state_counts_match_ledger!==true||audit.reconciliation?.published_counts_match!==true||
    !row||![row.records,row.settled,row.upcoming,row.excluded,row.pending,row.overdue,
     row.settled_with_quote,row.settled_without_quote].every(count)||
    row.records!==row.settled+row.upcoming+row.excluded+row.pending||row.overdue>row.pending||
    row.settled!==row.settled_with_quote+row.settled_without_quote)return [];
 const result=[row.settled+" settled forecasts · "+row.settled_with_quote+" with a saved line · "+
  row.settled_without_quote+" without a saved line.",
  row.excluded+" excluded records · "+row.pending+" awaiting verified finals · "+row.overdue+" overdue."];
 if(row.settled_without_quote)result.push("Forecasts without a saved line do not count as quoted prediction-validation examples.");
 const groups=Object.keys(row.active_calibration||{}).filter(key=>key.startsWith(market+"|")||key.startsWith("v1|"+market+"|"));
 if(groups.length===1){
  const progress=validationProgress({cohort:groups[0]},report.prediction_validation);
  if(progress)result.push(progress);
 }else if(groups.length>1)result.push(groups.length+" active probability sources are tested separately.");
 return result;
}
const methodVersion="frozen_market_method_selection_v1";
const methodFields=["sport","game","fixture","team","pid","stat","line","side","start","observed","capture","saved",
 "quote_id","source","source_model","bookmaker","period","scoring_rules","is_standard","provider_start","research_only","cohort",
 "probability_cohort","probability_side","probability_line","probability_model","probability_revision","revision",
 "chosen","models","p","calibrated","push_probability","reasons","context"];
const receiptFields=["cohort","trial_id","mapping_digest","assessment_digest","training_digest","plan_digest"];
const probability=n=>valid(n)&&n>=0&&n<=1;
const object=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
const hash=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
function sameValue(a,b){
 if(a===b)return true;
 if(Array.isArray(a)||Array.isArray(b))return Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((v,i)=>sameValue(v,b[i]));
 if(!object(a)||!object(b))return false;
 const keys=Object.keys(a);return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&sameValue(a[k],b[k]));
}
function methodCalibrationReceipt(q,report){
 const prospective=report?.prediction_validation,trial=prospective?.cohorts?.[q?.cohort],exposed=report?.calibration?.[q?.cohort];
 if(prospective?.schema!=="DAMES_PREDICTION_VALIDATION_V1"||prospective.protocol!=="frozen_prospective_calibration_v1"||
  prospective.generated!==report.generated||!passedValidation(trial)||!passedValidation(exposed)||
  trial.assessment_status!=="passed"||trial.training_evidence?.verified!==true||trial.pending!==0||
  !(trial.train>=200&&trial.train_games>=20&&trial.tested>=50&&trial.tested_games>=8)||
  !receiptFields.slice(1).every(k=>hash(trial[k])&&trial[k]===exposed[k]))return null;
 return Object.fromEntries(receiptFields.map(k=>[k,k==="cohort"?q.cohort:trial[k]]));
}
// A digest identifies evidence; it is not a signature. Recheck the original
// inputs, current calibration, exact contract and chosen-method arithmetic.
function selectionDecision(q,report,now=Date.now(),sourceContext=null){
 const selected=report?.method_selection,generated=when(report?.generated),limit=q?.sport==="NBA"?30*60000:12*3600000;
 if(report?.schema!=="DAMES_LEARNING_V1"||!Array.isArray(report.cards)||!report.cards.includes(q)||
  !(generated<=now&&now-generated<90*60000)||!qualified(q,now,sourceContext)||now-when(q.saved)>=90*60000||
  selected?.schema!=="DAMES_METHOD_SELECTION_V1"||selected.version!==methodVersion||selected.generated!==report.generated||
  !object(selected.decisions)||!object(selected.cohorts))return null;
 const currentLine=root.DS5ModelCards?.learningLineObservation?.(q,sourceContext,now);
 if(currentLine?.status==="saved_only")return null;
 const proof=methodCalibrationReceipt(q,report);
 if(!proof||!probability(q.p)||!probability(q.push_probability)||q.p+q.push_probability>1+1e-9||
  q.calibrated+q.push_probability>1+1e-9||q.period!=="full_game"||q.bookmaker!=="prizepicks"||q.is_standard!==true||
  q.probability_cohort!==q.cohort||q.probability_model!==q.chosen||q.probability_side!==q.side||q.probability_line!==q.line||
  !((q.models[q.chosen]-q.line)*q.side>0)||!Array.isArray(q.context?.flags)||q.context.flags.includes("availability"))return null;
 const contract={sport:q.sport,game:String(q.game),fixture:q.fixture??q.game,team:q.team,pid:String(q.pid),stat:q.stat,
  line:q.line,side:q.side,bookmaker:"prizepicks",period:q.period,quote_id:q.quote_id};
 const rows=Object.entries(selected.decisions).filter(([,d])=>object(d?.contract)&&
  Object.entries(contract).every(([k,v])=>d.contract[k]===v)&&when(d.contract.start)===when(q.start)&&when(d.contract.observed)===when(q.observed));
 if(rows.length!==1)return null;
 const [id,d]=rows[0],input={card:Object.fromEntries(methodFields.map(k=>[k,q[k]??null])),calibration:proof};
 const cohort=[q.sport,q.stat,q.cohort,q.revision||"-",q.probability_revision||"-","calibration:"+proof.mapping_digest,"calibrated"].join("|");
 if(!hash(id)||d.leg_id!==id||d.schema!=="DAMES_METHOD_DECISION_V1"||d.version!==methodVersion||d.generated!==report.generated||
  !hash(d.digest)||!hash(d.binding_digest)||!sameValue(d.input,input)||!sameValue(d.calibration_proof,proof)||d.cohort!==cohort||
  d.eligible!==true||!["model","market","blend"].includes(d.selected_method)||!probability(d.selected_probability)||
  d.selected_probability<.56||!probability(d.selected_push_probability)||d.selected_probability+d.selected_push_probability>1+1e-9||
  d.incumbent_probability!==q.calibrated)return null;
 if(d.selected_method==="model")return d.promoted===false&&d.selected_probability===q.calibrated&&
  d.selected_push_probability===q.push_probability?d:null;
 if(selected.enabled!==true)return null;
 const authority=selected.cohorts[cohort],seen=when(d.reference_observed_at),weight=d.blend_weight;
 if(authority?.validated!==true||authority.status!=="passed"||authority.research_only!==false||d.promoted!==true||
  authority.selected_method!==d.selected_method||!sameValue(authority.calibration_proof,proof)||
  !["model_version","assessment_digest","plan_digest"].every(k=>hash(d[k])&&authority[k]===d[k])||
  !(seen<=now&&now-seen<limit&&Math.abs(seen-when(q.observed))<=15*60000)||
  !Array.isArray(d.reference_quote_ids)||!d.reference_quote_ids.length||!d.reference_quote_ids.every(x=>typeof x==="string"&&x)||
  !probability(d.market_probability)||!probability(d.market_push_probability)||d.market_probability+d.market_push_probability>1+1e-9||
  !probability(weight))return null;
 const support=authority.support,scores=authority.scores,chosen=scores?.[d.selected_method];
 const baselines=d.selected_method==="blend"?["model","market"]:[0,1].includes(weight)?["model"]:["model","blend"];
 if(!object(support)||!Object.entries({samples:200,games:30,days:14}).every(([k,n])=>Number.isInteger(support[k])&&support[k]>=n)||
  ![...baselines,d.selected_method].every(k=>scores?.[k]?.samples===support.samples&&probability(scores[k].brier)&&valid(scores[k].log_loss)&&scores[k].log_loss>=0)||
  !valid(chosen.calibration_gap)||Math.abs(chosen.calibration_gap)>.05||
  !baselines.every(k=>valid(authority.difference_upper_bounds?.[k])&&authority.difference_upper_bounds[k]<-.001&&chosen.log_loss<scores[k].log_loss))return null;
 const expected=d.selected_method==="market"?d.market_probability:weight*q.calibrated+(1-weight)*d.market_probability;
 const push=d.selected_method==="market"?d.market_push_probability:weight*q.push_probability+(1-weight)*d.market_push_probability;
 return Math.abs(d.selected_probability-expected)<1e-12&&Math.abs(d.selected_push_probability-push)<1e-12?d:null;
}
function methodReceiptEqual(a,b){
 const keys=["schema","version","leg_id","contract","input","binding_digest","cohort","model_version","assessment_digest","plan_digest",
  "selected_method","selected_probability","selected_push_probability","incumbent_probability","market_probability","market_push_probability",
  "blend_weight","calibration_proof","reference_observed_at","reference_quote_ids"];
 return object(a)&&object(b)&&keys.every(k=>sameValue(a[k],b[k]));
}
// Index only fields already required by matches(). Every candidate still
// passes the full original identity, timing, threshold and capture predicate.
const exactLookupKey=(sport,game,team,pid,stat)=>JSON.stringify([sport,String(game),team,String(pid),stat]);
function buildLearningIndex(rows){
 const groups=new Map(),exact=new Map();
 const add=(map,key,q)=>{if(!map.has(key))map.set(key,[]);map.get(key).push(q);};
 for(const q of rows){
  add(groups,String(q.game),q);
  for(const stat of new Set([q.stat,q.label]))if(stat!==undefined)
   add(exact,exactLookupKey(q.sport,q.game,q.team,q.pid,stat),q);
 }
 return {groups,exact};
}
function indexedLearningCandidates(index,r,league){
 if(!r?.game)return [];
 return r.playerId&&r.stat!==undefined?
  index.exact.get(exactLookupKey(league,r.game.id,r.team,r.playerId,r.stat))||[]:
  index.groups.get(String(r.game.id))||[];
}
const api={buildLearningIndex,indexedLearningCandidates,ok,matches,decision,qualified,validationProgress,evidenceSummary,selectionDecision,methodReceiptEqual};
if(typeof module==="object"&&module.exports)module.exports=api;
if(!root.document)return;
const doc=root.document;
const make=(tag,text,cls)=>{const el=doc.createElement(tag);if(text!=null)el.textContent=text;if(cls)el.className=cls;return el;};
const p=t=>make("p",t);
let data=null,seen="",busy=false,requested=0,lineContext=null;
function updateLineContext(){lineContext=root.DS5ModelCards?.learningLineContext?.(data?.quote_currentness,Date.now())||null;}
let learningIndex=buildLearningIndex([]),byGame=learningIndex.groups,cardMembers=new Set();
const current=()=>data&&when(data.generated)<=Date.now()&&Date.now()-when(data.generated)<90*60000;
const version=()=>current()?data.generated:"";
function metrics(values,chosen){
 const row=make("div",null,"learn-grid");
 for(const [k,label] of Object.entries(labels)){
  const cell=make("div",null,chosen===k?"learn-active":"");
  cell.append(make("span",label),make("strong",num(values?.[k])));row.append(cell);
 }
 return row;
}
function context(q){
 const c=q.context,items=[];
 if(q.sport==="NBA"){
  items.push(num(c.minutes)+" min",c.lineup==="confirmed"?(c.starter?"Confirmed starter":"Confirmed bench"):pct(c.starter)+" weighted recent start rate",
   num(c.projected_possessions)+" possessions",num(c.close_minutes)+" min in close games vs "+num(c.blowout_minutes)+" in blowouts");
  if(c.vacated_minutes>0)items.push(num(c.vacated_minutes)+" teammate minutes out");
  if(c.back_to_back)items.push("Back-to-back");
  if(c.return_after_gap)items.push("Returning after a break");
  if(c.foul_risk>0)items.push("4+ fouls in "+pct(c.foul_risk)+" of recent games");
  for(const [key,v] of Object.entries(c.tracking||{}))items.push(num(v)+" "+key.replaceAll("_"," "));
 }else{
  if(valid(c.adot))items.push(num(c.adot)+" avg target depth",pct(c.air_share)+" air yard share",num(c.yards_after_catch)+" yards after catch per reception");
  if(valid(c.first_read_share))items.push(pct(c.first_read_share)+" first reads on charted targets");
  const trend=c.receiver_trend;
  if(trend?.last3&&trend.last5){
   const a=trend.last3,b=trend.last5;
   items.push("Targets per game over last 3 vs last 5 · "+num(a.targets_per_game)+" vs "+num(b.targets_per_game));
   if(valid(a.target_share)&&valid(b.target_share))items.push("Target share "+pct(a.target_share)+" vs "+pct(b.target_share));
   if(valid(a.yards_per_target)&&valid(b.yards_per_target))items.push("Yards per target "+num(a.yards_per_target)+" vs "+num(b.yards_per_target));
   if(valid(a.yards_per_route_run)&&valid(b.yards_per_route_run))items.push("Yards per route run "+num(a.yards_per_route_run)+" vs "+num(b.yards_per_route_run));
   else items.push("Route counts unavailable");
  }
  if(valid(c.route_participation))items.push(pct(c.route_participation)+" route participation",num(c.targets_per_route)+" targets per route");
  if(c.expected_carries>0)items.push(num(c.expected_carries)+" expected carries");
  if(c.red_zone_touches)items.push(c.red_zone_touches+" recent red zone carries and targets");
  if(valid(c.field_goal_attempt_probability))items.push(pct(c.field_goal_attempt_probability)+" estimated chance of an FG attempt");
  if(valid(c.explosive_probability))items.push(pct(c.explosive_probability)+" of qualifying simulations reached 20 yards");
  if(c.stadium)items.push(c.stadium);
  if(valid(c.wind_mph))items.push(num(c.wind_mph)+" mph wind",num(c.temperature_f)+" °F");
  else if(c.roof==="outdoors")items.push("No current weather");
 }
 return p(items.join(" · "));
}
function forecast(q,full=false){
 const block=make("section",null,"learn-forecast");
 const title=full?q.player+" · "+q.team+" · "+stamp(q.start):q.label||root.DamesToday?.displayMarket(q.stat)||q.stat;
 block.append(make("strong",title),metrics(q.models,q.chosen));
 if(q.line!=null){
  const move=q.movement;
  block.append(p("Line "+num(q.line)+" · "+reportedDecision(q,Date.now())));
  const progress=validationProgress(q,data?.prediction_validation);
  if(progress)block.append(p(progress));
  if(move?.snapshots>1)block.append(p("First saved "+num(move.open)+" → "+num(move.latest)+" across "+move.snapshots+" captures"));
  if(q.context.flags.includes("experimental market"))block.append(p("Experimental projection. Base uses historical results."));
 }
 if(full)block.append(context(q));
 return block;
}
function resolve(r,league){
 if(!current())return;
 const now=Date.now(),match=indexedLearningCandidates(learningIndex,r,league).filter(q=>matches(q,r,league,now));
 if(match.length===1)return match[0];
}
function calibrationVerified(q){
 const calibration=data?.calibration,report=data?.prediction_validation,group=calibration?.[q?.cohort],trial=report?.cohorts?.[q?.cohort];
 return !!(current()&&q&&cardMembers.has(q)&&ok(q,Date.now())&&
  typeof q.cohort==="string"&&calibration&&typeof calibration==="object"&&!Array.isArray(calibration)&&
  Object.hasOwn(calibration,q.cohort)&&report?.schema==="DAMES_PREDICTION_VALIDATION_V1"&&
  report.generated===data.generated&&
  passedValidation(group)&&passedValidation(trial)&&
  group.trial_id===trial.trial_id&&group.mapping_digest===trial.mapping_digest);
}
function currentSelection(q,now=Date.now()){
 return current()?selectionDecision(q,data,now,lineContext):null;
}
function effectiveProbability(q,now=Date.now()){
 if(!calibrationVerified(q)||!probability(q.calibrated)||!probability(q.push_probability)||q.calibrated+q.push_probability>1+1e-9)return null;
 const selected=currentSelection(q,now),promoted=selected?.promoted===true;
 return {probability:promoted?selected.selected_probability:q.calibrated,
  push:promoted?selected.selected_push_probability:q.push_probability,
  kind:promoted?"method_selected":"calibrated",method:promoted?selected.selected_method:"model",
  label:promoted?selected.selected_method==="market"?"Validated market":"Validated blend":"Calibrated",
  qualified:qualified(q,now,lineContext),method_decision:promoted?selected:null};
}
function methodForLeg(leg,now=Date.now()){
 if(!current()||!leg)return null;
 const rows=(byGame.get(String(leg.game))||[]).filter(q=>q.sport===leg.sport&&String(q.pid)===String(leg.pid??leg.player_id)&&
  q.team===leg.team&&q.stat===leg.stat&&q.line===leg.line&&q.side===leg.side&&when(q.start)===when(leg.start)&&
  when(q.observed)===when(leg.observed)&&q.quote_id===leg.quote_id);
 if(rows.length!==1)return null;
 const selected=currentSelection(rows[0],now);
 return selected?.promoted===true&&selected.leg_id===leg.leg_id?selected:null;
}
function reportedDecision(q,now=Date.now()){
 const effective=effectiveProbability(q,now);
 if(effective?.kind==="method_selected")return (q.side===1?"More":"Less")+" · "+pct(effective.probability)+" "+effective.label.toLowerCase();
 return decision(calibrationVerified(q)?q:{...q,calibrated:null},now,lineContext);
}
function reportedQualified(q,now=Date.now()){
 return calibrationVerified(q)&&qualified(q,now,lineContext);
}
function attach(el,group,league){
 const rows=group.records.map(r=>resolve(r,league)).filter(Boolean);
 if(!rows.length)return;
 const section=make("details",null,"learn-panel");
 section.append(make("summary","Compare forecasts"),context(rows[0]));
 for(const q of rows)section.append(forecast(q));
 section.append(p("The highlighted model is in use. The blend learns from past errors."));
 (el.querySelector(".simple-card-details")||el).append(section);
}
function render(){
 const anchor=doc.querySelector("#app-results #ds5-official-results");
 const league=root.DS5DashboardSource?.()?.league;
 if(!anchor||!["NBA","NFL"].includes(league))return;
 const key=league+version()+":"+data?.cards.filter(q=>q.sport===league&&ok(q,Date.now())).length;
 let disclosure=doc.getElementById("learning-results"),area=disclosure?.querySelector(".learn-results-body");
 if(area&&seen===key)return;
 seen=key;
 if(!area){
  disclosure=make("details",null,"learn-panel learn-results simple-disclosure simple-secondary-section");disclosure.id="learning-results";
  area=make("div",null,"learn-results-body");disclosure.append(make("summary",league+" model comparison"),area);
  (doc.getElementById("app-results-research")||anchor.parentElement).append(disclosure);
 }
 disclosure.querySelector("summary").textContent=league+" model comparison";
 const previous=area.querySelector("select")?.value;
 area.replaceChildren();
 if(!current()){area.append(p("Awaiting a current model update. Saved results are unchanged."));return;}
 const rows=data.cards.filter(q=>q.sport===league&&ok(q,Date.now()));
 const markets=Object.keys(data.markets).filter(k=>k.startsWith(league+" ")).sort();
 const keys=markets.filter(k=>rows.some(q=>k===league+" "+q.stat));
 const count=rows.filter(q=>q.line!=null).length;
 const calibrated=rows.filter(q=>!q.research_only&&!(q.sport==="NBA"&&q.provider_start)&&valid(q.calibrated)&&calibrationVerified(q)).length;
 area.append(p(rows.length+" upcoming forecasts · "+count+" with lines · "+calibrated+" calibrated"));
 const coverage=Object.entries(data.coverage||{}).filter(([k])=>k.startsWith(league+" "));
 const total=field=>coverage.reduce((n,[,c])=>n+(c[field]||0),0);
 const matched=total("matched_line_and_forecast"),unavailable=total("unavailable_inputs"),conflicts=total("conflicts");
 if(matched)area.append(p(matched+" matching lines and player forecasts were combined."));
 if(unavailable)area.append(p(unavailable+" inputs excluded by availability or model requirements."));
 if(conflicts)area.append(p(conflicts+" conflicting observations withheld."));
 if(data.issues.length||data.counts.overdue)area.append(p("Some observations or finals are delayed. Missing evidence stays out of training."));
 if(league==="NBA"&&data.minutes){const m=data.minutes;
  area.append(p("Minutes test across "+m.samples+" later player games. Average miss was "+num(m.mae)+" minutes vs "+num(m.prior_five_mae)+" for the five-game average."));
 }
 if(!markets.length)return;
 area.append(p("Base is the reference projection. Form uses recent games, Matchup adjusts for the opponent, Role estimates opportunities and Blend combines the four."));
 const sel=make("select");sel.setAttribute("aria-label","Compare models by market");
 for(const key of [...keys,...markets.filter(k=>!keys.includes(k))]){
  const text=key.slice(4),sample=rows.find(r=>r.stat===text);
  sel.add(new Option(sample?.label||root.DamesToday?.displayMarket(text)||text,key));
 }
 const preferred=markets.includes(previous)?previous:league==="NBA"?"NBA PTS":"NFL REC_YDS";
 if(keys.includes(preferred))sel.value=preferred;
 const body=make("div");
 area.append(sel,body);
 function draw(){
  const s=data.markets[sel.value],c=s.comparison;
  body.replaceChildren(p("Selected model · "+labels[s.selected]+" · "+s.reason));
  for(const line of evidenceSummary(data,sel.value))body.append(p(line));
  if(s.errors)body.append(p(s.errors+" earlier verified errors inform this market’s blend."));
  if(league==="NBA"&&data.nba_frozen_probability_review?.research_only===true){
   const stat=sel.value.slice(4);
   const groups=Object.entries(data.nba_frozen_probability_review.groups||{}).filter(([k])=>k.split("|")[0]===stat);
   if(groups.length){
    const count=groups.reduce((sum,[,g])=>sum+g.samples,0);
    body.append(p("Frozen probability check · "+count+" verified results. Each model and probability source is evaluated separately."));
    if(!groups.some(([,g])=>g.validated))body.append(p("Calibration pending · "+[...new Set(groups.map(([,g])=>g.reason))].join(" · ")+"."));
   }
  }
  if(s.samples)body.append(p("Average error across "+s.samples+" frozen forecasts in "+s.games+" games. Lower is better."),metrics(s.mae,s.selected));
  else body.append(p("Awaiting the first verified finals. New models need at least 200 training examples and 50 later results across separate games."));
  const score=v=>v.wins+" wins, "+v.losses+" losses, "+v.pushes+" pushes, "+v.skipped+" skipped";
  if(c.lines)body.append(p("All leans · "+score(c.unfiltered)),p("With PASS · "+score(c.filtered)));
  const picks=rows.filter(q=>league+" "+q.stat===sel.value).sort((a,b)=>when(a.start)-when(b.start)||a.player.localeCompare(b.player));
  if(!picks.length)return;
  const more=make("details");more.append(make("summary","Upcoming players ("+picks.length+")"));
  more.addEventListener("toggle",()=>{if(more.open&&more.childElementCount===1)for(const q of picks)if(ok(q,Date.now()))more.append(forecast(q,true));});
  body.append(more);
 }
 sel.addEventListener("change",draw);draw();
 area.append(p("Updated "+stamp(data.generated)+" · Game data from hoopR, ESPN, nflverse and FTN. Weather from NWS or Open-Meteo when available."));
}
async function refresh(){
 if(busy||doc.hidden||Date.now()-requested<240000)return;
 requested=Date.now();busy=true;
 try{
  const res=await fetch("../model_learning.json",{cache:"no-cache",signal:AbortSignal.timeout(16000)});
  if(!res.ok)throw Error("unavailable");
  const d=await res.json();
  if(d?.schema!=="DAMES_LEARNING_V1"||!Array.isArray(d.cards)||!d.markets||!d.counts||!Array.isArray(d.issues)||!Number.isFinite(when(d.generated))||when(d.generated)>Date.now())return;
  if(data&&when(d.generated)<=when(data.generated))return;
  const rows=d.cards.filter(q=>ok(q,Date.now()));
  learningIndex=buildLearningIndex(rows);byGame=learningIndex.groups;cardMembers=new Set(rows);
  data={...d,cards:rows};
  updateLineContext();
  doc.dispatchEvent(new CustomEvent("dames:reports-updated",{detail:{source:"model-learning",generated:d.generated}}));
  root.DamesToday?.refresh();
 }catch{if(!data)requested=0;}finally{busy=false;render();}
}
root.DS5Learning={attach,resolve,decision:reportedDecision,qualified:reportedQualified,calibrationVerified,version,
 effectiveProbability,selectionDecision:currentSelection,methodForLeg,methodReceiptEqual};
for(const event of ["ds5:data-updated","ds5:view-changed"])doc.addEventListener(event,()=>queueMicrotask(render));
doc.addEventListener("ds5:market-cache-updated",()=>{updateLineContext();seen="";queueMicrotask(render);});
doc.addEventListener("visibilitychange",()=>{if(!doc.hidden){render();refresh();}});
setInterval(()=>{if(!doc.hidden){render();refresh();}},60000);
refresh();
})(typeof window!=="undefined"?window:globalThis);
