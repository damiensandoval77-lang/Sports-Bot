const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const ctx={Intl,Date};vm.createContext(ctx);vm.runInContext(fs.readFileSync('docs/dames-picks/feeds.js','utf8'),ctx);
const m=ctx.DamesPicksModel,now=Date.parse('2026-11-13T00:35:00Z');
const game=(id,start)=>({sport:'NBA',gameId:id,start,state:'scheduled',sourceState:'schedule'});
test('live view separates tonight from tomorrow across UTC midnight',()=>{
 const games=[game('tonight','2026-11-13T00:00:00Z'),game('late','2026-11-13T02:00:00Z'),game('tomorrow','2026-11-14T00:00:00Z')];
 assert.equal(m.currentSlateGames(games,'NBA',now).map(g=>g.gameId).join(','),'tonight,late');
 assert.equal(games.length,3,'full schedule is not changed');
});
test('fresh live game survives Eastern midnight',()=>{
 const games=[{...game('late','2026-11-13T03:30:00Z'),state:'in',fresh:true},game('next','2026-11-14T00:00:00Z')];
 assert.equal(m.currentSlateGames(games,'NBA',Date.parse('2026-11-13T05:15:00Z')).length,2);
});
test('NFL retains its weekly upcoming view',()=>{
 assert.equal(m.currentSlateGames([{sport:'NFL',gameId:'nfl'}],'NFL',now).length,1);
});
test('observed game acquires exact schedule start without losing players',()=>{
 const feed={captured_at:new Date(now).toISOString(),games:[{event_id:'espn1',game:'A @ B',state:'in',player_rows:[{player:'P',team:'A',PTS:3}]}]};
 const schedule={games:[{id:'nba1',game:'A @ B',start:'2026-11-13T00:00:00Z'}]};
 const out=m.gameCatalog(feed,null,schedule,null,now);
 assert.equal(out.length,1);assert.equal(out[0].start,schedule.games[0].start);assert.equal(out[0].players[0].stats.PTS,3);
});
test('observed NFL game acquires kickoff before sorting with future schedule fixtures',()=>{
 const now=Date.parse('2026-12-14T06:00:00Z');
 const feed={checked_at:new Date(now).toISOString(),games:[{game_id:'2026_14_PIT_JAX',away:'PIT',home:'JAX',status:'pre',players:[]}]};
 const schedule={games:[{game_id:'2026_15_SF_LAC',away:'SF',home:'LAC',kickoff_utc:'2026-12-18T01:15:00Z'},
  {game_id:'2026_14_PIT_JAX',away:'PIT',home:'JAX',kickoff_utc:'2026-12-15T01:15:00Z'}]};
 const rows=m.gameCatalog(null,feed,null,schedule,now),sorted=m.sortLiveGames(rows);
 assert.equal(sorted.length,2);assert.equal(sorted[0].gameId,'2026_14_PIT_JAX');
 assert.equal(sorted[0].start,'2026-12-15T01:15:00Z');assert.equal(sorted[0].sourceState,'scheduled');
 assert.equal(feed.games[0].start,undefined,'input snapshot remains unchanged');
});
test('NFL kickoff cannot attach to a same-ID different fixture',()=>{
 const now=Date.parse('2026-12-14T06:00:00Z');
 const feed={checked_at:new Date(now).toISOString(),games:[{game_id:'2026_14_PIT_JAX',away:'PIT',home:'JAX',status:'pre',players:[]}]};
 const schedule={games:[{game_id:'2026_14_PIT_JAX',away:'JAX',home:'PIT',kickoff_utc:'2026-12-15T01:15:00Z'}]};
 // Reject contradictory observations altogether; retain only the verified
 // schedule fixture, rather than showing a mismatched live card with no time.
 const row=m.gameCatalog(null,feed,null,schedule,now)[0];
 assert.equal(row.sourceState,'schedule');assert.equal(row.fresh,false);
 assert.equal(row.away,'JAX');assert.equal(row.home,'PIT');
 assert.equal(row.players.length,0);assert.equal(row.awayScore,null);
 assert.equal(row.start,schedule.games[0].kickoff_utc);
});
