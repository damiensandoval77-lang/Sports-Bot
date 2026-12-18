const test = require('node:test');
const assert = require('node:assert/strict');
const {validationProgress} = require('../docs/dames-picks/model-learning.js');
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
test('only the active prospective result can report its completed pass',()=>{
 assert.equal(validationProgress(q,report({active:true,validated:true,status:'passed',
  protocol:'frozen_prospective_calibration_v1',trial_id:'a'.repeat(64),mapping_digest:'b'.repeat(64)})),
  'Validation passed on a frozen test of later games.');
 assert.equal(validationProgress(q,report({active:true,validated:true,status:'passed'})),null);
});
