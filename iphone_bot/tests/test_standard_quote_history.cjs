const {test}=require("node:test"), assert=require("node:assert/strict");
require("../../docs/dames-picks/line-history.js");
const {collect}=globalThis.StandardLineHistory;
const at=(hour, minute=0) => new Date(Date.UTC(2026,11,12,hour,minute)).toISOString();
const now=Date.parse(at(17)), source="native_prizepicks_public";
const q=(line=10.5, hour=14, extra={})=>({id:"pp1",player:"Alex Guard",team:"NYK",
 game:"New York Knicks @ Miami Heat",stat:"AST",line,starts_at:at(19),observed_at:at(hour),
 source_generated_at:at(hour,2),tier:"standard",more_tier:"standard",less_tier:"standard",
 source,is_demo:false,...extra});
const archive=(...quotes)=>({status:"VERIFIED_PRETIP_PRIZEPICKS_QUOTES_ARCHIVE",quotes});
const board=(generated_at,...board_offers)=>({generated_at,board_offers,status:"LIVE_NATIVE_PRIZEPICKS_LINES",source});
const frozen=(extra={})=>({sport:"NBA",marketTier:"standard",player:q().player,team:q().team,
 game:q().game,stat:"AST",start:at(19),line:10.5,captured:at(15),direction:"MORE",...extra});
test("Archived distinct prices keep first receipt; fresh board return is not appended to history; frozen price never moves",()=>{
 const [g]=collect(archive(q(),q(11.5,15),q(10.5,16)),board(at(16,40),q(10.5,16,{observed_at:at(16,39)})),[frozen()],now);
 assert.deepEqual(g.history, [{line:10.5,at:Date.parse(at(14))},{line:11.5,at:Date.parse(at(15))}]);
 assert.equal(g.opening.line,10.5);
 assert.deepEqual(g.board.map(r=>r.line),[10.5]);
 assert.deepEqual(g.frozen.map(r=>[r.direction,r.line]),[["MORE",10.5]]);
});
test("Reject alternatives, demo, unknown source, posttip, future, missing tier, and nonnumeric quote",()=>{
 assert.equal(collect(archive(q(10,14,{tier:"demon",more_tier:"demon",less_tier:"demon"}),
  q(10,14,{less_tier:"goblin"}),q(10,14,{is_demo:true}),q(10,14,{source:"unverified"}),
  q(10,19),q(10,18),q(10,14,{starts_at:null}),q("10")),null,[],now).length,0);
});
test("Stale, wrong-provider, or future snapshots never count as current",()=>{
 assert.equal(collect(null,board(at(15),q(12,15)),[],now).length,0);
 assert.equal(collect(null,board(at(18),q(12,17)),[],now).length,0);
 assert.equal(collect(null,board(at(17),q(12,16,{source:"independent_prizepicksapi_com"})),[],now).length,0);
 assert.equal(collect(null,board(at(17),q(12,15)),[],now).length,0);
});
test("Multiple current standard thresholds remain distinct and tied first archive receipts have no unique opening",()=>{
 const [g]=collect(archive(q(),q(11.5)),board(at(17),q(12,17),q(12.5,17)),[],now);
 assert.equal(g.opening,null);
 assert.deepEqual(g.board.map(r=>r.line),[12,12.5]);
});
test("Matching names are not merged across stat, team, matchup or start; quote-only not frozen",()=>{
 const groups=collect(archive(q()),null,[frozen({stat:"PRA"}),frozen({team:"MIA"}),
  frozen({game:"Different game"}),frozen({start:at(20)}),frozen({quoteOnly:true})],now);
 assert.equal(groups.length,5);
 assert.equal(groups.find(g=>g.history.length).frozen.length,0);
});
