# NeuroRoute Release Readiness Matrix

**Snapshot Date:** 7 December 2026 (`2026-12-07`)  
**Release Classification:** **MVP READY WITH DOCUMENTED LIMITATIONS** (Local Loopback MVP Release Candidate)

---

## 1. Feature Completion & Readiness Matrix

| Component | Classification | Evidence Summary |
|---|---|---|
| **AI Gateway (`providers/`, `execution/`, `api/inference.py`)** | **IMPLEMENTED AND VERIFIED (Mocks)** | Unified `Inference`/`Completion`, `ExecutionService`, `Draft202012Validator`, `CapacityLimiter(2)`, timeouts, safe errors, and `ExecutionHistory` ledger pass `backend/tests`. Live Ollama/Groq unverified. |
| **Intelligent Routing & Adaptive Planner (`routing/`, `adaptive/`)** | **IMPLEMENTED AND VERIFIED (Mocks)** | `COST_FIRST`, `QUALITY_FIRST`, `FIXED_MODEL`, privacy/budget/capability filters, 2-attempt escalation, `invoice-v1` complexity, and `routing-v2` DAG verified in tests & NR-020.4 simulation. |
| **Cost Intelligence (`costs/`, `execution/history.py`, `benchmarking/`)** | **IMPLEMENTED AND VERIFIED (Simulation / Offline)** | Decimal token/tariff estimates, retry cost, total task cost, cost per accepted/exact task, strict separation of `simulated_tariff`, `observed_usage_estimate`, and `unknown` local compute cost. |
| **Quality Evaluation & Financial Validation (`validation/`)** | **IMPLEMENTED AND VERIFIED (Synthetic)** | Evidence literal binding, table row alignment, Babel `ROUND_HALF_UP` financial arithmetic, `VERIFIED`/`REVIEW_REQUIRED`/`REJECTED` verdicts, and `verification-v1` ordinal confidence pass all tests. |
| **Agentic Optimization (`optimization/`)** | **IMPLEMENTED AND VERIFIED (Local)** | LangGraph workflow (`analyze_history -> identify_inefficiencies -> recommend_policy -> simulate_impact -> human_approval -> record_decision`) pauses at `WAITING_FOR_APPROVAL`, simulates counterfactuals, and enforces `applied_to_production=False`. |
| **Local STDIO MCP & Opt-In Analytics (`mcp/`, `mcp_server.py`)** | **IMPLEMENTED AND VERIFIED (Local Offline)** | 5 core tools + single-use expiring SQLite terminal grants (`approval_cli.py`) + opt-in `neuroroute_get_analytics` tool pass offline/Inspector tests. External assistant hosts remain **BLOCKED** (Codex suspended). |
| **Synthetic Streamable HTTP MCP Demo (`hackathon/`)** | **IMPLEMENTED AND VERIFIED (Simulation)** | `neuroroute.hackathon demo all` passes all 3 synthetic fixtures (`low_cost_success`, `escalation_success`, `human_review`) over Streamable HTTP. |
| **Invoice Pipeline & LangGraph Review (`documents/`, `invoices/`, `workflows/`)** | **IMPLEMENTED AND VERIFIED (CPU OCR + Mocks)** | Bounded PDF parsing, selective CPU PaddleOCR, structured extraction, validation, and LangGraph review pause/resume (`ACCEPT_FOR_MANUAL_USE` / `REJECT` without re-running inference) verified. |
| **Lightweight Web Dashboard (`dashboard/`, `api/dashboard.py`, `mvp.py`)** | **IMPLEMENTED AND VERIFIED (Local Loopback)** | Opt-in local UI (`/dashboard`, `GET /` redirect) covering all 12 required operational/demo/review/benchmark/optimization panels; excluded from default and `remote` modes. |
| **Remote Auth & PostgreSQL/Storage (`security/`, `database/`, `supabase/`, `worker.py`)** | **IMPLEMENTED AND CI-VERIFIED (Offline / Disposable)** | Auth0 RFC 9068 verifier verified offline; PostgreSQL RLS (66 pgTAP), `SKIP LOCKED` worker, `AsyncPostgresSaver`, and private Storage passed on disposable GitHub Actions Supabase stack. Live hosted services unverified. |
| **NR-021.3 Independent Ablation (`NR-021.3*`)** | **BLOCKED (0/8 Gates)** | Preregistration (`NR-021.3.1`) and readiness matrix (`NR-021.3.2`) preserved; blocked by missing dataset rights, blinded truth, installed generative models, runtime, and RAM headroom. |
| **Remote 4-Tool MCP, Browser Portal, Public Deployment, React SPA, Billing** | **NOT REQUIRED FOR LOCAL MVP / PLANNED** | Explicitly deferred per NR-016 roadmap and local MVP scope. |

---

## 2. Final Release Verdict

**Classification:** **MVP READY WITH DOCUMENTED LIMITATIONS**

- **Ready for Technical Evaluation Today:** Local loopback API, `python -m neuroroute.mvp` Web Dashboard (`/dashboard`), LangGraph invoice human-review and Agentic Optimization workflows, local STDIO MCP (with single-use grants & opt-in analytics), NR-019 Streamable HTTP MCP demo (`python -m neuroroute.hackathon demo all`), and offline benchmark/confidence replay (`477` passing backend tests, `pip check` clean).
- **Not Production-Ready:** Live model inference (`Ollama`/`Groq`), independent real-invoice accuracy/cost claims (`NR-021.3.2` blocked), external assistant host enforcement (`NR-014`/`NR-015` blocked), and public remote OAuth/Supabase deployment remain unverified and intentionally gated off.
