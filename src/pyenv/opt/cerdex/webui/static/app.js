/*
 * If not stated otherwise in this file or this component's LICENSE file the
 * following copyright and licenses apply:
 *
 * Copyright 2026 RDK Management
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

// Client-side polling. The server owns the run; this only reads status so the
// browser can close and reopen at any time without affecting execution.

const DONE = new Set(["passed", "failed", "error", "interrupted", "cancelled"]);
// Status value classes that applyStatus swaps (kept separate from the hook
// classes "status"/"js-status", which must never be stripped).
const STATUS_CLASSES = ["pending", "running", "passed", "failed", "error", "interrupted", "cancelled", "ok", "bad"];

// Persisted light/dark theme toggle. The initial theme is applied in <head>.
function cerdexToggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  const next = current === "light" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  try { localStorage.setItem("cerdex-theme", next); } catch (e) { /* ignore */ }
}

// Run page: load the scripts contained in the selected suite as a checklist.
async function cerdexLoadSuiteScripts() {
  const sel = document.querySelector("select[name=target_suite]");
  const box = document.getElementById("suite-scripts");
  if (!sel || !box) return;
  box.innerHTML = '<span class="muted small">Loading…</span>';
  try {
    const scripts = await (await fetch(`/api/suites/${encodeURIComponent(sel.value)}/scripts`)).json();
    if (!scripts.length) {
      box.innerHTML = '<span class="muted small">No individual scripts listed for this suite.</span>';
    } else {
      box.innerHTML = scripts.map(s => {
        const v = String(s).replace(/"/g, "&quot;");
        return `<label class="script-item"><input type="checkbox" name="scripts" value="${v}" checked onchange="cerdexUpdateScriptCount()"> ${v}</label>`;
      }).join("");
    }
  } catch (e) {
    box.innerHTML = '<span class="muted small">Could not load scripts.</span>';
  }
  cerdexUpdateScriptCount();
}

function cerdexUpdateScriptCount() {
  const all = document.querySelectorAll("#suite-scripts input[name=scripts]");
  const checked = document.querySelectorAll("#suite-scripts input[name=scripts]:checked");
  const el = document.getElementById("scripts-count");
  if (el) el.textContent = all.length ? `${checked.length} of ${all.length} selected` : "";
}

function cerdexSelectAllScripts(value) {
  document.querySelectorAll("#suite-scripts input[name=scripts]").forEach(c => { c.checked = value; });
  cerdexUpdateScriptCount();
}

// Run page (module mode): load a module's scripts as a checklist, or fall back
// to a manual text box when the framework tree can't be scanned.
async function cerdexLoadModuleScripts() {
  const sel = document.querySelector("select[name=target_module]");
  const picker = document.getElementById("module-picker");
  const manual = document.getElementById("module-manual");
  const box = document.getElementById("module-scripts");
  const hint = document.getElementById("module-scripts-hint");
  if (!sel || !picker || !manual || !box) return;
  if (hint) hint.textContent = "";
  box.innerHTML = '<span class="muted small">Loading…</span>';
  picker.classList.remove("hidden");
  manual.classList.add("hidden");
  const filter = document.getElementById("module-script-filter");
  if (filter) filter.value = "";
  try {
    const scripts = await (await fetch(`/api/modules/${encodeURIComponent(sel.value)}/scripts`)).json();
    if (!scripts.length) {
      picker.classList.add("hidden");
      manual.classList.remove("hidden");
      if (hint) hint.textContent = "(type names — auto-listing unavailable)";
      return;
    }
    box.innerHTML = scripts.map(s => {
      const v = String(s).replace(/"/g, "&quot;");
      return `<label class="script-item" data-name="${v.toLowerCase()}"><input type="checkbox" name="module_scripts_sel" value="${v}" checked onchange="cerdexUpdateModuleScriptCount()"> ${v}</label>`;
    }).join("");
    if (hint) hint.textContent = "(uncheck any to run a subset)";
  } catch (e) {
    picker.classList.add("hidden");
    manual.classList.remove("hidden");
  }
  cerdexUpdateModuleScriptCount();
}

function cerdexUpdateModuleScriptCount() {
  const all = document.querySelectorAll("#module-scripts input[name=module_scripts_sel]");
  const checked = document.querySelectorAll("#module-scripts input[name=module_scripts_sel]:checked");
  const el = document.getElementById("module-scripts-count");
  if (el) el.textContent = all.length ? `${checked.length} of ${all.length} selected` : "";
}

function cerdexSelectAllModuleScripts(value) {
  document.querySelectorAll("#module-scripts .script-item").forEach(item => {
    if (item.style.display !== "none") item.querySelector("input").checked = value;
  });
  cerdexUpdateModuleScriptCount();
}

function cerdexFilterModuleScripts() {
  const q = (document.getElementById("module-script-filter").value || "").toLowerCase();
  document.querySelectorAll("#module-scripts .script-item").forEach(item => {
    item.style.display = item.dataset.name.includes(q) ? "" : "none";
  });
}

const STATUS_LABELS = { passed: "SUCCESS", failed: "FAILURE" };

function applyStatus(el, status) {
  if (!el) return;
  el.textContent = STATUS_LABELS[status] || String(status).toUpperCase();
  el.classList.remove(...STATUS_CLASSES);
  el.classList.add(status);
}

function renderReportButtons(job) {
  const reports = job.reports || [];
  const html = reports.map((r, i) => {
    const name = r.split("/").pop().split("\\").pop();
    const label = reports.length > 1 ? `Download report ${i + 1}` : "Download report";
    const a = document.createElement("a");
    a.className = "btn small";
    a.href = `/reports/download?path=${encodeURIComponent(r)}`;
    a.title = name;
    a.setAttribute("download", "");
    a.textContent = label;
    return a.outerHTML;
  }).join("");
  document.querySelectorAll(`.js-reports[data-job="${job.id}"]`).forEach(e => {
    if (e.innerHTML !== html) e.innerHTML = html;
  });
}

// Jobs list page: refresh every row until all are done.
function cerdexPollJobs() {
  async function tick() {
    try {
      const jobs = await (await fetch("/api/jobs")).json();
      let active = false;
      for (const j of jobs) {
        document.querySelectorAll(`.js-status[data-job="${j.id}"]`).forEach(e => applyStatus(e, j.status));
        document.querySelectorAll(`.js-passed[data-job="${j.id}"]`).forEach(e => e.textContent = j.summary.passed);
        document.querySelectorAll(`.js-failed[data-job="${j.id}"]`).forEach(e => e.textContent = j.summary.failed);
        renderReportButtons(j);
        if (!DONE.has(j.status)) active = true;
      }
      if (active) setTimeout(tick, 2000);
    } catch (e) { setTimeout(tick, 4000); }
  }
  tick();
}

// Job detail page: tail the log incrementally and refresh status.
function cerdexWatchJob(jobId) {
  const logEl = document.getElementById("log");
  let offset = 0;
  let first = true;

  async function pollLog() {
    try {
      const data = await (await fetch(`/api/jobs/${jobId}/log?offset=${offset}`)).json();
      if (first) { logEl.textContent = ""; first = false; }
      if (data.chunk) {
        const atBottom = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 20;
        logEl.textContent += data.chunk;
        offset = data.offset;
        if (atBottom) logEl.scrollTop = logEl.scrollHeight;
      }
    } catch (e) { /* retry on next tick */ }
  }

  async function pollStatus() {
    let done = false;
    try {
      const j = await (await fetch(`/api/jobs/${jobId}`)).json();
      document.querySelectorAll(`.js-status[data-job="${jobId}"]`).forEach(e => applyStatus(e, j.status));
      document.querySelectorAll(`.js-passed[data-job="${jobId}"]`).forEach(e => e.textContent = j.summary.passed);
      document.querySelectorAll(`.js-failed[data-job="${jobId}"]`).forEach(e => e.textContent = j.summary.failed);
      if (DONE.has(j.status)) {
        done = true;
        renderReportButtons(j);
        const cancelForm = document.getElementById("cancel-form");
        if (cancelForm) cancelForm.style.display = "none";
      }
    } catch (e) { /* retry */ }
    return done;
  }

  async function tick() {
    await pollLog();
    const done = await pollStatus();
    if (!done) setTimeout(tick, 1500);
    else await pollLog(); // final flush
  }
  tick();
}
