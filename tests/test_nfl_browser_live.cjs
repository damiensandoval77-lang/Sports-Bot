const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const ctx={Intl,Date,setTimeout,clearTimeout,AbortController};vm.createContext(ctx);vm.runInContext(fs.readFileSync('docs/dames-picks/live_direct.js','utf8'),ctx);const L=ctx.DamesPicksLive;
const now=Date.parse('2026-11-13T02:45:00Z'),iso=new Date(now).toISOString();
const schedule={games:[{game_id:'2026_10_WAS_NYG',away:'WAS',home:'NYG',kickoff_utc:'2026-11-13T01:15:00Z'}]};
const sides=[{homeAway:'away',team:{abbreviation:'WSH'},score:'3'},{homeAway:'home',team:{abbreviation:'NYG'},score:'7'}];
const event={id:'123',date:'2026-11-13T01:15:00Z',competitions:[{competitors:sides}],status:{type:{state:'in',shortDetail:'2nd'},period:2,displayClock:'2:35'}};
const summary={header:{id:'123',competitions:[{competitors:sides}]},boxscore:{players:[{team:{abbreviation:'WSH'},statistics:[{name:'passing',labels:['C/ATT','YDS'],athletes:[{athlete:{id:'1',displayName:'Jayden Daniels'},stats:['7/10','61']}]}]}]}};
const fetcher=(e=event,s=summary)=>async u=>({ok:true,json:async()=>u.includes('/summary')?s:{events:[e]}});
test('browser NFL maps exact event/team and real passing totals',async()=>{const x=await L.fetchNFL(schedule,{now,fetch:fetcher()});assert.equal(x.games[0].away,'WAS');assert.equal(x.games[0].players[0].stats.PASS_YDS,61);assert.equal(x.games[0].players[0].stats.PASS_CMP,7);assert.equal(x.games[0].game_id,'2026_10_WAS_NYG')});
test('rejects another week even for same opponents',async()=>{assert.equal(await L.fetchNFL(schedule,{now,fetch:fetcher({...event,date:'2026-11-20T01:15:00Z'})}),null)});
test('mismatched summary withholds player totals without hiding verified team scores',async()=>{const x=await L.fetchNFL(schedule,{now,fetch:fetcher(event,{...summary,header:{...summary.header,id:'999'}})});assert.equal(x.games.length,0);assert.equal(x.scoreboard.length,1);assert.equal(x.scoreboard[0].game_id,'2026_10_WAS_NYG');assert.equal(x.scoreboard[0].away_score,3);assert.equal(x.scoreboard[0].home_score,7);});
test('CORS/offline does not destroy snapshot fallback',async()=>{await assert.rejects(L.fetchNFL(schedule,{now,fetch:async()=>{throw Error('CORS')}}));const x={status:'ok',checked_at:iso,games:[{game_id:'x',players:[{}]}]};assert.equal(L.mergeNFL(x,null,now).games[0].players.length,1)});
test('newest observation wins and stale game is not freshened by another',()=>{const old={status:'ok',checked_at:new Date(now-60000).toISOString(),games:[{game_id:'x',away_score:3}]},fresh={status:'ok',checked_at:iso,games:[{game_id:'x',away_score:7},{game_id:'stale',observed_at:new Date(now-25*60000).toISOString()}]};assert.equal(L.mergeNFL(fresh,old,now).games[0].away_score,7);assert.equal(L.mergeNFL(old,fresh,now).games.length,1)});
test('NFL-only live slate activates existing30second tick',()=>{const s=fs.readFileSync('docs/dames-picks/classic.html','utf8');assert.ok(s.includes('["NBA","NFL"].includes(g.sport)'));assert.ok(s.includes('L.fetchNFL(state.raw?.nflSchedule)'));assert.ok(s.includes('L.mergeNFL(state.raw.nflLive,state.directNFL)'))});

test('published NFL raw fallback bypasses Pages delay and polls on live tick',()=>{const s=fs.readFileSync('docs/dames-picks/classic.html','utf8');assert.ok(s.includes('new Set(["nfl/data/live_2026.json"'));assert.ok(s.includes('const fields=["nbaLive","nbaScores","independentPlayers","nflLive"]'));assert.ok(s.includes('o?.checked_at'));});

test('native score and status come from the same freshest verified observation',()=>{
 const row={state:'live',awayScore:17,homeScore:17,observedAt:new Date(now-60000).toISOString()};
 const newer={state:'in',awayScore:24,homeScore:17,observedAt:iso};
 const chosen=L.newestGameScore([row,newer],now);
 assert.deepEqual([chosen.state,chosen.awayScore,chosen.homeScore,chosen.observedAt],['live',24,17,iso]);
 const complete={...newer,state:'final',awayScore:31,homeScore:24};
 assert.equal(L.newestGameScore([row,complete],now).awayScore,31);
 assert.equal(L.newestGameScore([row,{...complete,homeScore:null}],now).state,'live');
 assert.equal(L.newestGameScore([row,{...complete,observedAt:new Date(now+180000).toISOString()}],now).state,'live');
 assert.equal(L.newestGameScore([row],now+21*60000),null);
 assert.equal(L.newestGameScore([newer,{state:'final',awayScore:31,homeScore:24,verifiedScheduleFinal:true}],now).state,'final');
});

test('Advanced Live readiness does not wait on optional NBA matchup fetches',async()=>{
 const classic=fs.readFileSync('docs/dames-picks/classic.html','utf8');
 const start=classic.indexOf('let matchupResearchRequest=null;');
 const source=classic.slice(start,classic.indexOf('function nbaCaptureSummary(',start));
 const refresh=classic.slice(classic.indexOf('async function refresh(){'),classic.indexOf('function rows(){'));
 assert.doesNotMatch(refresh,/getMatchupResearch\(\)/);
 assert.match(refresh,/state\.loading=false;render\(\);[\s\S]*applyOptionalMatchupResearch\(state\.updated\)/);
 let resolveEvidence,requests=0,paints=0;
 const state={updated:{},loading:false,nba:[1],league:'NFL'};
 const getMatchupResearch=()=>{requests++;return new Promise(resolve=>{resolveEvidence=resolve;});};
 const apply=new Function('state','m','render','getMatchupResearch',source+';return applyOptionalMatchupResearch')(
  state,{attachMatchupPreview:(rows,feed)=>[...rows,feed.count]},()=>paints++,getMatchupResearch);
 const obsolete=apply(state.updated);
 state.updated={};
 const current=apply(state.updated);
 assert.equal(requests,1);
 assert.deepEqual(state.nba,[1]);
 assert.equal(state.loading,false);
 resolveEvidence({count:2});
 await Promise.all([obsolete,current]);
 assert.deepEqual(state.nba,[1,2]);
 assert.equal(paints,0);
});

test('carry a prior-day live NBA fixture only with an exact fresh score and start',()=>{
 const at=Date.parse('2026-12-21T05:19:08Z'), start='2026-12-21T03:00:00Z';
 const row={id:'401910158',game:'Indiana Pacers @ LA Clippers',start,game_state:'in',
  away_abbreviation:'IND',home_abbreviation:'LAC',away_score:122,home_score:114,observed_at:'2026-12-21T05:18:00Z'};
 const schedule={dates_eastern:['2026-12-21','2026-12-22'],games:[]};
 const board={is_live_score_source:true,games:[row]};
 const updated=L.nbaScheduleWithScoreCarry(schedule,board,at);
 assert.deepEqual([updated.games[0].id,updated.games[0].start,updated.games[0].date_eastern],
  ['401910158',start,'2026-12-20']);
 assert.equal(L.nbaScheduleWithScoreCarry(schedule,{...board,is_live_score_source:false},at),schedule);
 assert.equal(L.nbaScheduleWithScoreCarry(schedule,board,at+21*60000),schedule);
 assert.equal(L.nbaScheduleWithScoreCarry(schedule,{...board,games:[row,{...row}]},at),schedule);
 assert.equal(L.nbaScheduleWithScoreCarry(schedule,{...board,games:[{...row,start:null}]},at),schedule);
 assert.equal(L.nbaScheduleWithScoreCarry(updated,board,at),updated);
});

test('the published late NBA fallback carries its actual event and start without direct ESPN',()=>{
 const now=Date.parse('2026-12-21T05:37:34Z'),start='2026-12-21T03:00:00+00:00',at='2026-12-21T05:25:38Z';
 const row={event_id:'401910158',game:'Indiana Pacers @ LA Clippers',state:'in',away_score:126,home_score:116,
   source_url:'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=401910158',
   date_eastern:'2026-12-20',start,observed_at:at,player_rows:[{team:'IND'},{team:'LAC'}]};
 const feed={status:'OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK',games:[row]};
 const score=L.nbaScoreboardWithBoxCarry(null,feed,now);
 const schedule=L.nbaScheduleWithScoreCarry({dates_eastern:['2026-12-21'],games:[]},score,now);
 assert.deepEqual([schedule.games[0].id,schedule.games[0].start,schedule.games[0].home_abbreviation],['401910158',start,'LAC']);
 assert.equal(L.nbaScoreboardWithBoxCarry(null,{...feed,games:[{...row,source_url:'https://example.com'}]},now),null);
 assert.equal(L.nbaScoreboardWithBoxCarry(null,{...feed,games:[{...row,player_rows:[{team:'IND'},{team:'DEN'}]}]},now),null);
 assert.equal(L.nbaScoreboardWithBoxCarry(null,feed,now+10*60000),null);
});
