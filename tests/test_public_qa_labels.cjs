const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const cards=require('../docs/dames-picks/model-card-evidence.js');
const {partner,returnedFeed}=require('./fixtures/nba_returned_scope.cjs');
const ctx={Date,Intl,DS5ModelCards:cards};vm.createContext(ctx);vm.runInContext(fs.readFileSync('docs/dames-picks/feeds.js','utf8'),ctx);
const m=ctx.DamesPicksModel;
const html=fs.readFileSync('docs/dames-picks/classic.html','utf8');
const status=vm.runInContext(html.slice(html.indexOf('function nbaCaptureSummary('),html.indexOf('async function refresh()'))+';nbaCaptureSummary',ctx);
const quote=(team,game)=>({tier:'standard',more_tier:'standard',less_tier:'standard',is_demo:false,stat:'PTS',line:10.5,player:'Test',team,game,observed_at:'2026-11-13T10:00:00Z',starts_at:'2026-11-14T00:00:00Z'});
test('archive opponents use exact own team on either matchup side',()=>{
 for(const [team,game,expected] of [['CLE','Cleveland Cavaliers @ Miami Heat','Miami Heat'],['MIA','Cleveland Cavaliers @ Miami Heat','Cleveland Cavaliers'],['NY','NYK @ CLE','CLE'],['XYZ','CLE @ MIA','Opponent unavailable'],['LAC','LA Clippers @ Phoenix Suns','Phoenix Suns']]){
 const row=m.includeArchivedStandard([],{quotes:[quote(team,game)]})[0];assert.equal(row.opponent,expected);assert.equal(row.projection,null);assert.equal(row.quoteOnly,true);
 }
});
test('scheduled display is not described as stale; tracker not mislabeled today',()=>{
 const html=fs.readFileSync('docs/dames-picks/classic.html','utf8');
 assert.ok(html.includes('Scheduled game — live stats begin after play starts'));
 assert.ok(html.includes('Frozen pick tracker'));assert.ok(!html.includes('Today’s frozen picks'));
 assert.ok(html.includes("g.start?' · Starts '"));
 const script=html.split('<script>').at(-1).split('</script>')[0];new vm.Script(script);
});

test('old pregame snapshots cannot claim game has not begun',()=>{
 const html=fs.readFileSync('docs/dames-picks/classic.html','utf8');
 assert.ok(html.includes('g.state==="scheduled"&&timestamp(g.start)>Date.now()?"Scheduled game'));
});

function captureFixture(){
 const now=Date.parse("2026-12-15T23:35:00Z"),day="2026-12-15",start="2026-12-16T01:00:00Z";
 const schedule={coverage_complete:true,dates_eastern:[day],games:[{date_eastern:day,game:"NOP @ SAC",id:"401910103",start,
  away:"New Orleans Pelicans",home:"Sacramento Kings",away_abbreviation:"NOP",home_abbreviation:"SAC"}]};
 const q=partner({league:"NBA",bookmaker:"prizepicks",is_standard:true,canonical_game_id:"401910103",
  event_start:start,matchup:"NOP @ SAC",player:"Test Player",market_key:"player_points",line:10.5,
  observed_at:"2026-12-15T22:00:00Z",captured_at:"2026-12-15T22:00:00Z"});
 const feed=returnedFeed([q],"2026-12-15T23:30:00Z");
 const board={schema:1,source:"nba_standard_board",quotes:feed.quotes,partner_coverage:feed.partnerCoverage};
 const receipt={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",checked_at:new Date(now).toISOString(),
  scope:"CURRENT_EASTERN_NBA_SLATE",game_date_eastern:day,is_a_simulated_outcome:false,
  primary_pick_certification:"NOT_CERTIFIED_SHARED_RESEARCH",ready_for_trustworthy_picks:false,
  historical_capture_status:"VERIFIED",historical_capture_gaps:[],issues:[],status:"OBSERVED_SOURCE_CAPTURE",
  current_operational_status:"OBSERVED_SOURCE_CAPTURE",summary:{schedule_games:1,waiting_games:0,
   total_standard_source_quotes:1,total_frozen_research_comparisons:1},
  current_upcoming_coverage:{currentness_evidence:{status:"VERIFIED_RETURNED_SCOPE",observed_at:feed.partnerCoverage.checked_at}},
  games:[{game_id:"401910103",game:"NOP @ SAC",start,issues:[],status:"OBSERVED_SOURCE_CAPTURE",
    source_quotes:1,originally_saved_pretip_quotes:1,frozen_ai_only:4,frozen_research_comparisons:1}]};
 return {now,day,start,q,board,schedule,receipt};
}
test('shared NBA receipts require a current slate, observed rows and original pregame evidence',()=>{
 const {now,start,board,schedule,receipt}=captureFixture();
 assert.equal(status(receipt,schedule,board,now).text,"1 saved NBA line · 1 frozen research comparison");
 for(const edit of [{ready_for_trustworthy_picks:true},{issues:["missing"]},{historical_capture_gaps:[{}]},
  {games:[{...receipt.games[0],originally_saved_pretip_quotes:0}]},{games:[]},{checked_at:"2026-12-15T22:00:00Z"}])
  assert.ok(status({...receipt,...edit},schedule,board,now).error);
 assert.ok(status(receipt,schedule,{...board,quotes:[]},now).error);
 const waiting="WAITING_FOR_CAPTURE";
 const early={...receipt,status:waiting,current_operational_status:waiting,
  summary:{...receipt.summary,total_standard_source_quotes:0,total_frozen_research_comparisons:0,waiting_games:1},
  games:[{...receipt.games[0],status:waiting,source_quotes:0,originally_saved_pretip_quotes:0,frozen_research_comparisons:0}]};
 assert.match(status(early,schedule,{...board,quotes:[]},now).text,/awaiting capture/);
 assert.ok(status(early,schedule,{...board,quotes:[]},Date.parse(start)-30*60000).error);
 assert.ok(status(null,schedule,board,now).error);
});
test('capture counts the returned contracts while retaining older rows in the display',()=>{
 const {now,q,board,schedule,receipt}=captureFixture();
 const old={...q,player:"Saved Player",provider_player_id:"333",provider_projection_id:"54321"};
 board.quotes.push(old,{...q,line:11.5},{...q});
 assert.equal(m.nbaStandardQuotes(board,schedule,now).length,1,'ambiguous latest price withheld by the display adapter');
 assert.equal(status(receipt,schedule,board,now).text,"1 saved NBA line · 1 frozen research comparison");
 assert.equal(board.quotes.length,4,'historical rows remain intact');
});
test('a later or malformed returned receipt cannot make a mismatched audit pass',()=>{
 for(const change of [
  b=>b.partner_coverage.raw_scope_receipt.page_observations[0].returned_projection_ids=[],
  b=>b.partner_coverage.raw_scope_receipt.unclassified_rows=1,
  b=>b.partner_coverage.raw_scope_receipt.standard_rows[0].quote.line=11.5,
  b=>b.quotes[0].line=11.5,
  b=>b.quotes[0].provider_player_id="444",
  b=>b.quotes[0].provider_team="SAC",
  b=>b.quotes[0].event_start="2026-12-16T01:05:00Z",
  b=>b.quotes[0].captured_at="2026-12-15T15:00:00Z",
  b=>{const original=new Date(b.quotes[0].captured_at);
    const naive=new Date(original.getTime()-original.getTimezoneOffset()*60000).toISOString().slice(0,-1);
    assert.equal(Date.parse(naive),original.getTime(),'naive clocks preserve the instant in the host timezone');
    b.quotes[0].observed_at=naive;b.quotes[0].captured_at=naive;
    b.quotes[0].player="Unreturned Player";b.quotes[0].provider_player_id="999";},
  b=>{b.quotes[0].source="the_odds_api";b.quotes[0].event_id="unverified-event";},
  b=>{const f=returnedFeed(b.quotes,"2026-12-15T23:36:00Z");b.partner_coverage=f.partnerCoverage;}
 ]){
  const {now,board,schedule,receipt}=captureFixture();change(board);
  assert.ok(status(receipt,schedule,board,now).error,String(change));
 }
});
test('the report must use the same shared-source observation as the raw board',()=>{
 const {now,board,schedule,receipt}=captureFixture();
 receipt.current_upcoming_coverage.observed_at="2026-12-15T23:31:00Z";
 board.handoff_observation={last_observed_at:"2026-12-15T23:31:00Z"};
 assert.ok(!status(receipt,schedule,board,now).error);
 board.handoff_observation.last_observed_at="2026-12-15T23:32:00Z";
 assert.ok(status(receipt,schedule,board,now).error);
});
test('tipoff between the audit and browser refresh does not change the audit denominator',()=>{
 const {start,board,schedule,receipt}=captureFixture();
 receipt.checked_at=new Date(Date.parse(start)-60000).toISOString();
 const feed=returnedFeed(board.quotes,new Date(Date.parse(start)-2*60000).toISOString());
 board.partner_coverage=feed.partnerCoverage;
 receipt.current_upcoming_coverage.currentness_evidence.observed_at=feed.partnerCoverage.checked_at;
 receipt.games[0].originally_saved_pretip_quotes=3;
 assert.equal(status(receipt,schedule,board,Date.parse(start)+60000).text,"1 saved NBA line · 1 frozen research comparison");
});
test('after tipoff the original archive denominator survives price changes and a retired live row',()=>{
 const {start,board,schedule,receipt}=captureFixture();
 const now=Date.parse(start)+60000;
 receipt.checked_at=new Date(now).toISOString();
 receipt.current_upcoming_coverage.currentness_evidence={status:"UNVERIFIED",observed_at:null};
 Object.assign(receipt.games[0],{source_quotes:3,originally_saved_pretip_quotes:3});
 receipt.summary.total_standard_source_quotes=3;
 board.quotes=[];
 assert.equal(status(receipt,schedule,board,now).text,"3 saved NBA lines · 1 frozen research comparison");
 receipt.games[0].originally_saved_pretip_quotes=0;
 assert.ok(status(receipt,schedule,board,now).error);
 receipt.games[0].originally_saved_pretip_quotes=2;
 assert.ok(status(receipt,schedule,board,now).error);
 for(const invalid of [-1,1.5,NaN,Infinity,"3"]){
  receipt.games[0].source_quotes=receipt.games[0].originally_saved_pretip_quotes=invalid;
  receipt.summary.total_standard_source_quotes=invalid;
  assert.ok(status(receipt,schedule,board,now).error,String(invalid));
 }
});
