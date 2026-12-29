/* Presentation regression checks using the published exact-line fixture. */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const today=require("../docs/dames-picks/simple-today.js");
const games=require("../docs/dames-picks/game-lines.js");
const context=require("../docs/dames-picks/slate-context.js");
const model=require("../docs/dames-picks/model-card-evidence.js");
const {partner:partnerFixture,returnedFeed}=require("./fixtures/nba_returned_scope.cjs");
const quotes=JSON.parse(fs.readFileSync(path.join(__dirname,"fixtures/ds5_lab_20261214_pretip_quotes.json"),"utf8"));
const now=Date.parse("2026-12-14T01:40:00Z");
const game={id:"401910103",start:"2026-12-14T02:00:00Z",state:"scheduled",
 away_code:"NOP",home_code:"SAC",away_name:"New Orleans Pelicans",home_name:"Sacramento Kings"};
const source={league:"NBA",status:"complete",games:[game],picks:[],matchEvent:()=>false};
const emptyArchive={status:"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",predictions:[]};
const defaultOptions={market:{NBA:quotes},archive:emptyArchive,collect:games.collect,
 modelOnlyMatches:context.modelOnlyMatches,modelCards:model};
const archive=rows=>({...emptyArchive,predictions:rows});
const forecast=(overrides={})=>({is_pregame_prediction:true,line:null,direction:null,player_id:"1629627",player:"Zion Williamson",
 team:"NOP",stat:"PTS",projection:24.5,start:game.start,game:"New Orleans Pelicans @ Sacramento Kings",captured_at:"2026-12-14T01:00:00Z",...overrides});
const read=(options={},when=now,data=source)=>today.buildSlate(data,when,{...defaultOptions,...options});

assert.equal(today.etDay(Date.parse("2026-12-14T01:40:00Z")),"2026-12-13","slate dates follow ET, not UTC");
assert.equal(today.nextDay("2026-12-31"),"2027-01-01");
{
 const clock=Date.parse("2026-12-29T02:12:44Z");
 const slate={league:"NFL",status:"complete",games:[
  {id:"2026_16_NYG_DET",start:"2026-12-28T20:15:00-05:00",state:"live"},
  {id:"2026_17_BAL_CIN",start:"2026-12-31T20:15:00-05:00",state:"scheduled"},
  {id:"2026_17_WAS_JAX",start:"2027-01-02T16:30:00-05:00",state:"scheduled"}
 ]};
 assert.deepEqual(today.slateDays(slate,clock),[["2026-12-28","Today"],["2026-12-29","Tomorrow"],["2026-12-31","Thu, Dec 31"]]);
 assert.equal(today.slateDays({...slate,league:"NBA"},clock).length,2);
 assert.equal(today.slateDays({...slate,status:"loading"},clock).length,2);
 assert.equal(today.slateDays({...slate,games:slate.games.slice(0,1)},clock).length,2);
 assert.equal(today.slateDays({...slate,games:[...slate.games,{...slate.games[1]}]},clock)[2][0],"2027-01-02");
 assert.deepEqual(today.slateDays(slate,Date.parse("2026-12-31T17:00:00Z")).map(d=>d[0]),["2026-12-31","2027-01-01","2027-01-02"]);
}
assert.equal(today.nextDay("2026-03-08"),"2026-03-09","calendar date increment survives DST");
{
 const original=Intl.DateTimeFormat;
 let allocated=0;
 Intl.DateTimeFormat=function(...args){allocated++;return new original(...args);};
 try {
  for(let i=0;i<100;i++)assert.equal(today.etDay(Date.parse("2026-03-08T04:59:59Z")),"2026-03-07");
  assert.equal(today.etDay(Date.parse("2026-03-08T05:00:00Z")),"2026-03-08");
  assert.equal(today.etDay(NaN),"");
  assert.equal(allocated,0,"repeated slate lookups reuse one Eastern date formatter");
 } finally {Intl.DateTimeFormat=original;}
}
assert.equal(today.etDay(Date.parse("2026-03-08T06:59:00Z")),"2026-03-08");
assert.equal(today.etDay(Date.parse("2026-03-08T07:01:00Z")),"2026-03-08");

const scheduled={...game,id:"soon"},live={...game,id:"live",state:"live",start:"2026-12-14T00:00:00Z"};
const finished={...game,id:"final",state:"final",start:"2026-12-13T22:00:00Z"};
assert.deepEqual(today.selectGames([finished,scheduled,live],"2026-12-13",now).map(g=>g.id),["live","soon","final"]);
assert.deepEqual(today.selectGames([scheduled,{...scheduled,start:"2026-12-14T03:00:00Z"}],"2026-12-13",now),[],"ambiguous duplicate fixture IDs are withheld");

const board=read();
const aliasLine={player:"Herb Jones",stat:"PTS",market:"Points",line:10,
 comparison:{playerId:"1630529",team:"NOP",forecastPlayer:"Herbert Jones",researchOnly:true,projection:12}};
const aliasBoard=()=>read({collect:()=>({lines:[aliasLine]})});
assert.equal(aliasBoard().groups[0].player,"Herbert Jones");
assert.equal(aliasLine.player,"Herb Jones");
delete aliasLine.comparison.playerId;
assert.equal(aliasBoard().groups[0].player,"Herb Jones","do not infer an identity from a similar name");
const zion=board.groups.find(g=>g.player==="Zion Williamson");
assert(zion);assert.equal(zion.playerId,"1629627");
assert.equal(zion.records[0].stat,"AST");assert.equal(zion.records[0].line,3.5);assert.equal(zion.records[0].projection,4);
assert.equal(Math.round(zion.records[0].estimate*100),57);assert.equal(zion.records[0].signal.text,"Research only");
const jalen=board.groups.find(g=>g.player==="Jalen Green");
assert(jalen);assert.equal(jalen.playerId,null);assert.equal(jalen.records[0].line,14.5);
assert.equal(jalen.records[0].projection,null);assert.equal(jalen.records[0].estimate,null);assert.equal(jalen.records[0].signal.text,"Quote only");
const collectBefore=games.collect(source,{league:"NBA",gameId:game.id},now,{market:defaultOptions.market});
read();
assert.deepEqual(games.collect(source,{league:"NBA",gameId:game.id},now,{market:defaultOptions.market}),collectBefore,"Today leaves source adapter records unchanged");

const combined=read({archive:archive([
 forecast(),forecast({stat:"AST",projection:99}),
 forecast({player:"Jalen Green",player_id:"1630224",stat:"PTS",projection:19})
])});
const combinedZion=combined.groups.find(g=>g.playerId==="1629627");
assert.equal(combinedZion.records.length,2,"a missing stat may join the same verified player/game");
assert.equal(combinedZion.records.find(r=>r.stat==="AST").projection,4,"verified line comparison wins over no-line forecast");
assert.equal(combinedZion.records.find(r=>r.stat==="PTS").line,null);
assert.equal(combinedZion.records.find(r=>r.stat==="PTS").estimate,null);
const jalens=combined.groups.filter(g=>g.player==="Jalen Green");
assert.equal(jalens.length,2,"a display name cannot join the forecast to an unidentified quote");
assert.equal(jalens.find(g=>!g.playerId).records[0].projection,null);
assert.equal(jalens.find(g=>g.playerId).records[0].line,null);
const priced=today.filterGroups(combined.groups,{linesOnly:true});
assert.equal(priced.length,2);
assert.equal(priced.flatMap(g=>g.records).length,2);
assert.equal(today.filterGroups(combined.groups,{linesOnly:true,search:"Zion",stat:"PTS"}).length,0);
assert.equal(today.filterGroups(combined.groups,{search:"Zion",stat:"PTS"}).length,1);
assert.equal(today.filterGroups(combined.groups,{linesOnly:true,search:"Zion",stat:"AST"})[0].records[0].line,3.5);
const uncertain=structuredClone(quotes);
const held=uncertain.quotes.find(q=>q.player==="Zion Williamson");
held.model_attachment.availability.status="QUESTIONABLE";
held.model_attachment.probability=null;
const pausedOptions={market:{NBA:uncertain},archive:archive([forecast(),forecast({stat:"AST"})])};
globalThis.DS5OfficialAvailability={fresh:()=>true,listed:()=>"QUESTIONABLE",out:()=>false};
try{
 const questioned=read(pausedOptions).groups.filter(g=>g.player==="Zion Williamson");
 assert.equal(questioned.length,1,"a questionable player gets a single card");
 const ast=questioned[0].records.find(r=>r.stat==="AST");
 assert.equal(ast.line,3.5);assert.equal(ast.projection,4);assert.equal(ast.estimate,null);
 assert.equal(ast.paused,"Questionable");assert.equal(ast.signal.side,null);
 const after=read({...pausedOptions,listed:()=>"OUT"},Date.parse(game.start)+60000);
 assert.equal(after.groups.some(g=>g.player==="Zion Williamson"),false,"Out players stay off Today after tip");
 assert.equal(held.line,3.5,"outcome does not alter the saved quote");
 held.model_attachment.line=1;
 assert.equal(model.nbaIdentity(held,now),null,"a mismatched quote cannot supply a roster ID");
}finally{delete globalThis.DS5OfficialAvailability;}

const forecastOnly=options=>read({market:{},archive:archive([forecast()]),...options});
assert.equal(forecastOnly({officialOut:()=>true}).records.length,0,"official Out forecasts are hidden");
assert.equal(forecastOnly({modelCards:{rosterStatus:()=>"ready",departedBefore:()=>true,rosterReports:()=>[]}}).records.length,0,"departed-player forecasts are hidden");
assert.equal(forecastOnly({modelCards:{rosterStatus:()=>"unavailable"}}).records.length,0,"upcoming forecasts require loaded roster evidence");
assert.equal(forecastOnly({archive:archive([forecast({game:"Sacramento Kings @ New Orleans Pelicans"})])}).records.length,0,"reversed fixture is not a match");
for(const captured_at of ["invalid","2026-12-14T01:50:00Z",game.start,"2026-12-14T02:01:00Z"]){
 assert.equal(forecastOnly({archive:archive([forecast({captured_at})])}).records.length,0,"future, malformed, and post-tip captures cannot display");
}
for(const projection of [null,"24.5",Infinity,NaN])assert.equal(forecastOnly({archive:archive([forecast({projection})])}).records.length,0);
assert.equal(forecastOnly({archive:archive([forecast({line:22.5})])}).records.length,0);
assert.equal(forecastOnly({archive:archive([forecast({direction:"MORE"})])}).records.length,0);

assert.equal(forecastOnly({archive:archive([forecast(),forecast({projection:25})])}).records.length,0,"conflicting same-time projections are withheld");
assert.equal(forecastOnly({archive:archive([forecast(),forecast({team:"SAC"})])}).records.length,0,"conflicting same-time teams are withheld");
const versions={...archive([forecast()]),prediction_versions:[forecast({captured_at:"2026-12-14T01:05:00Z",projection:25})]};
assert.equal(forecastOnly({archive:versions}).records[0].projection,25,"latest valid recorded version wins");

const afterTip=Date.parse("2026-12-14T02:10:00Z");
const archived=read({archive:archive([forecast()])},afterTip);
assert(archived.records.filter(r=>r.kind==="quote").every(r=>r.status==="Archived pregame lines"));
assert.equal(archived.records.find(r=>r.kind==="forecast").status,"Archived projection only");
const oldQuotes=structuredClone(quotes);
for(const q of oldQuotes.quotes){q.observed_at="2026-12-14T00:50:00Z";q.captured_at="2026-12-14T00:50:05Z";delete q.model_attachment;}
const saved=read({market:{NBA:oldQuotes}}).records;
assert.equal(saved.length,oldQuotes.quotes.length,"original pregame quotes remain available after freshness expires");
assert(saved.every(r=>r.status==="Saved pregame lines"&&r.projection===null&&r.estimate===null));

const tomorrowGame={...game,id:"tomorrow",start:"2026-12-15T02:00:00Z"};
const tomorrowArchive=archive([forecast({start:tomorrowGame.start})]);
const tomorrowSource={...source,games:[game,tomorrowGame]};
assert.equal(read({day:"2026-12-14",market:{},archive:tomorrowArchive},now,tomorrowSource).records[0].game.id,"tomorrow");
assert.equal(read({day:"2026-12-13",market:{},archive:tomorrowArchive},now,tomorrowSource).records.length,0);

const many=Array.from({length:30},(_,i)=>forecast({player_id:String(10000+i),player:"Player "+String(i).padStart(2,"0")}));
const all=forecastOnly({archive:archive(many)});
assert.equal(all.groups.length,30);
const found=today.filterGroups(all.groups,{search:"Player 29",stat:"PTS",game:game.id});
assert.equal(found.length,1);assert.equal(found[0].player,"Player 29","filter the complete slate before pagination");
assert.equal(today.filterGroups(all.groups,{stat:"REB"}).length,0);
assert.equal(today.displayMarket("PASS_CMP"),"Completions");
assert.equal(today.displayMarket("PASS_YDS"),"Passing yards");
assert.equal(today.displayMarket("RUSH_ATT"),"Rush attempts");
assert.equal(today.displayMarket("REC_YDS"),"Receiving yards");
const nflDisplay=today.buildSlate({...source,league:"NFL"},now,{collect:()=>({lines:[{
 player:"Trevor Lawrence",playerId:"00-0036971",team:"JAX",stat:"PASS_CMP",market:"PASS_CMP",line:20,
 seen:now-60000,capturedAt:new Date(now-59000).toISOString(),status:"Saved pregame lines",book:"PrizePicks"
}]})});
assert.equal(nflDisplay.records[0].stat,"PASS_CMP","friendly labels cannot change the filter or selection stat identifier");
assert.equal(today.filterGroups(nflDisplay.groups,{stat:"PASS_CMP"}).length,1);
assert.equal(nflDisplay.records[0].captureLabel,"Captured");
const sameCapture=forecastOnly({archive:archive([forecast(),forecast({stat:"REB",projection:7})])}).groups[0].records;
assert.equal(today.sharedMetadata(sameCapture).capturedAt,"2026-12-14T01:00:00Z");
assert.equal(today.sharedMetadata(sameCapture.map((r,i)=>({...r,capturedAt:i?"2026-12-14T01:01:00Z":r.capturedAt}))),null,"different receipts remain visible in per-stat source details");
assert.equal(today.sharedMetadata(combinedZion.records),null,"current quotes and projection-only records cannot receive one misleading state");

// Adding a prop preserves the actual source contract and the exact, separately
// resolved learning evidence. Displayed/rounded conditional estimates are not
// converted to an Over probability, a Less probability, or a qualification.
const zionProp=zion.records[0],jalenProp=jalen.records[0];
assert.equal(zionProp.rawQuote,quotes.quotes.find(q=>q.player==="Zion Williamson"));
assert.equal(zionProp.quoteId,null,"the provider did not supply a projection ID; do not manufacture one");
assert.equal(zionProp.sourceVerified,true);
assert.equal(today.slipEligibility(zionProp,"NBA",now).enabled,true,"canonical player identity plus the exact receipt can form a draft");
assert.equal(today.slipEligibility(jalenProp,"NBA",now).enabled,false,"a name-only quote is not a stable player identity");
const calls=[],selected=new Set(),contract=(r,l)=>JSON.stringify([l,r.game.id,r.game.start,r.playerId||r.providerPlayerId,r.target||r.stat,r.line]);
const builder={count:()=>selected.size,contains:(r,l)=>selected.has(contract(r,l)),add:(r,l)=>{
 calls.push([r,l]);selected.add(contract(r,l));return {ok:true,count:selected.size};
}};
const exactLearning={sport:"NBA",game:game.id,start:game.start,pid:"1629627",stat:"AST",line:3.5,
 chosen:"C",side:-1,p:.43,push_probability:.12,calibrated:null,probability_side:-1,probability_line:3.5,probability_model:"C"};
const displayOnly={...zionProp,estimate:.97};
const beforeSource=JSON.stringify(zionProp.rawQuote);
const add=today.addToSlip(displayOnly,"NBA",builder,(r,l)=>{
 assert.equal(r,displayOnly);assert.equal(l,"NBA");return exactLearning;
},now);
assert.equal(add.ok,true);assert.equal(add.count,1);assert.equal(calls.length,1);
assert.equal(calls[0][0].learning,exactLearning);assert.equal(calls[0][0].learning.p,.43);
assert.equal(calls[0][0].learning.push_probability,.12);assert.equal(calls[0][0].line,3.5);
assert.equal(calls[0][0].game,game);assert.equal(calls[0][0].rawQuote,zionProp.rawQuote);
assert.equal(Object.hasOwn(calls[0][0],"p"),false,"a display estimate cannot become a top-level betting probability");
assert.equal(Object.hasOwn(calls[0][0],"side"),false,"the user chooses More or Less in Slip");
assert.equal(JSON.stringify(zionProp.rawQuote),beforeSource,"add cannot mutate the source quote");
assert.equal(today.addToSlip(zionProp,"NBA",builder,()=>exactLearning,now).ok,false);
assert.equal(calls.length,1,"an already selected logical contract is never sent to add twice");
for(const change of [{kind:"forecast",line:null},{line:NaN},{playerId:null},{playerId:{}},{team:""},{sourceVerified:false},
 {capturedAt:"2026-12-14T01:50:00Z"},{game:{...game,id:""}},{game:{...game,state:"live"}},
 {game:{...game,state:"final"}},{status:"Archived pregame lines"},{providerStart:"2026-12-14T01:39:00Z"}]){
 const r={...zionProp,...change};
 assert.equal(today.slipEligibility(r,"NBA",now).enabled,false,JSON.stringify(change));
 assert.equal(today.addToSlip(r,"NBA",builder,()=>exactLearning,now).ok,false);
}
assert.equal(calls.length,1,"ineligible additions never reach the builder");
assert.equal(today.slipEligibility(zionProp,"NBA",Date.parse(game.start)).enabled,false,"kickoff closes add even before a score refresh");
assert.equal(today.slipEligibility(zionProp,"MLB",now).enabled,false);
assert.equal(today.addToSlip(zionProp,"NBA",null,()=>exactLearning,now).ok,false,"loading builder fails safely");

// Provider-only identity is useful for a draft, without pretending it is a
// canonical model identity. Conflicting raw identities cannot be name-joined.
const partner={...quotes.quotes[0],source:"prizepicks_partner",event_id:"pp:777",provider_projection_id:"333",
 provider_player_id:"222",provider_team:"NOP",provider_opponent:"SAC",provider_start_time:game.start,
 provider_updated_at:"2026-12-14T01:30:00Z",observed_at:"2026-12-14T01:31:00Z",captured_at:"2026-12-14T01:31:00Z",
 odds_type:"standard",allowed_wager_types:"under_or_over",duration:"Full",is_promo:false};
assert.equal(model.partnerQuote(partner,["NOP","SAC"]),true);
const providerRead=rows=>read({market:{NBA:{status:"available",quotes:rows}}}).records[0];
const providerProp=providerRead([partner]);
assert.equal(providerProp.playerId,null);assert.equal(providerProp.providerPlayerId,"222");
assert.equal(providerProp.sourceIdentity,"prizepicks");assert.equal(providerProp.quoteId,"333");
assert.equal(providerProp.team,"NOP");assert.equal(providerProp.projection,null);assert.equal(providerProp.estimate,null);
assert.equal(today.slipEligibility(providerProp,"NBA",now).enabled,true);
assert.equal(today.addToSlip(providerProp,"NBA",builder,()=>null,now).ok,true);
assert.equal(calls.at(-1)[0].learning,null,"quote-only drafts do not inherit model probabilities");
const removedFeed=returnedFeed([partner],new Date(now).toISOString(),[]);
const removedProp=read({market:{NBA:removedFeed}}).records[0];
assert.equal(games.savedOnly(partner,removedFeed,now),true,"the existing adapter independently confirms withdrawal evidence");
assert.equal(removedProp.sourceCurrent,false);assert.equal(removedProp.sourceAvailability,"saved_only");
assert.equal(removedProp.availabilityCheckedAt,removedFeed.partnerCoverage.checked_at);
assert.equal(removedProp.status,"Saved pregame lines");
assert.equal(today.slipEligibility(removedProp,"NBA",now).enabled,true,"removed real receipts can remain drafts for review");
assert.equal(removedProp.rawQuote,partner,"withdrawal evidence does not replace the immutable original quote");
const wrongRemoval=structuredClone(removedFeed);wrongRemoval.partnerCoverage.raw_scope_receipt.page_observations=[];
assert.equal(read({market:{NBA:wrongRemoval}}).records[0].sourceCurrent,null,"an incomplete response cannot establish removal");
const failedRemoval={...removedFeed,status:"unavailable"};
assert.equal(read({market:{NBA:failedRemoval}}).records[0].sourceCurrent,null,"a failed refresh cannot invent a new removal");
const oldModeled=partnerFixture(quotes.quotes.find(q=>q.model_attachment),{
 observed_at:"2026-12-14T00:55:00Z",captured_at:"2026-12-14T00:55:00Z",provider_updated_at:"2026-12-14T00:54:00Z"});
const originalModeled=JSON.stringify(oldModeled),repeatFeed=returnedFeed([oldModeled],"2026-12-14T01:39:00Z");
const repeated=read({market:{NBA:repeatFeed}}).records[0];
assert.equal(repeated.status,"Current standard lines");assert.equal(repeated.signal.text,"Research only");
assert.equal(repeated.latestLineObservedAt,"2026-12-14T01:39:00Z");
assert.equal(repeated.seen,Date.parse(oldModeled.observed_at));assert.equal(repeated.capturedAt,oldModeled.captured_at);
assert.equal(repeated.forecastCapturedAt,oldModeled.model_attachment.forecast_captured_at);
assert.equal(repeated.rawQuote,oldModeled);assert.equal(JSON.stringify(oldModeled),originalModeled);
assert.equal(read({market:{NBA:{...repeatFeed,status:"unavailable"}}}).records[0].signal.text,"Stale line");
const laterModeled=partnerFixture(oldModeled,{observed_at:"2026-12-14T01:20:00Z",captured_at:"2026-12-14T01:20:00Z",provider_updated_at:"2026-12-14T01:19:00Z"});
laterModeled.model_attachment.forecast_captured_at="2026-12-14T01:05:00Z";
const laterProbability=laterModeled.model_attachment.probability;laterProbability.counts.more++;laterProbability.counts.less--;
laterProbability.more=laterProbability.counts.more/laterProbability.sample_size;laterProbability.less=laterProbability.counts.less/laterProbability.sample_size;
assert.notEqual(model.nba(oldModeled,now).estimate,model.nba(laterModeled,now).estimate);
const versionInputs=JSON.stringify([oldModeled,laterModeled]);
const mergedVersions=(rows,returned=[laterModeled])=>{
 const feed=returnedFeed(rows,"2026-12-14T01:39:00Z",returned);
 // Each adapter row is independently valid. Exercise Today's own final merge,
 // including an adapter that supplied both versions of the unchanged price.
 const lines=rows.flatMap(q=>games.collect(source,{league:"NBA",gameId:game.id},now,
  {market:{NBA:{...feed,quotes:[q]}}}).lines);
 return read({market:{NBA:feed},collect:()=>({lines})}).records;
};
for(const rows of [[oldModeled,laterModeled],[laterModeled,oldModeled]]){
 const merged=mergedVersions(rows);assert.equal(merged.length,1);
 assert.equal(merged[0].seen,Date.parse(laterModeled.observed_at));assert.equal(merged[0].capturedAt,laterModeled.captured_at);
 assert.equal(merged[0].forecastCapturedAt,laterModeled.model_attachment.forecast_captured_at);
 assert.equal(merged[0].rawQuote,laterModeled);assert.equal(merged[0].estimate,model.nba(laterModeled,now).estimate);
}
assert.equal(JSON.stringify([oldModeled,laterModeled]),versionInputs);
const tiedPrice=structuredClone(quotes.quotes.find(q=>q.model_attachment));
tiedPrice.line+=1;tiedPrice.observed_at=tiedPrice.captured_at="2026-12-14T01:39:00Z";
Object.assign(tiedPrice.model_attachment,{line:tiedPrice.line,quote_observed_at:tiedPrice.observed_at,quote_captured_at:tiedPrice.captured_at,attached_at:tiedPrice.captured_at});
assert(model.nba(tiedPrice,now));
for(const rows of [[oldModeled,tiedPrice,laterModeled],[tiedPrice,laterModeled,oldModeled]])
 assert.equal(mergedVersions(rows).length,0,"a same-clock price conflict cannot be cleared by another version of either line");
const resolvedPrice=structuredClone(tiedPrice);resolvedPrice.observed_at=resolvedPrice.captured_at="2026-12-14T01:39:30Z";
Object.assign(resolvedPrice.model_attachment,{quote_observed_at:resolvedPrice.observed_at,quote_captured_at:resolvedPrice.captured_at,attached_at:resolvedPrice.captured_at});
const resolvedRows=mergedVersions([oldModeled,tiedPrice,laterModeled,resolvedPrice]);
assert.equal(resolvedRows.length,1);assert.equal(resolvedRows[0].rawQuote,resolvedPrice,"only a later genuine observation can resolve the price conflict");
const ambiguous=providerRead([partner,{...partner,provider_player_id:"444",provider_projection_id:"555"}]);
assert.equal(today.slipEligibility(ambiguous,"NBA",now).enabled,false,"same display label cannot choose between provider identities");
const wrongClock=read({collect:()=>({lines:[{...collectBefore.lines.find(r=>r.player==="Zion Williamson"),capturedAt:"2026-12-14T01:32:00Z"}]})}).records[0];
assert.equal(today.slipEligibility(wrongClock,"NBA",now).enabled,false,"the source attachment cannot cross capture times");
const wrongLine=read({collect:()=>({lines:[{...collectBefore.lines.find(r=>r.player==="Zion Williamson"),line:4.5}]})}).records[0];
assert.equal(today.slipEligibility(wrongLine,"NBA",now).enabled,false,"the source attachment cannot cross thresholds");

// Replay the complete source once per build, then share only that opaque proof
// at the same clock. A later build must validate its new response independently.
const otherGame={...game,id:"401910104",away_code:"DET",home_code:"IND",away_name:"Detroit Pistons",home_name:"Indiana Pacers"};
const otherQuote=partnerFixture({...oldModeled,canonical_game_id:otherGame.id,matchup:"Detroit Pistons @ Indiana Pacers",player:"Other Player"},
 {event_id:"pp:205013",provider_projection_id:"12346",provider_player_id:"333",provider_team:"DET",provider_opponent:"IND"});
delete otherQuote.model_attachment;
const multiSource={...source,games:[game,otherGame]},multiQuotes=[oldModeled,otherQuote];
const contextInputs=[],originalContext=model.lineContext;
model.lineContext=(feed,at)=>{contextInputs.push({feed,at});return originalContext(feed,at);};
try{
 const once=(feed,at=now)=>{
  const before=contextInputs.length,input=JSON.stringify([multiSource,feed]);
  const result=read({market:{NBA:feed}},at,multiSource);
  assert.equal(contextInputs.length-before,1,"one full-scope replay serves both game readers and exact receipt binding");
  assert.equal(contextInputs[before].feed,feed);assert.equal(contextInputs[before].at,at);
  assert.equal(JSON.stringify([multiSource,feed]),input,"validation never changes the saved input");
  return result.records;
 };
 const present=returnedFeed(multiQuotes,"2026-12-14T01:39:00Z"),initial=once(present);
 assert.equal(initial.length,2);assert(initial.every(r=>r.sourceCurrent===true&&r.status==="Current standard lines"));
 const original=initial.find(r=>r.playerId==="1629627");
 assert.equal(original.rawQuote,oldModeled);assert.equal(original.capturedAt,oldModeled.captured_at);
 assert.equal(original.forecastCapturedAt,oldModeled.model_attachment.forecast_captured_at);assert.equal(original.estimate,repeated.estimate);
 const removed=returnedFeed(multiQuotes,"2026-12-14T01:39:30Z",[otherQuote]),next=once(removed);
 assert.equal(next.find(r=>r.playerId==="1629627").sourceCurrent,false,"a newer complete omission wins on the next build");
 assert.equal(next.find(r=>r.player==="Other Player").sourceCurrent,true);
 const incomplete=structuredClone(present);incomplete.partnerCoverage.raw_scope_receipt.page_observations=[];
 for(const feed of [incomplete,{...present,status:"unavailable"},returnedFeed(multiQuotes,"2026-12-14T01:41:00Z")]){
  const records=once(feed);assert(records.every(r=>r.sourceCurrent===null&&r.latestLineObservedAt===null));
  assert(records.every(r=>r.status==="Saved pregame lines"),"failed, incomplete and future responses cannot reuse an earlier proof");
 }
 const expired=once(present,now+91*60000);
 assert(expired.every(r=>r.sourceCurrent===null&&r.latestLineObservedAt===null),"the next clock cannot reuse expired proof");
 const before=contextInputs.length;
 assert.equal(games.collect(multiSource,{league:"NBA",gameId:game.id},now,{market:{NBA:present}}).lines[0].status,"Current standard lines");
 assert.equal(contextInputs.length-before,1,"standalone Game Lines still validates its own source");
}finally{model.lineContext=originalContext;}

const nflGame={...game,id:"2026_15_JAX_HOU",away_code:"JAX",home_code:"HOU"};
const nflQuote={sport:"NFL",source:"PrizePicks",marketTier:"standard",gameId:nflGame.id,start:nflGame.start,
 player:"Trevor Lawrence",playerId:null,providerPlayerId:"99",sourceIdentity:"prizepicks",providerIsPregame:true,
 team:"JAX",opponent:"HOU",stat:"Pass Yards",target:"PASS_YDS",line:182.5,quoteOnly:true,quoteVerified:true,
 quoteId:"888",providerGameId:"777",quoteObservedAt:"2026-12-14T01:30:00Z",captured:"2026-12-14T01:30:00Z"};
const nflSource={league:"NFL",status:"complete",games:[nflGame],picks:[nflQuote],
 nflFrozenStatus:"complete",nflFrozenCapture:nflQuote.captured,matchEvent:(p,g)=>p.gameId===g.id&&p.start===g.start};
const nflProp=read({frozen:{rows:[]}},now,nflSource).records[0];
assert.equal(nflProp.stat,"Pass Yards");assert.equal(nflProp.target,"PASS_YDS");
assert.equal(nflProp.rawQuote,nflQuote);assert.equal(nflProp.providerPlayerId,"99");
assert.equal(today.slipEligibility(nflProp,"NFL",now).enabled,true,"NFL exact provider identity can form a quote-only draft");
assert.equal(today.slipEligibility({...nflProp,providerPlayerId:null},"NFL",now).enabled,false,"a quote ID is not a player ID");

// Scope is the whole loaded ET day, never the filtered page. Loading, stale
// authority and failed feeds cannot revoke a selection from another scope.
const scopeMarket={NBA:{status:"available",quotes:quotes.quotes}};
const scope=today.boardScope(source,"2026-12-13",{market:scopeMarket,now});
assert.equal(scope.scopeId,"NBA:2026-12-13");assert.equal(scope.authoritative,true);
assert.equal(scope.generatedAt,new Date(Date.parse(quotes.quotes[0].captured_at)).toISOString());
today.filterGroups(board.groups,{search:"Nobody",stat:"REB",game:"different"});
assert.deepEqual(today.boardScope(source,"2026-12-13",{market:scopeMarket,now}),scope,"display filters cannot change board authority or source generation");
assert.notEqual(today.boardScope(source,"2026-12-14",{market:scopeMarket,now}).scopeId,scope.scopeId);
assert.notEqual(today.boardScope(nflSource,"2026-12-13",{now}).scopeId,scope.scopeId);
for(const status of ["loading","unavailable"])
 assert.equal(today.boardScope(source,"2026-12-13",{market:{NBA:{...scopeMarket.NBA,status}},now}).authoritative,false);
assert.equal(today.boardScope({...source,status:"loading"},"2026-12-13",{market:scopeMarket,now}).authoritative,false);
assert.equal(today.boardScope({...source,games:[game,{...game}]},"2026-12-13",{market:scopeMarket,now}).authoritative,false);
assert.equal(today.boardScope(source,"2026-12-13",{market:{NBA:{status:"empty",quotes:[]}},now}).authoritative,false,"an undated empty feed is not a removal receipt");
assert.equal(today.boardScope(source,"2026-12-13",{market:{NBA:{status:"empty",quotes:[],partnerCoverage:{checked_at:"2026-12-14T01:39:00Z"}}},now}).authoritative,true);
assert.equal(today.boardScope(nflSource,"2026-12-13",{now}).authoritative,true);
assert.equal(today.boardScope({...nflSource,nflFrozenStatus:"unavailable"},"2026-12-13",{now}).authoritative,false);
console.log("simple-today data checks passed: exact source drafts, scoped reconciliation, immutable probabilities, identity gates, ET days, versions and full-slate search");

// The compact strip reuses the exact game market check; it does not show stale or cross-game odds.
{
 const quote={id:game.id,game:"New Orleans Pelicans @ Sacramento Kings",start:game.start,
  book:"DraftKings",observed_at:new Date(now-30_000).toISOString(),away:"+115",home:"-135",
  spread:{away:2.5,home:-2.5},total:226.5};
 const card=today.gameStripCard(game,now,games.pregameMarkets({...game,moneyline:quote},now),8);
 assert.deepEqual(card.sides,[{code:"NOP",value:"+115"},{code:"SAC",value:"-135"}]);
 assert.equal(card.footer,"SAC -2.5 · O/U 226.5");
 assert.equal(card.book,"DraftKings");
 const wrong={...game,moneyline:{...quote,id:"other"}};
 assert.equal(games.pregameMarkets(wrong,now),null);
 const stale={...game,moneyline:{...quote,observed_at:new Date(now-121_000).toISOString()}};
 const saved=today.gameStripCard(game,now,games.pregameMarkets(stale,now),8);
 assert.equal(saved.footer,"8 player lines");
 assert.equal(saved.prices,false);
 const playing={...game,state:"live",awayScore:0,homeScore:12};
 const live=today.gameStripCard(playing,now,quote,8);
 assert.deepEqual(live.sides,[{code:"NOP",value:"0"},{code:"SAC",value:"12"}]);
 assert.equal(live.prices,false);
 assert.equal(live.footer,"");
 assert.equal(live.state,"LIVE");
}


// Both offer tiers share the same exact player/fixture card. No raw hit-rate
// preference, no duplicate projection-only row, no quote or receipt rewrite.
{
 const game={id:"fixture",start:"2026-12-19T23:00:00Z"}, player={game,player:"Same Player",playerId:"1",team:"POR",stat:"PTS",kind:"quote",sourceVerified:true};
 const std={...player,line:20.5,quoteId:"std",rawQuote:{source:"standard"}};
 const gob={...player,line:15.5,marketTier:"goblin",goblinCandidateId:"alternate",providerProjectionId:"alt",goblinSide:1,rawQuote:{source:"goblin"}};
 const forecast={...player,kind:"forecast",stat:"REB",line:null};
 const reb={...gob,stat:"REB",line:4.5,goblinCandidateId:"reb",providerProjectionId:"reb-alt"};
 const other={...std,player:"Other Player",playerId:"2",quoteId:"other"};
 const p={id:"alternate",tier:"goblin",game_id:"fixture",start:game.start,player_id:"1",team:"POR",stat:"PTS",line:15.5,provider_projection_id:"alt",side:"More",rank_score:.8};
 const original={games:[game],records:[other,std,forecast],groups:[]};
 const mixed=require("../docs/dames-picks/simple-today.js").unifySlate(original,[gob,reb,gob],[p]);
 require("node:assert/strict").equal(mixed.groups.length,2);
 require("node:assert/strict").equal(mixed.groups[0].playerId,"1");
 require("node:assert/strict").deepEqual(mixed.groups[0].records.map(x=>x.line),[15.5,20.5,4.5]);
 require("node:assert/strict").equal(mixed.groups[0].records[0].combinedPrediction,p);
 require("node:assert/strict").equal(original.records.length,3);
 require("node:assert/strict").equal(gob.combinedPrediction,undefined);
}

// Keep only the exact already-visible prefix on an expansion.
{
 const rows=(...groups)=>({scope:"NBA:today",groups,reusable:groups.map(()=>true)});
 const old=rows("A","B"),expanded=rows("A","B","C");
 assert.equal(today.appendableCardPrefix(old,expanded),true);
 for(const next of [rows("A"),rows("A","B"),rows("B","A","C"),rows("A","B moved","C"),
   {...expanded,scope:"NBA:tomorrow"},{...expanded,reusable:[true,false,true]}])
  assert.equal(today.appendableCardPrefix(old,next),false);
 assert.equal(today.appendableCardPrefix(null,expanded),false);
 assert.equal(today.appendableCardPrefix({...old,reusable:[false,true]},expanded),false,
  "an expired learner attachment cannot leave an old badge on a reused card");
}

// A board with hundreds of alternate offers reuses the Eastern slate formatter.
{
 const dates=require("../docs/dames-picks/goblin-lines.js");
 const original=Intl.DateTimeFormat;
 let allocated=0;
 Intl.DateTimeFormat=function(...args){allocated++;return new original(...args);};
 try {
  for(let i=0;i<544;i++)assert.equal(dates.etDay(Date.parse("2026-12-20T04:59:59Z")),"2026-12-19");
  assert.equal(dates.etDay(Date.parse("2026-12-20T05:00:00Z")),"2026-12-20");
  assert.equal(dates.etDay(Date.parse("2026-03-08T05:00:00Z")),"2026-03-08");
  assert.equal(allocated,0,"alternate market date checks do not allocate new formatters");
 } finally {Intl.DateTimeFormat=original;}
}

{
 const now=Date.parse("2026-12-20T21:00:00Z"),start="2026-12-20T22:00:00Z";
 const make=(id,playerId=id,over={})=>{
  const p={id,projection:12,side:"More"};
  return {playerId,kind:"quote",sourceVerified:true,game:{start,state:"scheduled"},
          line:10.5,combinedPrediction:p,...over};
 };
 const a=make("a"),samePlayer=make("same-a","a"),b=make("b"),c=make("c"),d=make("d"),e=make("e"),f=make("f");
 const expired=make("expired","expired",{game:{start:"2026-12-20T21:00:00Z",state:"scheduled"}});
 const paused=make("paused","paused",{paused:true}),nonquote=make("forecast","forecast",{kind:"forecast"});
 const duplicate=make("ambiguous"),unmatched={id:"unmatched",projection:15,side:"More"};
 const ranked=[unmatched,expired,paused,nonquote,duplicate,c,a,samePlayer,d,b,e,f].map(r=>r.combinedPrediction||r);
 const rows=[a,b,c,d,e,f,samePlayer,expired,paused,nonquote,duplicate,{...duplicate}];
 assert.deepEqual(today.compactTopPicks(rows,ranked,now).map(r=>r.combinedPrediction.id),
                  ["c","a","d","b","e"],"use verified publisher order; no duplicates, holds, or guesses");
 assert.equal(today.compactTopPicks([c],[{...c.combinedPrediction}],now).length,0,"require exact matched forecast");
 assert.equal(today.compactTopPicks(rows,ranked,Date.parse(start)).length,0,"never show a pick at or after kickoff");
}

{
require("../docs/dames-picks/feeds.js");
const liveFixture=globalThis.DamesPicksModel.matchLiveFixture;
const tip="2026-12-20T23:00:00Z", request={league:"NBA",id:"0022600403",away:"UTA",home:"CLE",start:Date.parse(tip)};
const verifiedGame={sport:"NBA",gameId:"401910152",awayCode:"UTAH",homeCode:"CLE",start:tip,state:"in"};
assert.equal(liveFixture([verifiedGame],request),verifiedGame);
assert.equal(liveFixture([{...verifiedGame,awayCode:"SAC"}],request),null);
assert.equal(liveFixture([{...verifiedGame,start:"2026-12-21T23:00:00Z"}],request),null);
assert.equal(liveFixture([verifiedGame,{...verifiedGame,gameId:"alternate"}],request),null);
const nflGame={sport:"NFL",gameId:"2026_15_DAL_LA",away:"DAL",home:"LAR",start:"2026-12-20T21:25:00Z"};
const nflRequest={league:"NFL",id:nflGame.gameId,away:"DAL",home:"LA",start:Date.parse(nflGame.start)};
assert.equal(liveFixture([nflGame],nflRequest),nflGame);
assert.equal(liveFixture([nflGame],{...nflRequest,id:"different"}),null);

}

{
 const model=globalThis.DamesPicksModel;
 const checked=Date.parse("2026-12-21T00:48:00Z");
 const fixture={game_id:"2026_15_DEN_LV",kickoff_utc:"2026-12-20T21:25:00Z",status:"final",away:"DEN",home:"LV",away_score:31,home_score:30};
 const old={...fixture,status:"in",away_score:24,home_score:30,
  observed_at:"2026-12-21T00:17:00Z",players:[{player:"A",team:"DEN",stats:{PASS_YDS:290}}]};
 const make=game=>model.gameCatalog(null,{checked_at:old.observed_at,games:[old]},null,{games:[game]},checked);
 const final=make(fixture)[0];
 assert.equal(final.state,"final");
 assert.deepEqual([final.awayScore,final.homeScore,final.players.length],[31,30,0]);
 assert.equal(make({...fixture,status:"scheduled"})[0].state,"stale");
 assert.equal(make({...fixture,away_score:31.5})[0].state,"stale");
 assert.equal(model.nflScheduleFinalScore({...fixture,kickoff_utc:"2026-12-21T01:20:00Z"},checked),null);
}

 // Large mobile board: learner-qualified cards stay reusable only while their exact
 // rendered projection, receipt and verdict are identical. Expiration invalidates.
{
 const q={chosen:"A",models:{A:12},line:10.5,side:1,calibrated:.6,saved:"2026-12-23T01:00:00Z"};
 const learner={resolve:()=>q,decision:(_q,now)=>now<100?"Over":"Calibration pending",
  qualified:(_q,now)=>now<100,calibrationVerified:()=>true};
 const groups=Array.from({length:144},(_,i)=>({player:"Fixture "+i,records:[{stat:"PTS",kind:"quote",projection:12,line:10.5,market:"Points",player:"Fixture "+i,estimate:.6}]}));
 const list=(n,now)=>({scope:"NBA:today",groups:groups.slice(0,n).map(g=>JSON.stringify([g,today.cardMarketState(g,"NBA",learner,now)])),reusable:Array(n).fill(true)});
 assert.equal(today.appendableCardPrefix(list(132,10),list(144,20)),true);
 assert.equal(today.appendableCardPrefix(list(132,10),list(144,100)),false);
}
 // A pager expansion must not rewrite the 921 existing slip tiles in WebKit.
{
 let writes=0;const attrs=new Map(),dataset=new Proxy({}, {set(o,k,v){writes++;o[k]=v;return true}});
 const button=new Proxy({disabled:false,textContent:"+",title:"",dataset,getAttribute:k=>attrs.get(k),setAttribute(k,v){writes++;attrs.set(k,v)}},{set(o,k,v){writes++;o[k]=v;return true}});
 today.applySlipButton(button,false,false,"Ready");
 const first=writes;for(let i=0;i<921;i++)today.applySlipButton(button,false,false,"Ready");
 assert.equal(writes,first,"identical existing tiles must not trigger DOM writes");
 today.applySlipButton(button,true,true,"Now selected");assert.equal(button.disabled,true);assert.equal(button.textContent,"Added");
 assert.equal(button.getAttribute("aria-pressed"),"true");assert.equal(button.getAttribute("aria-description"),"Now selected");
}

 // Pagination only reuses a freshly-rendered verified snapshot; source events,
 // filters, broken prefixes, date/tip transitions and age force full rendering.
{
 const cache={scope:"NBA:today:all",at:1000,nextTip:20000,visible:132,total:200};
 assert.equal(today.canAppendCachedPage(cache,cache.scope,2000,132,144),true);
 for(const [scope,now,count,limit,queued] of [["NFL:today:all",2000,132,144,false],
 [cache.scope,16000,132,144,false],[cache.scope,2000,131,144,false],[cache.scope,2000,132,132,false],
 [cache.scope,2000,132,144,true],[cache.scope,20000,132,144,false]])
  assert.equal(today.canAppendCachedPage(cache,scope,now,count,limit,queued),false);
 assert.equal(today.canAppendCachedPage({...cache,nextTip:2000},cache.scope,2000,132,144),false);
}

// A long phone board retains the same accessible pager and natural row layout.
// The one continuation control remains visible above the fixed navigation;
// a reserved gap lets the user scroll the last card clear of it.
{
 const css=fs.readFileSync(path.join(__dirname,"../docs/dames-picks/simple-app.css"),"utf8");
 assert.match(css,/#app-props-list\.simple-long-board:has\(\+ \.simple-more:not\(\[hidden\]\)\)\{padding-bottom:64px\}/);
 assert.match(css,/#app-props-list\.simple-long-board\+\.simple-more:not\(\[hidden\]\)\{\s*position:fixed;bottom:calc\(var\(--simple-nav-height\) \+ 8px\)/);
 assert.doesNotMatch(css,/contain-intrinsic-block-size/);
}

// A pointer on an expanded phone board stays at the reachable pager; keyboard,
// desktop and the original short board retain the accessible heading focus.
{
 assert.equal(today.keepPagerPosition(1,true,true),true);
 assert.equal(today.keepPagerPosition(0,true,true),false);
 assert.equal(today.keepPagerPosition(1,false,true),false);
 assert.equal(today.keepPagerPosition(1,true,false),false);
 assert.equal(today.keepPagerPosition(undefined,true,true),false);
}

// A single changed quote must not reconstruct the other hundreds of exact
// cards. Duplicate signatures and context changes are never reused.
{
 const old={scope:"NBA",groups:Array.from({length:168},(_,i)=>"exact-"+i),reusable:Array(168).fill(true)};
 const next={...old,groups:[...old.groups],reusable:[...old.reusable]};next.groups[41]="changed-market-state";
 let indexes=today.exactCardReuse(old,next,168);assert.equal(indexes.filter(i=>i>=0).length,167);assert.equal(indexes[41],-1);
 assert.equal(today.exactCardReuse(old,{...next,scope:"NFL"},168).every(i=>i===-1),true);
 assert.equal(today.exactCardReuse(old,next,167).every(i=>i===-1),true);
 assert.deepEqual(today.exactCardReuse({scope:"NBA",groups:["a","b","a"],reusable:[true,true,true]},{scope:"NBA",groups:["b","a","b"],reusable:[true,true,true]},3),[-1,-1,-1]);
 assert.deepEqual(today.exactCardReuse({scope:"NBA",groups:["a","b"],reusable:[true,true]},{scope:"NBA",groups:["b","a"],reusable:[true,true]},2),[1,0]);
}

 // The modern shell consumes exactly the same published snapshot, without
 // constructing an invisible duplicate market card. The legacy view remains
 // functional. Both feeds are mocked; no provider request occurs.
(async()=>{
 const vm=require("node:vm"),js=fs.readFileSync(path.join(__dirname,"../docs/dames-picks/live-odds-bridge.js"),"utf8");
 const now=Date.now();
 const quote={league:"NBA",source:"the_odds_api",bookmaker:"prizepicks",is_standard:true,
  line:20.5,player:"Fixture Player",market_key:"player_points",canonical_game_id:"g",event_id:"e",matchup:"A @ B",
  event_start:new Date(now+3600000).toISOString(),observed_at:new Date(now-1500).toISOString(),captured_at:new Date(now-1000).toISOString(),
  model_projection:null,hit_estimate:null,grade:null,player_identity_verified:false};
 async function scenario(appShell){
  let renders=0,requests=0,finish;
  const done=new Promise(resolve=>{finish=resolve});
  function element(tag){
   const node={tag,children:[],style:{},value:"",append(...items){this.children.push(...items);if(tag==="select"&&!this.value)this.value=items[0]?.value||"";},
    prepend(...items){this.children.unshift(...items);},replaceChildren(...items){this.children=items;},querySelector(){return null;},
    setAttribute(){},addEventListener(){},get childElementCount(){return this.children.length;}};
   return node;
  }
  const root=element("main"),document={body:{dataset:{appShell}},querySelector(){return root;},createElement:element,addEventListener(){},
   dispatchEvent(event){if(event.type==="ds5:market-cache-updated")finish(event.detail);}};
  const window={DS5ModelCards:{loadRoster:async()=>{},lineObservation:()=>null,lineContext:()=>null,nba:()=>{renders++;return null;}},
   DS5PlayerMarketCard:()=>element("article")};
  vm.runInNewContext(js,{document,window,Date,Intl,AbortController,CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},
   setTimeout:()=>1,clearTimeout(){},setInterval(){},fetch:async url=>{
    requests++;return {ok:true,json:async()=>url.includes("nba_odds_github_board")?{schema:1,source:"the_odds_api",quotes:[quote]}:{status:"available",quotes:[]}};}});
  const event=await done,snapshot=window.DS5MarketCacheSnapshot();
  assert.equal(snapshot.NBA.status,"available");assert.equal(snapshot.NBA.quotes.length,1);
  assert.equal(event.NBA.quotes[0].line,20.5);assert.equal(requests,2);
  return renders;
 }
 assert.equal(await scenario("simple"),0);
 assert.equal(await scenario("legacy"),1);
})().catch(error=>{console.error(error);process.exitCode=1;});
