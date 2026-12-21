const test=require("node:test");
const assert=require("node:assert/strict");
const {lineCoverage,stories,officialOut,modelOnlyMatches}=require("../docs/dames-picks/slate-context.js");
const now=Date.parse("2026-12-12T15:25:00Z");
const start="2026-12-12T22:00:00Z", other="2026-12-13T00:00:00Z";
const game={id:"a",state:"scheduled",start,away_code:"MIL",home_code:"MEM",away_name:"Milwaukee Bucks",home_name:"Memphis Grizzlies"};
const next={id:"b",state:"scheduled",start:other,away_code:"CHA",home_code:"WAS"};
const s={league:"NBA",games:[game,next],formPlayers:[{player_id:"7",team:"MIL",metrics:{MIN:{l5:31.5}}}]};
const verified={is_standard:true,league:"NBA",bookmaker:"prizepicks",line:22.5,event_start:start,
 observed_at:"2026-12-12T15:05:00Z",matchup:"Milwaukee Bucks @ Memphis Grizzlies"};
const backup={status:"VERIFIED_BACKUP_COMPARISONS",date:"2026-12-12",calibrated:false,rows:[
 {gameId:"a",home:"MEM",away:"MIL",line:12.5,observed:"2026-12-12T15:08:00Z",start},
 {gameId:"a",home:"MEM",away:"MIL",line:2.5,observed:"2026-12-12T15:07:00Z",start}]};
test("dedupe games across quote sources and keep partial slate coverage",()=>{
 const r=lineCoverage(s,{NBA:{status:"available",quotes:[verified]}},backup,now);
 assert.equal(r.covered,1);assert.equal(r.total,2);assert.equal(r.fresh,1);assert.equal(r.backupCount,2);
 assert.equal(r.observed,Date.parse(backup.rows[0].observed));
 assert.match(r.status,/1 of 2/);
});
test("expired, missing, unavailable and no-slate states differ",()=>{
 assert.equal(lineCoverage(s,{NBA:{status:"empty",quotes:[]}},null,now).status,"No fresh standard quotes for today's games");
 assert.equal(lineCoverage(s,{NBA:{status:"unavailable",quotes:[]}},null,now).status,"Market cache unavailable");
 assert.equal(lineCoverage(s,null,backup,Date.parse("2026-12-12T17:00:00Z")).status,"Stale quotes only");
 assert.equal(lineCoverage({league:"NBA",games:[]},null,null,now).status,"No remaining pregame games today");
});
test("future observations, wrong fixtures, unchecked tiers and NFL backup cannot add coverage",()=>{
 const quotes=[{...verified,observed_at:"2026-12-12T15:25:01Z"},{...verified,event_start:other},
               {...verified,is_standard:false},{...verified,event_id:"wrong",matchup:"Wrong @ Team"}];
 const result=lineCoverage(s,{NBA:{status:"available",quotes}},null,now);
 assert.equal(result.covered,0);assert.equal(result.unassigned,2);
 assert.equal(lineCoverage({...s,league:"NFL"},null,backup,now).covered,0);
});
test("only official, relevant, pregame reports tied to actual rotations generate news",()=>{
 const p={player:"Test Player",player_id:"7",team:"MIL",game_date:"2026-12-12",status:"Out"};
 const official={status:"OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified:true,
  source_pdf:"https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-12_10_00AM.pdf",
  report_issued_at:"2026-12-12T15:00:00Z",players:[p,{...p,team:"LAL"},{...p,status:"Available"}]};
 const result=stories(s,official,null,now);
 assert.equal(result.length,1);assert.match(result[0].title,/Test Player out/);assert.match(result[0].why,/31.5 minutes/);
 assert.deepEqual(stories(s,{...official,injury_data_verified:false},null,now),[]);
 assert.deepEqual(stories(s,{...official,source_pdf:"https://nba.com.evil/injury.pdf"},null,now),[]);
 assert.deepEqual(stories(s,{...official,report_issued_at:"2026-12-12T15:30:00Z"},null,now),[]);
 assert.deepEqual(stories({...s,formPlayers:[]},official,null,now),[]);
});

test("official Out is exact across player, team and ET date; stale and conflicting evidence never veto",()=>{
 const row={player_id:"7",team:"MIL",game_date:"2026-12-12",status:"Out"};
 const r={status:"OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified:true,
  report_issued_at:"2026-12-12T15:00:00Z",players:[row]};
 assert.equal(officialOut(r,{playerId:"7",team:"MIL"},game,now),true);
 assert.equal(officialOut(r,{player_id:"7",team:"MIL"},game,now),true);
 assert.equal(officialOut(r,{playerId:"9",team:"MIL"},game,now),false);
 assert.equal(officialOut(r,{playerId:"7",team:"MEM"},game,now),false);
 assert.equal(officialOut({...r,players:[row,{...row,status:"Available"}]},{playerId:"7",team:"MIL"},game,now),false);
 assert.equal(officialOut({...r,report_issued_at:"2026-12-12T07:00:00Z"},{playerId:"7",team:"MIL"},game,now),false);
});

test("Today can use an updated post-tip report without changing the pregame decision",()=>{
 const {listedStatus}=require("../docs/dames-picks/slate-context.js");
 const t=Date.parse(game.start)+600000;
 const p={playerId:"7",team:"MIL"};
 const entry={player_id:"7",team:"MIL",game_date:"2026-12-12",status:"Out"};
 const report={status:"OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified:true,
  report_issued_at:new Date(t).toISOString(),players:[entry]};
 assert.equal(officialOut(report,p,game,t),false);
 assert.equal(listedStatus(report,p,game,t),"OUT");
 assert.equal(listedStatus(report,p,game,t-60000),null);
 assert.equal(listedStatus(report,p,game,t+9*3600000),null);
 assert.equal(listedStatus({...report,players:[{...entry,game_date:"2026-12-13"}]},p,game,t),null);
});

test("archived model-only name matches canonical full names, exact tip, ordered teams and player team",()=>{
 const p={game:"Milwaukee Bucks @ Memphis Grizzlies",team:"MIL",start};
 assert.equal(modelOnlyMatches(p,{...game,away:"MIL",home:"MEM"}),true);
 assert.equal(modelOnlyMatches({...p,game:"Memphis Grizzlies @ Milwaukee Bucks"},game),false);
 assert.equal(modelOnlyMatches({...p,start:other},game),false);
 assert.equal(modelOnlyMatches({...p,team:"NYK"},game),false);
 assert.equal(modelOnlyMatches(p,{...game,away_name:""}),false);
});

test("legacy verified standard rows still require exact matchup, participants and tip",()=>{
 const js=require("node:fs").readFileSync(require("node:path").resolve(__dirname,"../docs/dames-picks/concept-3-connected.js"),"utf8");
 const fn=js.slice(js.indexOf("function matchesEvent("),js.indexOf("function renderPlayer("));
 const match=new Function("validDate","norm",fn+";return matchesEvent;")(Date.parse,x=>String(x).toLowerCase().replace(/[^a-z0-9]/g,""));
 const row={sport:"NBA",playerId:"7",start,team:"MIL",opponent:"MEM",game:"Milwaukee Bucks @ Memphis Grizzlies"};
 assert.equal(match({...row,gameId:row.game},{...game,away:"MIL",home:"MEM"}),true);
 assert.equal(match({...row,gameId:row.game,opponent:"WAS"},game),false);
 assert.equal(match({...row,gameId:row.game,start:other},game),false);
 const reversed="Memphis Grizzlies @ Milwaukee Bucks";
 assert.equal(match({...row,game:reversed,gameId:reversed},game),false);
});
test("a new Pages backup updates coverage and comparison together without extending its observed TTL",()=>{
 const {publishedBackup}=require("../docs/dames-picks/slate-context.js");
 const {eligibleRows}=require("../docs/dames-picks/nba-free-backup.js");
 const older={...backup,publishedAt:"2026-12-12T14:00:00Z",rows:[{...backup.rows[0],projection:13,observed:"2026-12-12T13:59:00Z"}]};
 const newer={...backup,publishedAt:"2026-12-12T15:08:02Z",rows:[{...backup.rows[0],projection:13}]};
 assert.equal(publishedBackup(older,newer,now),newer);
 assert.equal(publishedBackup(newer,older,now),newer);
 assert.equal(publishedBackup(newer,{...newer,calibrated:true},now),newer);
 assert.equal(publishedBackup(newer,{...newer,publishedAt:"2026-12-12T15:31:00Z"},now),newer);
 const cutoff=Date.parse(newer.rows[0].observed)+30*60000;
 assert.equal(eligibleRows(newer,s,cutoff).length,1);
 assert.equal(lineCoverage(s,null,newer,cutoff).backupCount,1);
 assert.equal(eligibleRows(newer,s,cutoff+1).length,0);
 assert.equal(lineCoverage(s,null,newer,cutoff+1).lastExpired,Date.parse(newer.rows[0].observed));
 const republished={...newer,publishedAt:new Date(cutoff+1).toISOString()};
 assert.equal(eligibleRows(republished,s,cutoff+1).length,0);
 assert.equal(lineCoverage(s,null,republished,cutoff+1).backupCount,0);
 assert.equal(eligibleRows(newer,{...s,games:[game,game]},now).length,0);
});

test("NFL homepage frozen board accepts only day's exact intact captured pregame standards, separate from quotes",()=>{
 const {frozenNFLBoard}=require("../docs/dames-picks/slate-context.js");
 const a={...game,away_code:"BUF",home_code:"MIA"};
 const b={...next,away_code:"SF",home_code:"LA"};
 const data={league:"NFL",games:[a,b],nflFrozenCapture:"2026-12-12T14:00:00Z",
  matchEvent:(p,g)=>p.start===g.start&&p.team===g.away_code&&p.opponent===g.home_code};
 const base={sport:"NFL",source:"PrizePicks",marketTier:"standard",chanceMethod:"NFL_FROZEN_MODEL",
  gameId:"a",team:"BUF",opponent:"MIA",start,playerId:"8",player:"Test Player",stat:"Pass Yards",line:195.5,
  projection:205.5,direction:"MORE",captured:data.nflFrozenCapture};
 const picks=[base,{...base},{...base,playerId:"9",marketTier:"goblin"},{...base,playerId:"10",gameId:"b"},
  {...base,playerId:"11",captured:"2026-12-12T12:00:00Z"},{...base,playerId:"12",quoteOnly:true},
  {...base,playerId:"13",opponent:"NYG"},{...base,playerId:"14",projection:200},{...base,playerId:"14",projection:205}];
 const board=frozenNFLBoard({...data,picks},now);
 assert.equal(board.total,2);
 assert.equal(board.covered,1);
 assert.equal(board.rows.length,1);
 assert.equal(board.rows[0].p.line,195.5);
 assert.equal(lineCoverage({...data,picks},{NFL:{status:"empty",quotes:[]}},null,now).fresh,0);
 assert.equal(frozenNFLBoard({...data,picks,games:[a,a,b]},now).rows.length,0);
 assert.equal(frozenNFLBoard({...data,picks},Date.parse(start)).rows.length,0);
 assert.equal(frozenNFLBoard({...data,picks},Date.parse("2026-12-12T13:00:00Z")).rows.length,0);
});


test("full NFL board keeps upcoming first and shows only exact archived pregame cohorts for started games",()=>{
 const {frozenNFLBoard}=require("../docs/dames-picks/slate-context.js");
 const early={id:"early",start:"2026-12-12T17:00:00Z",state:"live",away_code:"BUF",home_code:"MIA"};
 const later={id:"later",start:"2026-12-12T21:00:00Z",state:"scheduled",away_code:"NYG",home_code:"PHI"};
 const savedEarly="2026-12-12T16:00:00Z", savedLater="2026-12-12T18:00:00Z";
 const base={sport:"NFL",source:"PrizePicks",marketTier:"standard",chanceMethod:"NFL_FROZEN_MODEL",
  gameId:"early",team:"BUF",opponent:"MIA",start:early.start,playerId:"1",player:"Early Player",
  stat:"Receptions",line:4.5,projection:5,direction:"MORE",captured:savedEarly};
 const upcoming={...base,playerId:"2",player:"Later Player",gameId:"later",start:later.start,
  team:"NYG",opponent:"PHI",captured:savedLater};
 const data={league:"NFL",games:[early,later],nflFrozenCapture:savedLater,
  matchEvent:(p,g)=>p.start===g.start&&p.team===g.away_code&&p.opponent===g.home_code,
  picks:[base,upcoming,{...base,playerId:"3",captured:early.start},{...base,playerId:"4",marketTier:"goblin"},
   {...base,playerId:"5",captured:"2026-12-12T15:00:00Z"},{...base,playerId:"6",opponent:"HOU"},
   {...upcoming,playerId:"7",captured:savedEarly}]};
 const checkTime=Date.parse("2026-12-12T19:00:00Z");
 const full=frozenNFLBoard(data,checkTime,{includeStarted:true});
 assert.equal(full.archivedCount,1);
 assert.equal(full.covered,2);
 assert.deepEqual(full.rows.map(({p,archived,received})=>[p.playerId,archived,received]),
  [["2",false,Date.parse(savedLater)],["1",true,Date.parse(savedEarly)]]);
 assert.deepEqual(frozenNFLBoard(data,checkTime).rows.map(({p})=>p.playerId),["2"]);
 const expired=frozenNFLBoard(data,Date.parse(later.start),{includeStarted:true});
 assert.equal(expired.archivedCount,2);
 assert.equal(frozenNFLBoard({...data,nflFrozenCapture:null},checkTime,{includeStarted:true}).rows.length,1);
});
test("current availability fails closed for stale, future or unverified reports",()=>{
 const {currentReport}=require("../docs/dames-picks/slate-context.js");
 const proof={report_issued_at:new Date(now-900000).toISOString(),status:"OFFICIAL_NBA_REPORT_VERIFIED",
  source_pdf:"https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-12_10_10AM.pdf",
  injury_data_verified:true,players:[{team:"MIL",status:"Out"}]};
 assert.equal(currentReport(proof,now),true);
 assert.equal(currentReport(proof,now+80*60000),false);
 assert.equal(currentReport(proof,now-900001),false);
 assert.equal(currentReport({...proof,players:[]},now),false);
 assert.equal(currentReport({...proof,source_pdf:""},now),false);
});

test("verified injuries apply while optional slate data is still pending",async()=>{
 const fs=require("node:fs"),js=fs.readFileSync(require.resolve("../docs/dames-picks/slate-context.js"),"utf8");
 const validation=js.slice(js.indexOf(" function verifiedAt"),js.indexOf(" function currentReport"));
 const fixture=js.slice(js.indexOf(" function applyVerifiedInjuries"),js.indexOf(" function render(){"));
 const stamp=Date.parse("2026-12-21T06:25:00Z"),report={
  status:"OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified:true,players:[{player_id:"1628973",status:"Out"}],
  source_pdf:"https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-21_01_15AM.pdf",
  report_issued_at:"2026-12-21T06:15:00Z"
 };
 let release,done=false,updates=0;
 const held=new Promise(r=>{release=r;}),state={injuries:null};
 const refresh=new Function("state","read","render","document","Event","Date","publishedBackup","dateTime",
  'let cacheStamp=0,pullBusy=false,recheckQueued=false;'+validation+fixture+';return refreshContext;')(
  state,path=>path.includes("injury_context")?Promise.resolve(report):held,()=>{},
  {dispatchEvent:()=>updates++},function(){},{now:()=>stamp},value=>value,Date.parse);
 const promise=refresh().then(()=>{done=true;});
 await Promise.resolve();await Promise.resolve();
 assert.equal(state.injuries,report);
 assert.equal(updates,1);
 assert.equal(done,false);
 release(null);await promise;
 assert.equal(done,true);
});
