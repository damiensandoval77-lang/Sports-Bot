/* Presentation regression checks using the published exact-line fixture. */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const today=require("../docs/dames-picks/simple-today.js");
const games=require("../docs/dames-picks/game-lines.js");
const context=require("../docs/dames-picks/slate-context.js");
const model=require("../docs/dames-picks/model-card-evidence.js");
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
assert.equal(today.nextDay("2026-03-08"),"2026-03-09","calendar date increment survives DST");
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
console.log("simple-today data checks passed: ET days, exact adapters, identity safety, roster gates, versions, archived states and full-slate search");
