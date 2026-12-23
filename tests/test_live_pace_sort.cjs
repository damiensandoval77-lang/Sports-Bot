const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const ctx={Intl,Date};vm.createContext(ctx);vm.runInContext(fs.readFileSync('docs/dames-picks/feeds.js','utf8'),ctx);
const m=ctx.DamesPicksModel;
test('NBA and NFL pace use verified regulation clock without modifying forecasts',()=>{
 assert.equal(m.livePace(10,'NBA',2,'12:00').value,40);
 assert.equal(m.livePace(10,'NBA',2,'PT12M00.00S').value,40);
 assert.equal(m.livePace(50,'NFL',2,'15:00').value,200);
 assert.equal(m.livePace(0,'NBA',2,720).value,0);
});
test('no unsupported pace from missing clock, early game, overtime or final clock',()=>{
 for(const [p,c] of [[1,'11:00'],[2,null],[2,'12:99'],[2,true],[5,'3:00'],[4,'0:00']])
  assert.equal(m.livePace(8,'NBA',p,c),null);
});
test('team then known position then player ordering, unknown positions last, input unchanged',()=>{
 const rows=[{team:'WAS',player:'W',position:'PG'},{team:'DET',player:'C',position:'C'},{team:'DET',player:'U'},{team:'DET',player:'G',position:'PG'}];
 assert.equal(m.sortByTeamPosition(rows).map(p=>p.player).join(','),'G,C,U,W');
 assert.equal(rows[0].player,'W');
});
test('fresh exact player observation attaches position and pace without changing frozen projection',()=>{
 const now=Date.parse('2026-11-13T00:45:00Z');
 const p={sport:'NBA',player:'P',team:'WAS',game:'A @ B',stat:'PTS',projection:12};
 const feed={status:'OBSERVED',captured_at:new Date(now).toISOString(),games:[{game:'A @ B',state:'in',period:2,displayClock:'12:00',player_rows:[{player:'P',team:'WSH',position:'PG',PTS:10}]}]};
 const [result]=m.attachLive([p],feed,null,now);assert.equal(result.position,'PG');assert.equal(result.live.pace.value,40);assert.equal(result.projection,12);assert.equal(p.live,undefined);
 assert.equal(m.attachLive([p],feed,null,now+21*60000)[0].live,null);
});

test('classic startup attaches verified actuals to newly appended shared and archived NBA rows',()=>{
 const html=fs.readFileSync('docs/dames-picks/classic.html','utf8');
 const begin=' state.liveGames=m.attachNBAFinals(state.liveGames,state.raw.finalPlayers);';
 const end=' if(nbaConfidence.status==="fulfilled")';
 const start=html.indexOf(begin)+begin.length,stop=html.indexOf(end,start);
 assert.ok(start>=begin.length&&stop>start);
 const bootstrap=html.slice(start,stop);
 const now=Date.parse('2026-12-23T00:25:00Z'),captured_at=new Date(now).toISOString();
 const make=(player,stat,projection)=>({sport:'NBA',player,team:'TOR',game:'TOR @ WAS',stat,projection});
 const standard=make('Player A','PTS',13.5),zero=make('Player A','AST',3.5),unmatched=make('Player B','PTS',9);
 const archive=make('Player A','REB',7);
 const feed={status:'OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES',captured_at,games:[{game:'TOR @ WAS',state:'in',period:2,clock:'12:00',observed_at:captured_at,player_rows:[{player:'Player A',team:'TOR',PTS:6,AST:0,REB:2}]}]};
 const state={nba:[]};
 const model={attachLive:(rows,nb,nf)=>m.attachLive(rows,nb,nf,now),includeArchivedStandard:rows=>[...rows,archive],nbaStandardQuotes:()=>[standard,zero,unmatched]};
 const fulfilled={status:'fulfilled',value:{}},rejected={status:'rejected'};
 vm.runInNewContext(bootstrap,{state,m:model,nb:feed,nf:null,nbaSchedule:fulfilled,form:rejected,injury:rejected,quoteArchive:fulfilled,nbaSharedQuotes:fulfilled,window:{},errors:[]});
 assert.equal(state.nba.length,4);
 assert.equal(state.nba.find(p=>p.stat==='PTS'&&p.player==='Player A').live.actual,6);
 assert.equal(state.nba.find(p=>p.stat==='AST').live.actual,0);
 assert.equal(state.nba.find(p=>p.stat==='REB').live.actual,2);
 assert.equal(state.nba.find(p=>p.stat==='PTS'&&p.player==='Player B').live,null);
 assert.equal(state.nba.find(p=>p.stat==='PTS'&&p.player==='Player A').projection,13.5);
 assert.equal(standard.live,undefined);
});

test('verified teamless NBA quote can show exact unique live observation without becoming a model pick',()=>{
 const now=Date.parse('2026-12-23T00:30:00Z'),start='2026-12-23T00:00:00Z',captured_at=new Date(now).toISOString();
 const row={sport:'NBA',player:'Fixture Player',team:'',playerId:null,quoteOnly:true,quoteVerified:true,game:'Away @ Home',gameId:'verified-fixture',start,stat:'AST',line:2.5,projection:null,grade:'UNMODELED'};
 const game={game:row.game,game_start:start,id:'0022600123',source_url:'https://cdn.nba.com/static/json/liveData/boxscore/boxscore_0022600123.json',state:'in',period:2,clock:'12:00',observed_at:captured_at,player_rows:[{player:'Fixture Player',team:'TOR',AST:0}]};
 const observe=(p,g)=>m.attachLive([p],{status:'OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES',captured_at,games:[g]},null,now)[0];
 const matched=observe(row,game);
 assert.equal(matched.live.actual,0);assert.equal(matched.live.pace.value,0);assert.equal(matched.live.quoteOnlyObservation,true);
 assert.equal(matched.team,'');assert.equal(matched.playerId,null);assert.equal(matched.projection,null);assert.equal(matched.grade,'UNMODELED');assert.equal(row.live,undefined);
 for(const g of [
  {...game,game_start:'2026-12-24T00:00:00Z'},
  {...game,source_url:'https://example.com/unverified'},
  {...game,player_rows:[...game.player_rows,{player:'Fixture Player',team:'WAS',AST:4}]}
 ])assert.equal(observe(row,g).live,null);
 assert.equal(observe({...row,quoteVerified:false},game).live,null);
 assert.equal(observe({...row,quoteOnly:false},game).live,null);
 assert.equal(observe({...row,team:'WAS'},game).live,null);
});

test('verified ESPN server fallback preserves quote-only actuals on an exact canonical event',()=>{
 const now=Date.parse('2026-12-23T01:20:00Z'),start='2026-12-23T01:00:00Z',captured_at=new Date(now).toISOString();
 const row={sport:'NBA',player:'Fixture Player',team:'',playerId:null,quoteOnly:true,quoteVerified:true,game:'Away @ Home',gameId:'401910170',start,stat:'AST',line:2.5,projection:null,grade:'UNMODELED'};
 const game={game:row.game,start,event_id:row.gameId,source_url:'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event=401910170',state:'in',period:1,clock:'5:00',observed_at:captured_at,player_rows:[{player:'Fixture Player',team:'TOR',AST:2}]};
 const observe=g=>m.attachLive([row],{status:'OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK',captured_at,games:[g]},null,now)[0];
 const good=observe(game);assert.equal(good.live.actual,2);assert.equal(good.live.quoteOnlyObservation,true);assert.equal(good.team,'');assert.equal(good.grade,'UNMODELED');
 for(const bad of [{...game,event_id:'401910171'},{...game,start:'2026-12-23T02:00:00Z'},{...game,source_url:'https://example.com/summary?event=401910170'},
   {...game,player_rows:[...game.player_rows,{player:'Fixture Player',team:'WAS',AST:1}]}])assert.equal(observe(bad).live,null);
});


test('active NBA midnight carryover restores immutable quote-only rows without assigning a model',()=>{
 const root={};vm.createContext(root);
 vm.runInContext(fs.readFileSync('docs/dames-picks/model-card-evidence.js','utf8'),root);
 vm.runInContext(fs.readFileSync('docs/dames-picks/feeds.js','utf8'),root);
 const model=root.DamesPicksModel,now=Date.parse('2026-12-23T05:10:00Z'),start='2026-12-23T03:30:00Z',observed='2026-12-23T05:08:00Z',capture='2026-12-23T03:16:00Z';
 const game='Dallas Mavericks @ Golden State Warriors';
 const fixture={id:'401910171',game,start,date_eastern:'2026-12-22',away:'Dallas Mavericks',home:'Golden State Warriors',away_abbreviation:'DAL',home_abbreviation:'GSW'};
 const active={sport:'NBA',game,start,state:'in',fresh:true,observedAt:observed,awayCode:'DAL',homeCode:'GSW'};
 const season={status:'VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE',games:[fixture]};
 const quote={league:'NBA',bookmaker:'prizepicks',source:'prizepicks_partner',event_id:'pp:206595',canonical_game_id:fixture.id,event_start:start,matchup:game,player:'Fixture Player',provider_player_id:'1',provider_projection_id:'2',provider_team:'DAL',provider_opponent:'GSW',provider_start_time:start,provider_updated_at:capture,market_key:'player_assists',line:2.5,observed_at:capture,captured_at:capture,is_standard:true,odds_type:'standard',allowed_wager_types:'under_or_over',is_promo:false,duration:'Full',player_identity_verified:false,model_projection:null,hit_estimate:null,grade:null};
 const record={quote_id:'a'.repeat(64),source_sha256:'b'.repeat(64),archived_at:capture,quote};
 const archive={schema:'NBA_SOURCE_VERIFIED_STANDARD_QUOTE_ARCHIVE_V1',source:'nba_standard_board',date_eastern:'2026-12-22',records:[record]};
 const get=(a=archive,s=season,g=active)=>model.nbaCarryoverStandardQuotes(s,a,[g],now);
 const [row]=get();assert.equal(row.line,2.5);assert.equal(row.gameId,fixture.id);
 assert.equal(row.quoteOnly,true);assert.equal(row.projection,null);assert.equal(row.grade,'UNMODELED');assert.equal(row.playerId,null);
 const feed={status:'OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES',captured_at:observed,games:[{game,game_start:start,id:'0022600123',source_url:'https://cdn.nba.com/static/json/liveData/boxscore/boxscore_0022600123.json',state:'in',period:3,clock:'6:00',observed_at:observed,player_rows:[{player:'Fixture Player',team:'DAL',AST:0}]}]};
 const [live]=model.attachLive([row],feed,null,now);assert.equal(live.live.actual,0);
 for(const g of [{...active,state:'final'},{...active,observedAt:'2026-12-23T04:30:00Z'},{...active,awayCode:'TOR'},{...active,start:'2026-12-23T03:31:00Z'}])assert.equal(get(archive,season,g).length,0);
 assert.equal(get({...archive,date_eastern:'2026-12-23'}).length,0);
 assert.equal(get({...archive,records:[{...record,archived_at:'2026-12-23T03:31:00Z'}]}).length,0);
 assert.equal(get({...archive,records:[record,{...record,quote:{...quote,line:99}}]}).length,0);
 assert.equal(get(archive,{...season,games:[fixture,{...fixture,id:'401910172'}]}).length,0);
 assert.equal(record.quote.line,2.5);
});

test('native live drawer groups verified teamless carryover lines by unique observed name only',()=>{
 const {nativeSavedLineKey:key}=require('../docs/dames-picks/simple-app.js');
 const sides=new Set(['DAL','GSW']),team=x=>String(x||''),name=x=>String(x||'').toLowerCase();
 const p={sport:'NBA',player:'Fixture Player',team:'',playerId:null,quoteOnly:true,quoteVerified:true,projection:null};
 const observed={player:'Fixture Player',team:'DAL'};
 assert.equal(key(p,[observed],sides,team,name),'DAL|fixture player');
 assert.equal(key(p,[observed,{...observed,team:'GSW'}],sides,team,name),'quote|fixture player');
 assert.equal(key(p,[],sides,team,name),'quote|fixture player');
 assert.equal(key({...p,quoteVerified:false},[observed],sides,team,name),null);
 assert.equal(p.playerId,null);assert.equal(p.team,'');assert.equal(p.projection,null);
});
