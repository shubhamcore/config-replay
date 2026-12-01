/* Config Replay — frontend.
   Server is the source of truth: this file only renders API responses and
   posts fixture IDs / supported change IDs back. No test data is trusted. */

const $ = (sel) => document.querySelector(sel);
const state = {
  view: null,          // current session view
  diagMode: "auto",    // which diagnosis tab is showing: 'ai' | 'heuristic'
  logTab: "failing",
  highlightedRefs: [], // log refs to highlight from clicked evidence
  busy: false,
  selectedRun: null,
  liveRuns: new Set(),
};

/* ---------------------------------------------------------------- utils */
function esc(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function el(html) { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; }
function ms(value) { return value == null ? "—" : `${value} ms`; }

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = null;
  try { data = await response.json(); } catch { /* non-JSON */ }
  if (!response.ok) {
    throw new Error((data && data.error) || `Request failed (${response.status})`);
  }
  return data;
}

function banner(text, kind = "warn") {
  const box = $("#banner");
  if (!text) { box.classList.add("hidden"); box.textContent = ""; return; }
  box.textContent = text;
  box.className = `banner ${kind}`;
}

/* --------------------------------------------------------------- health */
async function refreshHealth() {
  try {
    const health = await api("/api/health");
    renderPills(health);
    $("#footer-status").textContent = health.data_dir ? `data dir: ${health.data_dir}` : "";
    return health;
  } catch (error) {
    $("#runner-pill").className = "pill pill-bad";
    $("#runner-pill").textContent = "server unreachable";
    return null;
  }
}

function renderPills(health) {
  const runner = health.runner || {};
  const ai = health.ai || {};
  const runnerPill = $("#runner-pill");
  runnerPill.className = `pill ${runner.available ? "pill-ok" : "pill-bad"}`;
  runnerPill.textContent = runner.available ? "Docker runner ready" : "Docker unavailable — reruns off";
  runnerPill.title = runner.reason || "";
  const aiPill = $("#ai-pill");
  if (ai.configured && ai.available) {
    aiPill.className = "pill pill-ai-on";
    aiPill.textContent = `AI: ${ai.model}`;
    aiPill.title = ai.reason || "";
  } else {
    aiPill.className = "pill pill-warn";
    aiPill.textContent = "AI diagnosis off";
    aiPill.title = ai.reason && ai.reason.unconfigured ? ai.reason.unconfigured : (ai.reason || "Not configured");
  }
}

/* -------------------------------------------------------------- landing */
async function loadCases() {
  try {
    const data = await api("/api/cases");
    const list = $("#case-list");
    list.innerHTML = "";
    $("#case-count").textContent = `${data.cases.length} cases`;
    for (const item of data.cases) {
      const node = el(`
        <div class="case-item ${item.is_hero ? "hero" : ""}" role="button" tabindex="0">
          <div class="case-item-main">
            <div class="case-item-title">
              ${item.is_hero ? '<span class="tag tag-hero">Demo</span>' : ""}
              <span>${esc(item.title)}</span>
            </div>
            <div class="case-item-sub">${esc(item.family)} · ${esc(item.test)} · ${item.change_count} supported change(s)${item.runnable ? "" : " · diagnosis only"}</div>
          </div>
          <button class="btn btn-ghost" tabindex="-1">Open</button>
        </div>`);
      node.addEventListener("click", () => openCase(item.id));
      node.addEventListener("keydown", (event) => { if (event.key === "Enter") openCase(item.id); });
      list.appendChild(node);
    }
  } catch (error) {
    $("#case-list").innerHTML = `<div class="skeleton">Could not load cases: ${esc(error.message)}</div>`;
  }
}

function showSection(id) {
  for (const section of ["#landing", "#workspace", "#import"]) {
    $(section).classList.toggle("hidden", section !== id);
  }
  window.scrollTo({ top: 0 });
}

/* ------------------------------------------------------------- open case */
async function openCase(caseId) {
  if (state.busy) return;
  showSection("#workspace");
  $("#case-title").textContent = "Loading…";
  banner(null);
  try {
    let view = await api(`/api/cases/${encodeURIComponent(caseId)}`);
    if (!view.captured) {
      banner("Capturing baseline and failing environments with real Docker runs — first capture takes a few seconds…", "warn");
      const capture = await api(`/api/cases/${encodeURIComponent(caseId)}/capture`,
                                { method: "POST", body: "{}" });
      view = capture.view;
      banner(null);
    }
    state.view = view;
    state.selectedRun = null;
    state.highlightedRefs = [];
    state.logTab = "failing";
    state.diagMode = "auto";
    renderWorkspace();
  } catch (error) {
    banner(`Could not open case: ${error.message}`, "error");
    $("#case-title").textContent = "Case error";
  }
}

/* ------------------------------------------------------------- rendering */
function renderWorkspace() {
  const view = state.view;
  if (!view) return;
  const c = view.case;
  $("#case-title").textContent = c.title;
  $("#case-summary").textContent = c.summary;
  $("#case-family").textContent = c.family;
  $("#case-id").textContent = c.id;
  renderTestStrip();
  renderDiff();
  renderDiagnosis();
  renderRuns();
  renderLogs();
  renderPills({ runner: view.runner, ai: view.ai });
}

function outcomeFor(run) {
  if (!run) return { key: "pending", text: "not captured" };
  const r = run.result || {};
  if (r.status === "imported") return { key: r.test_outcome === "pass" ? "pass" : "fail", text: r.test_outcome.toUpperCase(), imported: true };
  if (r.status !== "completed") return { key: "unavailable", text: "UNAVAILABLE" };
  return r.test_outcome === "pass" ? { key: "pass", text: "PASS" } : { key: "fail", text: "FAIL" };
}

function renderTestStrip() {
  const view = state.view;
  const baseline = view.runs.baseline;
  const failing = view.runs.failing;
  const latest = selectedVerification(view);
  const strip = $("#test-strip");
  strip.innerHTML = "";

  const testCard = el(`
    <div class="strip-card">
      <div class="label">Test case</div>
      <div class="testname">${esc(view.case.test.name)}</div>
      <div class="meta">${esc(view.case.test.file || "")}</div>
    </div>`);
  strip.appendChild(testCard);

  const makeCard = (title, run, extraClass = "") => {
    const out = outcomeFor(run);
    const card = el(`
      <div class="strip-card ${out.key} ${extraClass}">
        <div class="label">${esc(title)}</div>
        <div class="value">${out.imported ? '<span class="source-tag heur">imported</span>' : ""}${out.text}</div>
        <div class="meta">${run && run.result.duration_ms != null ? ms(run.result.duration_ms) : "no run"}${run && run.result.exit_code != null ? ` · exit ${run.result.exit_code}` : ""}</div>
      </div>`);
    return card;
  };

  strip.appendChild(makeCard("Baseline (known-good)", baseline));
  strip.appendChild(makeCard("Failing env", failing));
  strip.appendChild(makeCard(
    latest ? `Verification · ${latest.change_label || "change"}` : "Verification",
    latest,
    latest ? "verification" : "pending"
  ));
}

function renderDiff() {
  const wrap = $("#diff-table-wrap");
  const diff = state.view.diff;
  if (!diff || !diff.available) {
    wrap.innerHTML = `<div class="skeleton">${esc((diff && diff.reason) || "No diff available.")}</div>`;
    $("#diff-summary").textContent = "";
    return;
  }
  if (!diff.diffs.length) {
    wrap.innerHTML = `<div class="skeleton">The two snapshots are identical — no environment differences to explain.</div>`;
    $("#diff-summary").textContent = diff.summary.text;
    return;
  }
  const highlight = currentHighlightedDiffs();
  $("#diff-summary").textContent = diff.summary.text;

  const rows = diff.diffs.map((d) => {
    const val = (v, kind) => v == null
      ? `<span class="diff-val unknown">${esc(d[`${kind}_display`])}</span>`
      : `<span class="diff-val ${kind}">${esc(v)}</span>`;
    return `
      <tr data-diff-id="${esc(d.id)}" class="${highlight.has(d.id) ? "hl" : ""}">
        <td><span class="diff-id" data-diff-id="${esc(d.id)}" title="Click to highlight evidence">${esc(d.id)}</span></td>
        <td class="diff-key"><span class="sec">${esc(d.section)}.</span>${esc(d.key)}</td>
        <td><span class="kind ${esc(d.change)}">${esc(d.change)}</span></td>
        <td>${val(d.before, "before")}</td>
        <td>${val(d.after, "after")}</td>
        <td>${esc(sectionLabel(d.section))}</td>
      </tr>`;
  }).join("");

  wrap.innerHTML = `
    <table class="diff">
      <thead><tr><th>ID</th><th>Field</th><th>Change</th><th>${esc(diff.before_label || "Baseline")}</th><th>${esc(diff.after_label || "Failing")}</th><th>Section</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  wrap.querySelectorAll(".diff-id").forEach((node) => {
    node.addEventListener("click", () => flashDiff(node.dataset.diffId));
  });
}

function sectionLabel(section) {
  return ({ python: "Python", platform: "Platform", packages: "Packages", locale: "Locale", timezone: "Timezone", settings: "App settings" })[section] || section;
}

function currentHighlightedDiffs() {
  const ids = new Set();
  const record = state.view && state.view.diagnosis;
  if (record) {
    const source = state.diagMode === "heuristic" ? record.heuristic : record.ai;
    const hyp = source && source.hypotheses && source.hypotheses[0];
    if (hyp) (hyp.evidence_diff_ids || []).forEach((id) => ids.add(id));
  }
  if (state.flashDiffId) ids.add(state.flashDiffId);
  return ids;
}

function flashDiff(id) {
  state.flashDiffId = id;
  const row = document.querySelector(`tr[data-diff-id="${id}"]`);
  if (row) {
    row.classList.add("hl");
    row.scrollIntoView({ block: "center", behavior: "smooth" });
    setTimeout(() => { state.flashDiffId = null; }, 1600);
  }
}

function renderDiagnosis() {
  const record = (state.view && state.view.diagnosis) || null;
  const tabs = $("#diag-tabs");
  const container = $("#hypotheses");
  const status = $("#ai-status");
  const aiStatus = (state.view && state.view.ai) || {};

  if (record && state.diagMode === "auto") {
    state.diagMode = ((record.ai && record.ai.status === "ok") || (record.ai && record.ai.status === "insufficient")) ? "ai" : "heuristic";
  }
  tabs.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === state.diagMode);
  });

  // AI status line (separate from any hypothesis)
  if (!aiStatus.configured) {
    status.className = "ai-status warn";
    const why = (aiStatus.reason && aiStatus.reason.unconfigured) || "No provider configured.";
    status.innerHTML = `<strong>AI diagnosis off.</strong> ${esc(why.replace(/^AI diagnosis unavailable — /, ""))} The plain diff and test-run views stay fully usable; the non-AI baseline ranks differences by log matches.`;
  } else if (record && record.ai && record.ai.status === "unavailable") {
    status.className = "ai-status warn";
    status.innerHTML = `<strong>AI diagnosis unavailable.</strong> ${esc(record.ai.reason || "")} Falling back to the transparent non-AI ranking.`;
  } else if (aiStatus.configured) {
    status.className = "ai-status ok";
    status.textContent = `AI configured: ${aiStatus.model}. ${aiStatus.reason || ""}`;
  }

  if (!record) {
    container.innerHTML = `<div class="skeleton">Run a diagnosis to rank the differences. Nothing is sent anywhere unless an AI provider is configured.</div>`;
    updateDiagnoseButton();
    return;
  }

  const source = state.diagMode === "heuristic" ? record.heuristic : record.ai;
  const sourceName = state.diagMode === "heuristic" ? "Non-AI baseline" : "AI";
  if (!source) {
    container.innerHTML = `<div class="skeleton">No diagnosis recorded for this mode.</div>`;
    updateDiagnoseButton();
    return;
  }

  if (source.status === "unavailable") {
    container.innerHTML = `<div class="insufficient"><strong>AI diagnosis unavailable</strong>${esc(source.reason || "")} Use the Non-AI baseline tab; the diff and runs are unaffected.</div>`;
    updateDiagnoseButton();
    return;
  }

  if (source.insufficient_evidence || source.status === "insufficient") {
    container.innerHTML = `<div class="insufficient"><strong>Insufficient evidence</strong>${esc(source.reason || "The available differences and log lines do not support a specific cause.")}</div>
      ${renderScores(record)}`;
    updateDiagnoseButton();
    return;
  }

  if (!source.hypotheses || !source.hypotheses.length) {
    container.innerHTML = `<div class="skeleton">${esc(source.reason || "No hypotheses returned.")}</div>`;
    updateDiagnoseButton();
    return;
  }

  container.innerHTML = source.hypotheses.map((hyp, index) => {
    const diffs = (hyp.evidence_diff_ids || []).map((id) => `<span class="chip" data-diff-id="${esc(id)}">${esc(id)}</span>`).join("");
    const refs = (hyp.evidence_log_refs || []).map((ref) => `<span class="chip log" data-log-ref="${esc(ref)}">${esc(ref)}</span>`).join("");
    const none = `<span class="chip none">no log evidence</span>`;
    const change = hyp.proposed_change_id ? changeById(hyp.proposed_change_id) : null;
    const proposal = change
      ? `<div class="hyp-actions"><span class="change-proposal">Proposed change:</span><button class="btn btn-primary" data-verify-change="${esc(change.id)}">Run this change</button><span class="change-proposal mono">${esc(change.effect_preview ? change.effect_preview.text : change.label)}</span></div>`
      : `<div class="hyp-actions"><span class="change-proposal">No supported change proposed for this hypothesis.</span></div>`;
    return `
      <div class="hyp ${index === 0 ? "top" : ""}">
        <div class="hyp-head">
          <span class="rank">${index + 1}</span>
          <span class="hyp-cause">${esc(hyp.cause)}</span>
          <span class="source-tag ${state.diagMode === "heuristic" ? "heur" : "ai"}">${sourceName}</span>
        </div>
        <div class="hyp-expl">${esc(hyp.explanation)}</div>
        <div class="hyp-evidence">
          <span class="ev-label">Evidence</span>${diffs || '<span class="chip none">none</span>'}
          ${refs || none}
        </div>
        ${proposal}
      </div>`;
  }).join("") + renderScores(record);

  container.querySelectorAll("[data-diff-id]").forEach((node) => node.addEventListener("click", () => flashDiff(node.dataset.diffId)));
  container.querySelectorAll("[data-log-ref]").forEach((node) => node.addEventListener("click", () => jumpToLog(node.dataset.logRef)));
  container.querySelectorAll("[data-verify-change]").forEach((node) => node.addEventListener("click", () => verifyChange(node.dataset.verifyChange)));
  updateDiagnoseButton();
}

function renderScores(record) {
  if (!record.heuristic || !record.heuristic.scores) return "";
  const rows = record.heuristic.scores
    .filter((s) => s.score > 0)
    .slice(0, 5)
    .map((s) => `<span class="muted mono small">${esc(s.diff_id)}:${s.score}</span>`)
    .join(" &nbsp; ");
  if (!rows) return "";
  return `<div class="small muted" style="margin-top:6px">Non-AI log-match scores — ${rows}</div>`;
}

function changeById(id) {
  return ((state.view && state.view.supported_change_view) || []).find((c) => c.id === id) || null;
}

function updateDiagnoseButton() {
  const button = $("#btn-diagnose");
  const configured = (state.view && state.view.ai && state.view.ai.configured);
  button.innerHTML = state.busy ? '<span class="spin"></span>Working…' : (configured ? "Diagnose with AI" : "Run non-AI diagnosis");
  button.disabled = state.busy || !(state.view && state.view.captured);
  $("#diagnose-hint").textContent = configured ? "" : "No AI provider configured — runs the transparent baseline ranker.";
}

/* ----------------------------------------------------------------- runs */
function selectedVerification(view) {
  return (view.verifications || []).find((run) => run.run_id === state.selectedRun)
    || (view.verifications || [])[0];
}

function renderRuns() {
  const view = state.view;
  const columns = $("#run-columns");
  const runs = [view.runs.baseline, view.runs.failing].filter(Boolean);
  const latest = selectedVerification(view);
  if (latest) runs.push(latest);
  columns.className = `run-columns ${runs.length >= 3 ? "three" : ""}`;
  columns.innerHTML = runs.map((run, index) => {
    const out = outcomeFor(run);
    const cls = out.key === "pass" ? "pass" : out.key === "fail" ? "fail" : "unavailable";
    const title = index === 0 ? "Baseline" : index === 1 ? "Failing env" : "Verification";
    const snap = run.snapshot || {};
    const env = run.environment || {};
    const image = (snap.platform && snap.platform.image) || env.base_image || "—";
    const pyver = (snap.python && snap.python.version) || "—";
    const pkg = (snap.packages || {})[view.case.id === "hero_httpx_proxies" ? "httpx" : ""] || "";
    return `
      <div class="run-card ${cls}">
        <div class="run-card-head">
          <span class="run-card-title">${esc(title)}</span>
          <span class="run-badge ${out.key}">${out.text}</span>
        </div>
        <div class="run-meta">
          <span><b>exit</b> ${run.result.exit_code ?? "—"} · <b>duration</b> ${ms(run.result.duration_ms)}</span>
          <span><b>image</b> ${esc(image)}</span>
          <span><b>python</b> ${esc(pyver)}${pkg ? ` · <b>httpx</b> ${esc(pkg)}` : ""}</span>
          <span><b>revision</b> ${esc(run.app_revision || "—")}</span>
          <span><b>run</b> ${esc(run.run_id)}</span>
          <span>${state.liveRuns.has(run.run_id) ? "Run in this browser session" : out.imported ? "Imported evidence" : "Recorded run"} · ${esc(run.created_at)}</span>
        </div>
        ${run.change_label ? `<div class="run-change">Applied: ${esc(run.change_label)}</div>` : ""}
        ${run.verdict ? `<div class="run-change" style="color:${run.verdict_key === "verified" ? "var(--pass)" : run.verdict_key === "still_fails" ? "var(--fail)" : "var(--warn)"}">${esc(run.verdict)}</div>` : ""}
      </div>`;
  }).join("");

  const diff = $("#verification-diff");
  diff.innerHTML = latest && latest.verification_diff
    ? `<div class="verif-diff"><h3>Failing environment → selected rerun</h3>
        <div class="table-scroll">${diffTable(latest.verification_diff)}</div></div>`
    : "";
  renderVerificationHistory(latest);
  renderVerifyControls();
}

function renderVerificationHistory(selected) {
  const view = state.view;
  const container = $("#run-history");
  const runs = [...new Map(
    [...(view.verifications || [])].reverse().map((run) => [run.change_id, run])
  ).values()].reverse();
  container.innerHTML = runs.length ? `<h3>Latest result for each tested change</h3>
    <div class="history-grid">${runs.map((run) => {
      const result = outcomeFor(run);
      return `<button class="history-run" data-run="${esc(run.run_id)}"
        aria-pressed="${selected?.run_id === run.run_id}">
        <strong>${esc(run.change_label)}</strong>
        <span class="run-badge ${result.key}">${result.text}</span>
        <span class="muted small">${state.liveRuns.has(run.run_id) ? "This session" : "Recorded"} ·
          ${esc(run.verdict)} · exit ${esc(run.result.exit_code ?? "—")}</span>
      </button>`;
    }).join("")}</div>` : "";
  container.querySelectorAll("[data-run]").forEach((button) => button.addEventListener("click", () => {
    state.selectedRun = button.dataset.run;
    state.logTab = "verification";
    renderTestStrip();
    renderRuns();
    renderLogs();
    container.querySelector(`[data-run="${CSS.escape(state.selectedRun)}"]`)?.focus();
  }));
}

function diffTable(diff) {
  if (!diff || !diff.diffs || !diff.diffs.length) {
    return `<div class="skeleton">No snapshot changes between these two runs.</div>`;
  }
  const rows = diff.diffs.map((d) => `
    <tr>
      <td><span class="diff-id">${esc(d.id)}</span></td>
      <td class="diff-key"><span class="sec">${esc(d.section)}.</span>${esc(d.key)}</td>
      <td><span class="kind ${esc(d.change)}">${esc(d.change)}</span></td>
      <td><span class="diff-val ${d.before == null ? "unknown" : "before"}">${esc(d.before ?? d.before_display)}</span></td>
      <td><span class="diff-val ${d.after == null ? "unknown" : "after"}">${esc(d.after ?? d.after_display)}</span></td>
    </tr>`).join("");
  return `<table class="diff"><thead><tr><th>ID</th><th>Field</th><th>Change</th><th>${esc(diff.before_label || "Failing env")}</th><th>${esc(diff.after_label || "Verification")}</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="small muted" style="margin-top:8px">${esc(diff.summary.text)}</p>`;
}

function renderVerifyControls() {
  const view = state.view;
  const box = $("#verify-controls");
  $("#btn-recapture").disabled = state.busy || !view.verifiable || !view.runner.available;
  if (!view.verifiable) {
    box.innerHTML = `<div class="verify-note">⚠ Rerun unavailable: ${view.imported ? "this comparison was imported and nothing imported is ever executed." : "this case has no runnable fixture. Diagnosis and evidence review still work."}</div>`;
    return;
  }
  const changes = view.supported_change_view || [];
  const canRun = view.runner.available;
  if (!changes.length) { box.innerHTML = ""; return; }

  const topHyp = latestTopHypothesis();
  const recommended = topHyp && topHyp.proposed_change_id ? topHyp.proposed_change_id : null;

  box.innerHTML = `
    <div class="verify-title">Verify a supported change — applied to a copy of the failing env, same test, same app revision</div>
    ${canRun ? "" : '<p class="verify-note">Docker is unavailable. Select a recorded result above to inspect the evidence.</p>'}
    <div class="change-options">
      ${changes.map((change) => `
        <div class="change-option ${change.id === recommended ? "recommended" : ""}">
          <div class="change-main">
            <div>
              <div class="change-label">${esc(change.label)}</div>
              <div class="change-effect">${esc(change.effect_preview ? change.effect_preview.text : "")}</div>
            </div>
          </div>
          <div class="change-actions">
            ${change.id === recommended ? '<span class="reco-tag">Top hypothesis</span>' : ""}
            <button class="btn ${change.id === recommended ? "btn-primary" : ""}" data-verify-change="${esc(change.id)}" ${state.busy || !canRun ? "disabled" : ""}>Run &amp; verify</button>
          </div>
        </div>`).join("")}
    </div>
    <div class="verify-note">The rerun decides the result — a change that doesn't fix the test is reported as “Test still fails”.</div>`;

  box.querySelectorAll("[data-verify-change]").forEach((node) =>
    node.addEventListener("click", () => verifyChange(node.dataset.verifyChange)));
}

function latestTopHypothesis() {
  const record = state.view && state.view.diagnosis;
  if (!record) return null;
  const source = state.diagMode === "heuristic" ? record.heuristic : record.ai;
  if (!source || !source.hypotheses || !source.hypotheses[0]) return null;
  return source.hypotheses[0];
}

/* ----------------------------------------------------------------- logs */
function renderLogs() {
  const view = state.view;
  const tabs = $("#log-tabs");
  const runs = [
    ["baseline", "Baseline log", view.runs.baseline],
    ["failing", "Failing log", view.runs.failing],
    ...(selectedVerification(view) ? [["verification", "Selected rerun log", selectedVerification(view)]] : []),
  ].filter(([, , run]) => run);
  tabs.innerHTML = runs.map(([key, label]) =>
    `<button class="log-tab ${state.logTab === key ? "active" : ""}" data-log-tab="${key}">${esc(label)}</button>`).join("");
  tabs.querySelectorAll("[data-log-tab]").forEach((node) =>
    node.addEventListener("click", () => { state.logTab = node.dataset.logTab; renderLogs(); }));

  const current = runs.find(([key]) => key === state.logTab) || runs[1] || runs[0];
  state.logRun = current ? current[2] : null;
  renderLogBody();
}

function renderLogBody() {
  const run = state.logRun;
  const target = $("#log-view");
  if (!run || !run.log) { target.innerHTML = `<div class="skeleton">No log.</div>`; return; }
  const highlight = new Set(state.highlightedRefs);
  const errorRefs = new Set((run.log.error_line_refs || []));
  const summary = run.log.summary_line;
  target.innerHTML = (run.log.lines || []).map((line) => {
    const classes = ["log-line"];
    if (highlight.has(line.ref)) classes.push("hl");
    if (errorRefs.has(line.ref)) classes.push("err");
    if (summary && line.text === summary) classes.push("summary");
    return `<div class="${classes.join(" ")}" data-ref="${esc(line.ref)}"><span class="ln">${esc(line.ref)}</span><span class="tx">${esc(line.text) || " "}</span></div>`;
  }).join("") || `<div class="skeleton">Empty log.</div>`;
}

function jumpToLog(ref) {
  state.highlightedRefs = [ref];
  const firstFailingTab = $("#log-tabs .log-tab");
  if (state.logTab !== "failing" && firstFailingTab) state.logTab = "failing";
  renderLogs();
  const target = document.querySelector(`#log-view [data-ref="${ref}"]`);
  const details = $("#logs-details");
  if (details) details.open = true;
  if (target) {
    target.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

/* -------------------------------------------------------------- actions */
async function runDiagnosis(mode) {
  if (state.busy) return;
  state.busy = true;
  updateDiagnoseButton();
  $("#hypotheses").innerHTML = `<div class="skeleton"><span class="spin"></span>Ranking differences against the failure log…</div>`;
  try {
    const requestMode = mode || ((state.view && state.view.ai && state.view.ai.configured) ? "auto" : "heuristic");
    const data = await api(`/api/cases/${encodeURIComponent(state.view.case.id)}/diagnose`, {
      method: "POST", body: JSON.stringify({ mode: requestMode }),
    });
    state.view.diagnosis = data.diagnosis;
    state.diagMode = "auto";
    state.highlightedRefs = [];
    renderDiagnosis();
    renderDiff();
    renderVerifyControls();
  } catch (error) {
    banner(`Diagnosis failed: ${error.message}`, "error");
    $("#hypotheses").innerHTML = `<div class="skeleton">Diagnosis failed: ${esc(error.message)}</div>`;
  } finally {
    state.busy = false;
    updateDiagnoseButton();
    renderVerifyControls();
  }
}

async function verifyChange(changeId) {
  if (state.busy) return;
  state.busy = true;
  banner("Applying the selected change to a copy of the failing environment and rerunning the same test in Docker…", "warn");
  document.querySelectorAll("[data-verify-change]").forEach((node) => { node.disabled = true; });
  try {
    const data = await api(`/api/cases/${encodeURIComponent(state.view.case.id)}/verify`, {
      method: "POST", body: JSON.stringify({ change_id: changeId }),
    });
    state.view = data.view;
    state.selectedRun = data.run.run_id;
    state.liveRuns.add(data.run.run_id);
    state.logTab = "verification";
    renderWorkspace();
    const verdict = data.view.verifications[0] && data.view.verifications[0].verdict;
    banner(verdict ? `Measured result: ${verdict}` : "Verification finished.", verdict === "Verified for this test" ? "ok" : verdict === "Rerun unavailable" ? "warn" : "error");
  } catch (error) {
    banner(`Verification failed: ${error.message}`, "error");
  } finally {
    state.busy = false;
    renderVerifyControls();
    updateDiagnoseButton();
  }
}

async function recapture() {
  if (state.busy) return;
  state.busy = true;
  banner("Re-capturing baseline and failing environments with real Docker runs…", "warn");
  try {
    const data = await api(`/api/cases/${encodeURIComponent(state.view.case.id)}/capture`, {
      method: "POST", body: JSON.stringify({ force: true }),
    });
    state.view = data.view;
    state.selectedRun = null;
    for (const run of Object.values(data.view.runs)) state.liveRuns.add(run.run_id);
    banner(null);
    renderWorkspace();
  } catch (error) {
    banner(`Re-capture failed: ${error.message}`, "error");
  } finally {
    state.busy = false;
    renderVerifyControls();
  }
}

/* --------------------------------------------------------------- import */
const SAMPLE_IMPORT = {
  baseline: {
    schema_version: 1, captured_at: "2026-11-20T09:00:00Z", source: "manual",
    python: { version: "3.11.9", implementation: "CPython", executable: "/usr/bin/python3" },
    platform: { image: "python:3.11-slim", os: "Linux 6.1", arch: "x86_64" },
    packages: { "httpx": "0.27.2", "pytest": "7.4.4" },
    locale: { LC_ALL: "C.UTF-8", LANG: "C.UTF-8", preferred_encoding: "UTF-8", setlocale: "C.UTF-8" },
    timezone: { TZ: "UTC", resolved: "UTC" },
    settings: { APP_API_BASE: "https://api.example.test" },
  },
  failing: {
    schema_version: 1, captured_at: "2026-11-21T17:30:00Z", source: "manual",
    python: { version: "3.11.9", implementation: "CPython", executable: "/usr/bin/python3" },
    platform: { image: "python:3.11-slim", os: "Linux 6.1", arch: "x86_64" },
    packages: { "httpx": "0.28.1", "pytest": "7.4.4" },
    locale: { LC_ALL: "C.UTF-8", LANG: "C.UTF-8", preferred_encoding: "UTF-8", setlocale: "C.UTF-8" },
    timezone: { TZ: "Asia/Kolkata", resolved: "IST" },
    settings: { APP_API_BASE: "https://api.example.test" },
  },
  log: `============================= test session starts ==============================\nplatform linux -- Python 3.11.9, pytest-7.4.4, pluggy-1.7.0\nreport-client deps: httpx 0.28.1\nrootdir: /srv/app\ncollected 1 item\n\ntests/test_httpx_client.py F                                             [100%]\n\n=================================== FAILURES ===================================\n___________________ test_report_client_accepts_proxy_config ____________________\n\n    def test_report_client_accepts_proxy_config():\n>       client = make_client("http://proxy.internal:8080")\n\ntests/test_httpx_client.py:5:\n_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _\n\n    def make_client(proxy_url: str) -> httpx.Client:\n>       return httpx.Client(proxies=proxy_url, timeout=DEFAULT_TIMEOUT)\nE       TypeError: Client.__init__() got an unexpected keyword argument 'proxies'\n\nreport/client.py:9: TypeError\n=========================== short test summary info ============================\nFAILED tests/test_httpx_client.py::test_report_client_accepts_proxy_config - ...\n============================== 1 failed in 0.09s ===============================`,
};

async function submitImport() {
  const errorBox = $("#import-error");
  errorBox.textContent = "";
  let baseline, failing;
  try { baseline = JSON.parse($("#imp-baseline").value); } catch { errorBox.textContent = "Baseline snapshot is not valid JSON."; return; }
  try { failing = JSON.parse($("#imp-failing").value); } catch { errorBox.textContent = "Failing snapshot is not valid JSON."; return; }
  try {
    const data = await api("/api/import", {
      method: "POST",
      body: JSON.stringify({ title: "Imported comparison", baseline, failing, log: $("#imp-log").value }),
    });
    showSection("#workspace");
    state.view = data.view;
    state.diagMode = "auto";
    state.logTab = "failing";
    banner("Imported evidence is analysed but never executed — reruns are unavailable for imported cases.", "warn");
    renderWorkspace();
  } catch (error) {
    errorBox.textContent = error.message;
  }
}

/* ----------------------------------------------------------------- wire */
function wire() {
  const loadDemo = async () => {
    await openCase("hero_httpx_proxies");
  };
  $("#btn-load-demo").addEventListener("click", loadDemo);
  $("#btn-load-demo-2").addEventListener("click", loadDemo);
  $("#btn-back").addEventListener("click", () => { showSection("#landing"); banner(null); loadCases(); });
  $("#btn-import-back").addEventListener("click", () => { showSection("#landing"); banner(null); });
  $("#btn-open-import").addEventListener("click", () => { showSection("#import"); banner(null); });
  $("#btn-import-fill").addEventListener("click", () => {
    $("#imp-baseline").value = JSON.stringify(SAMPLE_IMPORT.baseline, null, 2);
    $("#imp-failing").value = JSON.stringify(SAMPLE_IMPORT.failing, null, 2);
    $("#imp-log").value = SAMPLE_IMPORT.log;
  });
  $("#btn-import-run").addEventListener("click", submitImport);
  $("#btn-recapture").addEventListener("click", recapture);
  $("#btn-diagnose").addEventListener("click", () => runDiagnosis());
  $("#diag-tabs").addEventListener("click", (event) => {
    const button = event.target.closest("[data-mode]");
    if (!button) return;
    state.diagMode = button.dataset.mode;
    renderDiagnosis();
    renderDiff();
    renderVerifyControls();
  });
}

wire();
refreshHealth();
loadCases();
