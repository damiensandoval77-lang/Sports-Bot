"use strict";
const {test}=require("node:test"),assert=require("node:assert/strict");
const goblins=require("../docs/dames-picks/goblin-lines.js");
const NOW=Date.parse("2026-12-19T23:00:00Z"),iso=t=>new Date(t).toISOString();
const game={id:"401910141",start:iso(NOW+3600000),state:"scheduled",away_code:"NOP",home_code:"SAC",
 away_name:"New Orleans Pelicans",home_name:"Sacramento Kings"};
const source={league:"NBA",status:"complete",games:[game],picks:[{marketTier:"standard",line:25.5,estimate:.58}]};
function candidate(change={}){
 return {id:"goblin-1",sport:"NBA",game_id:game.id,fixture:"New Orleans Pelicans @ Sacramento Kings",team:"NOP",
  player_id:"1629627",player:"Zion Williamson",stat:"PTS",start:game.start,provider_projection_id:"18283001",
  provider_player_id:"12002",source:"prizepicks_partner",observed_at:iso(NOW-600000),captured_at:iso(NOW-540000),
  line:19.5,side:"More",tier:"goblin",status:"eligible",reason:"Current source-tagged Goblin",projection:24,
  model_reference:"frozen-projection-reference",standard_line:25.5,forecast_captured_at:iso(NOW-1200000),
  difficulty:{more:"goblin",less:"standard"},probability:{value:.72,method:"empirical_residual_distribution",calibrated:false,
   line:19.5,side:"More",model_reference:"frozen-projection-reference",conditional_on_playing:true},...change};
}
function report(rows=[candidate()],change={}){
 return {schema:goblins.SCHEMA,generated_at:iso(NOW-60000),coverage:{},candidates:rows,results:{},...change};
}
const read=(rows=[candidate()],data=source,options={})=>goblins.records(report(rows),data,{now:NOW,...options});

test("source-tagged More and Less preserve the actual alternate line and side",()=>{
 const more=candidate(),less=candidate({id:"goblin-2",provider_projection_id:"18283002",line:29.5,side:"Less",
  difficulty:{more:"standard",less:"goblin"},probability:{...more.probability,value:.76,line:29.5,side:"Less"}});
 const rows=read([more,less]);assert.equal(rows.length,2);
 const first=rows.find(r=>r.goblinSide===1),second=rows.find(r=>r.goblinSide===-1);
 assert.equal(first.line,19.5);assert.equal(first.slipSelection.side,1);
 assert.equal(second.line,29.5);assert.equal(second.slipSelection.side,-1);
 assert.equal(first.rawQuote,more);assert.equal(second.rawQuote.difficulty.less,"goblin");
 assert.equal(second.slipSelection.estimate,.76);assert.equal(second.marketTier,"goblin");
 assert.equal(second.goblinCandidateId,less.id);assert.equal(second.providerProjectionId,less.provider_projection_id);
 assert.equal(second.source,less.source);assert.equal(second.sourceIdentity,"prizepicks");
 assert.equal(second.researchOnly,true);assert.match(second.slipSelection.label,/Unvalidated Less/);
 assert.equal(second.slipSelection.conditional_on_playing,true);
});

test("standard-line percentages and mismatched probability receipts are never reused",()=>{
 const good=candidate();assert.equal(goblins.probability(good),.72);
 for(const change of [{line:25.5},{side:"Less"},{model_reference:"other"},{model_reference:null},
  {method:""},{calibrated:true},{calibrated:undefined},{value:null},{value:".9"},{value:Infinity},{value:-.01},{value:1.01}]){
  const c=candidate({probability:{...good.probability,...change}}),row=read([c])[0];
  assert.ok(row,JSON.stringify(change));assert.equal(row.estimate,null,JSON.stringify(change));
  assert.equal(row.slipSelection.estimate,null,JSON.stringify(change));
 }
 for(const probability of [null,undefined,{value:.99}])assert.equal(read([candidate({probability})])[0].estimate,null);
 assert.equal(read([candidate({model_reference:null})])[0].estimate,null);
});

test("standard, demon, withheld, unknown-side and unknown-source offers stay excluded",()=>{
 for(const change of [{tier:"standard"},{tier:"demon"},{tier:null},{status:"withheld"},{status:undefined},
  {side:"Over"},{side:"Under"},{side:null},{source:"other"},{source:"PrizePicks"},{source:undefined}])
  assert.deepEqual(read([candidate(change)]),[],JSON.stringify(change));
});

test("canonical identity and ordered fixture are mandatory before attaching an offer",()=>{
 for(const change of [{id:""},{id:0},{game_id:"wrong"},{player_id:null},{player_id:""},{provider_projection_id:null},
  {player:""},{team:"LAL"},{stat:"UNKNOWN"},{line:"19.5"},{line:null},{line:NaN},{line:-1},
  {start:iso(NOW+7200000)},{fixture:"Sacramento Kings @ New Orleans Pelicans"},{fixture:"NOP vs SAC"}])
  assert.deepEqual(read([candidate(change)]),[],JSON.stringify(change));
 assert.deepEqual(read([candidate()],{...source,games:[game,{...game}]}),[]);
 assert.deepEqual(read([candidate()],{...source,status:"loading"}),[]);
 assert.deepEqual(read([candidate()],{...source,league:"NFL"}),[]);
 assert.equal(read([candidate({fixture:"NOP @ SAC"})]).length,1);
});

test("Goblins cannot remain current after tip, during a game, or when a quote expires",()=>{
 for(const change of [{observed_at:iso(NOW-1800000)},{observed_at:iso(NOW+1)},
  {observed_at:iso(NOW-60000),captured_at:iso(NOW-120000)},
  {captured_at:iso(NOW+1)},{captured_at:"2026-12-19T22:59:00"},{observed_at:"bad"}])
  assert.deepEqual(read([candidate(change)]),[],JSON.stringify(change));
 assert.deepEqual(read([candidate()],source,{now:Date.parse(game.start)}),[]);
 for(const state of ["live","final","postponed","unknown"])
  assert.deepEqual(read([candidate()],{...source,games:[{...game,state}]}),[]);
 assert.equal(read([candidate({observed_at:iso(NOW-1799999)})]).length,1);
});

test("a report must be current, and cannot publish a quote captured after itself",()=>{
 for(const change of [{schema:"old"},{generated_at:iso(NOW+1)},{generated_at:iso(NOW-90*60000)},
  {generated_at:"invalid"},{generated_at:"2026-12-19T22:59:00"},{candidates:null}])
  assert.deepEqual(goblins.records(report(undefined,change),source,{now:NOW}),[],JSON.stringify(change));
 const c=candidate({captured_at:iso(NOW-30000)});
 assert.deepEqual(goblins.records(report([c]),source,{now:NOW}),[]);
 assert.equal(goblins.reportValid(report(),NOW),true);
});

test("conflicting candidate IDs are quarantined, identical repeats appear once",()=>{
 const c=candidate();assert.equal(read([c,structuredClone(c)]).length,1);
 assert.deepEqual(read([c,{...c,line:20.5}]),[]);
 assert.deepEqual(read([c,{...c,status:"withheld"}]),[]);
});

test("day filtering follows Eastern time and does not repurpose other-game quotes",()=>{
 assert.equal(goblins.etDay(Date.parse(game.start)),"2026-12-19");
 assert.equal(read([candidate()],source,{day:"2026-12-19"}).length,1);
 assert.deepEqual(read([candidate()],source,{day:"2026-12-20"}),[]);
 const nextGame={...game,id:"next-game",start:iso(NOW+27*3600000)};
 const next=candidate({id:"tomorrow",game_id:nextGame.id,start:nextGame.start});
 assert.deepEqual(read([next],source),[]);
 assert.equal(read([next],{...source,games:[game,nextGame]},{day:"2026-12-20"}).length,1);
});

test("board updates cover scheduled and previously published days independent of the visible day",()=>{
 const tomorrow={...game,id:"tomorrow",start:iso(NOW+27*3600000)};
 const data={...source,games:[game,tomorrow,{id:"invalid",start:"bad"}]};
 const previous=["goblin:NBA:2026-12-21","goblin:NFL:2026-12-22","standard:NBA:2026-12-23"];
 assert.deepEqual(goblins.boardDays(data,{day:"2026-12-19",previousScopes:previous}).sort(),
  ["2026-12-19","2026-12-20","2026-12-21"]);
 assert.deepEqual(goblins.boardDays({league:"MLB",games:[]},{day:"2026-12-19",previousScopes:previous}),[]);
});

test("a fresh empty report clears a withdrawn Tomorrow Goblin while Today is selected",()=>{
 const tomorrow={...game,id:"tomorrow",start:iso(NOW+27*3600000)};
 const offer=candidate({id:"tomorrow-offer",game_id:tomorrow.id,start:tomorrow.start});
 const old=read([offer],{...source,games:[game,tomorrow]})[0];assert.ok(old);
 const untouched={rows:[{id:"nfl-saved"}],authoritative:true};
 const boards=new Map([["goblin:NBA:2026-12-20",{rows:[old],authoritative:true}],
  ["goblin:NFL:2026-12-22",untouched]]);
 const empty=report([]),rows=goblins.records(empty,source,{now:NOW});
 assert.equal(goblins.reportValid(empty,NOW),true);
 // The withdrawn fixture has also left source.games. Prior NBA scopes still
 // receive the new empty board; neither the selected day nor filters hide it.
 for(const day of goblins.boardDays(source,{day:"2026-12-19",rows,previousScopes:boards.keys()}))
  boards.set("goblin:NBA:"+day,{rows:rows.filter(r=>goblins.etDay(Date.parse(r.game.start))===day),authoritative:true});
 assert.deepEqual(boards.get("goblin:NBA:2026-12-20"),{rows:[],authoritative:true});
 assert.deepEqual(boards.get("goblin:NBA:2026-12-19"),{rows:[],authoritative:true});
 assert.equal(boards.get("goblin:NFL:2026-12-22"),untouched);
 assert.equal(boards.has("goblin:NBA:2026-12-22"),false);
});

test("reading Goblins never mutates the standard slate, candidates or source receipts",()=>{
 const rows=[candidate()],data=structuredClone(source),original=structuredClone({rows,data});
 read(rows,data);assert.deepEqual({rows,data},original);
 assert.equal(data.picks[0].marketTier,"standard");assert.equal(data.picks[0].estimate,.58);
 assert.equal(read([candidate({probability:null})])[0].estimate,null,"standard estimate is not used as fallback");
});

test("adding a rendered offer requires the same contract and displayed forecast after refresh",()=>{
 const row=read()[0];assert.equal(goblins.sameOffer(row,structuredClone(row)),true);
 for(const change of [{line:20.5},{goblinSide:-1},{game:{...game,start:iso(NOW+7200000)}},
  {playerId:"other"},{providerProjectionId:"other"},{marketTier:"standard"},
  {slipSelection:{...row.slipSelection,estimate:.85}}])
  assert.equal(goblins.sameOffer(row,{...row,...change}),false,JSON.stringify(change));
 assert.equal(goblins.sameOffer(row,null),false);
});

test("presentation no longer exposes a tier preference or a separate browser switch",()=>{
 assert.equal(goblins.preferred,undefined);
 assert.equal(goblins.savePreference,undefined);
 assert.equal(goblins.STORAGE_KEY,undefined);
 assert.deepEqual(read([]),[]);
});

test("draft additions pause when the latest NBA availability no longer permits the player",()=>{
 const row=read()[0],valid={fresh:()=>true,permits:()=>true};
 assert.equal(goblins.availabilityHold(row,"NBA",valid,NOW),"");
 for(const availability of [null,{fresh:()=>false,permits:()=>true},{fresh:()=>true,permits:()=>false},
  {fresh:()=>true},{fresh:()=>{throw Error("loading");}}])
  assert.match(goblins.availabilityHold(row,"NBA",availability,NOW),/review/);
});


test("default combined predictions use only fresh exact offers and current availability",()=>{
 const c=candidate({observed_at:iso(NOW-540000)}),at=iso(NOW-540000);
 const row={id:c.id,player:c.player,player_id:c.player_id,game_id:c.game_id,team:c.team,fixture:c.fixture,
  start:c.start,stat:c.stat,tier:"goblin",line:c.line,side:c.side,source:c.source,
  provider_projection_id:c.provider_projection_id,captured_at:at,observed_at:at,projection:24,
  original_forecast_at:c.forecast_captured_at,vector_forecast_at:iso(NOW-1800000),
  raw_estimate:.72,rank_score:.72,models_agree:5,validated:false};
 const combined=(rows=[row],extra={})=>report([c],{coverage:{NBA:{status:"observed",checked_at:at}},
  hit_rate_selection:{current:[],model_council:{prediction_view:{
   schema:"DAMES_COMBINED_NBA_PREDICTIONS_V1",mode:"default_nba_predictions",generated_at:iso(NOW-60000),
   validated:false,automatic_wagers:false,predictions:rows}}},...extra});
 const availability={fresh:()=>true,permits:()=>true},read=(r)=>goblins.combinedRows(r,source,{now:NOW,availability});
 assert.deepEqual(read(combined()),[row]);
 for(const change of [{line:20.5},{side:"Less"},{rank_score:.9},{models_agree:3},{validated:true},
  {vector_forecast_at:iso(NOW-1000)},{provider_projection_id:"wrong"},{team:"LAL"},{raw_estimate:.75}])
  assert.deepEqual(read(combined([{...row,...change}])),[],JSON.stringify(change));
 assert.deepEqual(goblins.combinedRows(combined(),source,{now:NOW,availability:{fresh:()=>true,permits:()=>false}}),[]);
 assert.deepEqual(read(combined([row],{coverage:{NBA:{status:"stale",checked_at:at}}})),[]);
 const standard={...row,id:"standard-1",tier:"standard",line:25.5,side:"Less",raw_estimate:.71,rank_score:.7};
 const both=combined([standard,row]);
 both.hit_rate_selection.current=[{game_id:standard.game_id,player_id:standard.player_id,team:standard.team,
  stat:standard.stat,start:standard.start,baseline_line:standard.line,baseline_side:standard.side,
  baseline_probability:standard.raw_estimate,observed_at:at}];
 assert.deepEqual(read(both).map(r=>r.tier),["goblin","standard"]);
 both.hit_rate_selection.current=[];
 assert.deepEqual(read(both).map(r=>r.tier),["goblin"]);
});

test("single candidate slip lookup is exactly equivalent to full validated board, including conflicts and expiry",()=>{
 const c=candidate(),other=candidate({id:"other",provider_projection_id:"other"});
 const cases=[
  [report([other,c]),source,NOW],
  [report([c,structuredClone(c)]),source,NOW],
  [report([c,{...c,line:21.5}]),source,NOW],
  [report([c,{...c,status:"withheld"}]),source,NOW],
  [report([other]),source,NOW],
  [report([c],{generated_at:iso(NOW-90*60000)}),source,NOW],
  [report([c],{generated_at:iso(NOW-600000)}),source,NOW],
  [report([c]),source,NOW+30*60000],
  [report([c]),source,Date.parse(game.start)],
  [report([c]),{...source,games:[{...game,state:"live"}]},NOW],
  [report([c]),{...source,games:[game,{...game}]},NOW],
  [report([c]),{...source,status:"loading"},NOW],
 ];
 for(const [snapshot,board,now] of cases){
  const expected=goblins.records(snapshot,board,{now}).find(r=>r.goblinCandidateId===c.id)||null;
  assert.deepEqual(goblins.recordForId(snapshot,board,c.id,{now}),expected);
 }
 const mutable=report([c]);
 assert.ok(goblins.recordForId(mutable,source,c.id,{now:NOW}));
 mutable.candidates.push({...c,projection:30});
 assert.equal(goblins.recordForId(mutable,source,c.id,{now:NOW}),null);
});
test("one slip control does not construct unrelated candidates' probability and projection records",()=>{
 let reads=0;
 const unrelated=Array.from({length:600},(_,i)=>({
  ...candidate({id:"other-"+i,provider_projection_id:"other-"+i}),
  get projection(){reads++;return 24;}
 }));
 const c=candidate(),snapshot=report([...unrelated,c]);
 assert.equal(goblins.recordForId(snapshot,source,c.id,{now:NOW}).line,c.line);
 assert.equal(reads,0);
 assert.equal(goblins.records(snapshot,source,{now:NOW}).length,601);
 assert.ok(reads>=600);
});
