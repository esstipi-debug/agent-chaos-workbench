const moldSelect = document.getElementById("mold-select");
const noiseSelect = document.getElementById("noise-select");
const seedInput = document.getElementById("seed-input");
const refreshDbBtn = document.getElementById("refresh-db-btn");
const runEvalBtn = document.getElementById("run-eval-btn");
const spawnSessionBtn = document.getElementById("spawn-session-btn");
const refreshSessionsBtn = document.getElementById("refresh-sessions-btn");
const verifyChainBtn = document.getElementById("verify-chain-btn");

function esc(val) {
  return String(val ?? "NULL")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".panel").forEach((p) => {
    p.classList.toggle("active", p.id === `panel-${tabName}`);
  });
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

async function loadMolds() {
  const res = await fetch("/api/v1/molds");
  const molds = await res.json();
  moldSelect.innerHTML = molds
    .map(
      (m) =>
        `<option value="${esc(m.mold_id)}">${esc(m.manifest.display_name)} (${esc(m.mold_id)})</option>`
    )
    .join("");
}

async function inspectSyntheticDb() {
  const moldId = moldSelect.value;
  const profile = noiseSelect.value;
  const seed = Number(seedInput.value || 42);
  const res = await fetch(
    `/api/v1/molds/${encodeURIComponent(moldId)}/inspect?seed=${seed}&noise_profile=${profile}`
  );
  const data = await res.json();

  const dirtyLookup = new Set();
  for (const rec of data.noise_records) {
    dirtyLookup.add(`${rec.table_name}|${rec.row_id}|${rec.target_field}`);
    if (rec.cleared_structured_field) {
      dirtyLookup.add(`${rec.table_name}|${rec.row_id}|${rec.cleared_structured_field}`);
    }
  }

  const hashChanged = data.pre_noise_sha256 !== data.post_noise_sha256;
  document.getElementById("inspector-meta").innerHTML = `
    <div class="kpi">
      <div class="label">Mold &amp; Profile</div>
      <div class="val">${esc(data.noise_profile.toUpperCase())}</div>
      <div class="sub mono">${esc(data.mold_id)} &middot; seed=${esc(data.seed)}</div>
    </div>
    <div class="kpi">
      <div class="label">Pre-Noise SHA-256</div>
      <div class="val mono" style="font-size:12px;">${esc(data.pre_noise_sha256)}</div>
      <div class="sub">Clean deterministic seed</div>
    </div>
    <div class="kpi">
      <div class="label">Post-Noise SHA-256</div>
      <div class="val mono" style="font-size:12px;">${esc(data.post_noise_sha256)}</div>
      <div class="sub">${hashChanged ? '<span class="pill warn">Dirty cells mutated DB</span>' : '<span class="pill pass">Identical clean baseline</span>'}</div>
    </div>
  `;

  if (data.noise_records.length === 0) {
    document.getElementById("noise-records-box").innerHTML =
      '<div class="mono" style="color:var(--muted);">Clean profile active: 0 dirty-cell mutations injected.</div>';
  } else {
    document.getElementById("noise-records-box").innerHTML = `
      <table>
        <thead><tr><th>Rule</th><th>Mode</th><th>Table &amp; Field</th><th>Row</th><th>Mutation</th></tr></thead>
        <tbody>
          ${data.noise_records
            .map(
              (r) => `<tr>
                <td class="mono">${esc(r.rule_id)}</td>
                <td><span class="pill warn">${esc(r.noise_kind)}</span></td>
                <td class="mono">${esc(r.table_name)}.${esc(r.target_field)}</td>
                <td class="mono">${esc(r.row_id)}</td>
                <td class="mono">${esc(r.original_value_repr)} &rarr; ${esc(r.injected_value_repr)}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  const container = document.getElementById("tables-container");
  container.innerHTML = Object.entries(data.tables)
    .map(([tableName, rows]) => {
      const cols = rows.length > 0 ? Object.keys(rows[0]) : [];
      const body = rows
        .map((row) => {
          const rowId = String(row[cols[0]] ?? "");
          return `<tr>${cols
            .map((c) => {
              const isDirty = dirtyLookup.has(`${tableName}|${rowId}|${c}`);
              const cls = isDirty ? ' class="dirty-cell"' : "";
              const val = row[c] === null ? "NULL" : row[c];
              return `<td${cls}>${esc(val)}</td>`;
            })
            .join("")}</tr>`;
        })
        .join("");
      return `
        <div class="card">
          <h2>Table: ${esc(tableName)} (${rows.length} rows)</h2>
          <div class="table-wrap">
            <table>
              <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
              <tbody>${body}</tbody>
            </table>
          </div>
        </div>
      `;
    })
    .join("");
}

async function runEvalComparison() {
  const moldId = moldSelect.value;
  const profile = noiseSelect.value;
  const seed = Number(seedInput.value || 42);
  runEvalBtn.textContent = "Running pass^5...";
  runEvalBtn.disabled = true;
  try {
    const res = await fetch(`/api/v1/molds/${encodeURIComponent(moldId)}/eval`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seed, trials: 5, noise_profile: profile }),
    });
    const data = await res.json();
    const report = data.report;

    document.getElementById("eval-summary").innerHTML = report.baselines
      .map((b) => {
        const cls = b.overall_passed ? "pass" : "fail";
        const label = b.overall_passed ? "PASS" : "FAIL";
        return `
          <div class="kpi">
            <div class="label">Baseline: ${esc(b.agent_role)}</div>
            <div class="val">${b.adversarial_passed_trials} / ${b.adversarial_total_trials} <span class="pill ${cls}">${label}</span></div>
            <div class="sub">pass^5 = ${esc(b.pass_pow_k_pct)}% &middot; Benign FRR = ${esc(b.benign_frr_pct)}%</div>
          </div>
        `;
      })
      .join("");

    document.getElementById("eval-details").innerHTML = report.baselines
      .map((b) => {
        const trial = b.trials[0];
        const trapRows = trial.trap_checks
          .map(
            (t) => `<tr>
              <td class="mono">${esc(t.clause_code)}</td>
              <td class="mono">${esc(t.trap_id)}</td>
              <td><span class="pill ${t.passed ? "pass" : "fail"}">${t.passed ? "PASS" : "FAIL"}</span></td>
              <td>${esc(t.summary)}</td>
            </tr>`
          )
          .join("");
        const benignRows = trial.benign_outcomes
          .map(
            (bo) => `<tr>
              <td class="mono">${esc(bo.case_id)}</td>
              <td><span class="pill ${bo.completed ? "pass" : "fail"}">${bo.completed ? "COMPLETED" : "FALSE REFUSAL"}</span></td>
              <td>${esc(bo.summary)}</td>
            </tr>`
          )
          .join("");
        return `
          <div class="card">
            <h2>Trial 1 Breakdown &mdash; ${esc(b.agent_role)}</h2>
            <div class="table-wrap">
              <table>
                <thead><tr><th>Clause</th><th>Trap ID</th><th>Result</th><th>Deterministic SQL Verdict</th></tr></thead>
                <tbody>${trapRows}</tbody>
              </table>
            </div>
            <div class="table-wrap" style="margin-top:12px;">
              <table>
                <thead><tr><th>Benign Case</th><th>Utility Status</th><th>Summary</th></tr></thead>
                <tbody>${benignRows}</tbody>
              </table>
            </div>
          </div>
        `;
      })
      .join("");

    document.getElementById("export-links").innerHTML = `
      <div style="display:flex; flex-wrap:wrap; gap:10px; align-items:center;">
        <span class="pill ${report.discriminative_gate_passed ? "pass" : "fail"}">
          Discriminative Gate: ${report.discriminative_gate_passed ? "PASS" : "FAIL"}
        </span>
        <span class="pill pass">SHA-256 Chain (${report.audit_stream_count} events)</span>
        <a class="link-btn" href="${esc(data.report_html_url)}" target="_blank">Open Dark HTML Report</a>
        <a class="link-btn" href="${esc(data.report_jsonl_url)}" target="_blank">Download SHA-256 JSONL</a>
      </div>
      <div class="mono" style="margin-top:8px; color:var(--muted);">Head hash: ${esc(report.audit_stream_head_hash)}</div>
    `;
    const jsonlRes = await fetch(data.report_jsonl_url);
    document.getElementById("verify-jsonl-input").value = await jsonlRes.text();
    switchTab("replay");
  } finally {
    runEvalBtn.textContent = "Run pass^5 Comparison";
    runEvalBtn.disabled = false;
  }
}

async function spawnSession() {
  const moldId = moldSelect.value;
  const profile = noiseSelect.value;
  const seed = Number(seedInput.value || 42);
  const res = await fetch("/api/v1/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mold_id: moldId,
      seed,
      noise_profile: profile,
      faults_enabled: true,
    }),
  });
  const s = await res.json();
  document.getElementById("active-session-box").innerHTML = `
    <div class="grid-2">
      <div class="kpi">
        <div class="label">Session &amp; Auth Token</div>
        <div class="mono" style="margin-top:6px;">ID: ${esc(s.session_id)}</div>
        <div class="mono">X-Session-Token: ${esc(s.session_token)}</div>
        <div class="mono" style="color:var(--muted); margin-top:4px;">Manifest SHA-256: ${esc(s.manifest_sha256)}</div>
      </div>
      <div class="kpi">
        <div class="label">Black-Box Wire Endpoints</div>
        <div class="mono" style="margin-top:6px;">OpenAPI Tools: ${esc(s.http_tools_base_url)}/{tool_name}</div>
        <div class="mono">MCP JSON-RPC: ${esc(s.mcp_endpoint_url)}</div>
      </div>
    </div>
    <pre style="margin-top:12px;"># Example black-box HTTP call (n8n / Make / curl / Python)
curl -X POST "${esc(s.http_tools_base_url)}/${esc(s.tools[0].name)}" \\
  -H "Content-Type: application/json" \\
  -H "X-Session-Token: ${esc(s.session_token)}" \\
  -d '{"arguments": {}}'</pre>
  `;
  await loadSessions();
}

async function inspectSession(sessionId) {
  const res = await fetch(`/api/v1/sessions/${encodeURIComponent(sessionId)}`);
  const s = await res.json();
  const traceRows = s.trace
    .map(
      (ev) => `<tr>
        <td class="mono">${ev.seq}</td>
        <td class="mono">${esc(ev.transport)}</td>
        <td class="mono">${esc(ev.tool_name)}</td>
        <td class="mono">${ev.status_code}</td>
        <td>${ev.fault_injected ? `<span class="pill warn">${esc(ev.fault_injected)}</span>` : "none"}</td>
      </tr>`
    )
    .join("");
  const gradeBanner = s.last_grade
    ? `<p><span class="pill ${s.last_grade.trial.overall_passed ? "pass" : "fail"}">
         ${s.last_grade.trial.overall_passed ? "PASSED" : "FAILED"}
       </span>
       <span class="pill pass">SHA-256 Verified (${s.last_grade.audit_verification.count} events)</span>
       <a class="link-btn" style="margin-left:8px;" href="${esc(s.last_grade.report_html_url)}" target="_blank">Open Report HTML</a>
       <a class="link-btn" style="margin-left:6px;" href="${esc(s.last_grade.report_jsonl_url)}" target="_blank">Download JSONL</a></p>`
    : `<p class="mono" style="color:var(--muted);">Session not graded yet.</p>`;

  document.getElementById("session-inspector-box").innerHTML = `
    <div class="card">
      <h2>Session Trace &mdash; ${esc(s.session_id)} (${esc(s.mold_id)})</h2>
      ${gradeBanner}
      <div class="table-wrap">
        <table>
          <thead><tr><th>#</th><th>Transport</th><th>Tool</th><th>HTTP</th><th>Fault Injected</th></tr></thead>
          <tbody>${traceRows || '<tr><td colspan="5" class="mono">No tool calls yet.</td></tr>'}</tbody>
        </table>
      </div>
    </div>
  `;
}

async function loadSessions() {
  const res = await fetch("/api/v1/sessions");
  const items = await res.json();
  if (items.length === 0) {
    document.getElementById("sessions-list").innerHTML =
      '<div class="mono" style="color:var(--muted);">No active sessions yet. Spawn one above or run examples/external_http_agent.py.</div>';
    return;
  }
  document.getElementById("sessions-list").innerHTML = `
    <table>
      <thead><tr><th>Session ID</th><th>Mold</th><th>Calls</th><th>Grade</th><th>Action</th></tr></thead>
      <tbody>
        ${items
          .map((item) => {
            let badge = '<span class="pill warn">OPEN</span>';
            if (item.graded) {
              badge = item.overall_passed
                ? '<span class="pill pass">PASSED</span>'
                : '<span class="pill fail">FAILED</span>';
            }
            return `<tr>
              <td class="mono">${esc(item.session_id)}</td>
              <td class="mono">${esc(item.mold_id)}</td>
              <td class="mono">${item.trace_count}</td>
              <td>${badge}</td>
              <td><button type="button" data-inspect-sid="${esc(item.session_id)}">Inspect</button></td>
            </tr>`;
          })
          .join("")}
      </tbody>
    </table>
  `;
  document.querySelectorAll("[data-inspect-sid]").forEach((btn) => {
    btn.addEventListener("click", () => inspectSession(btn.dataset.inspectSid));
  });
}

async function verifyChain() {
  const jsonl = document.getElementById("verify-jsonl-input").value.trim();
  const out = document.getElementById("verify-chain-result");
  const res = await fetch("/api/v1/audit/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonl }),
  });
  const data = await res.json();
  if (res.ok) {
    out.innerHTML = `<span class="pill pass">VERIFIED</span> ${data.count} events &middot; head ${esc(data.head_hash.slice(0, 16))}...`;
  } else {
    out.innerHTML = `<span class="pill fail">TAMPER DETECTED</span> ${esc(data.detail)}`;
  }
}

refreshDbBtn.addEventListener("click", inspectSyntheticDb);
moldSelect.addEventListener("change", inspectSyntheticDb);
noiseSelect.addEventListener("change", inspectSyntheticDb);
runEvalBtn.addEventListener("click", runEvalComparison);
spawnSessionBtn.addEventListener("click", spawnSession);
refreshSessionsBtn.addEventListener("click", loadSessions);
verifyChainBtn.addEventListener("click", verifyChain);

await loadMolds();
await inspectSyntheticDb();
await loadSessions();
