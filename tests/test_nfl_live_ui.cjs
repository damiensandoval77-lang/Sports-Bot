/* Exercise the real NFL redirect and unified app, not the retired dashboard.
 * Local runs use checked-in feeds only. Hosted runs never inject data.
 */
const { chromium } = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const url = process.env.NFL_UI_URL || 'http://127.0.0.1:8765/nfl/';
const isLive = url.startsWith('https://');
const requireDeployed = isLive && process.env.NFL_REQUIRE_DEPLOYED_VERSION === 'true';
const output = process.env.NFL_SCREENSHOT_DIR || 'nfl-ui-artifacts';
const expectedRelease = JSON.parse(fs.readFileSync('docs/dames-picks/release.json','utf8')).release_id;
fs.mkdirSync(output,{recursive:true});

async function ensurePublished(){
 if(!requireDeployed)return;
 const releaseURL=new URL('../dames-picks/release.json',url.endsWith('/')?url:url+'/');
 for(let attempt=0;attempt<40;attempt++){
  try{const r=await fetch(releaseURL+'?v='+Date.now(),{cache:'no-store'});if(r.ok&&(await r.json()).release_id===expectedRelease)return;}catch(_){}
  if(attempt<39)await new Promise(resolve=>setTimeout(resolve,12000));
 }
 throw Error('Hosted release has not converged to '+expectedRelease);
}
async function verify(browser,name,viewport){
 const page=await browser.newPage({viewport,deviceScaleFactor:1});
 const errors=[]; page.on('pageerror',e=>errors.push(e.message));
 // Deterministic local QA must not mix checked-in fixtures with raw main or
 // current ESPN data. Published browser checks retain the real network path.
 if(!isLive)await page.route('**/*',route=>new URL(route.request().url()).origin===new URL(url).origin?route.continue():route.abort());
 const response=await page.goto(url,{waitUntil:'domcontentloaded',timeout:45000});
 assert(response?.ok(),name+' entry HTTP failure');
 await page.waitForURL('**/dames-picks/**',{timeout:15000});
 // Enter the single lazy Live renderer through the compact app.
 // The saved-board checks below still validate every original NFL record.
 await page.locator(".sport-nav").getByRole("button",{name:"NFL",exact:true}).click();
 const navigation=page.getByRole("navigation",{name:"Main navigation",exact:true});
 assert.deepEqual(await navigation.getByRole("button").evaluateAll(buttons=>buttons.map(b=>b.dataset.appView)),["today","players","slip","live","results"]);
 await navigation.getByRole("button",{name:"Live",exact:true}).click();
 await page.locator("#app-live-tracker > summary").click();
 const boardFrame=await (await page.locator('#unified-frame').elementHandle()).contentFrame();
 assert(boardFrame,name+' Live iframe missing');
 await boardFrame.waitForURL('**/classic.html**',{timeout:15000});
 await boardFrame.waitForFunction(()=>typeof state!=='undefined'&&!state.loading&&state.updated&&state.league==='NFL',null,{timeout:45000});
 assert.equal(await boardFrame.evaluate(()=>state.mode),'live',name+' Live must open games first');
 await boardFrame.evaluate(()=>document.querySelector('[data-view="board"]').click());
 const integrity=await boardFrame.evaluate(async()=>{
   const root=new URL('../nfl/data/',location.href);
   const json=async file=>{const r=await fetch(new URL(file,root),{cache:'no-store'});if(!r.ok)throw Error(file+' HTTP '+r.status);return r.json()};
   const manifest=await json('latest_2026.json');
   const chunks=await Promise.all(manifest.files.map(async file=>{const r=await fetch(new URL(file,root),{cache:'no-store'});if(!r.ok)throw Error(file+' HTTP '+r.status);return m.csv(await r.text())}));
   const latest=chunks.flat(),schedule=await json('schedule_2026.json'),archive=await json('active_frozen_2026.json');
   const expected=m.nfl([archive.records,...chunks],schedule);
   const keys=new Set(state.nfl.map(m.key));
   const actualByKey=new Map(state.nfl.map(p=>[m.key(p),p]));
   return {manifest,latestCount:latest.length,usageCount:latest.filter(r=>['1','1.0','True','true'].includes(String(r.usage_model_active))).length,
     withSnaps:latest.filter(r=>r.snap_pct_l3!==undefined&&r.snap_pct_l3!==null&&r.snap_pct_l3!=='').length,
     depthMismatches:expected.filter(p=>actualByKey.has(m.key(p))&&actualByKey.get(m.key(p)).depth?.snapPct!==p.depth?.snapPct).length,expected:expected.length,missing:expected.filter(r=>!keys.has(m.key(r))).length,loaded:state.nfl.length,
     errors:state.errors.filter(x=>x.startsWith('NFL ')),nonStandard:state.nfl.filter(p=>p.source!=='PrizePicks standard').map(p=>p.source),
     allFinite:state.nfl.every(p=>Number.isFinite(p.line)),build:document.querySelector('#app-build').textContent};
 });
 assert.equal(integrity.manifest.season,2026,name+' wrong season');
 assert(integrity.manifest.rows>0,name+' empty export');
 assert.equal(integrity.latestCount,integrity.manifest.rows,name+' incomplete chunk export');
 for(const col of ['snap_pct_l3','snap_pct_trend','target_share_l3','carry_share_l3','usage_model_active'])assert(integrity.manifest.schema.includes(col),'missing usage field '+col);
 assert.equal(integrity.usageCount,integrity.latestCount,name+' missing trained usage provenance');
 // Real sources can lack snap history (e.g. a returning player). Preserve
 // exact observed/null values rather than inventing a near-100% coverage quota.
 assert(integrity.withSnaps>0,name+' entire offensive snap feed absent');
 assert.equal(integrity.depthMismatches,0,name+' altered or lost observed snap provenance');
 assert(integrity.expected>0&&integrity.loaded>0,name+' no eligible archived/latest standard forecasts');
 assert.equal(integrity.missing,0,name+' app lost eligible source records');
 assert.deepEqual(integrity.errors,[],name+' NFL load failure');
 assert(integrity.allFinite,name+' invalid saved line');
 if(requireDeployed)assert(integrity.build.includes(expectedRelease),name+' deployed release mismatch: '+integrity.build);
 // Board rendering and highest-estimate order: zero cards is valid only when
 // no eligible upcoming lines exist. Never substitute synthetic public picks.
 const board=await boardFrame.evaluate(()=>({expected:shown().length,rendered:document.querySelectorAll('#cards [data-id]').length,
   rates:shown().map(p=>(m.hitEstimate(p)||p.matchupPreview)?.rate??null)}));
 assert.equal(board.rendered,board.expected,name+' board card count');
 let prior=Infinity;for(const value of board.rates){const rate=value===null?-Infinity:value;assert(rate<=prior,name+' hit-estimate ordering');prior=rate;}
 // Use a real saved player with multiple markets, even after kickoff.
 const sample=await boardFrame.evaluate(()=>{
  const groups=new Map();for(const p of state.nfl){const k=[p.gameId,p.playerId||p.player].join('|');if(!groups.has(k))groups.set(k,[]);groups.get(k).push(p)}
  const group=[...groups.values()].find(g=>new Set(g.map(p=>p.stat)).size>=2);if(!group)return null;
  open(m.key(group[0]));return {player:group[0].player,line:group[0].line,projection:group[0].projection};
 });
 assert(sample,name+' no real multi-market NFL sample');
 assert(await boardFrame.locator('#detail').isVisible(),name+' detail missing');
 assert((await boardFrame.locator('#player').innerText()).includes(sample.player),name+' wrong detail identity');
 assert(await boardFrame.locator('#markets button').count()>=2,name+' market switching missing');
 const text=await boardFrame.locator('#detail-content').innerText();
 for(const label of ['Matchup','Opponent','Saved at','Automatic grading','Pending results do not count as losses'])assert(text.includes(label),name+' missing detail '+label);
 await boardFrame.locator('#markets button').last().click();
 assert(await boardFrame.locator('#detail-content .hero').count()===1,name+' market switch broke detail');
 await boardFrame.locator('#back').click();
 await boardFrame.evaluate(()=>document.querySelector('[data-view="live"]').click());
 await boardFrame.waitForFunction(()=>document.querySelector('[data-view="live"]')?.classList.contains("active"),null,{timeout:15000});
 const game=await boardFrame.evaluate(()=>{
  function comparisonFixture(m,state,now){
   const saved=new Set(state.nfl.map(p=>p.gameId));
   const current=state.liveGames.filter(g=>g.sport==='NFL');
   const match=current.find(g=>saved.has(g.gameId));
   if(match)return {g:match,scope:'live-catalog'};
   // A gap is legitimate only if NONE of the saved games belongs to Live.
   // Do not hide an empty catalog, a lost eligible fixture or a bad join.
   const schedule=state.raw.nflSchedule;
   if(!current.length||!saved.size||!Array.isArray(schedule?.games))throw Error('missing NFL catalog or evidence');
   const games=schedule.games.filter(g=>saved.has(g.game_id));
   if(games.length!==saved.size||new Set(games.map(g=>g.game_id)).size!==saved.size||
      games.some(g=>!Number.isFinite(Date.parse(g.kickoff_utc))||Date.parse(g.kickoff_utc)>=now-48*3600000))
     throw Error('expected saved NFL fixture missing from Live');
   if(state.raw.nflLive?.games?.some(g=>saved.has(g.game_id)))throw Error('unmatched saved NFL feed game');
   // Query the real catalog at the archived kickoff. No changing state, dates,
   // provider rows or the app clock. Never represent this as a live comparison.
   const latest=games.sort((a,b)=>Date.parse(b.kickoff_utc)-Date.parse(a.kickoff_utc))[0];
   const g=m.gameCatalog(null,null,null,schedule,Date.parse(latest.kickoff_utc))
     .find(g=>g.sport==='NFL'&&g.gameId===latest.game_id);
   if(!g)throw Error('no scheduled archive match');
   return {g,scope:'archived-schedule'};
  }
  const {g,scope}=comparisonFixture(m,state,Date.now());
  if(scope==='archived-schedule'){
   const current=state.liveGames.find(g=>g.sport==='NFL');
   openGame(current);
   if(document.querySelectorAll('#detail-content [data-prop]').length||
      !document.querySelector('#detail-content').innerText.includes('No verified pregame standard quotes'))
     throw Error('current NFL matchup displayed unrelated archive props or lost empty disclosure');
  }
  openGame(g);
  return {id:g.gameId,scope,count:m.displayCurrentPicks(state.nfl.filter(p=>p.gameId===g.gameId)).length};
 });
 assert(game&&game.count>0,name+' no saved game comparison');
 assert.equal(await boardFrame.locator('#detail-content [data-prop]').count(),game.count,name+' saved comparison records missing');
 const before=await boardFrame.locator('#detail-content').innerText();
 assert(before.includes('Saved pregame standard lines')&&before.includes('Hit estimate'),name+' missing saved/live comparison context');
 for(const metric of ['line','projection','actual'])assert.equal(await boardFrame.locator('#detail-content [data-prop] [data-metric="'+metric+'"]').count(),game.count,name+' missing '+metric+' tile value');
 assert(await boardFrame.locator('#detail-content [data-prop] .classic-hit-estimate').count()>0,name+' missing estimate footer');
 // Re-render/refresh must retain the selected game and immutable saved records.
 await boardFrame.evaluate(()=>renderGameDetail());
 assert.equal(await boardFrame.locator('#detail-content [data-prop]').count(),game.count,name+' redraw lost records');
 await boardFrame.locator('#detail-content [data-prop]').first().click();
 assert(await boardFrame.locator('#detail-content .hero').count()===1,name+' game-to-prop navigation broken');
 await boardFrame.locator('#back').click();
 if(!isLive){
  const offline=await boardFrame.evaluate(({id,scope})=>{
   const schedule=state.raw.nflSchedule;
   const fixture=schedule.games.find(x=>x.game_id===id);
   const catalog=scope==='archived-schedule'?m.gameCatalog(null,null,null,schedule,Date.parse(fixture.kickoff_utc)):state.liveGames;
   const g=catalog.find(g=>g.sport==='NFL'&&g.gameId===id);
   const saved=state.nfl.filter(p=>p.gameId===g.gameId);
   const original=JSON.stringify(saved.map(p=>[m.key(p),p.line,p.projection]));
   openGame({...g,players:[],state:'stale',statusText:'Live feed unavailable',observedAt:null});
   renderGameDetail();
   return {count:m.displayCurrentPicks(saved).length,original,
    after:JSON.stringify(state.nfl.filter(p=>p.gameId===g.gameId).map(p=>[m.key(p),p.line,p.projection]))};
  },game);
  assert.equal(await boardFrame.locator('#detail-content [data-prop]').count(),offline.count,name+' unavailable live feed hid saved lines');
  assert.equal(offline.after,offline.original,name+' missing live feed changed frozen evidence');
  assert((await boardFrame.locator('#matchup').innerText()).includes('Live feed unavailable'),name+' missing unavailable-source disclosure');
  await boardFrame.locator('#back').click();
 }
 await boardFrame.evaluate(()=>document.querySelector('[data-view="tracker"]').click());
 await boardFrame.waitForFunction(()=>document.querySelector('[data-view="tracker"]')?.classList.contains("active"),null,{timeout:15000});
 assert(await boardFrame.locator('#board').isVisible(),name+' tracker navigation broken');
 const metrics=await boardFrame.evaluate(()=>({screen:innerWidth,width:document.documentElement.scrollWidth}));
 assert(metrics.width<=metrics.screen+2,name+' horizontal overflow '+JSON.stringify(metrics));
 const shellMetrics=await page.evaluate(()=>({screen:innerWidth,width:document.documentElement.scrollWidth}));
 assert(shellMetrics.width<=shellMetrics.screen+2,name+' shell horizontal overflow '+JSON.stringify(shellMetrics));
 await page.screenshot({path:output+'/'+name+'-unified-nfl.png',fullPage:false});
 assert.deepEqual(errors,[],name+' browser errors');
 console.log(name+' OK '+JSON.stringify({manifestRows:integrity.latestCount,eligible:integrity.expected,board:board.rendered,game,build:integrity.build,metrics}));
 await page.close();
}
(async()=>{
 await ensurePublished();
 const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{})});
 try{await verify(browser,'iphone-390',{width:390,height:844});await verify(browser,'desktop-1280',{width:1280,height:900});}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
