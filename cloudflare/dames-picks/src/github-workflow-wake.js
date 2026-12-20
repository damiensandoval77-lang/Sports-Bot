// The independent clock only wakes the existing GitHub runners. It never
// reads D1, calls an odds provider, or reads a provider credential.
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const API = "https://api.github.com";
const OWNER = "damiensandoval77-lang";
const ACTIVE = new Set(["queued", "in_progress", "requested", "waiting", "pending"]);
const EVENTS = new Set(["schedule", "workflow_dispatch", "push"]);
const TARGETS = Object.freeze({
  nba: ["Sports-Bot", "nba-odds-github-collector.yml"],
  nfl: ["Nfl-Bot", "nfl-prizepicks-line-logger.yml"],
  relay: ["Sports-Bot", "nfl-private-sync.yml"],
  schedule: ["Sports-Bot", "nfl-schedule-publish.yml"]
});
// Read the same public file directly instead of depending on an unauthenticated
// REST API request. This one fixed URL never receives the Actions token.
const SCHEDULE_URL = `https://raw.githubusercontent.com/${OWNER}/Sports-Bot/main/docs/nfl/data/schedule_2026.json`;
const time = value => typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value)
  ? Date.parse(value) : NaN;
const safeFailure = reason => ({status: "blocked", reason});

export function githubWakeConfiguration(env) {
  const enabled = env?.GITHUB_ACTIONS_WAKE === "enabled";
  const token = env?.GITHUB_ACTIONS_WAKE_TOKEN;
  const secretConfigured = typeof token === "string" && token.length >= 20 &&
    token.length <= 255 && !/\s/.test(token);
  const credentialFormat = typeof token !== "string" ? "unrecognized" :
    /^github_pat_[A-Za-z0-9_]+$/.test(token) ? "fine_grained" :
    /^ghp_[A-Za-z0-9]+$/.test(token) ? "classic" : "unrecognized";
  const providerDisabled = env?.PAID_PROVIDER_REQUESTS === "disabled" &&
    env?.ODDS_API_COLLECTION === "disabled" && env?.ODDS_API_GITHUB_HANDOFF === "enabled";
  const capsUnchanged = String(env?.ODDS_API_MONTHLY_CREDIT_CAP) === "450" &&
    String(env?.ODDS_API_DAILY_CREDIT_CAP) === "12";
  return {enabled, secret_configured: secretConfigured, credential_format: credentialFormat,
    configured: enabled && secretConfigured && providerDisabled && capsUnchanged,
    provider_calls: "disabled", collection_runtime: "github_actions",
    verification: "Match a completed GitHub run to its cloudflare-cron wake_slot"};
}

export function nflWindow(schedule, now) {
  const generated = time(schedule?.generated_at);
  const games = schedule?.games;
  if (schedule?.season !== 2026 || schedule?.game_count !== 272 ||
      !Array.isArray(games) || games.length !== 272 ||
      !Number.isFinite(generated) || generated > now || now - generated > 36 * HOUR) {
    return {valid: false, pregame: false};
  }
  const seen = new Set();
  for (const game of games) {
    if (!/^2026_\d{2}_[A-Z]{2,3}_[A-Z]{2,3}$/.test(game?.game_id || "") ||
        seen.has(game.game_id) || !Number.isFinite(time(game.kickoff_utc))) {
      return {valid: false, pregame: false};
    }
    seen.add(game.game_id);
  }
  return {valid: true, pregame: games.some(game => {
    const remaining = time(game.kickoff_utc) - now;
    return remaining > 0 && remaining <= 2 * HOUR;
  })};
}

function workflowPath(target) {
  const [repo, workflow] = TARGETS[target];
  return `/repos/${OWNER}/${repo}/actions/workflows/${workflow}`;
}

// A fixed request budget, fixed hosts/paths, no redirects, and a timeout bound
// both execution and the destinations that can ever receive the Actions token.
function githubClient(token, fetchImpl) {
  let requests = 0;
  async function request(path, {body, publicSchedule = false} = {}) {
    if (++requests > 9) throw safeFailure("request_limit");
    const headers = {"User-Agent": "DamesPicks-Independent-GitHub-Clock",
      "Accept": publicSchedule ? "application/vnd.github.raw+json" : "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28"};
    if (!publicSchedule) headers.Authorization = `Bearer ${token}`;
    if (body) headers["Content-Type"] = "application/json";
    try {
      const response = await fetchImpl(publicSchedule ? SCHEDULE_URL : API + path, {
        // This compatibility date supports manual redirects. The exact status
        // checks below reject every 3xx without following its Location header.
        method: body ? "POST" : "GET", headers, redirect: "manual",
        signal: AbortSignal.timeout(6000), ...(body ? {body: JSON.stringify(body)} : {})
      });
      if (body ? ![200, 204].includes(response.status) : response.status !== 200) {
        throw safeFailure(`github_http_${Number(response.status) || 0}`);
      }
      if (body) return; // Never emit an arbitrary success/error response body.
      const text = await response.text();
      if (text.length > 200_000) throw safeFailure("response_too_large");
      try { return JSON.parse(text); }
      catch (_) { throw safeFailure("invalid_json"); }
    } catch (error) {
      // Never include an exception message, response body, URL or headers.
      if (error?.status === "blocked") throw error;
      throw safeFailure(["AbortError", "TimeoutError"].includes(error?.name)
        ? "request_timeout" : "request_failed");
    }
  }
  return {
    requests: () => requests,
    schedule: () => request("", {publicSchedule: true}),
    async runs(target) {
      const data = await request(workflowPath(target) + "/runs?branch=main&per_page=10");
      if (!Array.isArray(data?.workflow_runs) || data.workflow_runs.length > 10) {
        throw safeFailure("invalid_run_history");
      }
      const rows = data.workflow_runs.filter(run => run.head_branch === "main" && EVENTS.has(run.event));
      if (rows.some(run => !Number.isSafeInteger(run.id) ||
          (!ACTIVE.has(run.status) && run.status !== "completed") ||
          !Number.isFinite(time(run.created_at)) || !Number.isFinite(time(run.updated_at)) ||
          (run.run_started_at && !Number.isFinite(time(run.run_started_at))))) {
        throw safeFailure("invalid_run_history");
      }
      return rows;
    },
    dispatch: (target, inputs) => request(workflowPath(target) + "/dispatches", {
      body: {ref: "main", inputs}
    })
  };
}

function blockedByHistory(runs, now, cooldown = 12 * MINUTE, wakeSlot) {
  if (wakeSlot && runs.some(run => typeof run.display_title === "string" &&
      (run.display_title === wakeSlot || run.display_title.endsWith(" " + wakeSlot)))) {
    return "wake_slot_already_seen";
  }
  if (runs.some(run => ACTIVE.has(run.status))) return "workflow_active";
  // Reruns keep their original created_at, and queued runs may start much
  // later. A recent start/completion is also evidence that work just ran.
  if (runs.some(run => Math.max(time(run.created_at),time(run.updated_at),
      time(run.run_started_at || run.created_at)) >= now - cooldown)) return "workflow_recent";
  return null;
}
const successful = runs => runs.filter(run => run.status === "completed" && run.conclusion === "success")
  .sort((a, b) => time(b.updated_at) - time(a.updated_at));

export async function wakeGithubWorkflows(controller, env, {fetchImpl = fetch, now = Date.now()} = {}) {
  const configuration = githubWakeConfiguration(env);
  if (!configuration.enabled) return {status: "skipped", reason: "disabled", requests: 0};
  if (!configuration.secret_configured) return {status: "blocked", reason: "secret_missing", requests: 0};
  if (!configuration.configured) return {status: "blocked", reason: "unsafe_configuration", requests: 0};
  const scheduled = controller?.scheduledTime;
  if (controller?.cron !== "*/15 * * * *" || !Number.isSafeInteger(scheduled) || scheduled < 0 ||
      !Number.isFinite(now) || scheduled > now) {
    return {status: "blocked", reason: "invalid_cron_slot", requests: 0};
  }
  // ScheduledController timestamps need not have zero seconds/milliseconds.
  // Canonicalize only the receipt; eligibility/cooldowns still use actual now.
  const slot = Math.floor(scheduled / (15 * MINUTE)) * (15 * MINUTE);
  const wakeSlot = "cloudflare-cron:" + new Date(slot).toISOString();
  const client = githubClient(env.GITHUB_ACTIONS_WAKE_TOKEN, fetchImpl);
  const result = {status: "checked", wake_slot: wakeSlot,
    scheduled_time_ms: scheduled, observed_time_ms: now, workflows: {}};
  // A failed private authorization does not disable the independent NBA clock.
  const [nba, nfl, relay, schedule] = await Promise.all([
    client.runs("nba"), client.runs("nfl"), client.runs("relay"), client.schedule()
  ].map(promise => promise.then(value => ({value}), error => ({error}))));
  async function dispatchIfIdle(target, history, inputs = {}, cooldown) {
    if (history.error) return history.error;
    const reason = blockedByHistory(history.value, now, cooldown, wakeSlot);
    if (reason) return {status: "skipped", reason};
    try {
      await client.dispatch(target, {wake_slot: wakeSlot, ...inputs});
      return {status: "dispatch_accepted"};
    } catch (error) { return error; }
  }
  result.workflows.nba = await dispatchIfIdle("nba", nba);

  const date = new Date(now);
  // Match the existing NFL schedules' Jan/Feb/Sep-Dec season restriction.
  const nflSeason = [0, 1, 8, 9, 10, 11].includes(date.getUTCMonth());
  const checkedSchedule = nflWindow(schedule.value, now);
  result.schedule_read = schedule.error ? {status: "blocked", reason: schedule.error.reason} :
    checkedSchedule.valid ? {status: "verified"} : {status: "blocked", reason: "schedule_validation_failed"};
  const window = nflSeason ? checkedSchedule : {valid: true, pregame: false};
  const gradeSlot = nflSeason && [5, 11, 17, 23].includes(date.getUTCHours()) && date.getUTCMinutes() < 15;
  if (window.pregame) {
    result.workflows.nfl = await dispatchIfIdle("nfl", nfl, {mode: "auto"});
  } else if (window.valid && gradeSlot) {
    result.workflows.nfl = await dispatchIfIdle("nfl", nfl, {mode: "grade"});
  } else {
    result.workflows.nfl = {status: "skipped", reason: window.valid ? "outside_nfl_window" : "schedule_unverified"};
  }
  if (!window.valid) {
    // The existing publisher fetches only free schedule data. Read main on the
    // next tick; never loosen the capture guard or await a Pages deployment.
    try {
      const history = {value: await client.runs("schedule")};
      result.workflows.schedule = await dispatchIfIdle("schedule", history, {}, HOUR);
    } catch (error) { result.workflows.schedule = error; }
  }

  if (nfl.error) result.workflows.relay = nfl.error;
  else if (relay.error) result.workflows.relay = relay.error;
  else if (nfl.value.some(run => ACTIVE.has(run.status))) {
    result.workflows.relay = {status: "skipped", reason: "private_workflow_active"};
  } else {
    const completed = successful(nfl.value)[0];
    const covered = completed && successful(relay.value).some(run =>
      time(run.run_started_at || run.created_at) >= time(completed.updated_at));
    if (!completed || covered) {
      result.workflows.relay = {status: "skipped", reason: completed ? "private_completion_already_relayed" : "no_successful_private_run"};
    } else {
      // A newly dispatched capture must not starve publication of the last
      // completed one. The relay pins an immutable source SHA before reading
      // the manifest/chunks, so both may proceed safely from this state.
      // A successful relay can have started before the next private capture
      // was published. In the final half-hour, don't let that older success
      // block the next independent slot. Keep a short cooldown, failure
      // backoff, exact slot deduplication and the no-active-writer guard.
      const finalHalfHour = window.valid && window.pregame && schedule.value.games.some(game => {
        const remaining = time(game.kickoff_utc) - now;
        return remaining > 0 && remaining <= 30 * MINUTE;
      });
      const recentRelays = relay.value.filter(run => time(run.updated_at) >= now - 12 * MINUTE);
      const onlyEarlierSuccess = recentRelays.length > 0 && recentRelays.every(run =>
        run.status === "completed" && run.conclusion === "success" &&
        time(run.run_started_at || run.created_at) < time(completed.updated_at));
      result.workflows.relay = await dispatchIfIdle("relay", relay, {},
        finalHalfHour && onlyEarlierSuccess ? 4 * MINUTE : undefined);
    }
  }
  result.requests = client.requests();
  if (Object.values(result.workflows).some(value => value.status === "blocked")) result.status = "partial_failure";
  return result;
}
