/* Read-only market evidence. Paper allocations never submit or size real entries. */
((root) => {
  "use strict";
  const SCHEMA = "DAMES_MARKET_INTELLIGENCE_V1", MAX_AGE = 90 * 60000;
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const probability = value => finite(value) && value >= 0 && value <= 1;
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const object = value => !!value && typeof value === "object" && !Array.isArray(value);
  const textValue = value => typeof value === "string" && value.trim().length > 0;
  const asTime = value => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? Date.parse(value) : NaN;
  const dayAt = value => new Intl.DateTimeFormat("en-CA", {timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit"}).format(value);
  const pct = value => probability(value) ? (value * 100).toFixed(1) + "%" : "—";
  const points = value => finite(value) ? (value > 0 ? "+" : "") + (100 * value).toFixed(1) + " pp" : "—";
  const roi = value => finite(value) ? (value > 0 ? "+" : "") + (100 * value).toFixed(1) + "%" : "—";
  const units = value => finite(value) ? value.toFixed(2) + " u" : "—";
  const score = value => finite(value) && value >= 0 ? value.toFixed(4) : "—";
  const formatLabel = value => /^[2-6]_(power|flex)$/.test(value || "") ? value[0] + "-pick " + (value.endsWith("flex") ? "Flex" : "Power") : "Paper entry";
  function validReport(report) {
    return object(report) && report.schema === SCHEMA && finite(asTime(report.generated)) && object(report.sports) && object(report.source);
  }
  function freshReport(report, now = Date.now()) {
    return validReport(report) && finite(now) && asTime(report.generated) <= now && now - asTime(report.generated) < MAX_AGE;
  }
  function validCoverage(value) {
    const keys = ["candidate_count", "reference_matched", "reference_unavailable", "paired_settled", "games", "closing_available"];
    return object(value) && keys.every(key => count(value[key])) && value.reference_matched <= value.candidate_count && value.reference_unavailable <= value.candidate_count;
  }
  function bookCount(value) {
    if (count(value)) return value;
    if (!Array.isArray(value)) return null;
    const names = value.map(item => typeof item === "string" ? item : item?.bookmaker);
    if (!names.every(textValue)) return null;
    return new Set(names.map(name => name.trim().toLowerCase())).size;
  }
  function sourceView(source, league) {
    const collection = object(source?.collection) ? source.collection[league] : null;
    if (!object(collection)) return {status: "unknown", message: "Only saved exact-line receipts are used; a full-board sportsbook feed is not assumed."};
    if (league === "NFL" && collection.status === "not_connected") return {status: "not_connected", message: "NFL automatic market collection is not connected yet. Only separately supplied verified receipts can support a comparison."};
    if (league === "NFL" && collection.pilot_market === "REC_YDS") return {status: collection.status, message: "NFL market collection is a limited receiving-yards pilot. It shares the existing free data budget with NBA, so coverage can be incomplete." + (collection.status === "unavailable_inputs" ? " Verified collection inputs are unavailable." : "")};
    if (league === "NBA" && collection.pilot_market === "PTS") return {status: collection.status, message: "NBA market collection is a limited points pilot. It shares the existing free data budget, so coverage can be incomplete."};
    return {status: textValue(collection.status) ? collection.status : "unknown", message: textValue(collection.reason) ? collection.reason : "Market collection is waiting for verified pairs."};
  }
  function candidateView(row, league, now = Date.now(), selectedDay, sourceContext) {
    if (!object(row) || row.sport !== league || !["NBA", "NFL"].includes(league) ||
        ![row.id, row.pid, row.player, row.game, row.stat].every(textValue) || !finite(row.line) || row.line < 0 ||
        ![1, -1].includes(row.side) || !probability(row.model_probability)) return null;
    if(sourceContext===undefined)sourceContext=root.DS5ModelCards?.learningLineContext?.(null,now);
    const observation=root.DS5ModelCards?.learningLineObservation?.(row,sourceContext,now);
    const start = asTime(row.start), original = asTime(row.observed), observed = observation?.status==="current"?asTime(observation.observedAt):original, maxAge = league === "NBA" ? 30 * 60000 : 12 * 3600000;
    if (observation?.status==="saved_only" || !finite(start) || !finite(original) || !(original <= now) || !finite(observed) || !(observed <= now && now < start) || now - observed >= maxAge ||
        selectedDay && dayAt(start) !== selectedDay) return null;
    const referenceTime = asTime(row.reference_observed_at), books = bookCount(row.reference_books);
    const reference = probability(row.market_probability) && books !== null && books > 0 && finite(referenceTime) &&
      referenceTime <= now && referenceTime < start && now - referenceTime < maxAge && Math.abs(referenceTime - observed) <= 15 * 60000;
    return {id: row.id, pid: row.pid, game: row.game, fixture: row.fixture, player: row.player, stat: row.stat, line: row.line, side: row.side,
      probability_kind: row.probability_kind === "calibrated" ? "calibrated" : "raw", qualified: row.qualified === true,
      start: row.start, observed: row.observed, model_probability: row.model_probability,
      market_probability: reference ? row.market_probability : null,
      blend_probability: reference && probability(row.blend_probability) ? row.blend_probability : null,
      disagreement: reference ? row.model_probability - row.market_probability : null,
      robust_probability_floor: reference && probability(row.robust_probability_floor) ? row.robust_probability_floor : null,
      reference_books: reference ? books : 0,
      method_spread: reference && finite(row.method_spread) && row.method_spread >= 0 && row.method_spread <= 1 ? row.method_spread : null,
      reference_observed_at: reference ? row.reference_observed_at : null,
      reason: reference && textValue(row.reason) ? row.reason : "A fresh, exact-line two-sided market reference is unavailable.",
      status: reference ? "research_comparison" : "reference_unavailable"};
  }
  function samplePlanView(value, now = Date.now()) {
    const countsValid = row => object(row) && [row.samples, row.games, row.days].every(count) && row.days <= row.games && row.games <= row.samples;
    if (!finite(now) || !object(value) || !countsValid(value.targets) || !countsValid(value.minimum_settled) || !countsValid(value.progress) ||
        !countsValid(value.selected_counts) || value.targets.samples < 250 || value.targets.games < 30 || value.targets.days < 14 ||
        value.minimum_settled.samples < 200 || value.minimum_settled.games < 30 || value.minimum_settled.days < 14 ||
        ![value.resolved_count, value.pending_count, value.excluded_count].every(count) ||
        ![value.selection_ready, value.prospectively_frozen, value.final_grace_complete, value.all_outcomes_verified].every(flag => typeof flag === "boolean") ||
        !["awaiting_training", "collecting_prospective_sample", "frozen", "selection_window_missed"].includes(value.status) ||
        value.selection_method !== "chronological_whole_games" || value.outcome_independent !== true || !Array.isArray(value.selected_case_ids)) return null;
    const common = {status: value.status, targets: {...value.targets}, minimum_settled: {...value.minimum_settled}, progress: {...value.progress},
      selected_counts: {...value.selected_counts}, resolved_count: value.resolved_count, pending_count: value.pending_count, excluded_count: value.excluded_count};
    if (value.selection_ready !== true) {
      if (value.status === "frozen" || value.selected_case_ids.length || value.selected_counts.samples || value.selected_counts.games || value.selected_counts.days ||
          value.resolved_count || value.pending_count || value.excluded_count || value.plan_digest != null || value.frozen_at != null || value.latest_selected_start != null || value.final_deadline != null ||
          value.prospectively_frozen || value.final_grace_complete || value.all_outcomes_verified) return null;
      return {...common, selection_ready: false, complete: false, frozen_at: null, latest_selected_start: null, final_deadline: null};
    }
    const frozen = asTime(value.frozen_at), latest = asTime(value.latest_selected_start), deadline = asTime(value.final_deadline);
    if (value.status !== "frozen" || value.prospectively_frozen !== true || !textValue(value.plan_digest) ||
        !value.selected_case_ids.every(textValue) || new Set(value.selected_case_ids).size !== value.selected_case_ids.length ||
        value.selected_case_ids.length !== value.selected_counts.samples ||
        !["samples", "games", "days"].every(key => value.selected_counts[key] >= value.targets[key] && value.progress[key] >= value.selected_counts[key]) ||
        value.resolved_count + value.pending_count !== value.selected_counts.samples || value.excluded_count > value.resolved_count ||
        !finite(frozen) || !finite(latest) || !finite(deadline) || frozen > now || frozen >= latest || deadline < latest + 24 * 3600000) return null;
    return {...common, selection_ready: true, frozen_at: value.frozen_at, latest_selected_start: value.latest_selected_start, final_deadline: value.final_deadline,
      complete: value.final_grace_complete === true && now >= deadline && value.all_outcomes_verified === true && value.pending_count === 0 && value.resolved_count === value.selected_counts.samples};
  }
  function experimentView(value, now = Date.now()) {
    if (!object(value) || ![value.train_samples, value.train_games, value.holdout_samples, value.holdout_games].every(count) ||
        value.train_games > value.train_samples || value.holdout_games > value.holdout_samples) return null;
    const metrics = {};
    for (const name of ["model", "market", "blend"]) {
      const source = value.metrics?.[name];
      metrics[name] = value.holdout_samples > 0 && object(source) && probability(source.brier) && finite(source.log_loss) && source.log_loss >= 0 ?
        {brier: source.brier, log_loss: source.log_loss} : null;
    }
    const cohorts = Array.isArray(value.cohorts) ? value.cohorts.filter(row => object(row) && typeof row.cohort === "string" && row.cohort.endsWith("|raw")) : [];
    const plans = cohorts.map(row => {
      const plan = samplePlanView(row.sample_plan, now);
      if (!plan) return null;
      const trained = asTime(row.trained_at), minimum = plan.minimum_settled;
      const sufficient = [row.holdout_samples, row.holdout_games, row.holdout_days].every(count) &&
        row.holdout_samples >= minimum.samples && row.holdout_games >= minimum.games && row.holdout_days >= minimum.days;
      return {...plan, cohort: row.cohort, label: row.cohort.split("|")[1] + " research cohort", sufficient,
        complete: plan.complete && sufficient && finite(trained) && trained <= asTime(plan.frozen_at) && trained < asTime(plan.latest_selected_start)};
    }).filter(Boolean);
    const complete = cohorts.length > 0 && plans.length === cohorts.length && plans.every(plan => plan.complete);
    return {status: textValue(value.status) ? value.status : "research", validated: value.validated === true && value.metrics_descriptive_only === false && complete &&
        cohorts.every(row => row.validated === true && row.metrics_descriptive_only === false) && Object.values(metrics).every(Boolean),
      train_samples: value.train_samples, train_games: value.train_games,
      holdout_samples: value.holdout_samples, holdout_games: value.holdout_games,
      blend_weight: probability(value.blend_weight) ? value.blend_weight : null,
      metrics_descriptive_only: !complete || value.metrics_descriptive_only !== false,
      evaluation: {cohorts: cohorts.length, plans, complete, frozen: plans.filter(plan => plan.selection_ready).length,
        training: plans.filter(plan => plan.status === "awaiting_training").length,
        collecting: plans.filter(plan => plan.status === "collecting_prospective_sample").length, blocked: plans.filter(plan => plan.status === "selection_window_missed").length},
      metrics, reason: textValue(value.reason) ? value.reason : "More frozen evidence is needed before this comparison can be validated."};
  }
  function referenceQualityView(value) {
    if (!object(value) || !count(value.method_samples) || value.methods_same_case_pool !== true || value.automatic_method_or_book_selection !== false) return null;
    const validScore = row => object(row) && count(row.samples) && row.samples > 0 && count(row.games) && row.games > 0 && row.games <= row.samples &&
      probability(row.brier) && finite(row.log_loss) && row.log_loss >= 0;
    const methods = ["proportional", "power", "shin"].map(name => ({...value.methods?.[name], name}));
    const common = value.method_samples > 0 && methods.every(row => validScore(row) && row.samples === value.method_samples);
    const books = object(value.books) ? Object.entries(value.books).filter(([name, row]) => textValue(name) && validScore(row)).map(([name, row]) => ({name, samples: row.samples, games: row.games})) : [];
    return {method_samples: common ? value.method_samples : null, methods: common ? methods : [], books};
  }
  function structuralExample(row, kind, league, now) {
    if (!finite(now) || !["NBA", "NFL"].includes(league) || !["arbitrage", "gap", "middle"].includes(kind) ||
        !object(row) || row.sport !== league || row.scope !== "sportsbook_prices_not_prizepicks_payouts" || row.recommendation !== false ||
        ![row.player, row.pid, row.game, row.stat].every(textValue) || !finite(row.line) || row.line < 0 ||
        !finite(asTime(row.start)) || asTime(row.start) <= now) return null;
    const maxAge = league === "NBA" ? 30 * 60000 : 12 * 3600000;
    const sources = kind === "gap" ? [row.target] : row.sources;
    if (!Array.isArray(sources) || sources.length !== (kind === "gap" ? 1 : 2) || !sources.every(source => {
      const observed = asTime(source?.observed_at), captured = asTime(source?.captured_at);
      return object(source) && textValue(source.bookmaker) && ["More", "Less"].includes(source.side) && finite(source.decimal_odds) && source.decimal_odds > 1 &&
        finite(observed) && finite(captured) && observed <= captured && captured <= now && now - observed < maxAge && captured < asTime(row.start);
    })) return null;
    if (kind !== "gap" && (sources[0].side !== "More" || sources[1].side !== "Less")) return null;
    const common = {kind, player: row.player, stat: row.stat, line: row.line, start: row.start};
    if (kind === "middle") {
      if (!finite(row.upper_line) || row.upper_line <= row.line || row.middle_probability !== null || row.expected_net_return !== null ||
          !Array.isArray(row.range_inclusive) || row.range_inclusive.length !== 2 || !row.range_inclusive.every(Number.isSafeInteger) || row.range_inclusive[0] > row.range_inclusive[1] ||
          row.range_inclusive[0] !== Math.floor(row.line) + 1 || row.range_inclusive[1] !== Math.ceil(row.upper_line) - 1) return null;
      const range = row.break_even_middle_probability_range;
      return {...common, upper_line: row.upper_line, range: row.range_inclusive.slice(),
        break_even: Array.isArray(range) && range.length === 2 && range.every(probability) && range[0] <= range[1] ? range.slice() : null,
        middle_probability: null, expected_net_return: null};
    }
    if (kind === "gap") {
      if (row.fair_probability_is_known !== false || row.benchmark_method !== "proportional_leave_one_book_out" ||
          !probability(row.benchmark_probability) || !count(row.reference_book_count) || row.reference_book_count === 0 ||
          !Array.isArray(row.reference_books) || row.reference_books.length !== row.reference_book_count || !row.reference_books.every(textValue) ||
          new Set(row.reference_books.map(name => name.toLowerCase())).size !== row.reference_book_count ||
          row.reference_books.some(name => name.toLowerCase() === row.target.bookmaker.toLowerCase())) return null;
    }
    if (kind === "arbitrage" && row.push_settlement_unresolved === true) return {...common, expected_net_return: null};
    if (!finite(row.expected_net_return) || row.expected_net_return < -1) return null;
    return {...common, expected_net_return: row.expected_net_return};
  }
  function structuresView(value, summary, league, now = Date.now()) {
    if (!finite(now) || !object(value) || !object(value.counts) || !object(summary) || summary.schema !== "DAMES_MARKET_STRUCTURES_V1" || !["NBA", "NFL"].includes(league)) return null;
    const keys = ["arbitrage_price_sets", "positive_arbitrage_arithmetic", "leave_one_book_out_cases", "positive_quote_gaps", "middle_price_ranges"];
    if (!keys.every(key => value.counts[key] === undefined || count(value.counts[key])) ||
        !["arbitrage", "quote_gaps", "middles"].every(key => Array.isArray(value[key]))) return null;
    const counts = Object.fromEntries(keys.map(key => [key, value.counts[key] ?? 0]));
    if (counts.positive_arbitrage_arithmetic > counts.arbitrage_price_sets || counts.positive_quote_gaps > counts.leave_one_book_out_cases) return null;
    const examples = [];
    for (const [field, kind, total] of [["arbitrage", "arbitrage", "arbitrage_price_sets"], ["quote_gaps", "gap", "leave_one_book_out_cases"], ["middles", "middle", "middle_price_ranges"]]) {
      if (value[field].length > counts[total]) return null;
      const first = value[field].slice(0, 20).map(row => structuralExample(row, kind, league, now)).find(Boolean);
      if (first) examples.push(first);
    }
    const reasons = object(value.unavailable_reasons) ? Object.entries(value.unavailable_reasons).filter(([reason, number]) => textValue(reason) && count(number) && number > 0).slice(0, 2).map(([reason]) => reason) : [];
    return {status: summary.status, counts, examples, reasons};
  }
  function closingView(value) {
    if (!object(value) || !count(value.samples) || !count(value.games) || value.games > value.samples) return null;
    const comparable = value.comparable_contracts_only === true && value.samples > 0;
    return {samples: value.samples, games: value.games,
      mean_probability_shift: comparable && finite(value.mean_probability_shift) && Math.abs(value.mean_probability_shift) <= 1 ? value.mean_probability_shift : null,
      mean_closing_reference_ev: comparable && finite(value.mean_closing_reference_ev) && value.mean_closing_reference_ev >= -1 ? value.mean_closing_reference_ev : null,
      reason: textValue(value.reason) ? value.reason : "No matching closing references yet.", comparable};
  }
  function positionView(value, now = Date.now()) {
    if (!object(value) || !textValue(value.id) || !/^[2-6]_(power|flex)$/.test(value.format || "") ||
        !finite(value.units) || value.units <= 0 || !finite(value.conservative_expected_return) || value.conservative_expected_return <= 0 ||
        value.payout_verified !== true || value.validation_verified !== true) return null;
    const n = Number(value.format[0]);
    if (!Array.isArray(value.candidate_ids) || value.candidate_ids.length !== n || !value.candidate_ids.every(textValue) || new Set(value.candidate_ids).size !== n) return null;
    const starts = Array.isArray(value.starts) ? value.starts : Array.isArray(value.legs) ? value.legs.map(leg => leg?.start) : [];
    if (starts.length !== n || !starts.every(start => finite(asTime(start)) && asTime(start) > now)) return null;
    const quoted = asTime(value.quote_observed_at);
    if (!finite(quoted) || quoted > now || now - quoted >= 30 * 60000) return null;
    return {id: value.id, format: value.format, units: value.units, conservative_expected_return: value.conservative_expected_return,
      candidate_ids: value.candidate_ids.slice(), starts: starts.slice(), quote_observed_at: value.quote_observed_at};
  }
  function performanceView(value) {
    if (!object(value) || !count(value.settled_positions) || value.comparable_total_exposure !== true ||
        value.is_bankroll_forecast !== false || !finite(value.fixed_net_units) || !finite(value.growth_net_units)) return null;
    return {settled_positions: value.settled_positions,
      fixed_net_units: value.settled_positions ? value.fixed_net_units : null,
      growth_net_units: value.settled_positions ? value.growth_net_units : null};
  }
  function portfolioView(value, now = Date.now()) {
    const elsewhere = value?.allocated_elsewhere_units === undefined ? 0 : value.allocated_elsewhere_units;
    if (!object(value) || value.paper_only !== true || value.execution_enabled !== false ||
        !finite(value.budget_units) || value.budget_units <= 0 || !finite(value.allocated_units) || value.allocated_units < 0 ||
        !finite(elsewhere) || elsewhere < 0 ||
        !finite(value.unallocated_units) || value.unallocated_units < 0 || !Array.isArray(value.positions) ||
        Math.abs(value.allocated_units + elsewhere + value.unallocated_units - value.budget_units) > 1e-8 ||
        value.shared_allocated_units !== undefined && (!finite(value.shared_allocated_units) || Math.abs(value.shared_allocated_units - value.allocated_units - elsewhere) > 1e-8)) return null;
    const frozen = asTime(value.frozen_at), frozenValid = finite(frozen) && frozen <= now;
    const snapshot = value.positions.map(position => positionView(position, frozenValid ? frozen : now));
    const valid = snapshot.every(Boolean) && new Set(snapshot.filter(Boolean).map(position => position.id)).size === value.positions.length;
    const total = snapshot.filter(Boolean).reduce((sum, position) => sum + position.units, 0);
    const recorded = {budget_units: value.budget_units, allocated_units: value.allocated_units,
      allocated_elsewhere_units: elsewhere, unallocated_units: value.unallocated_units,
      frozen_at: frozenValid ? value.frozen_at : null, performance: performanceView(value.performance)};
    if (!valid || Math.abs(total - value.allocated_units) > 1e-8 || total > value.budget_units + 1e-8 ||
        value.frozen_at !== undefined && !frozenValid)
      return {...recorded, status: "withheld", positions: [], reason: "The saved allocation cannot be verified for display. Recorded exposure has not been released or reset."};
    const current = value.positions.map(position => positionView(position, now));
    const historical = !current.every(Boolean) || frozenValid && dayAt(frozen) !== dayAt(now);
    return {...recorded, status: historical ? "historical" : textValue(value.status) ? value.status : "research",
      positions: historical ? [] : current,
      reason: historical ? "Historical paper allocation: its recorded exposure remains assigned. Started games or expired quotes are hidden from current positions." :
        textValue(value.reason) ? value.reason : "No qualified positive-value paper allocation is available."};
  }
  function view(report, league, now = Date.now(), selectedDay) {
    if (!validReport(report) || !["NBA", "NFL"].includes(league) || asTime(report.generated) > now || !object(report.sports[league]))
      return {status: "unavailable", title: "Market evidence pending", reason: "A current published market report is needed before comparisons appear."};
    const sport = report.sports[league], fresh = freshReport(report, now);
    const sourceContext=root.DS5ModelCards?.learningLineContext?.(null,now)||null;
    const current = fresh && Array.isArray(sport.candidates) ? sport.candidates.map(row => candidateView(row, league, now, selectedDay,sourceContext)).filter(Boolean) : [];
    const byContract = new Map(), priority = row => row.probability_kind === "calibrated" ? row.qualified ? 2 : 0 : 1;
    for (const row of current) {
      const key = JSON.stringify([row.fixture || row.game, row.start, row.pid, row.stat, row.line, row.side]), prior = byContract.get(key);
      if (!prior || priority(row) > priority(prior)) byContract.set(key, row);
    }
    const candidates = [...byContract.values()];
    const matched = candidates.filter(row => row.market_probability !== null).sort((a, b) => Math.abs(b.disagreement) - Math.abs(a.disagreement));
    return {status: fresh ? "ready" : "stale", title: !fresh ? "Waiting for refreshed market evidence" : matched.length ? "Compare the model with the market" : "No current exact-line market reference",
      reason: !fresh ? "Older comparisons and paper allocations are withheld from the current slate." : matched.length ? "Research comparisons show where estimates differ. A disagreement alone does not qualify a pick." : "Matching two-sided prices are needed for the same player, stat and original line.",
      generated: report.generated, source: sourceView(report.source, league),
      coverage: validCoverage(sport.coverage) ? sport.coverage : null, candidates, matched,
      experiment: experimentView(sport.experiment, now), closing: closingView(sport.closing),
      portfolio: fresh ? portfolioView(sport.portfolio, now) : null,
      reference_quality: referenceQualityView(sport.diagnostics?.reference_quality),
      structures: fresh ? structuresView(sport.structures, report.structural_research, league, now) : null,
      diagnostics: object(sport.diagnostics) ? sport.diagnostics : null};
  }
  const api = {SCHEMA, MAX_AGE, validReport, freshReport, validCoverage, bookCount, sourceView, candidateView, samplePlanView, experimentView, referenceQualityView, structuralExample, structuresView, closingView, positionView, performanceView, portfolioView, view};
  if (typeof module === "object" && module.exports) module.exports = api;
  root.DamesMarketIntelligence = api;
  if (!root.document) return;
  const doc = root.document;
  const make = (tag, cls, text) => { const node = doc.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
  const paragraph = text => make("p", "market-note", text);
  const stamp = value => finite(asTime(value)) ? new Intl.DateTimeFormat("en-US", {timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}).format(asTime(value)) + " ET" : "Time unavailable";
  const currentSport = () => { const selected = doc.querySelector(".sport-nav .selected")?.textContent.trim(); return ["NBA", "NFL"].includes(selected) ? selected : root.DS5DashboardSource?.()?.league || "NBA"; };
  function heading(title, id) {
    const head = make("div", "market-heading"), text = make("h2", "", title); text.id = id;
    head.append(text, make("span", "market-badge", "PAPER RESEARCH")); return head;
  }
  function counts(items) {
    const list = make("div", "market-counts");
    for (const [label, value] of items) { const cell = make("span"); cell.append(make("strong", "", String(value)), doc.createTextNode(" " + label)); list.append(cell); }
    return list;
  }
  function disclosure(label, key) {
    const detail = make("details"); detail.dataset.marketDisclosure = key; detail.append(make("summary", "", label)); return detail;
  }
  function chances(values) {
    const grid = make("dl", "market-chances");
    for (const [label, value] of values) { const cell = make("div"); cell.append(make("dt", "", label), make("dd", "", value)); grid.append(cell); }
    return grid;
  }
  let data = null, busy = false, requested = 0, todayPanel, resultsPanel, signature = "";
  function mount() {
    const slip = doc.querySelector("#app-slip"), results = doc.querySelector("#app-results");
    if (!slip || !results) return false;
    const slipHost = doc.querySelector("#app-slip-research") || slip, resultsHost = doc.querySelector("#app-results-research") || results;
    if (!todayPanel?.isConnected) {
      const detail = make("details", "simple-disclosure simple-secondary-section"); detail.id = "dames-market-check";
      detail.append(make("summary", "", "Market research")); todayPanel = make("section", "market-panel"); todayPanel.setAttribute("aria-labelledby", "market-check-title");
      detail.append(todayPanel); slipHost.append(detail);
    }
    if (!resultsPanel?.isConnected) {
      const detail = make("details", "simple-disclosure simple-secondary-section"); detail.id = "dames-market-results";
      detail.append(make("summary", "", "Model vs market research")); resultsPanel = make("section", "market-panel"); resultsPanel.setAttribute("aria-labelledby", "market-results-title");
      detail.append(resultsPanel); resultsHost.append(detail);
    }
    return true;
  }
  function renderToday(model, league) {
    todayPanel.replaceChildren(heading("Market Check", "market-check-title"), make("strong", "market-status", model.title), paragraph(model.reason));
    if (model.status === "unavailable") return;
    if (model.coverage) todayPanel.append(counts([["candidates in report", model.coverage.candidate_count], ["matches at report time", model.coverage.reference_matched]]));
    todayPanel.append(paragraph(model.source.message));
    const detail = disclosure("Compare estimates", "estimates");
    if (!model.matched.length) detail.append(paragraph(model.status === "stale" ? "Current estimate comparisons are paused until source data refreshes." : "No current comparison is available for the selected day. Missing prices stay missing."));
    else {
      const list = make("ul", "market-candidate-list");
      for (const row of model.matched.slice(0, 5)) {
        const item = make("li"), side = row.side === 1 ? "More" : "Less";
        item.append(make("strong", "market-candidate-name", row.player + " · " + side + " " + row.line + " " + row.stat));
        item.append(chances([[row.probability_kind === "calibrated" && row.qualified ? "Calibrated model" : "Model estimate", pct(row.model_probability)], ["Market estimate", pct(row.market_probability)], ["Research blend", pct(row.blend_probability)]]));
        item.append(paragraph("Model − market: " + points(row.disagreement) + " · " + row.reference_books + " reference " + (row.reference_books === 1 ? "book" : "books")));
        if (row.robust_probability_floor !== null || row.method_spread !== null)
          item.append(paragraph((row.robust_probability_floor !== null ? "Conservative scenario: " + pct(row.robust_probability_floor) : "") + (row.method_spread !== null ? (row.robust_probability_floor !== null ? " · " : "") + "Market-method spread: " + points(row.method_spread) : "")));
        item.append(paragraph(row.reason)); list.append(item);
      }
      detail.append(list, paragraph("Ordered by disagreement, not by betting quality. Market prices and scenario floors are estimates. Current advice follows the separately verified method-selection policy; saved model probabilities remain unchanged."));
    }
    if (model.coverage) detail.append(paragraph(league + " · " + model.coverage.reference_unavailable + " candidates without a matching market reference in the published report."));
    detail.append(paragraph("Report published " + stamp(model.generated) + ". Reference quotes must independently pass their freshness checks."));
    todayPanel.append(detail);
    const portfolio = model.portfolio;
    if (portfolio?.status === "withheld") todayPanel.append(paragraph(portfolio.reason));
    else if (portfolio) todayPanel.append(paragraph((portfolio.status === "historical" ? "Recorded paper allocation: " : "Paper allocation: ") + units(portfolio.allocated_units) + " for " + league + " · " + units(portfolio.unallocated_units) + " held back from the shared daily budget. " + (portfolio.positions.length ? "See Results for the simulated allocation." : portfolio.reason)));
  }
  function renderResults(model, league) {
    resultsPanel.replaceChildren(heading(league + " model vs market", "market-results-title"), paragraph("Research evidence from frozen predictions. Market comparisons and paper allocations do not change the primary model or place entries."));
    if (model.status === "unavailable") { resultsPanel.append(paragraph(model.reason)); return; }
    resultsPanel.append(paragraph(model.source.message));
    if (model.status === "stale") resultsPanel.append(paragraph("Historical snapshot · Current comparisons and allocations are paused."));
    const experiment = model.experiment;
    if (!experiment) resultsPanel.append(paragraph("Complete training and evaluation counts are unavailable."));
    else {
      resultsPanel.append(counts([["training cases", experiment.train_samples], ["training games", experiment.train_games], ["prospective cases", experiment.holdout_samples], ["prospective games", experiment.holdout_games]]));
      resultsPanel.append(paragraph(experiment.reason));
      resultsPanel.append(paragraph("Each research cohort preregisters at least 250 future cases, 30 games and 14 dates. Whole games enter chronologically without using their results. The chosen sample cannot expand after a failed check."));
      const evaluation = experiment.evaluation;
      if (evaluation.plans.length) {
        resultsPanel.append(counts([["cohorts training", evaluation.training], ["cohorts collecting", evaluation.collecting], ["cohorts frozen", evaluation.frozen], ["cohorts blocked", evaluation.blocked]]));
        if (evaluation.training) resultsPanel.append(paragraph("Future sample collection starts separately for each cohort after its training requirements are met."));
        const collecting = evaluation.plans.filter(plan => plan.status === "collecting_prospective_sample").sort((a, b) =>
          Math.min(...["samples", "games", "days"].map(key => b.progress[key] / b.targets[key])) - Math.min(...["samples", "games", "days"].map(key => a.progress[key] / a.targets[key])))[0];
        if (collecting) resultsPanel.append(paragraph("Closest collecting sample (" + collecting.label + "): " + collecting.progress.samples + "/" + collecting.targets.samples + " cases · " + collecting.progress.games + "/" + collecting.targets.games + " games · " + collecting.progress.days + "/" + collecting.targets.days + " dates. Each cohort must reach its own target."));
        const frozen = evaluation.plans.filter(plan => plan.selection_ready).sort((a, b) => Number(a.complete) - Number(b.complete) || asTime(a.final_deadline) - asTime(b.final_deadline))[0];
        if (frozen) {
          resultsPanel.append(paragraph("Frozen " + frozen.label + ": " + frozen.selected_counts.samples + " cases · " + frozen.selected_counts.games + " games · " + frozen.selected_counts.days + " dates. " + frozen.resolved_count + "/" + frozen.selected_counts.samples + " outcomes verified."));
          resultsPanel.append(paragraph("Its final-results grace ends " + stamp(frozen.final_deadline) + ", 24 hours after the latest selected game starts. " + (frozen.complete ? "The fixed sample meets the reported completion requirements." : "Validation waits for every selected outcome and at least 200 scoreable cases, 30 games and 14 dates.")));
        }
        if (evaluation.blocked) resultsPanel.append(paragraph("A sample-selection window was missed. A blocked sample cannot add later games to rescue its evaluation."));
      } else resultsPanel.append(paragraph("Fixed-sample progress is unavailable until a cohort has a complete published evaluation plan."));
      if (experiment.holdout_samples > 0 && Object.values(experiment.metrics).some(Boolean)) {
        const table = make("table", "market-score-table"); table.append(make("caption", "", (experiment.metrics_descriptive_only ? "Descriptive prospective scores" : "Fixed-sample prospective scores") + " on matching cases · Lower is better"));
        const head = make("thead"), header = make("tr");
        for (const label of ["Estimate", "Brier score", "Log loss"]) { const th = make("th", "", label); th.scope = "col"; header.append(th); }
        head.append(header); const body = make("tbody");
        for (const [key, label] of [["model", "Model"], ["market", "Market"], ["blend", "Research blend"]]) {
          const row = make("tr"); row.append(make("td", "", label), make("td", "", score(experiment.metrics[key]?.brier)), make("td", "", score(experiment.metrics[key]?.log_loss))); body.append(row);
        }
        table.append(head, body); resultsPanel.append(table);
      } else resultsPanel.append(paragraph("No prospective score is shown until verified matching results exist."));
      if (experiment.blend_weight !== null) resultsPanel.append(paragraph("Frozen blend weight: " + pct(experiment.blend_weight) + " model, " + pct(1 - experiment.blend_weight) + " market. Fit uses earlier results only."));
      resultsPanel.append(paragraph(experiment.validated ? "This experiment has passed its reported validation checks. Current advice also requires the separate method-selection policy and this market's exact calibration evidence." : "Blend validation is pending. Apparent improvement is research evidence, not a verified betting edge."));
    }
    const closing = disclosure("Closing-price check", "closing"), values = model.closing;
    closing.append(paragraph("Compare the later market price at the original threshold, captured before the game. Changed lines are not treated as equivalent contracts."));
    if (!values || !values.comparable) closing.append(paragraph(values?.reason || "No comparable closing-price evidence is available yet."));
    else {
      closing.append(counts([["matched cases", values.samples], ["games", values.games]]));
      closing.append(chances([["Probability shift", points(values.mean_probability_shift)], ["Closing reference EV", roi(values.mean_closing_reference_ev)]]));
      closing.append(paragraph(values.reason), paragraph("Positive price movement is a diagnostic; it is not realized profit or proof of future returns."));
    }
    resultsPanel.append(closing);
    const structures = disclosure("Market methods and price checks", "structures"), quality = model.reference_quality, checks = model.structures;
    structures.append(paragraph("Research from saved sportsbook prices. Actual costs, simultaneous acceptance, limits and cross-book settlement remain unverified; nothing here is an entry recommendation."));
    if (quality?.methods.length) {
      const table = make("table", "market-score-table"); table.append(make("caption", "", "Historical method scores · " + quality.method_samples + " identical cases · Lower is better"));
      const head = make("thead"), header = make("tr");
      for (const label of ["Method", "Brier score", "Log loss"]) { const th = make("th", "", label); th.scope = "col"; header.append(th); }
      head.append(header); const body = make("tbody");
      for (const method of quality.methods) {
        const row = make("tr"); row.append(make("td", "", method.name[0].toUpperCase() + method.name.slice(1)), make("td", "", score(method.brier)), make("td", "", score(method.log_loss))); body.append(row);
      }
      table.append(head, body); structures.append(table, paragraph("These methods share the same cases and book set. No method is selected automatically."));
    } else structures.append(paragraph("No method score table is shown until all three methods have verified results on the same nonzero case pool."));
    if (quality?.books.length) structures.append(paragraph("Book-history coverage: " + quality.books.slice(0, 3).map(book => book.name + " (" + book.samples + " cases)").join(", ") + (quality.books.length > 3 ? ", plus " + (quality.books.length - 3) + " other books" : "") + ". Books can cover different cases; this is not a book ranking or independent evidence count."));
    if (!checks) structures.append(paragraph(model.status === "stale" ? "Current price-structure examples are withheld until the report refreshes." : "No complete saved-price structure report is available."));
    else {
      structures.append(counts([["price sets", checks.counts.arbitrage_price_sets], ["positive arithmetic cases", checks.counts.positive_arbitrage_arithmetic], ["other-book comparisons", checks.counts.leave_one_book_out_cases], ["middle ranges", checks.counts.middle_price_ranges]]));
      structures.append(paragraph("Counts are from report time and assume zero fees for arithmetic. Positive arithmetic does not establish an executable profit."));
      if (checks.examples.length) {
        const list = make("ul", "market-candidate-list");
        for (const example of checks.examples) {
          const item = make("li"), label = example.kind === "arbitrage" ? "Arbitrage arithmetic" : example.kind === "gap" ? "Other-book price comparison" : "Middle range";
          item.append(make("strong", "market-candidate-name", label + " · " + example.player + " · " + example.stat + " " + example.line + (example.kind === "middle" ? " / " + example.upper_line : "")));
          if (example.kind === "middle") {
            item.append(paragraph("Both sides win in the integer range " + example.range[0] + "–" + example.range[1] + ". The exact range probability and expected return are unavailable."));
            if (example.break_even) item.append(paragraph("Required middle probability for break-even: " + pct(example.break_even[0]) + (example.break_even[0] === example.break_even[1] ? "" : "–" + pct(example.break_even[1])) + ", under the saved price and settlement scenario."));
          } else item.append(paragraph(example.expected_net_return === null ? "Push settlement is unresolved; no return estimate is shown." : "Hypothetical net return: " + roi(example.expected_net_return) + (example.kind === "gap" ? ". The target book is excluded from its estimated market benchmark." : ". This assumes compatible settlement and simultaneous prices, which remain unverified.")));
          list.append(item);
        }
        structures.append(list, paragraph("These are sportsbook thresholds; a different PrizePicks line does not inherit their probabilities. No middle probability is inferred from a player projection."));
      } else structures.append(paragraph("No current, complete price examples are available to display."));
      for (const reason of checks.reasons) structures.append(paragraph(reason));
    }
    resultsPanel.append(structures);
    const allocation = disclosure("Paper allocation", "portfolio"), portfolio = model.portfolio;
    allocation.append(paragraph("One simulated unit of daily budget shared by NBA and NFL. This feature has no access to your balance and submits no entries."));
    if (!portfolio) allocation.append(paragraph(model.status === "stale" ? "The current allocation is withheld until evidence refreshes." : "No complete, verified paper allocation is available."));
    else {
      if (portfolio.status !== "withheld") allocation.append(make("p", "market-portfolio-total", (portfolio.status === "historical" ? "Recorded exposure · " : "") + units(portfolio.allocated_units) + " for " + league + " · " + units(portfolio.allocated_elsewhere_units) + " for the other sport · " + units(portfolio.unallocated_units) + " held back"));
      allocation.append(paragraph(portfolio.reason));
      if (portfolio.positions.length) {
        const list = make("ul", "market-positions");
        for (const position of portfolio.positions) {
          const item = make("li"); item.append(make("strong", "market-candidate-name", formatLabel(position.format) + " · " + units(position.units)), make("span", "market-position-value", "Conservative expected net return: " + roi(position.conservative_expected_return))); list.append(item);
        }
        allocation.append(list, paragraph("Only positions with validated evidence, a fresh offered payout and positive conservative estimated return are shown. Shared exposure is evaluated by the paper allocator."));
      }
      if (portfolio.frozen_at) allocation.append(paragraph("Daily allocation frozen " + stamp(portfolio.frozen_at) + ". These are recorded simulated units, not available account funds."));
      const performance = portfolio.performance;
      if (performance?.settled_positions) {
        allocation.append(make("h3", "", "Shared paper history · NBA + NFL"), counts([["settled positions", performance.settled_positions]]));
        allocation.append(chances([["Equal allocation net", units(performance.fixed_net_units)], ["Quarter-Kelly net", units(performance.growth_net_units)]]));
        allocation.append(paragraph("Both methods use the same selected cases and total simulated exposure. These are shared historical results, not this sport’s separate return or a bankroll forecast."));
      } else allocation.append(paragraph("No verified settled paper performance is shown yet."));
    }
    resultsPanel.append(allocation, paragraph("Published " + stamp(model.generated)));
  }
  function render() {
    if (!mount()) return;
    const league = currentSport(), now = Date.now(), selectedDay = doc.querySelector("#app-day")?.value || dayAt(now);
    const model = view(data, league, now, selectedDay);
    const key = JSON.stringify([league, selectedDay, data?.generated, model.status, model.matched?.map(row => [row.id, row.market_probability]), model.portfolio?.status, model.portfolio?.positions.map(position => position.id), model.structures?.examples.map(row => [row.kind, row.player, row.stat, row.line, row.upper_line, row.start]), model.experiment?.evaluation.complete]);
    if (key === signature) return; signature = key;
    const open = new Set([...doc.querySelectorAll("[data-market-disclosure][open]")].map(el => el.dataset.marketDisclosure));
    renderToday(model, league); renderResults(model, league);
    for (const detail of doc.querySelectorAll("[data-market-disclosure]")) detail.open = open.has(detail.dataset.marketDisclosure);
  }
  async function refresh(force = false) {
    if (busy || doc.hidden || !force && Date.now() - requested < 240000) return;
    requested = Date.now(); busy = true;
    try {
      const response = await fetch("../market_intelligence.json", {cache: "no-cache", signal: AbortSignal.timeout(12000)});
      if (!response.ok) throw Error("unavailable");
      const report = await response.json();
      if (!validReport(report)) throw Error("invalid report");
      if (!data || asTime(report.generated) >= asTime(data.generated)) {
        data = report; signature = "";
        doc.dispatchEvent(new CustomEvent("dames:reports-updated", {detail: {source: "market-intelligence", generated: report.generated}}));
      }
    } catch { /* Stored metrics remain historical; current rows expire independently. */ }
    finally { busy = false; render(); }
  }
  function install() {
    if (doc.body.dataset.appShell !== "simple") return;
    render(); refresh();
    const schedule = () => queueMicrotask(render);
    for (const event of ["ds5:data-updated", "ds5:view-changed"]) doc.addEventListener(event, schedule);
    doc.addEventListener("ds5:market-cache-updated",()=>{signature="";schedule();});
    doc.addEventListener("change", event => { if (event.target?.id === "app-day") schedule(); });
    doc.querySelector(".sport-nav")?.addEventListener("click", schedule);
    doc.addEventListener("visibilitychange", () => { if (!doc.hidden) { render(); refresh(); } });
    setInterval(() => { if (!doc.hidden) { render(); refresh(); } }, 60000);
  }
  api.refresh = refresh;
  api.snapshot = () => freshReport(data) ? structuredClone(data) : null;
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", install, {once: true}); else install();
})(typeof window !== "undefined" ? window : globalThis);
