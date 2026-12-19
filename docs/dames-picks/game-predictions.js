/* Independent full-game forecasts. Reads the published report; no odds-provider calls. */
((root)=>{
 "use strict";
 const SCHEMA="DAMES_GAME_PREDICTIONS_V1",EVIDENCE_SCHEMA="DAMES_GAME_EVIDENCE_REPORT_V1",FRESH_MS=2*60*60*1000;
 const sports=new Set(["NBA","NFL"]),markets=["moneyline","spread","total"],marketNames={moneyline:"Moneyline",spread:"Spread",total:"Total"};
 const teams={NBA:new Set("ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS".split(" ")),
  NFL:new Set("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LA LAC LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(" "))};
 const aliases={NBA:{GS:"GSW",NY:"NYK",NO:"NOP",SA:"SAS",UTAH:"UTA",PHO:"PHX",BRK:"BKN",WSH:"WAS"},NFL:{LAR:"LA",JAC:"JAX",WSH:"WAS"}};
 const finite=x=>typeof x==="number"&&Number.isFinite(x),count=x=>Number.isSafeInteger(x)&&x>=0,prob=x=>finite(x)&&x>=0&&x<=1;
 const clean=x=>typeof x==="string"?x.trim():"";
 const stamp=x=>typeof x==="string"&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})$/.test(x)?Date.parse(x):NaN;
 const id=x=>(typeof x==="string"||Number.isSafeInteger(x))&&String(x).trim()?String(x).trim():"";
 const code=(sport,value)=>{const raw=clean(value).toUpperCase(),valueCode=aliases[sport]?.[raw]||raw;return teams[sport]?.has(valueCode)?valueCode:"";};
 const number=(x,digits=1)=>finite(x)?x.toFixed(digits):"—";
 const percent=x=>prob(x)?(100*x).toFixed(1)+"%":"—";
 const signed=x=>finite(x)?(x>0?"+":"")+x.toFixed(1):"—";
 const clock=value=>new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(stamp(value))+" ET";
 const reportValid=(data,now)=>data?.schema===SCHEMA&&finite(now)&&finite(stamp(data.generated_at))&&stamp(data.generated_at)<=now&&Array.isArray(data.games);
 const currentReport=(data,now)=>reportValid(data,now)&&now-stamp(data.generated_at)<=FRESH_MS;
 function projectionView(value){
  if(!value||!["home_score","away_score","total","home_margin"].every(k=>finite(value[k]))||
   value.home_score<0||value.away_score<0||value.home_score>300||value.away_score>300||
   Math.abs(value.home_score+value.away_score-value.total)>.05||Math.abs(value.home_score-value.away_score-value.home_margin)>.05)return null;
  return {home_score:value.home_score,away_score:value.away_score,total:value.total,home_margin:value.home_margin};
 }
 function probabilitiesView(value){
  if(!value||![value.home_win,value.away_win,value.tie].every(prob)||Math.abs(value.home_win+value.away_win+value.tie-1)>.0001)return null;
  return {home_win:value.home_win,away_win:value.away_win,tie:value.tie};
 }
 function rangeView(value){return Array.isArray(value)&&value.length===2&&value.every(finite)&&value[0]<=value[1]?[...value]:null;}
 function cohortPassed(cohort,sport,market,model){
  return cohort?.sport===sport&&cohort.market===market&&cohort.model===model&&cohort.active===true&&
   cohort.status==="passed"&&cohort.validated===true&&cohort.promotion_authorized===true;
 }
 function resolve(data,game,sport,now=Date.now()){
  if(!sports.has(sport)||!reportValid(data,now)||!game||!id(game.id??game.game_id))return null;
  const start=stamp(game.start),home=code(sport,game.home_code||game.home),away=code(sport,game.away_code||game.away);
  if(!finite(start)||!home||!away||home===away||(game.sport&&game.sport!==sport))return null;
  // IDs have different provider namespaces. An exact ordered fixture and time
  // must be unique even when an ID matches; conflicts never depend on row order.
  const matches=data.games.filter(row=>row?.sport===sport&&id(row.game_id)&&stamp(row.start)===start&&
   code(sport,row.home)===home&&code(sport,row.away)===away);
  if(matches.length!==1)return null;
  const row=matches[0],captured=stamp(row.captured_at),started=start<=now||["live","final","in","post"].includes(game.state||game.status);
  // A scheduled row can cross tipoff before the next publisher run. Only the
  // independently frozen original may survive that clock transition; the
  // latest score must never be relabeled as the original pregame receipt.
  if(started&&row.forecast_kind==="current"){
   const original=row.original_forecast,originalCapture=stamp(original?.captured_at);
   if(!original||original.forecast_kind!=="saved_pregame"||original.sport!==sport||
    id(original.game_id)!==id(row.game_id)||stamp(original.start)!==start||
    code(sport,original.home)!==home||code(sport,original.away)!==away||
    !finite(captured)||captured>stamp(data.generated_at)||captured>=start||
    !finite(originalCapture)||originalCapture>captured)return null;
   return resolve({...data,games:[original]},game,sport,now);
  }
  if(!finite(captured)||captured>stamp(data.generated_at)||captured>now||captured>=start||
   !["current","saved_pregame"].includes(row.forecast_kind)||started&&row.forecast_kind!=="saved_pregame")return null;
  if(!started&&(!currentReport(data,now)||now-captured>FRESH_MS))return null;
  const result={sport,home,away,start:row.start,captured_at:row.captured_at,generated_at:data.generated_at,started,kind:row.forecast_kind,row};
  if(!["ready","saved"].includes(row.status))return {...result,status:"unavailable"};
  const projection=projectionView(row.projection);
  if(!projection||!clean(row.model))return null;
  const validation={};
  for(const market of markets){
   const cohort=row.validation?.[market]||data.evidence?.validation?.cohorts?.[[sport,market,row.model].join("|")];
   validation[market]=currentReport(data,now)&&!row.availability_hold&&cohortPassed(cohort,sport,market,row.model);
  }
  return {...result,status:"ready",projection,probabilities:probabilitiesView(row.probabilities),
   ranges:Object.fromEntries(["home_score_80","away_score_80","total_80","home_margin_80"].map(key=>[key,rangeView(row.ranges?.[key])])),
   validation,label:markets.every(m=>validation[m])?"Future tests passed":"Research estimate"};
 }
 function compactView(value){
  if(value?.status!=="ready")return null;
  const prefix=value.started?"Pregame":"Model",p=value.projection;
  return {text:prefix+" "+Math.round(p.away_score)+"–"+Math.round(p.home_score)+" · "+(value.label==="Research estimate"?"Research":"Tested"),
   accessible:prefix+" score estimate: "+value.away+" "+number(p.away_score)+", "+value.home+" "+number(p.home_score)+". "+value.label+"; probabilities are uncalibrated.",
   captured_at:value.captured_at};
 }
 function comparisonView(value,forecast,now){
  const observed=stamp(value?.observed_at),captured=stamp(value?.captured_at),start=stamp(forecast.start);
  if(!markets.includes(value?.market)||!clean(value.book)||!finite(observed)||!finite(captured)||observed>captured||
   captured>now||captured>stamp(forecast.generated_at)||captured>=start)return null;
  if(value.market!=="moneyline"&&!finite(value.line))return null;
  const sides=value.market==="total"?["over","under"]:["away","home"],outcomes=[];
  for(const side of sides){
   const o=value.outcomes?.[side];
   if(!o||![o.win_probability,o.push_probability,o.loss_probability].every(prob)||
    Math.abs(o.win_probability+o.push_probability+o.loss_probability-1)>.0001)continue;
   const label=side==="home"?forecast.home:side==="away"?forecast.away:side==="over"?"Over":"Under";
   const line=value.market==="spread"?signed(side==="home"?value.line:-value.line):value.market==="total"?number(value.line):"";
   const priced=value.paired_prices===true&&finite(o.decimal_odds)&&o.decimal_odds>1;
   outcomes.push({label:[label,line].filter(Boolean).join(" "),model:prob(o.conditional_win_probability)?o.conditional_win_probability:null,
    market:priced&&prob(o.market_no_vig_probability)?o.market_no_vig_probability:null,
    ev:priced&&finite(o.expected_profit_per_unit)?o.expected_profit_per_unit:null,push:o.push_probability});
  }
  return outcomes.length===2?{market:value.market,book:value.book,observed_at:value.observed_at,outcomes}:null;
 }
 function evidenceView(data,now=Date.now()){
  if(!reportValid(data,now))return null;
  const e=data.evidence;
  if(e?.schema!==EVIDENCE_SCHEMA||stamp(e.generated)!==stamp(data.generated_at))return null;
  const performance=[],marketRows=[],cohorts=[];
  for(const [key,row] of Object.entries(e.projection_accuracy||{})){
   const [sport,model,...extra]=key.split("|");
   if(!sports.has(sport)||!model||extra.length||!count(row?.games))continue;
   const metric=name=>row.games>0&&finite(row[name])&&row[name]>=0?row[name]:null;
   const hasWinner=[row.winner_wins,row.winner_losses,row.winner_pushes].every(count)&&row.winner_wins+row.winner_losses+row.winner_pushes===row.games;
   performance.push({sport,model,games:row.games,score_mae:metric("score_mae"),margin_mae:metric("margin_mae"),total_mae:metric("total_mae"),
    winner:hasWinner?{wins:row.winner_wins,losses:row.winner_losses,pushes:row.winner_pushes,
     hit_rate:row.winner_wins+row.winner_losses?row.winner_wins/(row.winner_wins+row.winner_losses):null}:null});
  }
  for(const [key,row] of Object.entries(e.markets||{})){
   const [sport,market,model,...extra]=key.split("|");
   if(!sports.has(sport)||!markets.includes(market)||!model||extra.length||![row?.games,row?.wins,row?.losses,row?.pushes].every(count)||
    row.wins+row.losses+row.pushes!==row.games)continue;
   marketRows.push({sport,market,model,games:row.games,wins:row.wins,losses:row.losses,pushes:row.pushes,
    hit_rate:row.wins+row.losses?row.wins/(row.wins+row.losses):null});
  }
  for(const [key,row] of Object.entries(e.validation?.cohorts||{})){
   const [sport,market,model,...extra]=key.split("|");
   if(!sports.has(sport)||!markets.includes(market)||!model||extra.length||row?.sport!==sport||row.market!==market||row.model!==model||row.active!==true)continue;
   const progress=name=>count(row[name])?row[name]:null;
   cohorts.push({sport,market,model,status:clean(row.status),passed:currentReport(data,now)&&cohortPassed(row,sport,market,model),
    train_games:progress("train_games"),train_dates:progress("train_dates"),future_games:progress("future_games"),
    future_resolved:progress("future_resolved"),future_scoreable:progress("future_scoreable"),future_dates:progress("future_dates")});
  }
  const counts=Object.fromEntries(["frozen_forecasts","settled","pending_final","overdue"].map(key=>[key,count(e.counts?.[key])?e.counts[key]:null]));
  const requirements=Object.fromEntries(["train_games","train_dates","future_games","future_scoreable_games","future_dates"].map(key=>[key,count(e.validation?.requirements?.[key])?e.validation.requirements[key]:null]));
  return {performance,markets:marketRows,cohorts,counts,requirements,generated_at:data.generated_at,stale:!currentReport(data,now)};
 }
 function element(doc,tag,cls,text){const node=doc.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=String(text);return node;}
 function renderDetail(doc,value,now=Date.now()){
  const node=(tag,cls,text)=>element(doc,tag,cls,text),section=node("section","game-prediction ds5-game-lines-section");
  section.setAttribute("aria-label","Independent game forecast");
  if(value?.status!=="ready"){
   section.append(node("h3","","Game prediction"),node("p","game-prediction-note",value?.started?"No saved pregame forecast is available for this matchup.":"An independent game forecast is not available for this matchup yet."));return section;
  }
  const p=value.projection,head=node("div","game-prediction-head"),score=node("div","game-prediction-score");
  head.append(node("h3","",value.started?"Saved pregame prediction":"Game prediction"),node("span","game-prediction-badge",value.label));
  for(const [team,points] of [[value.away,p.away_score],[value.home,p.home_score]]){
   const side=node("div","game-prediction-side");side.append(node("span","",team),node("strong","",number(points)));score.append(side);
  }
  section.append(head,score);
  const list=node("dl","game-prediction-metrics");
  function metric(label,text,market){
   const box=node("div","");box.append(node("dt","",label),node("dd","",text));
   if(market)box.append(node("small","",value.validation[market]?"Future test passed":"Research estimate"));list.append(box);
  }
  metric("Model win probability",value.probabilities?[value.away+" "+percent(value.probabilities.away_win),value.home+" "+percent(value.probabilities.home_win),
   ...(value.sport==="NFL"?["Tie "+percent(value.probabilities.tie)]:[])].join(" · "):"Unavailable","moneyline");
  metric("Fair home handicap",value.home+" "+signed(-p.home_margin),"spread");
  metric("Model game total",number(p.total),"total");section.append(list);
  const range=value.ranges.total_80;
  if(range)section.append(node("p","game-prediction-note","80% model total range: "+number(range[0],0)+"–"+number(range[1],0)+". Range coverage and probabilities are uncalibrated."));
  else section.append(node("p","game-prediction-note","Win probabilities are uncalibrated model estimates."));
  const notes=[];
  if(value.sport==="NBA"){
   const availability=[value.away,value.home].map(team=>value.row.features?.teams?.[team]?.availability);
   if(availability.some(a=>a?.lineup?.status!=="confirmed"))notes.push("Starting lineups are unconfirmed.");
   if(availability.some(a=>a?.status!=="verified_report"))notes.push("Injury availability is incomplete.");
  }else{
   const qb=value.row.features?.quarterback;
   const confirmed=new Set(["confirmed_recent_primary","confirmed_change_historical_adjustment","confirmed_change_insufficient_history"]);
   if([qb?.away,qb?.home].some(q=>!confirmed.has(q?.status)))notes.push("Starting quarterbacks are unconfirmed.");
  }
  if(value.row.availability_hold)notes.push("Availability hold: key inputs need verification.");
  if(notes.length)section.append(node("p","game-prediction-note game-prediction-context",notes.join(" ")));
  const training=count(value.row.training?.games)?" · "+value.row.training.games+" prior completed games":"";
  section.append(node("p","game-prediction-note",(value.started?"Original forecast saved ":"Forecast captured ")+clock(value.captured_at)+training+"."));
  const comparisons=(Array.isArray(value.row.comparisons)?value.row.comparisons:[]).slice(0,6).map(x=>comparisonView(x,value,now)).filter(Boolean);
  if(comparisons.length){
   const detail=node("details","game-prediction-comparisons");detail.append(node("summary","","Saved model / sportsbook comparisons"));
   for(const comparison of comparisons){
    const group=node("section","game-prediction-comparison");group.append(node("h4","",comparison.book+" · "+marketNames[comparison.market]));
    for(const outcome of comparison.outcomes){
     group.append(node("p","",outcome.label+": model "+percent(outcome.model)+" · no-vig book "+percent(outcome.market)+
      " · paper EV "+(finite(outcome.ev)?signed(outcome.ev*100)+"%":"unavailable")+" · push "+percent(outcome.push)));
    }
    group.append(node("small","",clock(comparison.observed_at)));detail.append(group);
   }
   detail.append(node("p","game-prediction-note","Model / book probabilities exclude pushes. These saved prices and paper estimates are research comparisons; no wager is recommended."));section.append(detail);
  }
  return section;
 }
 function renderResults(doc,data,now=Date.now()){
  const host=doc.querySelector("#app-results-research")||doc.querySelector("#app-results");if(!host)return null;
  const node=(tag,cls,text)=>element(doc,tag,cls,text);
  let panel=doc.querySelector("#game-prediction-results");
  if(!panel){panel=node("details","game-prediction-results simple-disclosure simple-secondary-section");panel.id="game-prediction-results";host.append(panel);}
  const summary=node("summary","","Game forecast results"),body=node("div","game-prediction-results-body"),view=evidenceView(data,now);
  if(!view)body.append(node("p","game-prediction-note","Game forecast results are not available yet. This evidence is tracked separately from player props."));
  else{
   const counts=view.counts;
   body.append(node("p","game-prediction-note","Original forecasts saved before each game. Separate from player-prop results."));
   if(counts.frozen_forecasts!==null)body.append(node("p","game-prediction-results-counts",counts.frozen_forecasts+" saved forecasts"+
    (counts.settled!==null?" · "+counts.settled+" verified finals":"")+(counts.pending_final!==null?" · "+counts.pending_final+" awaiting finals":"")));
   if(!view.performance.length)body.append(node("p","game-prediction-note","No settled prospective score forecasts yet. Accuracy improvement is unconfirmed."));
   for(const row of view.performance){
    const group=node("section","game-prediction-result-group");group.append(node("h4","",row.sport+" · "+row.model));
    group.append(node("p","",row.games+" settled game forecasts · average absolute error: team score "+number(row.score_mae)+", margin "+number(row.margin_mae)+", total "+number(row.total_mae)+" points."));
    if(row.winner)group.append(node("p","", "Projected winner: "+row.winner.wins+" correct, "+row.winner.losses+" incorrect, "+row.winner.pushes+" ties · "+percent(row.winner.hit_rate)+" excluding ties."));body.append(group);
   }
   for(const row of view.markets)body.append(node("p","game-prediction-note",row.sport+" "+marketNames[row.market]+" · "+row.model+": "+row.wins+" wins / "+row.losses+" losses / "+row.pushes+" pushes ("+row.games+" frozen line comparisons)."));
   const r=view.requirements,show=x=>x===null?"—":String(x),progress=(a,b)=>show(a)+"/"+show(b);
   for(const row of view.cohorts){
    const status=row.passed?"Future test passed":({collecting_training:"Collecting training evidence",collecting_future:"Collecting future evidence",passed:"Promotion not authorized",failed:"Future test did not pass",invalidated:"Evidence invalidated",authority_withdrawn:"Promotion withdrawn"}[row.status]||"Research evidence pending");
    const group=node("section","game-prediction-result-group");group.append(node("h4","",row.sport+" "+marketNames[row.market]+" · "+status));
    group.append(node("p","", "Training: "+progress(row.train_games,r.train_games)+" games across "+progress(row.train_dates,r.train_dates)+" dates. Future sample: "+progress(row.future_games,r.future_games)+
     " games, "+show(row.future_resolved)+" resolved, "+progress(row.future_scoreable,r.future_scoreable_games)+" scoreable across "+progress(row.future_dates,r.future_dates)+" dates."));body.append(group);
   }
   body.append(node("p","game-prediction-note","Each sport, model revision and market must pass its own future test. Passing does not establish calibrated hit percentages. "+(view.stale?"Saved report from ":"Updated ")+clock(view.generated_at)+"."));
  }
  panel.replaceChildren(summary,body);return panel;
 }
 const api={SCHEMA,EVIDENCE_SCHEMA,FRESH_MS,resolve,compactView,projectionView,probabilitiesView,comparisonView,evidenceView,renderDetail,renderResults};
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(!root.document)return;
 const doc=root.document;let report=null,busy=false,revision=0;
 const render=()=>renderResults(doc,report,Date.now());
 async function refresh(){
  if(busy||doc.hidden)return;busy=true;
  try{
   const response=await fetch("../game_predictions.json",{cache:"no-store",signal:AbortSignal.timeout(10000)});
   if(!response.ok)throw new Error("Forecast report unavailable");
   const next=await response.json();if(!reportValid(next,Date.now()))throw new Error("Invalid forecast report");
   report=next;revision++;
  }catch(_){/* Existing receipts remain historical; resolve expires current rows. */}
  finally{busy=false;render();doc.dispatchEvent(new CustomEvent("ds5:game-predictions-updated"));}
 }
 root.DS5GamePredictions={resolve:(game,sport,now=Date.now())=>resolve(report,game,sport,now),
  compact:(game,sport,now=Date.now())=>compactView(resolve(report,game,sport,now)),
  detail:(game,sport,now=Date.now())=>renderDetail(doc,resolve(report,game,sport,now)||{started:stamp(game?.start)<=now||["live","final"].includes(game?.state)},now),
  version:()=>revision,refresh,renderResults:render};
 for(const event of ["ds5:data-updated","ds5:view-changed"])doc.addEventListener(event,render);
 doc.addEventListener("visibilitychange",()=>{if(!doc.hidden)refresh();});
 if(doc.readyState==="loading")doc.addEventListener("DOMContentLoaded",()=>{render();refresh();},{once:true});else{render();refresh();}
 setInterval(()=>{if(!doc.hidden)refresh();},60000);
})(typeof window!=="undefined"?window:globalThis);
