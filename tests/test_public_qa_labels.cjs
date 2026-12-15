const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const ctx={Date,Intl};vm.createContext(ctx);vm.runInContext(fs.readFileSync('docs/dames-picks/feeds.js','utf8'),ctx);
const m=ctx.DamesPicksModel;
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

test('shared NBA receipts require a current slate, observed rows and original pregame evidence',()=>{
 const html=fs.readFileSync('docs/dames-picks/classic.html','utf8');
 const status=vm.runInNewContext('('+html.slice(html.indexOf('function nbaCaptureSummary('),html.indexOf('async function refresh()'))+')');
 const now=Date.parse("2026-12-15T23:35:00Z"),day="2026-12-15",start="2026-12-16T01:00:00Z";
 const schedule={coverage_complete:true,dates_eastern:[day],games:[{date_eastern:day,game:"SAS @ CLE",id:"101",start}]};
 const rows=[{gameId:"101",start}];
 const receipt={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",checked_at:new Date(now).toISOString(),
  scope:"CURRENT_EASTERN_NBA_SLATE",game_date_eastern:day,is_a_simulated_outcome:false,
  primary_pick_certification:"NOT_CERTIFIED_SHARED_RESEARCH",ready_for_trustworthy_picks:false,
  historical_capture_status:"VERIFIED",historical_capture_gaps:[],issues:[],status:"OBSERVED_SOURCE_CAPTURE",
  current_operational_status:"OBSERVED_SOURCE_CAPTURE",summary:{schedule_games:1,waiting_games:0,
   total_standard_source_quotes:1,total_frozen_research_comparisons:1},
  games:[{game_id:"101",game:"SAS @ CLE",start,issues:[],status:"OBSERVED_SOURCE_CAPTURE",
    source_quotes:1,originally_saved_pretip_quotes:1,frozen_ai_only:4,frozen_research_comparisons:1}]};
 assert.equal(status(receipt,schedule,rows,now).text,"1 saved NBA line · 1 frozen research comparison");
 for(const edit of [{ready_for_trustworthy_picks:true},{issues:["missing"]},{historical_capture_gaps:[{}]},
  {games:[{...receipt.games[0],originally_saved_pretip_quotes:0}]},{games:[]},{checked_at:"2026-12-15T22:00:00Z"}])
  assert.ok(status({...receipt,...edit},schedule,rows,now).error);
 assert.ok(status(receipt,schedule,[],now).error);
 const waiting="WAITING_FOR_CAPTURE";
 const early={...receipt,status:waiting,current_operational_status:waiting,
  summary:{...receipt.summary,total_standard_source_quotes:0,total_frozen_research_comparisons:0,waiting_games:1},
  games:[{...receipt.games[0],status:waiting,source_quotes:0,originally_saved_pretip_quotes:0,frozen_research_comparisons:0}]};
 assert.match(status(early,schedule,[],now).text,/awaiting capture/);
 assert.ok(status(early,schedule,[],Date.parse(start)-30*60000).error);
 assert.ok(status(null,schedule,[],now).error);
});
