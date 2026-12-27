const test=require("node:test"),assert=require("node:assert/strict"),m=require("../scripts/partner-research-local.cjs"),research=require("../docs/dames-picks/partner-research.js");
const now=Date.parse("2026-12-27T00:45:00Z"),start="2026-12-27T01:00:00Z",seen="2026-12-27T00:44:00Z";
const r={league:"NBA",game_id:"g",official_game_id:"nba-final",player_id:"42",player:"Example",team:"ATL",away:"ATL",home:"MIA",start,observed_at:seen};
const wrap=(source,records)=>({schema:research.SCHEMA,source,authorized_local_use:true,records});
const hash=s=>"fixture-hash:"+s; // deterministic test only; CLI uses SHA-256
const fixture={league:"nba",id:"event",start,away:{id:"ATL"},home:{id:"MIA"}};
const mapping={league:"NBA",game_id:"g",away:"ATL",home:"MIA",provider_away:"ATL",provider_home:"MIA",start,markets:[{player_id:"42",player:"Example",team:"ATL",provider_player_id:"provider42",provider_player_name:"Example",provider_team:"ATL",stat:"PTS",line:20.5}]};
const line={id:"line",event:"event",type:"player_points",period:"full",line:20.5,player:{id:"provider42",name:"Example",team:"ATL"},prices:[{book:"dk",side:"yes",prob:.55},{book:"dk",side:"no",prob:.5}]};
test("BestBook two bounded exact-fixture reads, no quarter or wrong player join",async()=>{
 const calls=[],f=async route=>{calls.push(route);return calls.length===1?{seq:1,live:true,events:[fixture]}:{seq:2,live:true,event:fixture,lines:[{...line,period:"1q"},{...line,player:{...line.player,id:"other"}},line]};};
 const x=await m.collectBestBook(mapping,f,["dk"],()=>now);
 assert.equal(x.records.length,1);assert.equal(x.records[0].provider_line_id,"line");assert.equal(calls.length,2);
 assert.ok(calls[1].includes("types=player_points"));
});
test("stale board and mismatched fixture fail before line fetch",async()=>{
 let calls=0;const f=async()=>{calls++;return {seq:1,live:false,events:[fixture]};};
 let failed=false;try{await m.collectBestBook(mapping,f,["dk"],()=>now);}catch{failed=true;}
 assert.equal(failed,true);assert.equal(calls,1);
});
test("pregame frozen receipt and paired final evaluation, no auto promotion",()=>{
 const data=wrap("courtai",[{...r,context:{projected_minutes:30,projections:{PTS:24}}}]),receipt=m.freeze(data,now,hash);
 const f={verified_final:true,league:"NBA",game_id:"nba-final",player_id:"42",team:"ATL",start,stat:"PTS",line:null,captured_at:"2026-12-27T00:30:00Z",projection:22,actual:25};
 const result=m.evaluate([receipt,receipt],[f],hash);assert.equal(result.groups.length,1);assert.equal(result.groups[0].samples,1);assert.equal(result.groups[0].baseline,3);assert.equal(result.groups[0].candidate,1);assert.equal(result.promoted,false);
 assert.throws(()=>m.freeze(data,Date.parse(start),hash));assert.throws(()=>m.validateFrozen({...receipt,sha256:"changed"},hash));
});
test("what-if output never enters evaluation and post-observation baseline excluded",()=>{
 const k={...r,stat:"PTS",line:20.5,period:"full",scenario:"what_if",source_reference:"authorized response",projection:26,over_probability:.6};
 const f={verified_final:true,league:"NBA",game_id:"nba-final",player_id:"42",team:"ATL",start,stat:"PTS",line:20.5,captured_at:"2026-12-27T00:30:00Z",projection:22,actual:25,over_probability:.55};
 assert.equal(m.evaluate([m.freeze(wrap("sportsking",[k]),now,hash)],[f],hash).groups.length,0);
 const baseline={...k,scenario:"baseline"};
 assert.equal(m.evaluate([m.freeze(wrap("sportsking",[baseline]),now,hash)],[{...f,captured_at:new Date(now).toISOString()}],hash).groups.length,0);
 assert.equal(m.evaluate([m.freeze(wrap("sportsking",[baseline]),now,hash)],[f],hash).groups.length,2);
});
test("CSV preserves quoted comma and newline fields",()=>assert.deepEqual(m.csv('a,b\n1,"x,y"\n2,"z\nw"\n'),[{a:"1",b:"x,y"},{a:"2",b:"z\nw"}]));
