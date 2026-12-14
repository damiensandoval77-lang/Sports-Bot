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
