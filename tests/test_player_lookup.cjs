"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path");
const root=path.join(__dirname,"../docs/dames-picks");
const connected=fs.readFileSync(path.join(root,"concept-3-connected.js"),"utf8");
const shell=fs.readFileSync(path.join(root,"simple-app.js"),"utf8");
const chooseSource=connected.slice(connected.indexOf("function choose("),connected.indexOf("\nfunction render(){"));
const feedbackSource=shell.slice(shell.indexOf("  function searchFeedback("),shell.indexOf("  search?.querySelector(\"button\")"));
const normalize=value=>String(value||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
const zion=Object.freeze({player:"Zion Williamson",player_id:"1629627",team:"NOP"});
const frozen=Object.freeze({player:"Zion Williamson",playerId:"1629627",stat:"AST",line:3.5,
 projection:4,probability:.57,captured:"2026-12-14T01:31:00Z",start:"2026-12-14T02:00:00Z"});
function harness(extra={}){
 const state={league:"NBA",form:{players:[zion]},selected:zion,nflSelected:null,
  detailGameId:"401910103",stat:"AST",picks:[frozen],...extra};
 const notices=[],renders=[],input={value:zion.player};
 const snapshot=()=>({selected:state.league==="NBA"?state.selected:state.nflSelected,
  gameId:state.detailGameId,lookup:state.playerLookup});
 const render=()=>renders.push(snapshot());
 const choose=new Function("state","norm","document","$","render","changeNotice","supported","wireNBAStat","wireNFLStat",
  "let photoRequest=0;\n"+chooseSource+"\nreturn choose;")(
  state,normalize,{body:{dataset:{appShell:"simple"}}},()=>input,render,
  message=>{notices.push({message,...snapshot()});render();},{AST:true,PTS:true},()=>{},()=>{});
 return {state,choose,renders,notices,render,input};
}
test("a mismatched canonical ID clears the active identity before notifying refresh listeners",()=>{
 const h=harness(),before=JSON.stringify(h.state.picks);
 assert.equal(h.choose("Zion Williamson","AST","999999","NOP","401910103"),false);
 assert.equal(h.state.selected,null);
 assert.equal(h.state.detailGameId,null);
 assert(h.notices.length);
 assert(h.renders.every(x=>x.selected===null&&x.gameId===null));
 assert.equal(h.state.playerLookup.matched,false);
 assert.equal(h.state.playerLookup.query,"Zion Williamson");
 assert(Object.isFrozen(h.state.playerLookup));
 assert.equal(JSON.stringify(h.state.picks),before);
 assert.equal(h.state.form.players[0],zion);
});
test("an unsuccessful name search stays empty through queued source refreshes, then recovers explicitly",async()=>{
 const h=harness();
 assert.equal(h.choose("No Such NBA Player"),false);
 const failed=h.state.playerLookup;
 await Promise.resolve().then(()=>h.render());
 await Promise.resolve().then(()=>h.render());
 assert.equal(h.state.selected,null);
 assert(h.renders.every(x=>x.selected===null&&x.gameId===null));
 assert.equal(h.state.playerLookup,failed);
 assert.equal(h.choose("Zion Williamson","AST","1629627","NOP","401910103"),true);
 assert.equal(h.state.selected,zion);
 assert.equal(h.state.detailGameId,"401910103");
 assert.equal(h.state.playerLookup.matched,true);
 assert.equal(failed.matched,false,"a later successful search cannot rewrite its earlier result");
 assert.equal(h.state.picks[0],frozen,"selection never rebuilds the saved forecast");
});
test("unavailable and unmatched NFL feeds clear only the requested sport's active selection",()=>{
 const nfl=Object.freeze({player:"Example Receiver",playerId:"00-0030000",team:"SF",stat:"REC_YDS"});
 for(const nflPicks of [undefined,[],[nfl]]){
  const h=harness({league:"NFL",nflSelected:nfl,nflPicks});
  assert.equal(h.choose("Unknown Receiver","REC_YDS","wrong","SF","2026_15_SF_LAC"),false);
  assert.equal(h.state.nflSelected,null);
  assert.equal(h.state.selected,zion,"a different sport's saved selection is not overwritten");
  assert.equal(h.state.detailGameId,null);
  assert.equal(h.state.playerLookup.league,"NFL");
 }
});
function feedback(source,query){
 const status={textContent:""},frames=[];
 const controller=new Function("window","searchInput","sport","updatePlayer","searchStatus",
  "let playerMissing=false;\n"+feedbackSource+"\nreturn ()=>{searchFeedback();return playerMissing;};")(
  {DS5DashboardSource:()=>source},{value:query},()=>"NBA",()=>frames.push(true),status);
 return {missing:controller(),status:status.textContent,frames};
}
test("the shell accepts only the explicit matching lookup result, never an old matching display name",()=>{
 const source={league:"NBA",status:"complete",selectedPlayer:zion.player,
  playerLookup:Object.freeze({query:"No Such NBA Player",league:"NBA",matched:false})};
 assert.equal(feedback(source,"No Such NBA Player").missing,true);
 assert.equal(feedback(source,zion.player).missing,true,"a mutable input cannot turn a failed attempt into success");
 assert.equal(feedback({...source,playerLookup:{query:zion.player,league:"NBA",matched:false}},zion.player).missing,true);
 assert.equal(feedback({...source,playerLookup:{query:zion.player,league:"NFL",matched:true}},zion.player).missing,true);
 assert.equal(feedback({...source,playerLookup:undefined},zion.player).missing,true);
 const found={...source,playerLookup:{query:zion.player,league:"NBA",matched:true}};
 assert.equal(feedback(found,zion.player).missing,false);
 assert.equal(feedback(found,"No Such NBA Player").missing,true);
});
