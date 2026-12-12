"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const folder=path.join(__dirname,"../docs/dames-picks");
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(folder,"dames_take.js"),"utf8"),context);
const decision=context.DamesPickPolicy.decision, NOW=Date.parse("2026-12-12T15:00:00Z");
const row=Object.freeze({sport:"NBA",source:"PrizePicks",marketTier:"standard",line:5.5,projection:5.6,direction:"MORE",
 start:"2026-12-12T22:00:00Z",captured:"2026-12-12T14:55:00Z",quoteObservedAt:"2026-12-12T14:51:00Z",grade:"PENDING",hit:null});
test("near tie passes for both sports and sides without touching frozen evidence",()=>{
 for(const sport of ["NBA","NFL"])for(const direction of ["MORE","LESS"]){
  const p=Object.freeze({...row,sport,direction,projection:direction==="MORE"?5.75:5.25});
  assert.equal(decision(p,{now:NOW}).code,"thin");
  assert.equal(p.direction,direction);assert.equal(p.grade,"PENDING");assert.equal(p.hit,null);
 }
});
test("settled archive, missing forecasts, and stale quotes cannot appear as actionable",()=>{
 assert.equal(decision({...row,grade:"GRADED"},{now:Date.parse("2026-12-13T00:00:00Z")}).status,"archive");
 assert.equal(decision({...row,quoteOnly:true},{now:NOW}).status,"unavailable");
 assert.equal(decision({...row,projection:7,quoteObservedAt:"2026-12-12T12:00:00Z"},{now:NOW}).code,"stale");
 assert.equal(decision({...row,projection:7,quoteObservedAt:undefined},{now:NOW}).code,"stale");
 assert.equal(decision({...row,projection:7,marketTier:"demon"},{now:NOW}).code,"stale");
 assert.equal(decision({...row,projection:7,injury:{status:"OUT"}},{now:NOW}).code,"context");
});
test("other forecasts keep their original side and aren't mistaken for a proven hit rate",()=>{
 assert.equal(decision({...row,projection:5.76},{now:NOW}).status,"lean");
 assert.equal(decision({...row,projection:7,direction:"LESS"},{now:NOW}).side,"LESS");
});
test("homepage and classic both call shared rule and expose pass reasons",()=>{
 for(const k of ["ds5-v1.js","classic.html","concept-3-connected.js"])assert.match(fs.readFileSync(path.join(folder,k),"utf8"),/DamesPickPolicy/);
 assert.match(fs.readFileSync(path.join(folder,"ds5-v1.js"),"utf8"),/Why the bot passed/);
 assert.match(fs.readFileSync(path.join(folder,"classic.html"),"utf8"),/currentDirectionMark/);
});
test("homepage excludes an actual eligible pass from the ranked set but retains it in review",()=>{
 const ui=fs.readFileSync(path.join(folder,"ds5-v1.js"),"utf8");
 const body=ui.slice(ui.indexOf(" function reviewSlate("),ui.indexOf(" function matchupTime("));
 const v=new Function("stamp","etDate","num",body+";return reviewSlate;")(Date.parse,x=>new Date(x).toISOString().slice(0,10),x=>x==null?null:Number(x));
 const rows=[{...row,playerId:"1",player:"A",stat:"AST"},{...row,playerId:"2",player:"B",stat:"AST",projection:6.5}];
 const state={league:"NBA",games:[{id:"401",start:row.start,state:"scheduled"}],matchEvent:()=>true};
 const out=v(state,rows,NOW,()=>({calibrated:true,opponentAwareVerified:true,rate:.65}),decision);
 assert.equal(out.reviewed,2); assert.equal(out.passes.length,1);assert.equal(out.list.length,1);
 assert.equal(out.list[0].p.player,"B");assert.equal(out.passes[0].decision.code,"thin");
});test("opt-in Top 5 deduplicates after eligibility using stable ID and the original market order",()=>{
 const ui=fs.readFileSync(path.join(folder,"ds5-v1.js"),"utf8");
 const body=ui.slice(ui.indexOf(" function reviewSlate("),ui.indexOf(" function matchupTime("));
 const review=new Function("stamp","etDate","num",body+";return reviewSlate;")(Date.parse,x=>new Date(x).toISOString().slice(0,10),x=>x==null?null:Number(x));
 const r=(id,stat,rate,extra={})=>({...row,playerId:id,player:id<3?"Same Name":"Player "+id,stat,rate,projection:7,...extra});
 for(const sport of ["NBA","NFL"]){
  const state={league:sport,games:[{id:"401",start:row.start,state:"scheduled"}],matchEvent:()=>true};
  const props=[r(1,"AST",.80),r(1,"PTS",.80),r("1","REB",.79),r(2,"PRA",.78),r(3,"PTS",.77),r(4,"PTS",.76),r(5,"PTS",.75),
   r(1,"FG3",.99,{quoteObservedAt:"2026-12-12T12:00:00Z"}),
   r(1,"FG3A",.98,{projection:5.6}),r(7,"PTS",.97,{marketTier:"goblin"}),
   r(8,"PTS",.96,{source:"Underdog"}),r(9,"PTS",.95,{opponentAwareVerified:false})].map(p=>({...p,sport}));
  const estimate=p=>({calibrated:true,opponentAwareVerified:p.opponentAwareVerified!==false,rate:p.rate});
  const normal=review(state,props,NOW,estimate,decision);
  const distinct=review(state,props,NOW,estimate,decision,true);
  assert.deepEqual(normal.topList.map(x=>x.p.stat),["AST","PTS","REB","PRA","PTS"]);
  assert.deepEqual(distinct.topList.map(x=>x.p.playerId),[1,2,3,4,5]);
  assert.equal(distinct.topList[0].p.stat,"AST"); // unchanged tie order within the same name
  assert.equal(distinct.topList[1].p.player,"Same Name"); // distinct ID with an identical name
  assert.deepEqual(distinct.list,normal.list); // standard Props table remains unchanged
  assert.deepEqual(distinct.passes,normal.passes);
  assert.equal(distinct.passes[0].p.stat,"FG3A");
  assert.equal(distinct.qualified,7);
  assert.deepEqual(review(state,[props[7],props[8]],NOW,estimate,decision,true).topList,[]);
 }
});
