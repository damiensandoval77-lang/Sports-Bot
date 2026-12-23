// Live ESPN browser-direct behavioral contracts. All fixtures are original synthetic test data.
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const ctx={Intl,Date,AbortController,setTimeout,clearTimeout};vm.createContext(ctx);
for(const f of ["feeds.js","live_direct.js"])vm.runInContext(fs.readFileSync("docs/dames-picks/"+f,"utf8"),ctx);
const m=ctx.DamesPicksModel,L=ctx.DamesPicksLive;
const plain=x=>JSON.parse(JSON.stringify(x));
const competitors=(away,home,a,h)=>[
 {homeAway:"away",team:{displayName:away},score:a},
 {homeAway:"home",team:{displayName:home},score:h}];
const event=(id,status,away,home,a,h)=>({id,
 status:{period:2,displayClock:"5:00",type:{state:status,shortDetail:"5:00 · 2nd"}},
 competitions:[{competitors:competitors(away,home,a,h)}]});
const summary=(away,home,team,rows)=>({
 header:{competitions:[{competitors:competitors(away,home)}]},
 boxscore:{players:[{team:{abbreviation:team},
  statistics:[{labels:["MIN","PTS","REB","AST"],athletes:rows}]}]}});
const player=(id,name,stats,extra={})=>({athlete:{id,displayName:name},stats,...extra});
const NOW=Date.parse("2026-11-11T01:10:00Z");
test("ESPN aliases attach Knicks, Jazz, Warriors, Pelicans, Spurs, Wizards to the correct ledger franchise",()=>{
 for(const [api,ledger] of [["NY","NYK"],["UTAH","UTA"],["GS","GSW"],["NO","NOP"],["SA","SAS"],["WSH","WAS"]])
  assert.equal(m.nbaTeam(api),m.nbaTeam(ledger));
 const {feed}=L.build(NOW,[event("1","in","Milwaukee Bucks","New York Knicks","34","58")],
  {"1":summary("Milwaukee Bucks","New York Knicks","NY",[player("9","Jalen Brunson",["20","14","2","6"])])});
 const [r]=m.attachLive([{sport:"NBA",player:"Jalen Brunson",team:"NYK",
  game:"Milwaukee Bucks @ New York Knicks",stat:"PRA"}],feed,null,NOW);
 assert.equal(r.live.actual,22);
 assert.equal(r.live.source,"ESPN direct (browser)");
});
test("DNP rows are excluded and mismatched game summaries never attach a player's totals",()=>{
 const {feed}=L.build(NOW,[event("1","in","A","B","1","2"),event("2","in","C","D","3","4")],
  {"1":summary("A","B","AAA",[player("1","Played",["10","4","1","1"]),player("2","Sat",[],{didNotPlay:true})]),
   "2":summary("X","Y","CCC",[player("3","Wrong",["9","9","9","9"])])});
 assert.deepEqual(plain(feed.games[0].player_rows.map(p=>p.player)),["Played"]);
 assert.deepEqual(plain(feed.errors.map(e=>e.reason)),["DIFFERENT_GAME"]);
});
test("Pregame scores do not masquerade as live; in and final scores are real observations",()=>{
 const {board}=L.build(NOW,[event("1","pre","A","B","0","0"),
  event("2","in","C","D","50","48"),event("3","post","E","F","101","99")],{});
 assert.deepEqual(plain(board.games.map(g=>[g.game,g.away_score,g.home_score,g.game_state])),
  [["C @ D",50,48,"in"],["E @ F",101,99,"post"]]);
});
test("Per-game newer genuine player observations supersede older and empty upstream cannot erase them",()=>{
 const snapshot={status:"OK",captured_at:"2026-11-11T01:08:00Z",games:[
  {game:"A @ B",state:"in",observed_at:"2026-11-11T01:08:00Z",player_rows:[{player:"Old"}]},
  {game:"C @ D",state:"in",observed_at:"2026-11-11T01:09:59Z",player_rows:[{player:"Keep"}]}]};
 const direct={captured_at:"2026-11-11T01:09:00Z",games:[
  {game:"A @ B",state:"in",observed_at:"2026-11-11T01:09:00Z",player_rows:[{player:"New"}]},
  {game:"C @ D",state:"in",observed_at:"2026-11-11T01:09:00Z",player_rows:[]}]};
 const result=L.mergeFeeds(snapshot,direct,NOW);
 assert.equal(result.games.find(g=>g.game==="A @ B").player_rows[0].player,"New");
 assert.equal(result.games.find(g=>g.game==="C @ D").player_rows[0].player,"Keep");
 assert.equal(result.games.length,2);
});
test("Direct scoreboard restores scores on actual merged live matchup cards even if snapshot is stale",()=>{
 const stale={generated_at:"2026-11-10T17:00:00Z",is_live_score_source:true,
  games:[{id:"7",game:"A @ B",game_state:"pre",away_score:null,home_score:null}]};
 const {feed,board}=L.build(NOW,[event("7","in","A","B","30","28")],
  {"7":summary("A","B","AAA",[player("1","P",["10","4","1","1"])])});
 const actual=m.gameCatalog(feed,null,null,null,NOW,L.mergeScores(stale,board,NOW));
 assert.equal(actual[0].awayScore,30);assert.equal(actual[0].homeScore,28);
 assert.equal(actual[0].players.length,1);
});
test("Fresh per-game score wins independently; stale or mismatched scores never overwrite good scores",()=>{
 const old={generated_at:"2026-11-11T01:06:00Z",is_live_score_source:true,
  games:[{id:"7",game:"A @ B",game_state:"in",away_score:30,home_score:28},
   {id:"8",game:"C @ D",game_state:"in",away_score:40,home_score:39}]};
 const fresh={generated_at:"2026-11-11T01:09:00Z",is_live_score_source:true,
  games:[{id:"7",game:"A @ B",game_state:"in",away_score:35,home_score:31}]};
 const merged=L.mergeScores(old,fresh,NOW);
 assert.equal(merged.games.find(g=>g.game==="A @ B").away_score,35);
 assert.equal(merged.games.find(g=>g.game==="C @ D").away_score,40);
 const failed=L.mergeScores(merged,null,NOW);
 assert.equal(failed.games.length,2);
});
test("ESPN network failure retains fallback: never invent success",async()=>{
 const result=await L.fetchNBA({now:NOW,fetch:async()=>({ok:false,status:403})});
 assert.equal(result,null);
});

test("fresh pregame status survives advertised tip without invented live scores or players",()=>{
 const {feed,board}=L.build(NOW,[event("7","pre","A","B","0","0")],{});
 assert.equal(feed.games[0].state,"pre");
 assert.equal(board.games.length,0);
 const schedule={games:[{id:"7",game:"A @ B",start:"2026-11-11T01:00:00Z"}]};
 const [g]=m.gameCatalog(L.mergeFeeds(null,feed,NOW),null,schedule,null,NOW,board);
 assert.equal(g.state,"scheduled");assert.equal(g.players.length,0);
 assert.equal(g.awayScore,null);assert.equal(g.homeScore,null);
 const [stale]=m.gameCatalog(L.mergeFeeds(null,feed,NOW+21*60000),null,schedule,null,NOW+21*60000,board);
 assert.equal(stale.state,"unknown");
});
test("pregame observations cannot erase an existing fresh live player snapshot",()=>{
 const old={captured_at:new Date(NOW-1000).toISOString(),games:[{game:"A @ B",state:"in",player_rows:[{player:"P"}]}]};
 const {feed}=L.build(NOW,[event("7","pre","A","B","0","0")],{});
 const result=L.mergeFeeds(old,feed,NOW);
 assert.equal(result.games[0].state,"in");assert.equal(result.games[0].player_rows.length,1);
});
test("real live and final scoreboard observations override preserved pregame status",()=>{
 const pre=L.build(NOW-1000,[event("7","pre","A","B","0","0")],{});
 const schedule={games:[{id:"7",game:"A @ B",start:"2026-11-11T01:00:00Z"}]};
 for(const st of ["in","post"]){
  const next=L.build(NOW,[event("7",st,"A","B","35","33")],{});
  const [g]=m.gameCatalog(L.mergeFeeds(pre.feed,next.feed,NOW),null,schedule,null,NOW,L.mergeScores(pre.board,next.board,NOW));
  assert.equal(g.state,st==="in"?"in":"final");
  assert.equal(g.awayScore,35);assert.equal(g.homeScore,33);assert.equal(g.players.length,0);
 }
});
test("summary clock and score stay coherent with newer player totals",()=>{
 const e=event("1","in","A","B","0","0");e.status={period:1,displayClock:"12:00",clock:720,type:{state:"in"}};
 const s=summary("A","B","AAA",[player("9","Tester",["3","5","2","1"])]);
 s.header.id="1";Object.assign(s.header.competitions[0],{id:"1",status:{period:1,displayClock:"9:27",type:{state:"in",shortDetail:"9:27 - 1st"}},competitors:competitors("A","B","5","5")});
 const x=L.build(NOW,[e],{"1":s});assert.equal(x.feed.games[0].displayClock,"9:27");assert.equal(x.feed.games[0].clock,null);assert.equal(x.board.games[0].away_score,5);
 assert.equal(m.livePace(5,"NBA",1,x.feed.games[0].displayClock),null);
 s.header.competitions[0].status.displayClock="6:00";
 assert.equal(m.livePace(5,"NBA",1,L.build(NOW,[e],{"1":s}).feed.games[0].displayClock).value,40);
 delete s.header.competitions[0].status;assert.equal(L.build(NOW,[e],{"1":s}).feed.games[0].period,null);
 s.header.id="2";assert.equal(L.build(NOW,[e],{"1":s}).feed.games.length,0);
});
test("final summary cannot produce live pace or overwrite frozen grades",()=>{
 const s=summary("A","B","AAA",[player("9","Tester",["30","20","2","1"])]);
 s.header.competitions[0].status={period:4,displayClock:"0:00",type:{state:"post"}};
 const x=L.build(NOW,[event("1","in","A","B","10","10")],{"1":s});
 assert.equal(x.feed.games[0].state,"post");
 assert.equal(m.attachLive([{sport:"NBA",player:"Tester",team:"AAA",game:"A @ B",stat:"PTS"}],x.feed,null,NOW)[0].live,null);
});
test("UI surfaces guarded pace on game rows and pick detail",()=>{
 const html=fs.readFileSync("docs/dames-picks/classic.html","utf8");
 assert.ok(html.includes('g.state==="in"&&p.live?.actual===actual&&Number.isFinite(p.live?.pace?.value)'));
 assert.ok(html.includes('Game-clock pace; not an AI forecast'));
 assert.ok(html.includes('Pace unavailable: needs a fresh regulation clock and at least 5 elapsed minutes.'));
});

test("pregame team moneylines remain separate and disappear at tip or when a score exists",()=>{
 const start=NOW+60000,time=new Date(start).toISOString(),e=event("42","pre","Boston Celtics","Brooklyn Nets",0,0);
 e.status.type.name="STATUS_SCHEDULED";e.date=time;
 const comp=e.competitions[0];comp.competitors[0].team.id="2";comp.competitors[1].team.id="17";
 const offer={provider:{id:"100",name:"DraftKings"},awayTeamOdds:{team:{id:"2"}},homeTeamOdds:{team:{id:"17"}},
  moneyline:{away:{close:{odds:"-297"}},home:{close:{odds:"+242"}}}};
 comp.odds=[offer];
 const {feed,board,pregameMoneylines}=L.build(NOW,[e],{});
 const g={id:"42",start:time,game:"Boston Celtics @ Brooklyn Nets"};
 assert.equal(pregameMoneylines.length,1);assert.equal(board.games.length,0);assert.equal(feed.games[0].state,"pre");
 assert.equal(L.moneylineForGame(pregameMoneylines,g,null,NOW).away,"-297");
 assert.equal(L.moneylineForGame(pregameMoneylines,g,{},NOW),null);
 assert.equal(L.moneylineForGame(pregameMoneylines,g,null,start),null);
 assert.equal(L.moneylineForGame(pregameMoneylines,{...g,game:"Other @ Fixture"},null,NOW),null);
 assert.equal(L.moneylineForGame([{...pregameMoneylines[0],observed_at:new Date(NOW-120001).toISOString()}],g,null,NOW),null);
 e.status.type.state="in";assert.equal(L.build(NOW,[e],{}).pregameMoneylines.length,0);
 e.status.type.state="post";assert.equal(L.build(NOW,[e],{}).pregameMoneylines.length,0);
 e.status.type.state="pre";offer.awayTeamOdds.team.id="17";assert.equal(L.pregameMoneyline(e,NOW),null);
 offer.awayTeamOdds.team.id="2";delete offer.moneyline.home.close;assert.equal(L.pregameMoneyline(e,NOW),null);
});

test("NFL reuses the existing scoreboard for later moneylines and in-progress scores without a box score",async()=>{
 const upcoming=event("51","pre","Buffalo Bills","Green Bay Packers",0,0),live=event("52","in","Denver Broncos","New York Jets",14,7);
 upcoming.date=new Date(NOW+5*3600000).toISOString();upcoming.status.type.name="STATUS_SCHEDULED";
 live.date=new Date(NOW-3600000).toISOString();
 for(const [e,teams] of [[upcoming,["BUF","GB"]],[live,["DEN","NYJ"]]])e.competitions[0].competitors.forEach((x,i)=>Object.assign(x.team,{id:String(i+1),abbreviation:teams[i]}));
 upcoming.competitions[0].odds=[{provider:{id:"100",name:"DraftKings"},awayTeamOdds:{team:{id:"1"}},homeTeamOdds:{team:{id:"2"}},moneyline:{away:{close:{odds:"-130"}},home:{close:{odds:"+110"}}}}];
 const schedule={games:[{game_id:"buf-gb",kickoff_utc:upcoming.date,away:"BUF",home:"GB"},{game_id:"den-nyj",kickoff_utc:live.date,away:"DEN",home:"NYJ"}]};
 const paths=[];const result=await L.fetchNFL(schedule,{now:NOW,fetch:async url=>{
  paths.push(url);if(url.includes("/summary"))throw Error("fixture: players feed unavailable");
  return {ok:true,json:async()=>({events:[upcoming,live]})};
 }});
 const pre=result.scoreboard.find(g=>g.game_id==="buf-gb"),started=result.scoreboard.find(g=>g.game_id==="den-nyj");
 assert.equal(pre.away_score,null);assert.equal(pre.moneyline.home,"+110");assert.equal(started.away_score,14);
 assert.equal(started.moneyline,null);assert.equal(result.games.some(g=>g.game_id==="den-nyj"),false);
 assert.equal(paths.length,2);
});

test("scoreboard game controls open the exact matchup and omit the check-time label",()=>{
 const source=fs.readFileSync("docs/dames-picks/concept-3-connected.js","utf8");
 const out=source.slice(source.indexOf("function renderGames()"),source.indexOf("function picksOfSelected()"));
 assert.match(out,/createElement\("button"\)/);
 assert.match(out,/dataset\.ds5GameId=gameId/);
 assert.match(out,/CustomEvent\("ds5:open-game-lines",\{detail:\{gameId,league\}\}\)/);
 assert.doesNotMatch(out,/Checked|checked\+|observed_at/);
 const index=fs.readFileSync("docs/dames-picks/index.html","utf8");
 const gameScripts=[...index.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)]
  .map(match=>new URL(match[1].replaceAll("&amp;","&"),"https://ds5.test/dames-picks/"))
  .filter(url=>url.pathname.endsWith("/game-lines.js"));
 assert.equal(gameScripts.length,1,"The exact-game renderer must be loaded once");
 assert.ok(gameScripts[0].searchParams.get("v"),"The exact-game renderer must have an asset version");
});

require("../../tests/test_ds5_game_lines.cjs");

test("official NBA liveData ID joins only a unique identical canonical schedule fixture",()=>{
 const start="2026-12-23T00:00:00Z",now=Date.parse("2026-12-23T00:30:00Z"),generated_at=new Date(now).toISOString();
 const schedule={id:"401910169",game:"Toronto Raptors @ Washington Wizards",start,date_eastern:"2026-12-22",away_abbreviation:"TOR",home_abbreviation:"WAS"};
 const row={...schedule,id:"0022600420",game_state:"in",away_score:0,home_score:6};
 const board=games=>({is_live_score_source:true,status:"OBSERVED_NBA_LIVE_SCOREBOARD",generated_at,games});
 assert.equal(L.nbaScoreForScheduleGame(board([row]),schedule,now).away_score,0);
 assert.equal(L.nbaScoreForScheduleGame(board([row]),schedule,now).home_score,6);
 assert.equal(schedule.id,"401910169");
 for(const bad of [{...row,start:"2026-12-23T01:00:00Z"},{...row,date_eastern:"2026-12-23"},
  {...row,home_abbreviation:"TOR"},{...row,id:"another-id"},{...row,game:"Wrong matchup"},
  {...row,away_score:null},{...row,observed_at:"2026-12-22T23:50:00Z"}])
   assert.equal(L.nbaScoreForScheduleGame(board([bad]),schedule,now),null);
 assert.equal(L.nbaScoreForScheduleGame(board([row,{...row,id:"0022600429"}]),schedule,now),null);
 assert.equal(L.nbaScoreForScheduleGame({...board([row]),is_live_score_source:false},schedule,now),null);
 const exact={...row,id:schedule.id};
 assert.equal(L.nbaScoreForScheduleGame(board([exact]),schedule,now).id,schedule.id);
});
