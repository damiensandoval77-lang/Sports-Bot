((root) => {
  "use strict";
  const FILE="../nfl/data/standard_frozen_line_history_2026-12-12.json";
  const FIELDS="game_id,player_id,player,team,opponent,stat,line,captured_at,pick";
  const SOURCE_PATHS=["schedule_2026.json","pp_graded_2026.csv","pp_grading_pending_2026.csv"];
  const time=x=>typeof x==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(x)?Date.parse(x):NaN;
  const str=x=>typeof x==="string"&&!!x.trim();
  function markets(doc) {
    if (doc?.schema!=="NFL_STANDARD_FROZEN_LINES_V1" || doc.season!==2026 ||
        doc.coverage!=="PUBLICLY_VALIDATED_FROZEN_SETTLEMENT_SUBSET" ||
        !/^\d{4}-\d{2}-\d{2}$/.test(doc.snapshot_date) || !/^[0-9a-f]{40}$/.test(doc.source_commit) ||
        !SOURCE_PATHS.every(p=>/^[0-9a-f]{64}$/.test(doc.source_sha256?.[p])) ||
        [doc.opening_available,doc.current_available,doc.sequence_available].some(v=>v!==false) ||
        !Array.isArray(doc.records) || !doc.records.length || !Array.isArray(doc.columns) ||
        doc.columns.join(",")!==FIELDS) throw Error("Invalid frozen line snapshot");
    const found=new Map();
    for (const r of doc.records) {
      if (!Array.isArray(r) || r.length!==9) throw Error("Invalid frozen line row");
      const [game,playerId,player,team,opponent,stat,line,captured,pick]=r;
      const fixture=typeof game==="string"&&game.match(/^2026_\d{2}_([A-Z]{2,3})_([A-Z]{2,3})$/);
      const kickoff=time(doc.game_starts?.[game]),at=time(captured);
      if (!fixture || !(at<kickoff) || ![playerId,player,stat].every(str) ||
          !Number.isFinite(line) || line<0 || !["More","Less"].includes(pick) ||
          !((team===fixture[1]&&opponent===fixture[2])||(team===fixture[2]&&opponent===fixture[1])))
        throw Error("Invalid frozen line evidence");
      const key=JSON.stringify([game,playerId,team,stat]);
      if (!found.has(key)) found.set(key,{key,game,kickoff,player,team,opponent,stat,picks:[]});
      found.get(key).picks.push({line,at,pick});
    }
    return [...found.values()].sort((a,b)=>b.kickoff-a.kickoff||a.player.localeCompare(b.player)||a.stat.localeCompare(b.stat));
  }
  root.NFLStandardFrozenHistory={markets};
  if(!root.document)return;
  const $=id=>document.getElementById("nfl-"+id);
  const date=new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",dateStyle:"medium",timeStyle:"short"});
  let saved=[];
  const node=(tag,text)=>{const x=document.createElement(tag);x.textContent=text;return x;};
  function detail(){
    const picked=saved.find(r=>r.key===$("market").value);
    $("detail").hidden=!picked;
    if(!picked)return;
    $("title").textContent=picked.player+" · "+picked.stat;
    $("game").textContent=picked.team+" vs "+picked.opponent+" · "+date.format(picked.kickoff);
    $("line").replaceChildren(...picked.picks.map(p=>{
      const row=node("li",""), value=node("strong",p.pick+" "+p.line), meta=node("span","Saved "+date.format(p.at)+" ET");
      value.className="evidence-line";meta.className="evidence-meta";
      row.append(value,meta);return row;
    }));
  }
  function render(){
    const tokens=$("query").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const hits=saved.filter(g=>tokens.every(word=>[g.player,g.team,g.opponent,g.stat].join(" ").toLowerCase().includes(word)));
    const select=$("market"),old=select.value;
    const options=hits.slice(0,100).map(g=>{
      const o=node("option",g.player+" · "+g.stat+" · "+g.team+" · "+date.format(g.kickoff));
      o.value=g.key;return o;
    });
    select.replaceChildren(...options);
    select.disabled=!options.length;
    if(options.some(o=>o.value===old))select.value=old;
    $("count").textContent=hits.length>100?hits.length+" matching markets. Showing the newest 100; narrow your search to see older markets.":
      hits.length?hits.length+" matching markets.":"No matches in the dated snapshot.";
    detail();
  }
  $("query").addEventListener("input",render);
  $("market").addEventListener("change",detail);
  (async()=>{
    const response=await fetch(FILE,{signal:AbortSignal.timeout(15000)});
    if(!response.ok)throw Error("Unavailable snapshot");
    const snapshot=await response.json();
    saved=markets(snapshot);
    const dateLabel=new Intl.DateTimeFormat("en-US",{timeZone:"UTC",dateStyle:"long"}).format(new Date(snapshot.snapshot_date+"T00:00:00Z"));
    $("status").textContent="Snapshot dated "+dateLabel+" · "+saved.length.toLocaleString("en-US")+" saved NFL markets.";
    render();
  })().catch(()=>{$("status").textContent="The dated NFL snapshot is unavailable. No prices have been substituted.";});
})(globalThis);
