const {test}=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs");
require("../docs/dames-picks/nfl-line-history.js");
const {markets}=globalThis.NFLStandardFrozenHistory;
const doc=JSON.parse(fs.readFileSync("docs/nfl/data/standard_frozen_line_history_2026-12-12.json","utf8"));
test("Live consumer reads the exact dated receipt and includes a known frozen pick",()=>{
 const rows=markets(doc);
 assert.equal(rows.length,2425);
 const raridon=rows.find(r=>r.player==="Eli Raridon"&&r.stat==="Receiving Yards");
 assert.ok(raridon);assert.ok(raridon.picks.some(p=>p.line===22.5&&p.pick==="More"));
});
test("Live consumer fails closed on lost fingerprints, mislabelled coverage and bad fixtures",()=>{
 assert.throws(()=>markets({...doc,source_sha256:{}}),/Invalid frozen line snapshot/);
 assert.throws(()=>markets({...doc,current_available:true}),/Invalid frozen line snapshot/);
 const r=doc.records[0].slice();r[3]="ZZ";
 assert.throws(()=>markets({...doc,records:[r]}),/Invalid frozen line evidence/);
});
