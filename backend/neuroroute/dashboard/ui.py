"""Self-contained HTML/CSS/JS MVP Dashboard served locally by FastAPI."""

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>NeuroRoute MVP — Hybrid AI Delegation &amp; Inference Optimization</title>
<style>
  :root {
    --bg: #0b1020;
    --surface: #131b31;
    --surface-2: #192340;
    --border: #27345a;
    --text: #e6ecf8;
    --muted: #98a6c8;
    --accent: #5fa8ff;
    --ok: #3ad29f;
    --warn: #f5b942;
    --bad: #ff6b7a;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.45;
  }
  header {
    padding: 18px 24px; border-bottom: 1px solid var(--border);
    background: var(--surface); display: flex; flex-wrap: wrap;
    justify-content: space-between; align-items: center; gap: 12px;
  }
  h1 { margin: 0; font-size: 1.25rem; letter-spacing: 0.01em; }
  .subtitle { color: var(--muted); font-size: 0.85rem; margin-top: 2px; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; }
  button {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    padding: 8px 12px; border-radius: 6px; cursor: pointer; font-size: 0.82rem; font-weight: 600;
  }
  button:hover { border-color: var(--accent); }
  button.primary { background: #1e4280; border-color: var(--accent); }
  button.ok { background: #124436; border-color: var(--ok); }
  button.bad { background: #4a1822; border-color: var(--bad); }
  main { max-width: 1380px; margin: 0 auto; padding: 20px 24px 48px; }
  .banner {
    background: #17233f; border: 1px solid var(--border); border-left: 4px solid var(--warn);
    padding: 10px 14px; border-radius: 6px; margin-bottom: 18px; font-size: 0.84rem;
  }
  .banner strong { color: var(--warn); }
  .grid-kpi {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px; margin-bottom: 20px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 8px; padding: 14px 16px;
  }
  .kpi-label { color: var(--muted); font-size: 0.76rem; text-transform: uppercase; letter-spacing: 0.04em; }
  .kpi-value { font-size: 1.5rem; font-weight: 700; margin-top: 4px; font-family: var(--mono); }
  .kpi-sub { color: var(--muted); font-size: 0.75rem; margin-top: 4px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; margin-bottom: 16px; }
  .section-title { margin: 0 0 10px; font-size: 1rem; display: flex; justify-content: space-between; align-items: center; }
  .badge {
    display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 0.72rem;
    font-family: var(--mono); border: 1px solid var(--border); background: var(--surface-2);
  }
  .badge.ok { color: var(--ok); border-color: #246850; }
  .badge.warn { color: var(--warn); border-color: #70551d; }
  .badge.bad { color: var(--bad); border-color: #7a2934; }
  table { width: 100%; border-collapse: collapse; font-size: 0.82rem; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { color: var(--muted); font-weight: 600; font-size: 0.75rem; text-transform: uppercase; }
  .mono { font-family: var(--mono); }
  .empty { color: var(--muted); font-size: 0.84rem; padding: 8px 0; }
  .row-actions { display: flex; gap: 6px; margin-top: 6px; }
  .upload-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 8px; }
  input[type="file"], select, input[type="text"] {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    padding: 6px 8px; border-radius: 5px; font-size: 0.82rem;
  }
  pre {
    background: #090d1a; border: 1px solid var(--border); border-radius: 6px;
    padding: 10px; overflow-x: auto; font-size: 0.76rem; font-family: var(--mono); max-height: 220px;
  }
</style>
</head>
<body>
<header>
  <div>
    <h1>NeuroRoute MVP Control Plane</h1>
    <div class="subtitle">Local Loopback Mode &middot; Hybrid AI Delegation, Cost Routing, Verification &amp; LangGraph Review</div>
  </div>
  <div class="actions">
    <button class="primary" onclick="runDemo('low_cost_success')">Demo: Low-Cost Pass</button>
    <button class="primary" onclick="runDemo('escalation_success')">Demo: Cascade Repair</button>
    <button class="primary" onclick="runDemo('human_review')">Demo: Human Review</button>
    <button onclick="startOptimization()">Run Agentic Optimization</button>
    <button onclick="refreshAll()">Refresh</button>
  </div>
</header>

<main>
  <div class="banner">
    <strong>Boundary Notice:</strong>
    Local mode operates on synthetic/local fixtures unless an authorized local Ollama or Groq model is configured.
    Simulated USD tariffs (<span class="mono">DETERMINISTIC_SIMULATION</span>) are not provider bills; unpriced local compute cost is explicitly <span class="mono">UNKNOWN</span>.
    Independent evaluation (NR-021.3.2) remains <span class="mono">BLOCKED (0/8 gates)</span>.
  </div>

  <!-- 1. Overview KPIs -->
  <section class="grid-kpi" id="kpi-grid"></section>

  <div class="grid-2">
    <!-- 2 & 5. Requests / Status / Routing Decisions -->
    <section class="card">
      <h2 class="section-title">Execution Status &amp; Routing Decisions <span class="badge" id="mode-badge">local</span></h2>
      <div id="status-routing-box" class="empty">Loading...</div>
    </section>

    <!-- 3, 4, 6. Provider & Model Usage, Cost Overview, Latency -->
    <section class="card">
      <h2 class="section-title">Provider, Model Usage, Cost &amp; Latency</h2>
      <div id="providers-box" class="empty">Loading...</div>
    </section>
  </div>

  <div class="grid-2">
    <!-- 7 & 8. Quality Evaluation & Invoice Processing -->
    <section class="card">
      <h2 class="section-title"><span>Quality Evaluation &amp; Confidence (<span class="mono">verification-v1</span>)</span></h2>
      <div id="quality-box" class="empty">Loading...</div>
    </section>

    <!-- 8b. Local PDF Intake & Process -->
    <section class="card">
      <h2 class="section-title">Local Invoice PDF Upload &amp; Pipeline</h2>
      <div class="subtitle">Parses via bounded <span class="mono">POST /api/v1/documents/parse</span>, then starts routed workflow if workflows are enabled.</div>
      <div class="upload-row">
        <input type="file" id="pdf-file" accept="application/pdf" />
        <select id="routing-mode">
          <option value="COST_FIRST">COST_FIRST (adaptive)</option>
          <option value="QUALITY_FIRST">QUALITY_FIRST</option>
        </select>
        <button class="primary" onclick="uploadAndProcess()">Parse &amp; Process PDF</button>
      </div>
      <pre id="upload-output">No PDF uploaded in this view.</pre>
    </section>
  </div>

  <!-- 9. Human Review Queue -->
  <section class="card" style="margin-bottom:16px;">
    <h2 class="section-title">Human Review Queue (LangGraph Workflows) <span class="badge" id="review-count">0 waiting</span></h2>
    <div id="workflows-box" class="empty">No workflows recorded yet.</div>
  </section>

  <!-- 12. Agentic Optimization Recommendations -->
  <section class="card" style="margin-bottom:16px;">
    <h2 class="section-title">Agentic Optimization Workflow (LangGraph &middot; Human Approval Required)</h2>
    <div class="subtitle">Analyzes historical executions, simulates counterfactual changes, pauses for human approval, and never silently changes live policy.</div>
    <div id="optimization-box" class="empty" style="margin-top:8px;">No optimization runs yet. Click "Run Agentic Optimization" above.</div>
  </section>

  <!-- 10. Offline Benchmark Comparison & MCP Analytics -->
  <div class="grid-2">
    <section class="card">
      <h2 class="section-title">Offline Benchmark Comparison (NR-020.4 &amp; NR-021.2) <span class="badge warn">SIMULATION SNAPSHOT</span></h2>
      <div id="benchmarks-box" class="empty">Loading benchmark snapshots...</div>
    </section>
    <section class="card">
      <h2 class="section-title">MCP Capabilities &amp; Opt-In Analytics <span class="badge" id="mcp-badge">STDIO + Streamable HTTP</span></h2>
      <div id="mcp-box" class="empty">Loading MCP status...</div>
    </section>
  </div>

  <!-- 11. Execution History -->
  <section class="card">
    <h2 class="section-title">Execution History</h2>
    <div id="history-box" class="empty">No executions recorded yet.</div>
  </section>
</main>

<script>
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const text = await res.text();
  let data;
  try { data = JSON.parse(text); } catch { data = { raw: text }; }
  if (!res.ok) throw new Error(data.code || data.detail || `HTTP ${res.status}`);
  return data;
}

function kvBadges(obj) {
  const entries = Object.entries(obj || {});
  if (!entries.length) return '<span class="empty">None</span>';
  return entries.map(([k, v]) => `<span class="badge">${esc(k)}: ${esc(v)}</span>`).join(" ");
}

function renderKPIs(a, wfList) {
  const waiting = (wfList || []).filter(w => w.workflow_status === "WAITING_FOR_REVIEW").length;
  const kpis = [
    ["Total Executions", a.total_executions, `${a.total_attempts} model attempts`],
    ["Accepted / Verified", a.status_counts?.ACCEPTED || 0, `VERIFIED: ${a.validation_counts?.VERIFIED || 0}`],
    ["Escalations / Repairs", `${a.escalation_count} / ${a.repair_count}`, `Retry cost: $${esc(a.retry_total_cost)}`],
    ["Human Reviews Waiting", waiting, `Total requiring review: ${a.review_required_count}`],
    ["Simulated Cost (USD)", `$${esc(a.simulated_total_cost)}`, `Per accepted: ${a.simulated_cost_per_accepted ? '$' + esc(a.simulated_cost_per_accepted) : 'n/a'} (billing=false)`],
    ["Latency (avg / p50)", a.avg_latency_ms != null ? `${a.avg_latency_ms} ms` : "n/a", `Median: ${a.median_latency_ms != null ? a.median_latency_ms + ' ms' : 'n/a'}`],
  ];
  document.getElementById("kpi-grid").innerHTML = kpis.map(([label, val, sub]) => `
    <div class="card">
      <div class="kpi-label">${esc(label)}</div>
      <div class="kpi-value">${esc(val)}</div>
      <div class="kpi-sub">${esc(sub)}</div>
    </div>
  `).join("");
}

function renderStatusAndRouting(overview) {
  const a = overview.analytics;
  document.getElementById("mode-badge").textContent = `${overview.auth_mode} · workflows=${overview.workflows_enabled}`;
  document.getElementById("status-routing-box").innerHTML = `
    <p><strong>Final Statuses:</strong> ${kvBadges(a.status_counts)}</p>
    <p><strong>Effective Routing Modes:</strong> ${kvBadges(a.routing_mode_counts)}</p>
    <p><strong>Workflow States:</strong> ${kvBadges(a.workflow_status_counts)}</p>
    <p><strong>Human Decisions:</strong> ${kvBadges(a.human_decision_counts)}</p>
    <p><strong>Tokens (in / out):</strong> <span class="mono">${a.total_input_tokens} / ${a.total_output_tokens}</span></p>
  `;
}

function renderProviders(overview) {
  const providers = overview.providers || [];
  const models = overview.analytics.models || [];
  const provHtml = providers.map(p =>
    `<span class="badge ${p.enabled ? 'ok' : ''}">${esc(p.provider_id)} (${esc(p.availability)}${p.default_model ? ' · ' + esc(p.default_model) : ''})</span>`
  ).join(" ");
  const modelTable = models.length ? `
    <table style="margin-top:10px;">
      <thead><tr><th>Model</th><th>Attempts (OK/Fail)</th><th>Tokens (In/Out)</th><th>Avg ms</th><th>Cost</th></tr></thead>
      <tbody>
        ${models.map(m => `
          <tr>
            <td class="mono">${esc(m.model_key)}</td>
            <td class="mono">${m.attempts} (${m.completed_attempts}/${m.failed_attempts})</td>
            <td class="mono">${m.input_tokens} / ${m.output_tokens}</td>
            <td class="mono">${m.avg_latency_ms ?? 'n/a'}</td>
            <td class="mono">${m.observed_cost != null ? '$' + esc(m.observed_cost) : 'UNKNOWN (' + m.unknown_cost_attempts + ')'}</td>
          </tr>`).join("")}
      </tbody>
    </table>` : '<div class="empty">No model attempts recorded yet.</div>';
  document.getElementById("providers-box").innerHTML = `<div><strong>Configured:</strong> ${provHtml}</div>
    <div style="margin-top:6px;font-size:0.8rem;color:var(--muted);">
      Simulated USD: <span class="mono">$${esc(overview.analytics.simulated_total_cost)}</span> &middot;
      Estimated Live USD: <span class="mono">$${esc(overview.analytics.estimated_live_total_cost)}</span> &middot;
      Unknown Cost Executions: <span class="mono">${overview.analytics.unknown_cost_executions}</span>
    </div>
    ${modelTable}`;
}

function renderQuality(a) {
  document.getElementById("quality-box").innerHTML = `
    <p><strong>Validation Verdicts:</strong> ${kvBadges(a.validation_counts)}</p>
    <p><strong>Verification Confidence (ordinal):</strong> ${kvBadges(a.confidence_counts)}</p>
    <p style="color:var(--muted);font-size:0.8rem;">
      Acceptance requires <span class="mono">VERIFIED</span> validation. <span class="mono">UNKNOWN</span> indicates insufficient checks and never triggers confidence retry.
    </p>
  `;
}

function renderWorkflows(wfList) {
  const waiting = (wfList || []).filter(w => w.workflow_status === "WAITING_FOR_REVIEW").length;
  document.getElementById("review-count").textContent = `${waiting} waiting`;
  if (!wfList || !wfList.length) {
    document.getElementById("workflows-box").innerHTML = '<div class="empty">No workflows in memory. Run "Demo: Human Review" or upload a PDF.</div>';
    return;
  }
  document.getElementById("workflows-box").innerHTML = `
    <table>
      <thead><tr><th>Workflow ID</th><th>Status / Stage</th><th>Validation</th><th>Findings / Actions</th></tr></thead>
      <tbody>
        ${wfList.map(w => {
          const findings = (w.review?.findings || []).map(f => `<span class="badge warn">${esc(f.check_id)} (${esc(f.status)})</span>`).join(" ");
          const actions = w.workflow_status === "WAITING_FOR_REVIEW" ? `
            <div class="row-actions">
              <button class="ok" onclick="resumeWorkflow('${esc(w.workflow_id)}', 'ACCEPT_FOR_MANUAL_USE')">Accept for Manual Use</button>
              <button class="bad" onclick="resumeWorkflow('${esc(w.workflow_id)}', 'REJECT')">Reject</button>
            </div>` : `<span class="mono">${esc(w.human_decision || '-')}</span>`;
          return `<tr>
            <td class="mono">${esc(w.workflow_id)}</td>
            <td><span class="badge ${w.workflow_status === 'COMPLETED' || w.workflow_status === 'HUMAN_ACCEPTED' ? 'ok' : w.workflow_status === 'WAITING_FOR_REVIEW' ? 'warn' : 'bad'}">${esc(w.workflow_status)}</span> <span class="mono">${esc(w.current_stage)}</span></td>
            <td class="mono">${esc(w.validation_status || w.error_code || '-')}</td>
            <td>${findings ? findings + '<div style="margin-top:4px;">' + actions + '</div>' : actions}</td>
          </tr>`;
        }).join("")}
      </tbody>
    </table>`;
}

function renderOptimization(opt) {
  const runs = opt?.runs || [];
  const decisions = opt?.decisions || [];
  if (!runs.length) {
    document.getElementById("optimization-box").innerHTML = '<div class="empty">No optimization runs recorded yet.</div>';
    return;
  }
  const runHtml = runs.map(r => {
    const findings = (r.findings || []).map(f => `<li><span class="badge">${esc(f.severity)}</span> <strong>${esc(f.category)}</strong>: ${esc(f.summary)}</li>`).join("");
    const recs = (r.recommendations || []).map(rec => `<li><strong>${esc(rec.title)}</strong> (${esc(rec.recommended_mode)}, max_attempts=${rec.max_attempts}, auto_apply=${rec.applies_automatically}) — ${esc(rec.rationale)}</li>`).join("");
    const sim = r.simulation ? `Evaluated: ${r.simulation.evaluated_executions} | Attempts: ${r.simulation.baseline_attempts} -> ${r.simulation.projected_attempts} (delta ${r.simulation.projected_attempt_delta}) | Cost basis: ${esc(r.simulation.cost_basis)} | Delta: ${r.simulation.projected_cost_delta ?? 'unknown'}` : "";
    const btns = r.status === "WAITING_FOR_APPROVAL" ? `
      <div class="row-actions">
        <button class="ok" onclick="decideOptimization('${esc(r.run_id)}', 'APPROVE_ADVISORY')">Approve Advisory</button>
        <button class="bad" onclick="decideOptimization('${esc(r.run_id)}', 'REJECT')">Reject</button>
      </div>` : `<span class="badge">${esc(r.human_decision || r.status)} (applied_to_production=${r.applied_to_production})</span>`;
    return `<div class="card" style="margin-top:10px;background:var(--surface-2);">
      <div><strong>Run:</strong> <span class="mono">${esc(r.run_id)}</span> <span class="badge warn">${esc(r.status)}</span></div>
      <div style="font-size:0.8rem;margin-top:6px;"><strong>Findings:</strong><ul>${findings}</ul></div>
      <div style="font-size:0.8rem;"><strong>Recommendations:</strong><ul>${recs}</ul></div>
      <div style="font-size:0.8rem;" class="mono"><strong>Counterfactual Simulation:</strong> ${esc(sim)}</div>
      <div style="margin-top:8px;">${btns}</div>
    </div>`;
  }).join("");
  const decHtml = decisions.length ? `<p style="margin-top:10px;font-size:0.8rem;"><strong>Recorded Decisions:</strong> ${decisions.length} (never silently applied to live production policy)</p>` : "";
  document.getElementById("optimization-box").innerHTML = runHtml + decHtml;
}

function renderBenchmarks(b) {
  const gate = b.nr0213_independent_status;
  const gateHtml = `<p><span class="badge bad">NR-021.3.2: ${esc(gate.status)} (${gate.gates_passed}/${gate.gates_total} gates)</span> ${esc(gate.summary)}</p>`;
  if (!b.available) {
    document.getElementById("benchmarks-box").innerHTML = gateHtml + '<div class="empty">Offline benchmark snapshot files not found under artifacts/benchmarks/.</div>';
    return;
  }
  const quality = b.nr0204_quality_metrics || {};
  const cost = b.nr0204_cost_metrics || {};
  const rows = Object.keys(quality).map(name => {
    const q = quality[name] || {};
    const c = cost[name] || {};
    const exact = q.grades ? `${q.grades.correct}/${q.documents}` : "-";
    const fieldPct = q.field_match_pct != null ? `${Number(q.field_match_pct).toFixed(2)}%` : "-";
    const revPct = q.review_rate != null ? `${(Number(q.review_rate) * 100).toFixed(2)}%` : "-";
    const obsCost = c.observed != null ? `$${esc(c.observed)}` : "-";
    const escStr = `${q.escalations ?? 0} / ${q.repairs ?? 0}`;
    return `<tr>
      <td class="mono">${esc(name)}</td>
      <td class="mono">${esc(exact)}</td>
      <td class="mono">${esc(fieldPct)}</td>
      <td class="mono">${esc(revPct)}</td>
      <td class="mono">${esc(escStr)}</td>
      <td class="mono">${obsCost}</td>
    </tr>`;
  }).join("");
  const conf = b.nr0212_confidence_metrics;
  const confSummary = conf ? `NR-021.2 (${conf.documents} docs, ${conf.scored_predictions} scored): actual accepted=${conf.actually_accepted}, false acceptances=${conf.false_acceptances}, reviews=${conf.human_reviews}.` : "";
  document.getElementById("benchmarks-box").innerHTML = `
    ${gateHtml}
    <p style="font-size:0.8rem;color:var(--muted);">${esc(b.simulation_disclaimer)}</p>
    ${rows ? `<table><thead><tr><th>Strategy (NR-020.4)</th><th>Exact</th><th>Field Match</th><th>Review Rate</th><th>Esc / Repair</th><th>Simulated USD</th></tr></thead><tbody>${rows}</tbody></table>` : ''}
    <p style="font-size:0.8rem;margin-top:8px;" class="mono">${esc(confSummary)}</p>
  `;
}

function renderMcp(mcp) {
  if (!mcp) {
    document.getElementById("mcp-box").innerHTML = '<div class="empty">MCP status unavailable.</div>';
    return;
  }
  const core = (mcp.stdio_core_tools || []).map(t => `<span class="badge">${esc(t)}</span>`).join(" ");
  const demo = (mcp.demo_http_tools || []).map(t => `<span class="badge ok">${esc(t)}</span>`).join(" ");
  const m = mcp.analytics_mirror || {};
  document.getElementById("mcp-box").innerHTML = `
    <p><strong>STDIO Core Tools (grant-protected):</strong> ${core}</p>
    <p><strong>Opt-In Analytics Tool:</strong> <span class="badge ok">${esc(mcp.analytics_tool)}</span> <span class="mono" style="font-size:0.75rem;color:var(--muted);">(${esc(mcp.analytics_flag)})</span></p>
    <p><strong>Streamable HTTP Demo Tools:</strong> ${demo}</p>
    <p><strong>External Host Status:</strong> <span class="badge bad">${esc(mcp.external_host_status)}</span></p>
    <p class="mono" style="font-size:0.78rem;color:var(--muted);">
      Live Analytics Mirror: executions=${m.total_executions ?? 0}, attempts=${m.total_attempts ?? 0}, escalations=${m.escalation_count ?? 0}, sim_cost=$${esc(m.simulated_total_cost ?? "0")} (billing=${m.provider_billing_performed})
    </p>
  `;
}

function renderHistory(executions) {
  if (!executions || !executions.length) {
    document.getElementById("history-box").innerHTML = '<div class="empty">No executions recorded yet.</div>';
    return;
  }
  document.getElementById("history-box").innerHTML = `
    <table>
      <thead><tr><th>Task</th><th>Source</th><th>Mode / Complexity</th><th>Model</th><th>Attempts</th><th>Cost (Basis)</th><th>Latency</th><th>Validation / Conf</th><th>Status</th></tr></thead>
      <tbody>
        ${executions.map(e => `
          <tr>
            <td class="mono">${esc(String(e.task_id).slice(0,8))}</td>
            <td class="mono">${esc(e.source)}</td>
            <td class="mono">${esc(e.effective_mode || '-')} / ${esc(e.complexity_level || '-')}</td>
            <td class="mono">${esc(e.selected_model || '-')}</td>
            <td class="mono">${e.total_attempts}${e.escalated ? ' (esc)' : ''}</td>
            <td class="mono">${e.total_observed_cost != null ? '$' + esc(e.total_observed_cost) : 'unknown'} (${esc(e.cost_basis)})</td>
            <td class="mono">${e.total_latency_ms} ms</td>
            <td class="mono">${esc(e.validation_status || '-')} / ${esc(e.confidence_level || '-')}</td>
            <td><span class="badge ${e.final_status === 'ACCEPTED' || e.final_status === 'COMPLETED' ? 'ok' : e.final_status === 'REVIEW_REQUIRED' ? 'warn' : 'bad'}">${esc(e.final_status)}</span></td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

async function refreshAll() {
  try {
    const [overview, wf] = await Promise.all([
      api("/api/v1/dashboard/overview"),
      api("/api/v1/dashboard/workflows"),
    ]);
    renderKPIs(overview.analytics, wf.workflows);
    renderStatusAndRouting(overview);
    renderProviders(overview);
    renderQuality(overview.analytics);
    renderWorkflows(wf.workflows);
    renderOptimization(overview.optimization);
    renderBenchmarks(overview.benchmarks);
    renderMcp(overview.mcp);
    renderHistory(overview.executions);
  } catch (err) {
    alert("Refresh failed: " + err.message);
  }
}

async function runDemo(scenario) {
  try {
    const res = await api(`/api/v1/dashboard/demo/${scenario}`, { method: "POST" });
    const wf = res.workflow || {};
    const trace = wf.execution?.trace || res.execution?.trace || {};
    document.getElementById("upload-output").textContent = JSON.stringify({
      scenario: res.scenario,
      mode: res.mode,
      provider_billing_performed: res.provider_billing_performed,
      document_id: wf.document_id || null,
      workflow_id: wf.workflow_id || null,
      selected_model: trace.selected_model || null,
      total_attempts: trace.total_attempts ?? null,
      validation_status: trace.validation_status || null,
      final_status: trace.final_status || null,
      workflow_status: wf.workflow_status || null,
      total_observed_cost: trace.total_observed_cost ?? null,
      demonstration_latency_ms: res.demonstration_latency_ms,
    }, null, 2);
    await refreshAll();
  } catch (err) {
    alert("Demo error: " + err.message);
  }
}

async function resumeWorkflow(id, action) {
  try {
    await api(`/api/v1/dashboard/workflows/${id}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    await refreshAll();
  } catch (err) {
    alert("Resume error: " + err.message);
  }
}

async function startOptimization() {
  try {
    await api("/api/v1/optimization/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ include_benchmark_reference: true }),
    });
    await refreshAll();
  } catch (err) {
    alert("Optimization error: " + err.message);
  }
}

async function decideOptimization(id, action) {
  try {
    await api(`/api/v1/optimization/${id}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, reviewer_note: "Recorded from local MVP dashboard" }),
    });
    await refreshAll();
  } catch (err) {
    alert("Optimization decision error: " + err.message);
  }
}

async function uploadAndProcess() {
  const input = document.getElementById("pdf-file");
  const out = document.getElementById("upload-output");
  if (!input.files || !input.files.length) {
    out.textContent = "Select a local PDF file first.";
    return;
  }
  const fd = new FormData();
  fd.append("file", input.files[0]);
  try {
    out.textContent = "Parsing PDF...";
    const parsed = await api("/api/v1/documents/parse", { method: "POST", body: fd });
    const mode = document.getElementById("routing-mode").value;
    const processed = await api("/api/v1/invoices/process", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_id: parsed.document_id,
        local_only: true,
        policy: { mode, allow_unknown_cost: true, allow_escalation: true, max_attempts: 2 },
      }),
    });
    out.textContent = JSON.stringify({ parsed_status: parsed.status, document_id: parsed.document_id, trace: processed.trace }, null, 2);
    await refreshAll();
  } catch (err) {
    out.textContent = "Error: " + err.message;
  }
}

refreshAll();
</script>
</body>
</html>
"""


def render_dashboard_html() -> str:
    return DASHBOARD_HTML
