const test=require('node:test'),assert=require('node:assert/strict');
require('../docs/dames-picks/feeds.js');const M=globalThis.DamesPicksModel;
const game=(name,start,state='scheduled')=>({game:name,start,state});
test('nearer NFL kickoffs precede alphabetically earlier next-week games',()=>{
 const rows=[game('ARI @ KC','2026-11-22T18:00Z'),game('NE @ DET','2026-11-15T14:30Z'),game('BUF @ NYJ','2026-11-15T18:00Z')];
 assert.deepEqual(M.sortLiveGames(rows).map(x=>x.game),['NE @ DET','BUF @ NYJ','ARI @ KC']);assert.equal(rows[0].game,'ARI @ KC');
});
test('live state priority preserved, invalid starts last and ties deterministic',()=>{
 const rows=[game('A','bad'),game('Z','2026-11-15T18:00Z'),game('B','2026-11-15T18:00Z'),game('LIVE','2026-11-22T18:00Z','in')];
 assert.deepEqual(M.sortLiveGames(rows).map(x=>x.game),['LIVE','B','Z','A']);
});
test('live games lead, upcoming games precede most recent completed games',()=>{
 const rows=[game('older final','2026-12-13T18:00Z','final'),game('next week','2026-12-20T18:00Z'),
  game('today','2026-12-15T01:15Z'),game('live','2026-12-14T01:00Z','in'),game('recent final','2026-12-14T01:20Z','final')];
 assert.deepEqual(M.sortLiveGames(rows).map(x=>x.game),['live','today','next week','recent final','older final']);
});
test('renderer uses tested game ordering',()=>{assert.match(require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/classic.html'),'utf8'),/const games=sortLiveGamesCompat\(slate\.filter/)});

test('Live distinguishes the initial pending load from completed empty coverage',()=>{
 const html=require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/classic.html'),'utf8');
 const source=html.slice(html.indexOf('function renderLiveGames('),html.indexOf('function announceWorkspaceDetail('));
 const elements={query:{value:''},games:{textContent:''},cards:{innerHTML:'',querySelectorAll:()=>[]}};
 const state={league:'NBA',loading:true,updated:null,liveGames:[]};
 const render=require('node:vm').runInNewContext(source+';renderLiveGames',{
  state,$:id=>elements[id],m:{currentSlateGames:rows=>rows,displayCurrentPicks:rows=>rows},
  sortLiveGamesCompat:rows=>rows,escapeText:String,rows:()=>[],when:String,scoreText:String,timestamp:Date.parse
 });
 render();
 assert.match(elements.cards.innerHTML,/Loading NBA game snapshots/);
 assert.doesNotMatch(elements.cards.innerHTML,/feed coverage issue/);
 assert.match(elements.cards.innerHTML,/role="status"/);
 state.loading=false;state.updated=new Date('2026-12-18T10:00:00Z');render();
 assert.match(elements.cards.innerHTML,/No NBA game snapshots published/);
 assert.match(elements.cards.innerHTML,/feed coverage issue/);
 state.loading=true;render();
 assert.match(elements.cards.innerHTML,/feed coverage issue/,'a later refresh cannot erase an established empty result');
 state.updated=null;state.liveGames=[{sport:'NBA',gameId:'g',game:'A @ B',away:'A',home:'B',state:'scheduled',statusText:'Scheduled',players:[]}];render();
 assert.match(elements.cards.innerHTML,/UPCOMING/);
 assert.doesNotMatch(elements.cards.innerHTML,/Loading NBA/,'available games remain visible while a refresh is pending');
});

test('unexpected Live load failures end loading without discarding an established board',async()=>{
 const html=require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/classic.html'),'utf8');
 const source=html.slice(html.indexOf('function refreshFailed('),html.indexOf('async function refresh('));
 const boot=html.match(/^\$\("date"\).*refresh\(\)\.catch\(refreshFailed\);$/m)?.[0];
 assert(boot,'the actual initial request must use terminal error handling');
 const pending='<div class="empty" data-live-loading role="status">Loading NBA game snapshots…</div>';
 const elements={date:{textContent:''},status:{textContent:''},cards:{innerHTML:pending,
  querySelector(selector){assert.equal(selector,'[data-live-loading]');return this.innerHTML.includes('data-live-loading')?{}:null;}}};
 const state={league:'NBA',loading:true,updated:null};
 const vm=require('node:vm'),context=vm.createContext({state,$:id=>elements[id],escapeText:String,
  refresh:()=>Promise.reject(new Error('Unexpected feed shape')),
  render:()=>{throw Error('the failing render path must not be retried');}});
 await vm.runInContext(source+'\n'+boot,context);
 assert.equal(state.loading,false);
 assert.match(elements.status.textContent,/Cannot load published bot outputs: Unexpected feed shape/);
 assert.match(elements.cards.innerHTML,/Cannot load NBA game snapshots/);
 assert.doesNotMatch(elements.cards.innerHTML,/Loading NBA|data-live-loading/);
 const fail=vm.runInContext('refreshFailed',context);
 state.updated=new Date('2026-12-18T10:00:00Z');state.loading=true;elements.cards.innerHTML=pending;
 fail(new Error('First render failed after assigning its completion time'));
 assert.doesNotMatch(elements.cards.innerHTML,/Loading NBA/,'a failed first render must also clear the pending card');
 for(const established of ['<button data-game="NBA|g">A @ B · LIVE</button>',
  '<div class="empty">No NBA game snapshots published. This is a feed coverage issue.</div>']){
  elements.cards.innerHTML=established;state.loading=true;fail(new Error('Refresh failed'));
  assert.equal(state.loading,false);
  assert.equal(elements.cards.innerHTML,established,'later failures preserve the already rendered result');
 }
});

test('new HTML works with old cached model lacking helper',()=>{
 const html=require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/classic.html'),'utf8');
 const source=html.slice(html.indexOf('function sortLiveGamesCompat('),html.indexOf('function renderLiveGames('));
 const oldModel={};const sort=require('node:vm').runInNewContext(source+';sortLiveGamesCompat',{m:oldModel});
 const rows=[game('ARI @ KC','2026-11-22T18:00Z'),game('NE @ DET','2026-11-15T14:30Z'),game('final','2026-11-14T18:00Z','final')];
 assert.equal(sort(rows)[0].game,'NE @ DET');assert.equal(rows[0].game,'ARI @ KC');
 assert.equal(sort(rows).map(x=>x.game).join('|'),M.sortLiveGames(rows).map(x=>x.game).join('|'));
 const release=JSON.parse(require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/release.json'),'utf8'));
 assert(html.includes('feeds.js?bundle='+release.release_id));
});
