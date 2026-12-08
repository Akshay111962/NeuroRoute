# NeuroRoute Final Demonstration Runbook

This runbook demonstrates the completed local NeuroRoute MVP using **zero external API keys, zero GPU requirements, zero Docker/Supabase dependencies, and zero private invoice documents**.

> **Simulation Disclosure:** Scenarios marked `DETERMINISTIC_SIMULATION` use real PDF generation (`pypdf`), real bounded PDF parsing (`parse_upload`), real evidence/financial validation, real adaptive/cost routing, real `verification-v1` confidence scoring, and real LangGraph human-review workflows paired with the scripted `Mock` provider and synthetic USD tariffs (`simulation-v1`). No live provider billing or real-world accuracy claim is made.

---

## Prerequisites

From the repository root (`D:\NeuroRoute` on Windows) with the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip check
```

If setting up from scratch in a clean environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,mcp,workflow,benchmark]"
```

---

## Part 1 — Interactive Web Dashboard Demonstration (Recommended)

1. Start the local MVP server (enables workflows + dashboard + analytics + agentic optimization on loopback `127.0.0.1:8000`):

```powershell
.\.venv\Scripts\python.exe -m neuroroute.mvp
```

2. Open [http://127.0.0.1:8000/dashboard](http://127.0.0.1:8000/dashboard) in a local browser.
3. Walk through the end-to-end platform loop directly in the UI:
   - **Step A — Low-Cost First-Pass Verification:** Click **Demo: Low-Cost Pass**.
     - *Observed:* Fixture `syn-017` is parsed by the bounded PDF worker, routed via `COST_FIRST` to `groq:fixture-small`, achieves `VERIFIED` validation and `HIGH` confidence in **1 attempt**, `COMPLETED`, `0.000862` simulated USD (`provider_billing_performed=false`).
   - **Step B — Quality-Gated Cascade Repair:** Click **Demo: Cascade Repair**.
     - *Observed:* Fixture `syn-015` first goes to `fixture-small`, which omits `invoice_number`. Validation flags the recoverable omission (`LOW` confidence, `retry_recommended=true`), escalating once to `fixture-large`, which extracts the grounded field and achieves `VERIFIED` / `COMPLETED` in **2 attempts** (`0.003185` simulated USD).
   - **Step C — Human-in-the-Loop Review Pause & Decision:** Click **Demo: Human Review**.
     - *Observed:* Fixture `syn-014` fails `invoice_number` extraction on both attempts. Validation returns `REVIEW_REQUIRED`, and the LangGraph workflow pauses at `WAITING_FOR_REVIEW`.
     - In the **Human Review Queue** panel, inspect the non-passing findings (`source:invoice_number`), then click **Accept for Manual Use** (or **Reject**).
     - *Observed:* Workflow transitions to `HUMAN_ACCEPTED` (or `REJECTED`) **without re-running model inference** (`total_attempts` remains `2`), preserving the automated validation verdict.
   - **Step D — Telemetry, Cost & Quality Inspection:** Inspect the KPI cards, **Execution Status & Routing Decisions**, **Provider/Model Usage/Latency**, **Quality Evaluation**, **Offline Benchmark Comparison** (NR-020.4 & NR-021.2 snapshots + NR-021.3.2 `BLOCKED 0/8 gates`), and **Execution History** table.
   - **Step E — Agentic Optimization Workflow (LangGraph):** Click **Run Agentic Optimization**.
     - *Observed:* The optimization graph executes `analyze_history -> identify_inefficiencies -> recommend_policy -> simulate_impact -> human_approval`, detects `UNPRODUCTIVE_RETRIES` from the `human_review` run, runs a non-mutating `COUNTERFACTUAL_SIMULATION`, and pauses at `WAITING_FOR_APPROVAL`.
     - Click **Approve Advisory** (or **Reject**) to record the decision. Confirm `applied_to_production=false` (live routing policies are never silently modified).

---

## Part 2 — Standalone Synthetic Streamable HTTP MCP Demo (NR-019)

Run the self-contained MCP client + Streamable HTTP server demo in one command:

```powershell
.\.venv\Scripts\python.exe -m neuroroute.hackathon demo all
```

Expected output covers:
- `transport`: `"streamable-http"`
- `tools`: `["neuroroute_demo_list_scenarios", "neuroroute_demo_run_scenario"]`
- Three scenario reports (`low_cost_success`, `escalation_success`, `human_review`) with `mode: "DETERMINISTIC_SIMULATION"` and `provider_billing_performed: false`.

To start the standalone MCP server for external inspection:

```powershell
.\.venv\Scripts\python.exe tools/nr019_demo_mcp.py --transport streamable-http --host 127.0.0.1 --port 8001
```

---

## Part 3 — Local STDIO MCP Server with Opt-In Analytics & Single-Use Grants

With the local MVP server running on `http://127.0.0.1:8000`:

1. Start the STDIO MCP adapter with opt-in read-only analytics enabled:

```powershell
.\.venv\Scripts\python.exe -m neuroroute.mcp_server --analytics
```

2. Available tools:
   - Core 5 tools: `neuroroute_health`, `neuroroute_list_providers`, `neuroroute_parse_invoice_pdf`, `neuroroute_start_invoice_workflow`, `neuroroute_get_workflow_status` (sensitive operations require single-use expiring SQLite terminal grants via `python -m neuroroute.mcp.approval_cli authorize ...`).
   - Opt-in analytics tool: `neuroroute_get_analytics` (read-only sanitized aggregate telemetry from `/api/v1/analytics/summary`).

*(Note: Live external assistant host connections such as Codex remain suspended under NR-014/NR-015 security decisions.)*

---

## Part 4 — Offline Paired Benchmark & Confidence Risk–Coverage Replay

Read existing frozen synthetic simulation outputs under `artifacts/benchmarks/nr0204/` and `artifacts/benchmarks/nr0212/`, or replay to fresh ignored directories:

```powershell
$env:NEUROROUTE_OCR_MODE = "disabled"
.\.venv\Scripts\python.exe -m neuroroute.benchmarking dry-run --config configs/adaptive-benchmark.json
.\.venv\Scripts\python.exe -m neuroroute.benchmarking mock --config configs/adaptive-benchmark.json --out artifacts/benchmarks/demo-replay
.\.venv\Scripts\python.exe -m neuroroute.benchmarking score --data data/benchmark/pilot --out artifacts/benchmarks/demo-replay
.\.venv\Scripts\python.exe -m neuroroute.benchmarking.confidence_report --source artifacts/benchmarks/demo-replay --out artifacts/benchmarks/demo-confidence
```

---

## Part 5 — Optional Live Local Ollama Smoke (Only If Ollama & Model Are Installed)

If an authorized local Ollama server and a structured-output model (16K context) are provisioned later:

```powershell
$env:OLLAMA_NO_CLOUD = "1"
$env:NEUROROUTE_OLLAMA_MODEL = "<installed-local-tag>"
.\.venv\Scripts\python.exe tools/smoke_invoice.py
```

Or run the isolated hackathon live-local command:

```powershell
.\.venv\Scripts\python.exe -m neuroroute.hackathon live-local low_cost_success --model <installed-local-tag>
```
