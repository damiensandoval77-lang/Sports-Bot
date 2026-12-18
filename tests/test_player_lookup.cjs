"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path");
const root=path.join(__dirname,"../docs/dames-picks");
const connected=fs.readFileSync(path.join(root,"concept-3-connected.js"),"utf8");
const shell=fs.readFileSync(path.join(root,"simple-app.js"),"utf8");
const chooseSource=connected.slice(connected.indexOf("function choose("),connected.indexOf("\nfunction render(){"));
const feedbackSource=shell.slice(shell.indexOf("  function searchFeedback("),shell.indexOf('  searchInput?.addEventListener("dames:player-search-committed"'));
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

const bindingSource=connected.slice(connected.indexOf("function bindPlayerSearch("),connected.indexOf("\nfunction wire(){"));
function emit(target,type,properties={}){
 const event=new Event(type,{cancelable:true});Object.assign(event,properties);target.dispatchEvent(event);return event;
}
function searchHarness(){
 const jalen=Object.freeze({player:"Jalen Green",player_id:"1630224",team:"NOP"});
 const h=harness({form:{players:[zion,jalen]},selected:jalen});
 const input=Object.assign(new EventTarget(),{value:jalen.player});
 const button=new EventTarget(),document=new EventTarget(),submitted=[];
 button.contains=target=>target===button;
 const bind=new Function("document",bindingSource+"\nreturn bindPlayerSearch;")(document);
 const controller=bind(input,button,query=>{submitted.push(query);return h.choose(query);});
 const edit=(value,event="input")=>{input.value=value;emit(input,event);};
 return {...h,input,button,document,submitted,controller,edit};
}
test("pointer submission preserves the typed player across a native blur-value reversion",()=>{
 for(const pointerType of ["mouse","touch"]){
  const h=searchHarness(),before=JSON.stringify(h.state.picks);
  h.edit("Zion Williamson");emit(h.button,"pointerdown",{pointerType});
  h.edit("Jalen Green","change");
  emit(h.button,"click");
  assert.deepEqual(h.submitted,["Zion Williamson"],pointerType);
  assert.equal(h.input.value,"Zion Williamson");assert.equal(h.state.selected,zion);
  assert.equal(h.state.playerLookup.query,"Zion Williamson");
  assert.equal(JSON.stringify(h.state.picks),before);
 }
});
test("clear, suggestion selection and retyping remain explicit drafts",()=>{
 const h=searchHarness();
 h.edit("Zion Williamson");h.edit("");emit(h.button,"pointerdown");
 h.input.value="Jalen Green";emit(h.button,"click");
 assert.equal(h.submitted.at(-1),"");assert.equal(h.input.value,"");assert.equal(h.state.selected,null);
 h.edit("Jalen Green","change");emit(h.button,"click");
 assert.equal(h.submitted.at(-1),"Jalen Green");assert.equal(h.state.selected.player,"Jalen Green");
 h.edit("No Such NBA Player");emit(h.input,"keydown",{key:"Enter"});emit(h.input,"keyup",{key:"Enter"});
 assert.equal(h.state.selected,null);assert.equal(h.state.playerLookup.matched,false);
 h.edit("Zion Williamson");h.input.value="Jalen Green";emit(h.button,"click");
 assert.equal(h.submitted.at(-1),"Zion Williamson","background DOM changes cannot replace a typed draft");
 assert.equal(h.state.selected,zion);
});
test("Enter allows native suggestion selection and only then commits; composition Enter does not submit",()=>{
 const h=searchHarness();h.edit("Zion Williamson");
 let notifications=0;
 h.input.addEventListener("dames:player-search-committed",()=>{
  notifications++;assert.equal(h.state.playerLookup.query,h.input.value,"feedback follows the completed lookup");
 });
 emit(h.input,"keydown",{key:"Enter",isComposing:true});
 emit(h.input,"keyup",{key:"Enter",isComposing:false});assert.equal(h.submitted.length,0);
 const enter=emit(h.input,"keydown",{key:"Enter",isComposing:false});
 assert.equal(enter.defaultPrevented,false,"native highlighted suggestions must remain selectable");
 h.edit("Jalen Green","change");emit(h.input,"keyup",{key:"Enter",isComposing:false});
 assert.deepEqual(h.submitted,["Jalen Green"]);assert.equal(notifications,1);
 emit(h.input,"keyup",{key:"Enter",isComposing:false});assert.equal(notifications,1);
});
test("canceled pointer gestures and keyboard activation cannot reuse an older pointer query",()=>{
 for(const cancel of [h=>emit(h.document,"pointercancel"),h=>emit(h.document,"pointerup"),
  h=>emit(h.button,"keydown",{key:" "})]){
  const h=searchHarness();h.edit("Zion Williamson");emit(h.button,"pointerdown");
  cancel(h);h.edit("Jalen Green");emit(h.button,"click");
  assert.deepEqual(h.submitted,["Jalen Green"]);
 }
});
test("unchanged background renders do not rebuild native suggestions during typing",()=>{
 const source=connected.slice(connected.indexOf("function render(){"),connected.indexOf("\nasync function resolvePhoto("));
 const input={value:"Jalen Green"},state={league:"NBA",selected:zion,form:{players:[zion]}};
 let replacements=0;
 const list={replaceChildren(){replacements++;input.value="Jalen Green";}};
 const document={body:{classList:{toggle(){}}},createElement:()=>({}),dispatchEvent(){}};
 const render=new Function("state","document","list","Event",
  "let renderNum=0,playerOptionsKey=null;const renderGames=()=>{},renderPlayer=()=>{},makeStats=()=>{},renderProp=()=>{},answer=()=>{};\n"+
  source+"\nreturn render;")(state,document,list,Event);
 render();input.value="Zion Williamson";render();render();
 assert.equal(replacements,1);assert.equal(input.value,"Zion Williamson");
 state.form.players=[zion,{player:"New Verified Player"}];render();
 assert.equal(replacements,2,"new verified choices still update the datalist");
});
test("explicit app selection and sport synchronization reset both draft and pointer intent",()=>{
 const h=searchHarness();
 const source=()=>({selectPlayer:h.choose,setPlayerSearchQuery:h.controller.setQuery,
  selectedPlayer:(h.state.league==="NBA"?h.state.selected:h.state.nflSelected)?.player});
 const window={DS5DashboardSource:source},searchStatus={textContent:""};
 const setterSource=shell.slice(shell.indexOf("  function setPlayerQuery("),shell.indexOf("  const searchStatus="));
 const setPlayerQuery=new Function("window","searchInput",setterSource+"\nreturn setPlayerQuery;")(window,h.input);
 const selectSource=shell.slice(shell.indexOf("  function selectPlayer("),shell.indexOf("  window.DamesSimpleApp="));
 const select=new Function("window","setPlayerQuery","open","sport","searchStatus",
  "let playerMissing=false;\n"+selectSource+"\nreturn selectPlayer;")(window,setPlayerQuery,()=>{},()=>h.state.league,searchStatus);
 h.edit("Zion Williamson");emit(h.button,"pointerdown");
 select("Jalen Green","PTS","1630224","NOP","401910103");emit(h.button,"click");
 assert.equal(h.submitted.at(-1),"Jalen Green");assert.equal(h.input.value,"Jalen Green");
 h.edit("Zion Williamson");emit(h.button,"pointerdown");
 const receiver={player:"Verified Receiver",playerId:"00-0030000",team:"SF",stat:"REC_YDS"};
 h.state.league="NFL";h.state.nflSelected=receiver;h.state.nflPicks=[receiver];
 const leagueNav=new EventTarget();
 const start=shell.indexOf('  leagueNav?.addEventListener("click"');
 const listener=shell.slice(start,shell.indexOf('\n  document.addEventListener("ds5:data-updated"',start));
 new Function("leagueNav","window","setPlayerQuery","searchStatus","sync",
  "let playerMissing=true,restoringHistory=true;\n"+listener)(leagueNav,window,setPlayerQuery,searchStatus,()=>{});
 emit(leagueNav,"click");emit(h.button,"click");
 assert.equal(h.submitted.at(-1),receiver.player);assert.equal(h.input.value,receiver.player);
 assert.equal(h.state.playerLookup.league,"NFL");assert.equal(h.state.playerLookup.matched,true);
});
