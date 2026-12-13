/* Display-only. Raw archive keeps first receipt per distinct price, not every tick. */
((root) => {
  "use strict";
  const hour = 3600000;
  const market = new Set(["PTS", "REB", "AST", "PRA"]);
  const sources = {
    LIVE_THIRD_PARTY_PRIZEPICKS_LINES: "independent_prizepicksapi_com",
    LIVE_NATIVE_PRIZEPICKS_LINES: "native_prizepicks_public"
  };
  const allowed = new Set(Object.values(sources));
  const time = v => typeof v === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(v) ? Date.parse(v) : NaN;
  const present = v => typeof v === "string" && !!v.trim();
  const goodLine = v => typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 200;
  const key = r => JSON.stringify([r.player, r.team, r.game, r.stat, r.start]);
  function quote(q, generated, now) {
    if (!q || !allowed.has(q.source) || q.is_demo !== false || q.more_tier !== "standard" ||
        q.less_tier !== "standard" || !present(q.id) || !present(q.player) || !present(q.team) ||
        !present(q.game) || !market.has(q.stat) || !goodLine(q.line)) return null;
    const at = time(q.observed_at), start = time(q.starts_at);
    if (!(at <= generated && generated <= now && generated < start &&
          generated - at <= 1.5 * hour && start - generated <= 24 * hour)) return null;
    return {player:q.player, team:q.team, game:q.game, stat:q.stat, start, at, line:q.line};
  }
  function collect(archive, board, model, now = Date.now()) {
    const groups = new Map();
    function group(r) {
      const id = key(r);
      if (!groups.has(id)) {
        const {player, team, game, stat, start} = r;
        groups.set(id, {id, player, team, game, stat, start, history:[], board:[], frozen:[]});
      }
      return groups.get(id);
    }
    if (archive?.status === "VERIFIED_PRETIP_PRIZEPICKS_QUOTES_ARCHIVE" && Array.isArray(archive.quotes)) {
      for (const q of archive.quotes) {
        if (q?.tier !== "standard") continue;
        const r = quote(q, time(q.source_generated_at), now);
        if (r) group(r).history.push({line:r.line, at:r.at});
      }
    }
    const generated = time(board?.generated_at);
    if (Object.hasOwn(sources, board?.status) && sources[board.status] === board.source &&
        generated <= now && now - generated <= hour && Array.isArray(board.board_offers)) {
      for (const q of board.board_offers) {
        if (q?.source !== board.source) continue;
        const r = quote(q, generated, now);
        if (r && r.start > now && now - r.at <= hour) group(r).board.push({line:r.line, at:r.at});
      }
    }
    // The same saved-model adapter as the live app. Do not mint or recalculate grades.
    if (Array.isArray(model)) for (const p of model) {
      const at = time(p?.captured), start = time(p?.start);
      if (p?.sport !== "NBA" || p.marketTier !== "standard" || p.quoteOnly || !goodLine(p.line) ||
          !present(p.player) || !present(p.team) || !present(p.game) || !market.has(p.stat) ||
          !["MORE", "LESS"].includes(p.direction) || !(at < start && at <= now)) continue;
      group({player:p.player, team:p.team, game:p.game, stat:p.stat, start}).frozen.push(
        {line:p.line, at, direction:p.direction});
    }
    return [...groups.values()].map(g => {
      const first = new Map();
      for (const r of g.history) if (!first.has(r.line) || r.at < first.get(r.line).at) first.set(r.line, r);
      const history = [...first.values()].sort((a,b) => a.at-b.at || a.line-b.line);
      const latestBoard = new Map();
      for (const r of g.board) if (!latestBoard.has(r.line) || r.at > latestBoard.get(r.line).at) latestBoard.set(r.line, r);
      const frozen = [...new Map(g.frozen.map(r => [JSON.stringify(r), r])).values()]
        .sort((a,b) => a.at-b.at || a.line-b.line || a.direction.localeCompare(b.direction));
      const opening = history.length && history[0].at !== history[1]?.at &&
        ![...latestBoard.values()].some(r => r.at < history[0].at) ? history[0] : null;
      return {...g, history, opening, board:[...latestBoard.values()].sort((a,b)=>a.line-b.line), frozen};
    }).sort((a,b) => b.start-a.start || a.player.localeCompare(b.player) || a.stat.localeCompare(b.stat));
  }
  root.StandardLineHistory = {collect};
  if (!root.document) return;
  const $ = id => document.getElementById(id);
  const dt = new Intl.DateTimeFormat("en-US", {timeZone:"America/New_York", month:"short", day:"numeric",
    year:"numeric", hour:"numeric", minute:"2-digit", timeZoneName:"short"});
  const labels = {PTS:"Points", REB:"Rebounds", AST:"Assists", PRA:"Points + rebounds + assists"};
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }
  async function get(name) {
    const response = await fetch("../" + name, {cache:"no-store", signal:AbortSignal.timeout(20000)});
    if (!response.ok) throw Error("Unavailable source");
    return response.json();
  }
  let groups = [], complete = false;
  function render() {
    const terms = $("filter").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const stat = $("market").value;
    const matched = groups.filter(g => (!stat || g.stat === stat) &&
      terms.every(t => (g.player + " " + g.team + " " + g.game).toLowerCase().includes(t)) &&
      (!$("moved").checked || g.history.length > 1));
    const previous = $("games").value;
    $("games").replaceChildren(...matched.map(g => {
      const option = node("option", g.player + " · " + g.stat + " · " + g.team + " · " + dt.format(g.start));
      option.value = g.id;
      return option;
    }));
    $("games").disabled = !matched.length;
    if (matched.some(g => g.id === previous)) $("games").value = previous;
    $("match-count").textContent = matched.length + " matching markets";
    detail();
  }
  function rows(section, title, descriptions, empty) {
    const block = node("section", undefined, "card evidence-card");
    block.append(node("h3", title));
    if (descriptions.length) {
      const ul = node("ul", undefined, "evidence-list");
      ul.append(...descriptions.map(({value, meta}) => {
        const item = node("li");
        item.append(node("strong", value, "evidence-line"), node("span", meta, "evidence-meta"));
        return item;
      }));
      block.append(ul);
    } else block.append(node("p", empty));
    section.append(block);
  }
  function detail() {
    const out = $("detail");
    out.replaceChildren();
    const g = groups.find(v => v.id === $("games").value);
    if (!g) { if (complete) out.append(node("p","No matching saved markets in the available sources.")); return; }
    const heading = node("div", undefined, "card history-match");
    heading.append(node("h2", g.player + " · " + labels[g.stat]),
      node("p",g.team + " · " + g.game + " · " + dt.format(g.start)));
    out.append(heading);
    const section = node("div", undefined, "cards");
    const receipt = r => ({value: (r.direction === "MORE" ? "More " : r.direction === "LESS" ? "Less " : "") + r.line,
      meta: dt.format(r.at)});
    rows(section, "Opening evidence", g.opening ? [{...receipt(g.opening),
      meta: receipt(g.opening).meta + " · First captured; not necessarily provider opening."}] : [],
      "A unique first archived observation is unavailable.");
    rows(section, "Current pregame capture", g.board.map(receipt), "No fresh standard line verified for this market.");
    rows(section, "Frozen bot grading lines", g.frozen.map(receipt),
      "No published frozen model pick in the available evidence.");
    out.append(section);
    rows(out, "Archived price observations", g.history.map(receipt),
      "No archived quote observations for this market.");
    if (g.history.length > 1) out.append(node("p", "Different thresholds were captured before the game. Exact move times, reversals and closing price are not established."));
  }
  $("games").addEventListener("change", detail);
  $("filter").addEventListener("input", render);
  $("market").addEventListener("change", render);
  $("moved").addEventListener("change", render);
  async function load() {
    const inputs = await Promise.allSettled([
      get("prizepicks_pregame_line_archive.json"), get("prizepicks_site.json"),
      get("lagged_matchup_all_market_ledger.json")
    ]);
    const [archive, board, ledger] = inputs.map(x => x.value);
    const missing = [];
    if (archive?.status !== "VERIFIED_PRETIP_PRIZEPICKS_QUOTES_ARCHIVE" || !Array.isArray(archive.quotes)) missing.push("quote archive");
    if (!board || !Array.isArray(board.board_offers)) missing.push("board snapshot");
    if (ledger?.status !== "FROZEN_NEW_AI_ALL_MARKET" || !Array.isArray(ledger.records) ||
        typeof root.DamesPicksModel?.nba !== "function") missing.push("frozen pick ledger");
    const saved = root.DamesPicksModel?.nba(ledger, null) || [];
    groups = collect(archive, board, saved);
    $("status").textContent = missing.length ? "Some sources could not be loaded: " + missing.join(", ") + "." :
      "Showing " + groups.length + " NBA player-game markets from available sources.";
    complete = true;
    render();
  }
  load().catch(() => { $("status").textContent = "Could not load line history. Refresh to try again."; });
})(globalThis);
