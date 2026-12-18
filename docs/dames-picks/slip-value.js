/* Exact payout arithmetic and a read-only view of frozen paper slips. */
((root) => {
  "use strict";
  const SCHEMA = "DAMES_SLIP_VALUE_V1", MAX_AGE = 90 * 60000;
  const BASE = Object.freeze({
    "2_power": [0, 0, 3], "3_power": [0, 0, 0, 6],
    "4_power": [0, 0, 0, 0, 10], "5_power": [0, 0, 0, 0, 0, 20],
    "6_power": [0, 0, 0, 0, 0, 0, 37.5],
    "2_flex": [0, .5, 2], "3_flex": [0, 0, 1, 3],
    "4_flex": [0, 0, 0, 1.5, 6], "5_flex": [0, 0, 0, .4, 2, 10],
    "6_flex": [0, 0, 0, 0, .4, 2, 25]
  });
  const finite = n => typeof n === "number" && Number.isFinite(n);
  const probability = n => finite(n) && n >= 0 && n <= 1;
  const count = n => Number.isSafeInteger(n) && n >= 0;
  const pct = n => finite(n) ? (100 * n).toFixed(1) + "%" : "—";
  const signed = n => finite(n) ? (n > 0 ? "+" : "") + n.toFixed(2) : "—";
  const roi = n => finite(n) ? (n > 0 ? "+" : "") + pct(n) : "—";
  const asTime = s => typeof s === "string" && /(?:Z|[+-]\d{2}:\d{2})$/i.test(s) ? Date.parse(s) : NaN;
  const dayAt = ms => new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit"}).format(ms);
  const formatLabel = key => /^[2-6]_(power|flex)$/.test(key || "") ? key[0] + "-pick " + (key.endsWith("flex") ? "Flex" : "Power") : "Unknown format";
  function basePayouts(size, type) {
    const row = BASE[size + "_" + type];
    return row ? row.slice() : null;
  }
  function inputNumber(value) {
    if (finite(value)) return value;
    if (typeof value !== "string" || !value.trim() || !/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.trim())) return null;
    const parsed = Number(value);
    return finite(parsed) ? parsed : null;
  }
  function parsePercent(value) {
    const parsed = inputNumber(value);
    return parsed !== null && parsed >= 0 && parsed <= 100 ? parsed / 100 : null;
  }
  function evaluate(probabilities, payouts) {
    if (!Array.isArray(probabilities) || probabilities.length < 2 || probabilities.length > 6 || !probabilities.every(probability))
      return {ok: false, error: "Enter a hit chance from 0% to 100% for every pick."};
    if (!Array.isArray(payouts) || payouts.length !== probabilities.length + 1 || !payouts.every(n => finite(n) && n >= 0 && n <= 1000000))
      return {ok: false, error: "Enter a valid return multiplier for every outcome."};
    let distribution = [1];
    for (const p of probabilities) {
      const next = Array(distribution.length + 1).fill(0);
      distribution.forEach((mass, hits) => { next[hits] += mass * (1 - p); next[hits + 1] += mass * p; });
      distribution = next;
    }
    let gross = 0, profit = 0, any = 0, partial = 0, refund = 0, loss = 0, second = 0;
    distribution.forEach((mass, hits) => {
      const pay = payouts[hits];
      gross += mass * pay; second += mass * pay * pay;
      if (pay > 1) profit += mass;
      if (pay > 0) any += mass;
      if (pay > 0 && pay < 1) partial += mass;
      if (pay === 1) refund += mass;
      if (pay < 1) loss += mass;
    });
    return {ok: true, distribution, expected_return: gross - 1, expected_gross_return: gross,
      profit_probability: profit, any_return_probability: any, partial_return_probability: partial,
      refund_probability: refund, loss_probability: loss, full_loss_probability: 1 - any,
      variance: Math.max(0, second - gross * gross)};
  }
  function evaluateStates(legs, format, payouts, reversions = null) {
    if (!Array.isArray(legs) || legs.length < 2 || legs.length > 6 || !Object.hasOwn(BASE, format) || Number(format[0]) !== legs.length ||
        !Array.isArray(payouts) || payouts.length !== legs.length + 1 || !payouts.every(x => finite(x) && x >= 0 && x <= 1000000) ||
        !legs.every(x => probability(x.probability) && probability(x.push) && x.probability + x.push <= 1 + 1e-9))
      return {ok:false, error:"Exact probabilities and payouts are unavailable."};
    const allHit = legs.reduce((p, leg) => p * leg.probability, 1);
    if (legs.every(leg => leg.push === 0)) return {...evaluate(legs.map(x => x.probability), payouts), all_hit_probability:allHit};
    if (legs.filter(leg => leg.push > 0).length > 1)
      return {ok:false, all_hit_probability:allHit, error:"Multiple possible ties need verified settlement rules; payout estimates are unavailable."};
    const n = legs.length, type = format.split("_")[1], base = basePayouts(n, type);
    if (!base || !["power","flex"].includes(type)) return {ok:false, error:"Unsupported payout format."};
    const adjusted = !base.every((value, index) => value === payouts[index]), returns = new Map(); let error = null;
    function finish(states, mass) {
      const ties = states.filter(x => x === "tie").length, wins = states.filter(x => x === "win").length;
      let vector = payouts;
      if (ties) {
        const target = n === 2 ? format + ":tie" : (n === 3 && type === "flex" ? "2_power" : (n-1) + "_" + type);
        const indices = states.map((state, i) => state === "tie" ? null : i).filter(i => i !== null);
        vector = (reversions && typeof reversions === "object" && !Array.isArray(reversions)) ? reversions[target + "@" + indices.join(",")] ?? reversions[target] : null;
        if (vector == null && !adjusted) vector = n === 2 ? [0,1.5] : basePayouts(n-1, n === 3 && type === "flex" ? "power" : type);
        if (!Array.isArray(vector) || vector.length !== (n === 2 ? 2 : n) || !vector.every(x => finite(x) && x >= 0 && x <= 1000000)) {
          error = "This adjusted payout needs a verified tie reversion quote."; return;
        }
      }
      const gross = vector[wins]; returns.set(gross, (returns.get(gross) || 0) + mass);
    }
    function walk(index, states, mass) {
      if (index === n) { finish(states, mass); return; }
      const leg = legs[index];
      for (const [state, p] of [["win",leg.probability],["loss",Math.max(0,1-leg.probability-leg.push)],["tie",leg.push]])
        if (p > 0) walk(index+1, [...states,state], mass*p);
    }
    walk(0, [], 1);
    if (error) return {ok:false, all_hit_probability:allHit, error};
    let gross=0, second=0, profit=0, any=0, partial=0, refund=0, loss=0;
    for (const [pay,mass] of returns) {
      gross += pay*mass; second += pay*pay*mass;
      if (pay>1) profit+=mass; if (pay>0) any+=mass; if (pay>0 && pay<1) partial+=mass;
      if (pay===1) refund+=mass; if (pay<1) loss+=mass;
    }
    return {ok:true, expected_return:gross-1, expected_gross_return:gross, profit_probability:profit,
      any_return_probability:any, partial_return_probability:partial, refund_probability:refund, loss_probability:loss,
      full_loss_probability:1-any, variance:Math.max(0,second-gross*gross), all_hit_probability:allHit,
      return_distribution:[...returns].sort((a,b)=>a[0]-b[0]).map(([gross_return,probability])=>({gross_return,probability}))};
  }
  function equalBreakEven(payouts) {
    if (!Array.isArray(payouts) || payouts.length < 3 || payouts.length > 7 ||
        !payouts.every((n, i) => finite(n) && n >= 0 && (!i || n >= payouts[i - 1])) || payouts[0] >= 1 || payouts.at(-1) <= 1) return null;
    let lo = 0, hi = 1;
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2;
      if (evaluate(Array(payouts.length - 1).fill(mid), payouts).expected_return < 0) lo = mid; else hi = mid;
    }
    return (lo + hi) / 2;
  }
  function reportValid(report) {
    return !!report && report.schema === SCHEMA && finite(asTime(report.generated)) &&
      report.coverage && typeof report.coverage === "object" && !Array.isArray(report.coverage) &&
      Array.isArray(report.comparisons) && Array.isArray(report.pass_reasons) &&
      report.performance && typeof report.performance === "object";
  }
  function reportFresh(report, now = Date.now()) {
    return reportValid(report) && finite(now) && now >= asTime(report.generated) && now - asTime(report.generated) < MAX_AGE;
  }
  function boundQuote(row, now) {
    const quote=row.payout_quote, observed=asTime(quote?.observed_at);
    if(!quote || quote.verified!==true || quote.offered!==true || quote.format!==row.format ||
       typeof quote.id!=="string" || !quote.id || typeof quote.source!=="string" || !quote.source ||
       !finite(observed) || observed>now || now-observed>=30*60000 ||
       row.legs.some(leg=>asTime(leg.capture)>observed || observed>=asTime(leg.start)) ||
       !Array.isArray(quote.payout_vector) || quote.payout_vector.length!==row.legs.length+1 ||
       !quote.payout_vector.every((value,hits)=>finite(value)&&value===(row.payouts[hits]??0)) ||
       !Array.isArray(quote.leg_ids) || quote.leg_ids.length!==row.legs.length ||
       !quote.leg_ids.every(uid=>typeof uid==="string"&&uid.trim()) || new Set(quote.leg_ids).size!==row.legs.length ||
       new Set(row.legs.map(leg=>leg.leg_id)).size!==row.legs.length ||
       JSON.stringify(quote.leg_ids.slice().sort())!==JSON.stringify(row.legs.map(leg=>leg.leg_id).sort()))return null;
    return quote;
  }
  function comparisonMath(row, now, drop=0) {
    const quote=boundQuote(row,now), byId=new Map(row.legs.map(leg=>[leg.leg_id,leg]));
    const ordered=quote?quote.leg_ids.map(uid=>byId.get(uid)):row.legs;
    const states=ordered.map(leg=>({probability:Math.max(0,leg.p-drop),push:leg.push_probability}));
    const payouts=Array.from({length:row.legs.length+1},(_,i)=>row.payouts[i]??0);
    return evaluateStates(states,row.format,payouts,quote?.reverted_payouts);
  }
  function validComparison(row, league, now, selectedDay, sourceContext) {
    if (!row || row.sport !== league || !BASE[row.format] || !Array.isArray(row.legs) ||
        row.legs.length !== Number(row.format[0]) || !finite(row.expected_return) ||
        ![row.profit_probability, row.any_return_probability, row.partial_return_probability, row.loss_probability].every(probability)) return false;
    if (row.profit_probability > row.any_return_probability + 1e-9 || row.partial_return_probability > row.any_return_probability + 1e-9) return false;
    if(sourceContext===undefined)sourceContext=root.DS5ModelCards?.learningLineContext?.(null,now);
    const games = new Set(), fixtures = new Set(), players = new Set(), teams = new Set(); let ties = false;
    for (const leg of row.legs) {
      const start = asTime(leg?.start), observed = asTime(leg?.observed), capture = asTime(leg?.capture), pid = leg?.player_id ?? leg?.pid;
      const observation=root.DS5ModelCards?.learningLineObservation?.(leg,sourceContext,now),latest=observation?.status==="current"?asTime(observation.observedAt):observed;
      if (!leg || !probability(leg.p) || !probability(leg.push_probability) || leg.p + leg.push_probability > 1 + 1e-9 ||
          !finite(leg.line) || !finite(start) || start <= now || !finite(observed) || !finite(capture) ||
          observation?.status==="saved_only" || observed > capture || capture > now || !finite(latest) || latest>now || now - latest >= (league === "NBA" ? 30 * 60000 : 12 * 3600000) ||
          ![1, -1, "MORE", "LESS", "OVER", "UNDER", "More", "Less", "over", "under"].includes(leg.side) ||
          leg.sport !== league || typeof leg.team !== "string" || !leg.team.trim() ||
          typeof leg.player !== "string" || !leg.player.trim() || pid == null || !String(pid).trim() ||
          leg.game == null || !String(leg.game).trim() || selectedDay && dayAt(start) !== selectedDay) return false;
      const fixture=JSON.stringify([leg.fixture||String(leg.game),start]);
      if (games.has(String(leg.game)) || fixtures.has(fixture) || players.has(String(pid))) return false;
      games.add(String(leg.game)); players.add(String(pid));
      fixtures.add(fixture); teams.add(leg.team.trim().toUpperCase());
      ties = ties || leg.push_probability > 0;
    }
    if(teams.size<2)return false;
    if (!row.payouts || typeof row.payouts !== "object" || Array.isArray(row.payouts) ||
        !Object.entries(row.payouts).every(([key, value]) => /^\d$/.test(key) && Number(key) <= row.legs.length && finite(value) && value >= 0)) return false;
    if(ties&&row.assumes_no_dnp_or_reboot!==true)return false;
    const math = comparisonMath(row,now);
    return math.ok && Math.abs(math.expected_return - row.expected_return) < .00001 &&
      ["profit_probability", "any_return_probability", "partial_return_probability", "loss_probability"].every(k => Math.abs(math[k] - row[k]) < .00001);
  }
  function selectedMethodVerified(leg,now,verify){
    if(leg.probability_kind!=="method_selected")return true;
    let current=null;try{current=verify?verify(leg,now):root.DS5Learning?.methodForLeg?.(leg,now);}catch{}
    const saved=leg.method_decision;
    const keys=["leg_id","cohort","binding_digest","model_version","assessment_digest","plan_digest","selected_method",
      "selected_probability","selected_push_probability","market_probability","market_push_probability","blend_weight"];
    return !!(current&&saved&&current.promoted===true&&current.eligible===true&&
      keys.every(k=>current[k]===saved[k])&&current.leg_id===leg.leg_id&&
      ["contract","input","calibration_proof","reference_quote_ids"].every(k=>JSON.stringify(current[k])===JSON.stringify(saved[k]))&&
      current.reference_observed_at===saved.reference_observed_at&&current.selected_probability===leg.p&&current.selected_push_probability===leg.push_probability);
  }
  function recommendation(report, league, now = Date.now(), selectedDay,verifyMethod) {
    if (!["NBA", "NFL"].includes(league) || !reportFresh(report, now)) return null;
    const row = report.recommendation?.[league];
    if (!validComparison(row, league, now, selectedDay) || row.status !== "qualified" || row.research_only !== false ||
        row.calibration_verified !== true || row.payout_verified !== true || row.independence_assumed !== true || row.expected_return <= 0) return null;
    if(row.legs.some(leg=>leg.probability_kind==="method_selected")&&
       (row.method_selection_verified!==true||!row.legs.every(leg=>selectedMethodVerified(leg,now,verifyMethod))))return null;
    if (!boundQuote(row,now) ||
        row.stress?.kind !== "sensitivity_scenario_not_confidence_interval" || row.stress.probability_drop !== .02 ||
        !finite(row.stress.expected_return) || row.stress.expected_return <= 0) return null;
    const stress=comparisonMath(row,now,.02);
    if(!stress.ok||stress.expected_return<=0||Math.abs(stress.expected_return-row.stress.expected_return)>=.00001)return null;
    return row;
  }
  function status(report, league, now = Date.now(), selectedDay) {
    if (!reportValid(report)) return {code: "unavailable", title: "PASS · Current report unavailable", reason: "A current published slip report is needed before a recommendation can appear."};
    if (!reportFresh(report, now)) return {code: "stale", title: "PASS · Awaiting a fresh report", reason: "The report has expired. Started games and old recommendations stay out of the current slate."};
    const chosen = recommendation(report, league, now, selectedDay);
    if (chosen) return {code: "qualified", title: formatLabel(chosen.format), reason: "Validated estimates and a verified payout quote. Cross-game independence is assumed.", chosen};
    const labels = {
      "availability_hold": "Some players need availability confirmation.",
      "calibration pending": "Hit estimates still need calibration evidence.",
      "calibration_pending": "Hit estimates still need calibration evidence.",
      "cohort_calibration_unvalidated": "Hit estimates still need calibration evidence.",
      "game script changes lean": "Some picks change direction under different game scenarios.",
      "model disagreement": "The models disagree on some picks.",
      "insufficient_independent_game_candidates": "There are too few eligible picks from separate games.",
      "stale_quote": "Some lines need a fresh quote."
    };
    const reasons = [...new Set(report.pass_reasons.filter(r => r?.sport === league && typeof r.message === "string" && r.message.trim()).map(r => labels[r.code] || r.message.trim().replace(/^./, c => c.toUpperCase()).replace(/[.!?]?$/, ".")))];
    return {code: "pass", title: "PASS · No qualified slip", reason: reasons.slice(0, 2).join(" ") || "No eligible upcoming combination has verified probabilities, a payout quote, and enough estimated value."};
  }
  const api = {SCHEMA, MAX_AGE, basePayouts, parsePercent, evaluate, evaluateStates, equalBreakEven, reportValid, reportFresh, validComparison, recommendation, selectedMethodVerified, status, formatLabel};
  if (typeof module === "object" && module.exports) module.exports = api;
  root.DamesSlipValue = api;
  if (!root.document) return;
  const doc = root.document;
  const make = (tag, cls, text) => { const el = doc.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; };
  const paragraph = text => make("p", "slip-note", text);
  const sport = () => { const active = doc.querySelector(".sport-nav .selected")?.textContent.trim(); return ["NBA", "NFL"].includes(active) ? active : root.DS5DashboardSource?.()?.league || "NBA"; };
  const stamp = value => finite(asTime(value)) ? new Intl.DateTimeFormat("en-US", {timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}).format(asTime(value)) + " ET" : "Time unavailable";
  function metricGrid(values) {
    const grid = make("dl", "slip-metrics");
    for (const [label, value, tone] of values) {
      const item = make("div", tone || ""); item.append(make("dt", "", label), make("dd", "", value)); grid.append(item);
    }
    return grid;
  }
  function buildCalculator() {
    const details = make("details", "slip-calculator slip-panel simple-disclosure simple-secondary-section"), summary = make("summary", "", "Advanced simulator");
    details.id = "dames-slip-simulator";
    details.append(summary, paragraph("Manual scenario · Enter a separate hit chance for each pick. These inputs are examples, not the bot’s validated predictions."));
    const controls = make("div", "slip-controls"), size = make("select"), type = make("select");
    size.id = "slip-calc-size"; type.id = "slip-calc-type";
    for (let n = 2; n <= 6; n++) { const option = make("option", "", n + " picks"); option.value = n; size.append(option); }
    for (const value of ["power", "flex"]) { const option = make("option", "", value === "power" ? "Power" : "Flex"); option.value = value; type.append(option); }
    for (const [copy, input] of [["Pick count", size], ["Format", type]]) { const label = make("label", "", copy); label.append(input); controls.append(label); }
    const inputs = make("div", "slip-prob-inputs"), payoutDetails = make("details", "slip-payout-editor");
    payoutDetails.append(make("summary", "", "Edit the offered payouts"));
    const payoutSource = paragraph("Published base preset · No live payout quote"), payoutInputs = make("div", "slip-payout-inputs");
    const reset = make("button", "slip-secondary", "Reset base payouts"); reset.type = "button";
    payoutDetails.append(payoutSource, paragraph("Return multipliers include your entry. A 0.4× return loses 60%; 1× returns the entry."), payoutInputs, reset);
    const output = make("div", "slip-calc-output"); output.setAttribute("aria-live", "polite"); output.setAttribute("aria-atomic", "true");
    let probabilities = ["56", "56", "56", "56", "56", "56"], returns = [];
    function drawOutput() {
      const ps = [...inputs.querySelectorAll("input")].map(el => parsePercent(el.value));
      returns = [...payoutInputs.querySelectorAll("input")].map(el => inputNumber(el.value));
      const result = evaluate(ps, returns); output.replaceChildren();
      if (!result.ok) { output.append(paragraph(result.error)); return; }
      const title = result.expected_return > 1e-10 ? "Positive return in this scenario" : result.expected_return < -1e-10 ? "Negative return in this scenario" : "Break-even in this scenario";
      output.append(make("strong", "slip-scenario-title", title), metricGrid([
        ["Expected net return", roi(result.expected_return), result.expected_return > 0 ? "slip-positive" : "slip-negative"],
        ["Chance of profit", pct(result.profit_probability)], ["Any money returned", pct(result.any_return_probability)]
      ]));
      const threshold = equalBreakEven(returns);
      output.append(paragraph("Partial return: " + pct(result.partial_return_probability) + " · Full entry lost: " + pct(result.full_loss_probability) + (threshold === null ? "" : " · Equal-chance break-even: " + pct(threshold))));
      const stress = evaluate(ps.map(p => Math.max(0, p - .02)), returns);
      output.append(paragraph("Sensitivity check: if every hit chance is 2 percentage points lower, expected net return is " + roi(stress.expected_return) + ". This is a scenario, not a confidence interval."));
      output.append(paragraph("Assumes independent picks and correct input chances. Ties, DNPs, reboots and payout changes are excluded from this manual scenario. A positive estimate does not validate these inputs."));
    }
    function drawFields() {
      const n = Number(size.value), preset = basePayouts(n, type.value);
      inputs.replaceChildren(); payoutInputs.replaceChildren();
      payoutSource.textContent = "Published base preset · No live payout quote";
      for (let i = 0; i < n; i++) {
        const label = make("label", "", "Pick " + (i + 1) + " chance (%)"), input = make("input");
        input.type = "number"; input.inputMode = "decimal"; input.min = "0"; input.max = "100"; input.step = "0.1"; input.value = probabilities[i];
        input.id = "slip-calc-p-" + i; input.autocomplete = "off";
        input.addEventListener("input", () => { probabilities[i] = input.value; drawOutput(); }); label.append(input); inputs.append(label);
      }
      for (let hits = n; hits >= 0; hits--) {
        const label = make("label", "", hits + " of " + n + " correct (×)"), input = make("input");
        input.type = "number"; input.inputMode = "decimal"; input.min = "0"; input.max = "1000000"; input.step = "0.01"; input.value = preset[hits];
        input.dataset.hits = String(hits); input.id = "slip-calc-return-" + hits; input.autocomplete = "off";
        input.addEventListener("input", () => { payoutSource.textContent = "Custom payouts · Entered by you, not independently verified"; drawOutput(); }); label.append(input); payoutInputs.prepend(label);
      }
      drawOutput();
    }
    size.addEventListener("change", drawFields); type.addEventListener("change", drawFields); reset.addEventListener("click", drawFields);
    details.append(controls, inputs, payoutDetails, output); drawFields(); return details;
  }
  let data = null, requested = 0, busy = false, todayPanel, todayBody, resultPanel, rendered = "";
  function ensurePanels() {
    const slip = doc.querySelector("#app-slip"), results = doc.querySelector("#app-results");
    if (!slip || !results) return false;
    const slipHost = doc.querySelector("#app-slip-research") || slip, resultsHost = doc.querySelector("#app-results-research") || results;
    if (!todayPanel?.isConnected) {
      todayPanel = make("details", "simple-disclosure simple-secondary-section"); todayPanel.id = "dames-slip-value";
      const head = make("summary", "", "Automatic suggestions"); head.id = "slip-value-title";
      todayBody = make("section", "slip-panel slip-live-summary"); todayBody.setAttribute("aria-live", "polite");
      todayPanel.append(head, todayBody); slipHost.append(todayPanel, buildCalculator());
    }
    if (!resultPanel?.isConnected) {
      const detail = make("details", "simple-disclosure simple-secondary-section"); detail.id = "dames-slip-results";
      detail.append(make("summary", "", "Paper slip results")); resultPanel = make("section", "slip-panel slip-results");
      detail.append(resultPanel); resultsHost.append(detail);
    }
    return true;
  }
  function renderResults(league) {
    resultPanel.replaceChildren(make("h2", "", league + " slip results"));
    resultPanel.append(paragraph("Paper tracking · Frozen before play. These are simulated entries, not your account balance."));
    if (!reportValid(data)) { resultPanel.append(paragraph("No published paper results yet. Missing results are not counted as losses or wins.")); return; }
    const info = data.performance[league];
    if (!info || ![info.entries, info.settled, info.open, info.partial_returns].every(count) || !finite(info.net_units) || info.settled > info.entries || info.partial_returns > info.settled) {
      resultPanel.append(paragraph("Complete paper totals are unavailable for this sport.")); return;
    }
    resultPanel.append(metricGrid([
      ["Net units", signed(info.net_units) + " u", info.net_units > 0 ? "slip-positive" : info.net_units < 0 ? "slip-negative" : ""],
      ["Profitable entries", info.settled && probability(info.profit_rate) ? pct(info.profit_rate) : "—"],
      ["Settled / open", info.settled + " / " + info.open]
    ]));
    resultPanel.append(paragraph(info.entries + " frozen entries · " + info.partial_returns + " partial returns (losses below 1×). One unit is one simulated entry."));
    resultPanel.append(paragraph(typeof info.overlap_note === "string" ? info.overlap_note : "Different formats can reuse picks. Entries with shared players or games are not independent evidence."));
    const rows = Array.isArray(info.by_format) ? info.by_format : Object.entries(info.by_format || {}).map(([format, value]) => ({...value, format}));
    if (rows.length) {
      const detail = make("details", "slip-results-detail"); detail.append(make("summary", "", "Results by format"));
      const list = make("ul", "slip-format-results");
      for (const row of rows) {
        if (!BASE[row.format] || !count(row.settled) || !finite(row.net_units)) continue;
        const item = make("li"); item.append(make("strong", "", formatLabel(row.format)), make("span", "", signed(row.net_units) + " u · " + row.settled + " settled")); list.append(item);
      }
      detail.append(list); resultPanel.append(detail);
    }
    const evidence = make("details", "slip-results-detail"); evidence.append(make("summary", "", "Probability evidence"));
    const groups = Object.entries(data.probability_quality?.groups || {}).filter(([key]) => key.startsWith(league + "|"));
    if (!groups.length) evidence.append(paragraph("No settled prospective probability groups yet. Frozen paper picks will build this record as games finish."));
    else {
      const list = make("ul", "slip-format-results");
      for (const [key, quality] of groups) {
        if (!count(quality.examples) || !count(quality.games) || !probability(quality.mean_probability) || !probability(quality.unconditional_win_rate)) continue;
        const pieces = key.split("|"), label = (pieces.find(part => part.startsWith(league + " ")) || league) + " · " + (pieces.at(-1) === "calibrated" ? "Calibrated estimates" : "Raw estimates");
        const item = make("li"); item.append(make("strong", "", label), make("span", "", "Predicted " + pct(quality.mean_probability) + " · Observed " + pct(quality.unconditional_win_rate) + " · " + quality.examples + " cases / " + quality.games + " games")); list.append(item);
      }
      evidence.append(list, paragraph("Descriptive results, not validation. Shared slip copies count once. Ties are nonwins for this unconditional probability check; ordinary pick hit rates exclude ties."));
    }
    resultPanel.append(evidence);
    resultPanel.append(paragraph("Published " + stamp(data.generated) + (reportFresh(data) ? "" : " · Historical totals; current recommendations are paused.")));
  }
  function render() {
    if (!ensurePanels()) return;
    const league = sport(), selectedDay = doc.querySelector("#app-day")?.value || dayAt(Date.now()), now = Date.now();
    const state = status(data, league, now, selectedDay);
    const key = JSON.stringify([league, selectedDay, data?.generated, Math.floor(now/60000), state.code, state.chosen?.format, state.chosen?.legs?.map(leg => leg.leg_id)]);
    if (key === rendered) return; rendered = key;
    todayBody.replaceChildren(make("strong", "slip-decision" + (state.chosen ? " slip-positive" : ""), state.title), paragraph(state.reason));
    const coverage = reportValid(data) ? data.coverage[league] : null;
    if (coverage && [coverage.candidates, coverage.calibrated, coverage.eligible].every(count))
      todayBody.append(paragraph(league + " report · " + coverage.candidates + " candidates · " + coverage.calibrated + " calibrated · " + coverage.eligible + " eligible"));
    if (state.chosen) {
      const row = state.chosen;
      todayBody.append(metricGrid([["Expected net return", roi(row.expected_return)], ["Chance of profit", pct(row.profit_probability)], ["Any money returned", pct(row.any_return_probability)]]));
      const list = make("ul", "slip-legs");
      for (const leg of row.legs) {
        const side = [1, "MORE", "OVER", "More", "over"].includes(leg.side) ? "More" : "Less";
        list.append(make("li", "", leg.player + " · " + side + " " + leg.line + " " + leg.stat + " · " + pct(leg.p)));
      }
      todayBody.append(list, paragraph("Payout verified · Probability evidence validated · Independence assumed · The estimate can change when a line, method or payout changes."));
      todayBody.append(paragraph("With each chance 2 points lower: " + roi(row.stress.expected_return) + " estimated net return. Sensitivity scenario, not a confidence interval."));
    }
    const sourceContext=root.DS5ModelCards?.learningLineContext?.(null,now)||null;
    const research = reportFresh(data, now) ? data.comparisons.filter(row => row?.status === "research" && validComparison(row, league, now, selectedDay,sourceContext)) : [];
    if (research.length && !state.chosen) {
      const details = make("details", "slip-research"); details.append(make("summary", "", "Research comparisons · not qualified"));
      details.append(paragraph("These use unvalidated probabilities or unverified payouts. Their returns are hypothetical and are excluded from recommendations."));
      const list = make("ul", "slip-format-results");
      for (const row of research) { const item = make("li"); item.append(make("strong", "", formatLabel(row.format)), make("span", "", roi(row.expected_return) + " hypothetical net return")); list.append(item); }
      details.append(list); todayBody.append(details);
    }
    renderResults(league);
  }
  async function refresh(force = false) {
    if (busy || doc.hidden || !force && Date.now() - requested < 240000) return;
    requested = Date.now(); busy = true;
    try {
      const response = await fetch("../slip_value.json", {cache: "no-cache", signal: AbortSignal.timeout(12000)});
      if (!response.ok) throw Error("unavailable");
      const report = await response.json();
      if (!reportValid(report)) throw Error("invalid report");
      if (!data || asTime(report.generated) >= asTime(data.generated)) {
        data = report; rendered = "";
        doc.dispatchEvent(new CustomEvent("dames:reports-updated", {detail: {source: "slip-value", generated: report.generated}}));
      }
    } catch { /* Keep last historical totals; the age gate independently blocks stale recommendations. */ }
    finally { busy = false; render(); }
  }
  const schedule = () => queueMicrotask(render);
  function install() {
    if (doc.body.dataset.appShell !== "simple") return;
    render(); refresh();
    for (const event of ["ds5:data-updated", "ds5:view-changed"]) doc.addEventListener(event, schedule);
    doc.addEventListener("dames:reports-updated",event=>{if(event.detail?.source==="model-learning"){rendered="";schedule();}});
    doc.addEventListener("ds5:market-cache-updated",()=>{rendered="";schedule();});
    doc.addEventListener("change", event => { if (event.target?.id === "app-day") schedule(); });
    doc.querySelector(".sport-nav")?.addEventListener("click", schedule);
    doc.addEventListener("visibilitychange", () => { if (!doc.hidden) { render(); refresh(); } });
    setInterval(() => { if (!doc.hidden) { render(); refresh(); } }, 60000);
  }
  api.refresh = refresh;
  api.snapshot = () => reportFresh(data) ? structuredClone(data) : null;
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", install, {once: true}); else install();
})(typeof window !== "undefined" ? window : globalThis);
