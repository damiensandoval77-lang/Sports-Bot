const test=require("node:test"),assert=require("node:assert/strict");
const {fixtureBreakdown,invalidFixtures,summarize}=require("../docs/dames-picks/results-watchlist.js");
test("Only proven wrong games leave filtered pending totals",()=>{
 const entry={game_id:"g0",verified_game_id:"g1",team:"ARI",weekly_team:"BAL",week:10,
  captured_at:"2026-11-12T15:00:00Z",target:"PASS_YDS",player_id:"123",decision:"EXCLUDE_INVALID_FIXTURE"};
 const h={source_snapshot_status:"verified",standard_invalid_fixtures:1,standard_invalid_fixture_records:[entry],
  standard_pending_picks:2,standard_quarantined_team_conflicts:1,standard_unresolved_excluding_invalid:1};
 const game={game_id:"g0",kickoff_utc:"2026-11-16T01:00:00Z",week:10,home:"ARI",away:"LA",status:"final"};
 const s={games:[game,{...game,game_id:"g1",home:"BAL",away:"LAC"}]};
 const rows=[{stat:"PASS_YDS",day:"2026-11-15",result:"pending",count:2}];
 const excluded=fixtureBreakdown(rows,h,s);
 assert.equal(excluded.length,1);
 assert.equal(summarize(excluded,{stat:"PASS_CMP"}).pending,0);
 assert.equal(summarize(excluded,{from:"2026-11-16"}).pending,0);
 assert.equal(summarize(excluded,{to:"2026-11-15"}).pending,1);
 assert.equal(summarize(excluded).decisions,0);
 assert.equal(summarize(rows).pending,2);
 assert.equal(invalidFixtures({...h,standard_invalid_fixtures:2}),0);
 assert.deepEqual(fixtureBreakdown([],h,s),[]);
 s.games[1].week=11;
 assert.deepEqual(fixtureBreakdown(rows,h,s),[]);
 entry.verified_game_id="g0";
 assert.equal(invalidFixtures(h),0);
});
