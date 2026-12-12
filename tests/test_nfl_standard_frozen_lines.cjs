const {test}=require("node:test"),assert=require("node:assert/strict");
const {build,csvSource}=require("../scripts/export_nfl_standard_frozen_lines.cjs");
const game={game_id:"2026_09_BUF_MIN",home:"MIN",away:"BUF",kickoff_utc:"2026-11-05T01:15:00Z",
 status:"final",home_score:17,away_score:24};
const schedule={season:2026,games:[game]};
const row={game_id:game.game_id,player_id:"00-0000001",player:"Sample Player",team:"BUF",opponent:"MIN",
 stat:"Rush Yards",line:"30.5",captured_at:"2026-11-04T14:00:00-05:00",pick:"More",proj:"33",
 odds_type:"standard",grade_status:"graded",won:"1",actual:"35",matchup_evidence:""};
test("Only exact scheduled standard source rows and original line/direction enter export",()=>{
 const out=build(schedule,[row,{...row,line:"3.5",odds_type:"demon"},{...row,team:"NE"},
 {...row,line:""},{...row,captured_at:game.kickoff_utc},{...row,pick:"MADE_UP"}],[]);
 assert.deepEqual(out.records,[[game.game_id,row.player_id,row.player,row.team,row.opponent,row.stat,30.5,"2026-11-04T19:00:00.000Z","More"]]);
 assert.equal(out.opening_available,false);assert.equal(out.current_available,false);assert.equal(out.sequence_available,false);
 assert.ok(!out.columns.includes("actual")&&!out.columns.includes("won"));
});
test("Pending grading archive preserves threshold without adding a verdict",()=>{
 const out=build(schedule,[],[{...row,actual:"",won:"",grade_status:"NEEDS_BOX_SCORE"}]);
 assert.equal(out.records.length,1);assert.equal(out.records[0].length,out.columns.length);
});
test("Reject ambiguous fixture, incomplete settlement CSV, or unvalidated newer game",()=>{
 assert.throws(()=>build({...schedule,games:[game,game]},[row],[]),/Ambiguous/);
 assert.throws(()=>csvSource("line,stat"),/Missing NFL settlement column/);
 const late={...game,game_id:"2026_10_BUF_MIN",kickoff_utc:"2026-11-20T01:15:00Z"};
 assert.equal(build({...schedule,games:[late]},[{...row,game_id:late.game_id}],[]).records.length,0);
});
