const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const {pointOnly}=require('../scripts/nfl_recent_catch_rate_receipt.cjs');
const {check}=require('../scripts/check_nfl_pregame_coverage.cjs');
require('../docs/dames-picks/model-card-evidence.js');
const F=JSON.parse(fs.readFileSync('tests/fixtures/nfl_recent_catch_rate_point_only.json','utf8'));
const M=globalThis.DamesPicksModel;
const at=Date.parse(F.row.captured_at)+60*1000,kick=F.schedule.games[0].kickoff_utc;
test('public exact receipt gate and unchanged Today card model',()=>{
 assert.equal(pointOnly(F.row,kick),true);
 assert.equal(check([F.row],F.schedule,F.manifest,at).status,'HEALTHY');
 const [p]=M.nfl([[F.row]],F.schedule,at);
 assert.equal(p.projection,Number(F.row.proj));assert.equal(p.direction,'MORE');
 assert.equal(p.chance,null);assert.equal(p.matchupPreview,null);
 const card=globalThis.DS5ModelCards.nfl(p,M);
 assert.equal(card.side,'MORE');assert.equal(card.estimate,null);
});
test('missing probability allowed for only valid pinned REC_YDS',()=>{
 for(const patch of [{model_pct:'65'},{proj:'900'},{target:'REC'},{team:'JAX'},{odds_type:'demon'}]){
  assert.equal(pointOnly({...F.row,...patch},kick),false);
 }
 for(const patch of [{model_pct:'65'},{proj:'900'},{target:'REC'},{team:'JAX'}]){
  assert.equal(check([{...F.row,...patch}],F.schedule,F.manifest,at).status,'FAILED');
 }
});
