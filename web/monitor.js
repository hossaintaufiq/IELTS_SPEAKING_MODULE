(() => {
// Monitoring page
const $ = (id) => document.getElementById(id);
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const PHASES = {
  intro: "Introduction", name: "Introduction", part1: "Part 1", part2_intro: "Part 2 intro", part2_prep: "Part 2 prep", part2_speak: "Part 2 talk",
  part2_followup: "Part 2 follow-up", part3: "Part 3", done: "Finished",
};
const REASONS = {
  completed: "finished normally", ended_by_candidate: "candidate ended it", off_topic: "too many off-test questions",
  no_response: "stopped answering", skipped_to_end: "skipped to the end", aborted: "connection dropped", interrupted: "service stopped", error: "service error",
};
const POLL_MS = 3000, LOG_MS = 6000;
let last = null, lastOk = 0;
const page = { live: 1, fail: 1, recent: 1 };
const SIZE = { live: 8, fail: 10, recent: 14 };
// Paged list
function paged(key, items, el) {
  const pages = Math.max(1, Math.ceil(items.length / SIZE[key]));
  page[key] = Math.min(Math.max(1, page[key]), pages);
  const from = (page[key] - 1) * SIZE[key];
  el.innerHTML = items.length > SIZE[key]
    ? `<button data-pg="${key}" data-d="-1" ${page[key] <= 1 ? "disabled" : ""}>Previous</button><span class="pg">Page ${page[key]} of ${pages}</span>` +
      `<button data-pg="${key}" data-d="1" ${page[key] >= pages ? "disabled" : ""}>Next</button>` : "";
  return items.slice(from, from + SIZE[key]);
}

const mmss = (s) => (s == null ? "-" : String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(Math.floor(s % 60)).padStart(2, "0"));
const clock = (epoch) => (epoch ? new Date(epoch * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "-");
const day = (epoch) => (epoch ? new Date(epoch * 1000).toLocaleDateString([], { month: "short", day: "numeric" }) : "");
const sec = (v) => (v == null ? "-" : v.toFixed(2) + " s");
const uptime = (s) => (s >= 86400 ? Math.floor(s / 86400) + "d " + Math.floor((s % 86400) / 3600) + "h" : s >= 3600 ? Math.floor(s / 3600) + "h " + Math.floor((s % 3600) / 60) + "m" : mmss(s));
const tag = (text, kind = "") => `<span class="tag ${kind}">${esc(text)}</span>`;
const who = (r) => esc(r.user || r.device) || `<span class="mono muted">${esc(r.id)}</span>`;
const openLog = (r) => `<button class="openlog" data-id="${esc(r.id)}">Open log</button>`;
// band and the three criteria, as four cells
const scores = (r) => {
  const band = r.band != null ? `<span class="band">${r.band.toFixed(1)}</span>`
    : `<span class="muted" title="${esc(r.no_band)}">${r.no_band ? "no band" : "-"}</span>`;
  return `<td>${band}</td>` + ["fluency_coherence", "lexical_resource", "grammar"]
    .map((k) => `<td class="mono">${esc(r.criteria?.[k] ?? "-")}</td>`).join("");
};

function banner(text, kind = "") {
  const b = $("m-banner");
  b.hidden = !text;
  b.className = "banner " + kind;
  b.textContent = text || "";
}

function pill(text, kind) {
  const p = $("m-status");
  p.textContent = text;
  p.className = "pill " + kind;
}

function render(d) {
  const s = d.server, lat = d.latency;
  // status
  if (s.models_error) { pill("Models failed", "bad"); banner("The models did not load: " + s.models_error + ". New tests are refused until the service is restarted.", ""); }
  else if (!s.ready) { pill("Starting", "warn"); banner("The service is loading its models; new tests are refused until it is ready.", "warn"); }
  else if (s.running >= s.max_tests) { pill("Full", "warn"); banner("", ""); }
  else { pill(s.mock ? "Ready (mock)" : "Ready", "ok"); banner("", ""); }
  $("m-updated").textContent = "updated " + clock(d.now);

  // tiles
  $("t-running").textContent = s.running;
  $("t-cap").textContent = "of " + s.max_tests + " allowed";
  const pct = s.max_tests ? Math.min(100, (s.running / s.max_tests) * 100) : 0;
  const m = $("t-meter");
  m.style.width = pct + "%";
  m.className = pct >= 100 ? "bad" : pct >= 80 ? "warn" : "";
  const p95 = $("t-p95");
  p95.textContent = sec(lat.p95);
  p95.className = "v" + (lat.p95 != null && lat.p95 > lat.slow_over_s ? " bad" : "");
  $("t-slow").textContent = lat.n ? `typical ${sec(lat.p50)}, ${lat.slow} of ${lat.n} slower than ${lat.slow_over_s} s` : "no replies yet";
  const banded = d.recent.filter((r) => r.band != null);
  $("t-band").textContent = banded.length ? (banded.reduce((a, r) => a + r.band, 0) / banded.length).toFixed(1) : "-";
  $("t-bands").textContent = banded.length ? `${banded.length} scored test${banded.length > 1 ? "s" : ""}` : "no scored test yet";
  const c = d.counts, total = c.completed + c.aborted + c.failed + c.unknown;
  $("t-total").textContent = total;
  $("t-counts").textContent = `${c.completed} completed, ${c.aborted} aborted, ${c.failed} failed` + (c.unknown ? `, ${c.unknown} older` : "");
  const cp = d.captions || {};
  $("m-foot").textContent = `Up ${uptime(s.uptime_s)} · API v${s.version}${s.mock ? " (mock mode)" : ""}` +
    (cp.enabled === undefined ? "" : cp.enabled ? ` · live captions on (${cp.skipped} skipped)` : " · live captions off");

  // live tests
  const liveBody = $("live").tBodies[0];
  liveBody.innerHTML = paged("live", d.live, $("pg-live")).map((r) => {
    const probs = [];
    if (r.errors) probs.push(tag(r.errors + " error" + (r.errors > 1 ? "s" : ""), "bad"));
    if (r.llm_error) probs.push(tag("LLM: " + r.llm_error.slice(0, 40), "bad"));
    if (r.slow_replies) probs.push(tag(r.slow_replies + " slow", "warn"));
    if (r.started && r.elapsed_s > 10 && r.mic_chunks === 0) probs.push(tag("no mic audio", "bad"));
    const slow = r.last_reply_s != null && r.last_reply_s > lat.slow_over_s;
    return `<tr class="${probs.length ? "bad" : ""}"><td class="mono">${esc(r.id)}</td><td>${who(r)}</td>` +
      `<td>${esc(PHASES[r.phase] || r.phase)}${r.started ? "" : " " + tag("not started")}</td><td class="mono">${mmss(r.elapsed_s)}</td>` +
      `<td class="mono">${r.mic_rms.toFixed(3)}</td><td class="mono">${slow ? tag(sec(r.last_reply_s), "warn") : sec(r.last_reply_s)}</td>` +
      `<td>${probs.join("") || tag("none", "ok")}</td></tr>`;
  }).join("");
  $("live-empty").hidden = d.live.length > 0;
  $("live-count").textContent = d.live.length + " connected";

  // failures
  const items = [
    ...d.failures.map((f) => ({ at: f.at, level: f.level, kind: f.level === "ERROR" || f.level === "CRITICAL" ? "bad" : "warn", msg: f.message, src: f.source })),
    ...d.recent.filter((r) => r.failed).map((r) => ({
      at: r.ended_at || r.started_at || 0, level: "TEST", kind: r.status === "completed" ? "warn" : "bad",
      msg: `test ${r.id}${r.user ? " (" + r.user + ")" : ""}: ${r.problems.join(", ")}`, src: "recent tests" })),
  ].sort((a, b) => b.at - a.at);
  $("failures").innerHTML = paged("fail", items, $("pg-fail")).map((f) =>
    `<div class="f"><span class="t">${clock(f.at)}</span>${tag(f.level, f.kind)}<span class="msg">${esc(f.msg)}</span><span class="src">${esc(f.src)}</span></div>`).join("");
  $("fail-empty").hidden = items.length > 0;
  const nf = $("nav-fail");
  nf.hidden = !items.length;
  nf.textContent = items.length;
  $("fail-count").textContent = items.length ? items.length + " item" + (items.length > 1 ? "s" : "") : "";

  // latest results
  $("latest").tBodies[0].innerHTML = d.recent.slice(0, 6).map((r) =>
    `<tr><td class="mono">${esc(day(r.ended_at))} ${esc(clock(r.ended_at))}</td><td>${who(r)}</td>${scores(r)}<td>${openLog(r)}</td></tr>`).join("");
  $("latest-empty").hidden = d.recent.length > 0;

  // all results
  const only = $("only-problems").checked;
  const rows = d.recent.filter((r) => !only || r.failed);
  $("recent").tBodies[0].innerHTML = paged("recent", rows, $("pg-recent")).map((r) => {
    const p95v = r.latency.p95, slow = p95v != null && p95v > r.latency.slow_over_s;
    return `<tr class="${r.failed ? "bad" : ""}"><td class="mono">${esc(day(r.started_at))} ${esc(clock(r.started_at))}</td>` +
      `<td>${who(r)}</td>${scores(r)}<td>${esc(REASONS[r.end_reason] || r.end_reason || "-")}</td><td class="mono">${mmss(r.duration_s)}</td>` +
      `<td class="mono">${slow ? tag(sec(p95v), "warn") : sec(p95v)}</td><td>${r.problems.map((p) => tag(p, "bad")).join("") || "-"}</td><td>${openLog(r)}</td></tr>`;
  }).join("");
  $("recent-empty").hidden = rows.length > 0;
  // reply delay chart
  const pts = d.recent.filter((r) => r.latency.p95 != null).slice(0, 40).reverse();
  const top = Math.max(1, ...pts.map((r) => r.latency.p95));
  $("chart").innerHTML = pts.map((r) => `<div class="bar1${r.latency.p95 > r.latency.slow_over_s ? " slow" : ""}" style="height:${Math.max(4, (r.latency.p95 / top) * 100)}%" title="${esc(r.id)}: ${r.latency.p95.toFixed(2)} s"></div>`).join("");
  $("chart-empty").hidden = pts.length > 0;
  $("recent-empty").textContent = only && d.recent.length ? "No test with problems in the recent list." : "No saved test yet.";
}

async function poll() {
  try {
    const res = await fetch("/api/monitor", { cache: "no-store" });
    if (!res.ok) {
      pill(res.status === 503 ? "Closed" : "No access", "bad");
      banner((await res.text()) || "HTTP " + res.status, "");
      return;
    }
    last = await res.json();
    lastOk = Date.now();
    render(last);
  } catch (e) {
    pill("Unreachable", "bad");
    banner("Cannot reach the service" + (lastOk ? " (last data " + clock(lastOk / 1000) + "). Showing the last numbers received." : "."), "");
  }
}

// Navigation
const VIEWS = ["overview", "results", "failures", "runlog", "serverlog"];
function showView() {
  const h = (location.hash || "#overview").slice(1);
  const v = VIEWS.includes(h) ? h : "overview";
  document.querySelectorAll("[data-view]").forEach((el) => { el.hidden = !(el.dataset.view === "all" || el.dataset.view.split(" ").includes(v)); });
  document.body.dataset.v = v;
  document.querySelectorAll("#topnav a").forEach((a) => a.classList.toggle("on", a.dataset.tab === v));
}
window.addEventListener("hashchange", showView);
showView();

document.addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-pg]");
  if (b && last) { page[b.dataset.pg] += Number(b.dataset.d); render(last); }
});

// Open a saved run
document.addEventListener("click", async (ev) => {
  const b = ev.target.closest(".openlog");
  if (!b) return;
  const list = await (await fetch("/api/runs")).json();
  const hit = list.find((r) => r.name.endsWith("_" + b.dataset.id));
  if (!hit) { b.textContent = "no log saved"; b.disabled = true; return; }
  location.hash = "#runlog";
  window.openRun(hit.name);
});

$("only-problems").addEventListener("change", () => last && render(last));
poll();
setInterval(poll, POLL_MS);
})();
