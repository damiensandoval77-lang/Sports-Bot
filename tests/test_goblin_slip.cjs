const {test}=require('node:test');
const assert=require('node:assert/strict');
const builder=require('../docs/dames-picks/slip-builder.js');
const math=require('../docs/dames-picks/slip-value.js');
const NOW=Date.parse('2026-12-19T00:00:00Z'),iso=t=>new Date(t).toISOString();
const copy=x=>JSON.parse(JSON.stringify(x));

// Synthetic quotes exercise contract handling, never prediction evidence.
function goblin(i=0,side=-1){
  const q={id:'goblin-'+i,sport:'NBA',game_id:'game-'+i,fixture:'fixture-'+i,
    player_id:'player-'+i,player:'Player '+i,team:'T'+i,stat:'PTS',start:iso(NOW+3600000),
    provider_projection_id:'provider-'+i,source:'prizepicks_partner',observed_at:iso(NOW-120000),
    captured_at:iso(NOW-60000),line:side===-1?29.5:15.5,side:side===-1?'Less':'More',
    tier:'goblin',status:'eligible',reason:null,projection:24,model_reference:'model-'+i,
    probability:{value:.74,method:'synthetic-test-only',calibrated:false,line:side===-1?29.5:15.5,
      side:side===-1?'Less':'More',model_reference:'model-'+i,conditional_on_playing:true}};
  return {kind:'quote',marketTier:'goblin',goblinSide:side,
    game:{id:q.game_id,start:q.start,state:'scheduled'},player:q.player,playerId:q.player_id,
    team:q.team,stat:q.stat,target:q.stat,line:q.line,projection:q.projection,estimate:q.probability.value,
    signal:{side},sourceVerified:true,source:q.source,sourceIdentity:'prizepicks',
    quoteId:q.provider_projection_id,providerProjectionId:q.provider_projection_id,
    capturedAt:q.captured_at,quoteObservedAt:q.observed_at,seen:Date.parse(q.observed_at),
    sourceCurrent:true,sourceAvailability:'observed',rawQuote:q,goblinCandidateId:q.id,researchOnly:true,
    slipSelection:{schema:'DAMES_SELECTED_FORECAST_V1',source:'goblin_candidate',side,
      projection:q.projection,estimate:q.probability.value,conditional_on_playing:true,
      forecast_captured_at:iso(NOW-180000),model_reference:q.model_reference}};
}
function standard(i=2){
  return {kind:'quote',game:{id:'game-'+i,start:iso(NOW+3600000),state:'scheduled'},
    player:'Player '+i,playerId:'player-'+i,team:'T'+i,stat:'PTS',line:24.5,projection:25,
    seen:NOW-120000,capturedAt:iso(NOW-60000),sourceCurrent:true,signal:{side:1}};
}
function model(r){
  return {sport:'NBA',game:r.game.id,start:r.game.start,pid:r.playerId,player:r.player,team:r.team,
    stat:r.stat,line:r.line,chosen:'A',models:{A:25},side:1,p:.57,push_probability:0,calibrated:null,
    cohort:'v1|NBA PTS|A',probability_cohort:'v1|NBA PTS|A',probability_side:1,
    probability_line:r.line,probability_model:'A',observed:iso(r.seen),capture:r.capturedAt,
    saved:iso(NOW-30000),source:'prizepicks_partner',bookmaker:'prizepicks',is_standard:true,
    period:'full_game',reasons:['calibration pending'],context:{flags:[]}};
}
function harness(rows=[goblin()],options={}){
  const env={now:NOW,hold:null};
  const store=builder.createStore({now:()=>env.now,storage:{getItem:()=>null,setItem:()=>{}},math,
    resolve:model,availability:()=>env.hold,...options});
  const board=(records,marketTier='goblin')=>store.updateBoard(records,'NBA',{
    marketTier,scopeId:marketTier+':NBA:2026-12-18',day:'2026-12-18',
    authoritative:true,generatedAt:iso(env.now-1000)});
  board(rows.filter(r=>r.marketTier==='goblin'));
  board(rows.filter(r=>!r.marketTier),'standard');
  rows.forEach(r=>assert.equal(store.add(r,'NBA').ok,true));
  return {env,store,board};
}

test('Less Goblin keeps the exact green side and rejects More through the API and restore',()=>{
  const {store}=harness(),leg=store.snapshot().legs[0];
  assert.equal(leg.side,-1);
  assert.equal(store.setSide(leg.key,1).ok,false);
  assert.equal(store.snapshot().legs[0].side,-1);
  const changed=store.snapshot();changed.legs[0].side=1;
  const restored=builder.restore(changed);
  assert.equal(restored.skipped,1);assert.equal(restored.draft.legs.length,0);
});

test('restored Goblin cannot lose its tier or substitute side, source or provider identity',()=>{
  const original=harness().store.snapshot();
  for(const mutate of[
    r=>delete r.marketTier,r=>r.marketTier='standard',r=>r.marketTier='demon',
    r=>r.goblinSide=1,r=>r.sourceIdentity='different-provider',
    r=>r.source='different-source',r=>r.providerProjectionId='other-quote',
    r=>r.goblinCandidateId='other-candidate',r=>r.rawQuote.side='More',
    r=>r.rawQuote.tier='demon',r=>r.line++,r=>r.game.id='other-game'
  ]){const changed=copy(original);mutate(changed.legs[0].record);
    assert.equal(builder.restore(changed).draft.legs.length,0);}
});

test('standard and Goblin refreshes are isolated, including empty authoritative boards',()=>{
  const g=goblin(),s=standard(),h=harness([g,s]);
  let a=h.store.analyze();assert.equal(a.legs[0].line_current_verified,true);assert.equal(a.legs[1].ok,true);
  h.env.now+=100;h.board([]);a=h.store.analyze();
  assert.match(a.legs[0].reason,/no longer verified/);assert.equal(a.legs[1].ok,true);
  h.env.now+=100;h.board([g]);h.env.now+=100;h.board([],'standard');a=h.store.analyze();
  assert.equal(a.legs[0].line_current_verified,true);assert.match(a.legs[1].reason,/no longer verified/);
});

test('Goblin and mixed drafts expose no standard multipliers, joint probability or EV',()=>{
  for(const rows of[[goblin(),goblin(1,1)],[goblin(),standard()]]){
    const {store}=harness(rows);
    for(const format of['power','flex']){
      store.setFormat(format);const a=store.analyze();
      assert.equal(a.has_goblins,true);assert.equal(a.payout_vector,null);
      for(const key of['expected_return','expected_net','profit_probability','all_hit_probability','any_return_probability'])assert.equal(a[key],null);
      assert.equal(a.qualified,false);assert.equal(a.payout_verified,false);
      assert.deepEqual(a.comparisons,[]);assert.deepEqual(builder.payoutRows(a),[]);
      assert.deepEqual(builder.payoutRows({...a,payout_vector:[0,0,3]}),[]);
      assert.equal(builder.findOffer({},a.legs,a.format,NOW),null);
      assert.match(builder.slipSummary(a).reason,/actual entry payout/);
    }
  }
});

test('an exact Goblin probability stays conditional and unvalidated display information',()=>{
  const a=harness().store.analyze(),leg=a.legs[0];
  assert.equal(leg.ok,false);assert.equal(leg.probability,null);assert.equal(leg.certified,false);
  assert.equal(leg.display.probability,.74);assert.equal(leg.display.conditional_on_playing,true);
  assert.equal(builder.legSummary(leg).validation,'Not yet validated');
});

test('a quoted Goblin without an exact alternate-line probability remains usable without a percentage',()=>{
  for(const change of[p=>p.line++,p=>p.side='More',p=>p.calibrated=true,p=>p.model_reference='other',p=>p.value=null]){
    const g=goblin();change(g.rawQuote.probability);
    const leg=harness([g]).store.analyze().legs[0];
    assert.equal(leg.line_current_verified,true);assert.equal(leg.display.probability,null);
    assert.equal(builder.legSummary(leg).label,'Goblin quote');
  }
  const g=goblin();g.rawQuote.probability=null;g.estimate=null;g.slipSelection.estimate=null;
  assert.equal(harness([g]).store.analyze().legs[0].display.probability,null);
});

test('changed threshold, start, provider offer or forecast pauses the saved Goblin',()=>{
  for(const mutate of[
    r=>{r.line++;r.rawQuote.line++;},
    r=>{r.game.start=iso(NOW+7200000);r.rawQuote.start=r.game.start;},
    r=>{r.providerProjectionId='new-offer';r.rawQuote.provider_projection_id='new-offer';},
    r=>{r.rawQuote.model_reference='new-model';},
    r=>{r.rawQuote.probability.value=.79;}
  ]){
    const g=goblin(),h=harness([g]),changed=copy(g);mutate(changed);h.board([changed]);
    const leg=h.store.analyze().legs[0];assert.equal(leg.ok,false);
    assert.equal(leg.display?.verified??false,false);assert.equal(leg.line_current_verified??false,false);
  }
});

test('stale, started, withdrawn and unavailable Goblins pause instead of renewing the saved receipt',()=>{
  const g=goblin(),h=harness([g]);
  h.env.hold='Availability hold: this player is out or doubtful.';
  assert.equal(builder.legSummary(h.store.analyze().legs[0]).label,'Player unavailable');
  h.env.hold=null;h.env.now=NOW+31*60000;h.board([g]);
  assert.equal(builder.legSummary(h.store.analyze().legs[0]).label,'Line outdated');
  h.env.now=NOW;const withdrawn=copy(g);withdrawn.sourceCurrent=false;h.board([withdrawn]);
  assert.equal(builder.legSummary(h.store.analyze().legs[0]).label,'Line outdated');
  h.env.now=NOW+3600000;
  assert.equal(builder.legSummary(h.store.analyze().legs[0]).label,'Game started');
  assert.deepEqual(h.store.snapshot().legs[0].record,g);
});

test('standard and Goblin alternatives for one player market cannot occupy separate legs',()=>{
  const g=goblin(),s=standard(0),h=harness([g]);
  assert.equal(h.store.add(s,'NBA').ok,false);
  const reverse=harness([s]);assert.equal(reverse.store.add(g,'NBA').ok,false);
  const other=copy(g);other.line--;other.rawQuote.line--;
  assert.equal(h.store.add(other,'NBA').ok,false);
  assert.equal(h.store.count(),1);
});

test('a fresh Questionable or uncovered-team report removes the saved Goblin percentage',()=>{
  let status='AVAILABLE',covered=true;
  const availability={fresh:()=>true,out:()=>false,listed:()=>status,
    permits:()=>covered&&status==='AVAILABLE'};
  const g=goblin(),h=harness([g],{availability:(record,league,q,now)=>builder.currentAvailability(record,league,availability,now)});
  assert.equal(h.store.analyze().legs[0].display.probability,.74);
  for(const change of[()=>status='QUESTIONABLE',()=>{status='AVAILABLE';covered=false;}]){
    change();const leg=h.store.analyze().legs[0];
    assert.equal(leg.display,undefined);assert.equal(leg.probability,null);
    assert.equal(builder.legSummary(leg).label,'Check availability');
    assert.deepEqual(h.store.snapshot().legs[0].record,g);
  }
});

test('the actual Goblin UI adapter produces a locked draft accepted by Slip',()=>{
  const ui=require('../docs/dames-picks/goblin-lines.js'),q=copy(goblin().rawQuote);
  q.team='BOS';q.fixture='Boston Celtics @ New York Knicks';
  const source={league:'NBA',status:'complete',games:[{id:q.game_id,start:q.start,state:'scheduled',
    away_code:'BOS',home_code:'NYK',away_name:'Boston Celtics',home_name:'New York Knicks'}]};
  const record=ui.draftRecord(q,source,NOW);
  assert.ok(record);assert.ok(builder.identity(record,'NBA'));
  const h=harness([record]),leg=h.store.analyze().legs[0];
  assert.equal(leg.side,-1);assert.equal(leg.display.probability,.74);
  assert.equal(leg.probability,null);assert.equal(leg.ok,false);
});
