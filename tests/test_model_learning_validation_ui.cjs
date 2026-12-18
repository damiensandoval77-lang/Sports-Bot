const test = require('node:test');
const assert = require('node:assert/strict');
const {validationProgress,evidenceSummary} = require('../docs/dames-picks/model-learning.js');
const q = {cohort:'v1|NBA PTS|A'};
const report = row => ({schema:'DAMES_PREDICTION_VALIDATION_V1',cohorts:{[q.cohort]:row}});

test('current family progress does not imply a validation pass',()=>{
 const text=validationProgress(q,report({active:true,validated:false,train:258,train_games:18,holdout:0,holdout_games:0}));
 assert.equal(text,'Validation: 258/200 results and 18/20 games saved. A separate future test follows.');
 assert.doesNotMatch(text,/passed|calibrated/i);
});
test('inactive, missing and malformed evidence cannot display progress or a pass',()=>{
 assert.equal(validationProgress(q,null),null);
 assert.equal(validationProgress(q,{schema:'old',cohorts:{}}),null);
 assert.equal(validationProgress(q,report({active:false,validated:true})),null);
 assert.equal(validationProgress(q,report({active:true,validated:false,train:NaN})),null);
 assert.equal(validationProgress(q,report({active:true,validated:true,status:'failed'})),null);
});
test('completed failure is explicit rather than displayed as a training shortage',()=>{
 const text=validationProgress(q,report({active:true,validated:false,train:300,train_games:30,
  holdout:60,holdout_games:8,reason:'test did not improve probability error'}));
 assert.match(text,/did not improve probability error/);
 assert.match(text,/60 test predictions across 8 games/);
 assert.doesNotMatch(text,/Validation passed/);
});
test('qualified families explain the actual pending-final action without implying a pass',()=>{
 const text=validationProgress(q,report({active:true,validated:false,train:300,train_games:30,
  holdout:60,holdout_games:8,lifecycle:{next_action:'recover_selected_finals',
   next_action_detail:'Recover 2 missing selected finals; keep the fixed sample.'}}));
 assert.match(text,/Recover 2 missing selected finals; keep the fixed sample/);
 assert.match(text,/60 test predictions across 8 games/);
 assert.doesNotMatch(text,/Validation passed/);
});
test('only the active prospective result can report its completed pass',()=>{
 assert.equal(validationProgress(q,report({active:true,validated:true,status:'passed',
  protocol:'frozen_prospective_calibration_v1',trial_id:'a'.repeat(64),mapping_digest:'b'.repeat(64)})),
  'Validation passed on a frozen test of later games.');
 assert.equal(validationProgress(q,report({active:true,validated:true,status:'passed'})),null);
});

function auditedReport(){
 const generated='2026-12-18T22:32:16Z',cohort='v1|NBA AST|A';
 return {generated,prediction_validation:{schema:'DAMES_PREDICTION_VALIDATION_V1',cohorts:{[cohort]:{
   active:true,validated:false,train:109,train_games:18,holdout:0,holdout_games:0}}},
  evidence_audit:{schema:'DAMES_PREDICTION_EVIDENCE_AUDIT_V1',generated,
   reconciliation:{state_counts_match_ledger:true,published_counts_match:true},
   markets:{'NBA AST':{records:500,settled:373,upcoming:100,excluded:27,pending:0,overdue:0,
    settled_with_quote:109,settled_without_quote:264,active_calibration:{[cohort]:{}}}}}};
}
test('evidence summary separates settled forecasts from saved-line validation evidence',()=>{
 const lines=evidenceSummary(auditedReport(),'NBA AST');
 assert.match(lines[0],/373 settled forecasts.*109 with a saved line.*264 without/);
 assert.match(lines[1],/27 excluded.*0 awaiting.*0 overdue/);
 assert.match(lines[2],/do not count/);
 assert.match(lines[3],/109\/200 results and 18\/20 games/);
 assert.doesNotMatch(lines.join(' '),/Validation passed/);
});
test('unreconciled, mismatched and malformed audit counts cannot display authoritative evidence',()=>{
 for(const mutate of [
  r=>{r.evidence_audit.generated='2026-12-18T22:31:00Z';},
  r=>{r.evidence_audit.reconciliation.published_counts_match=false;},
  r=>{r.evidence_audit.reconciliation.state_counts_match_ledger=false;},
  r=>{r.evidence_audit.markets['NBA AST'].settled_with_quote=110;},
  r=>{r.evidence_audit.markets['NBA AST'].pending=-1;},
  r=>{r.evidence_audit.markets['NBA AST'].overdue=1;},
  r=>{r.evidence_audit.markets['NBA AST'].records=501;},
  r=>{r.evidence_audit.markets['NBA AST'].settled='373';}
 ]){
  const value=auditedReport();mutate(value);assert.deepEqual(evidenceSummary(value,'NBA AST'),[]);
 }
 assert.deepEqual(evidenceSummary(auditedReport(),'NBA REB'),[]);
});
