# NeuroRoute Final Architecture

**Release Scope:** Local MVP Release Candidate with documented external/production limitations  
**Primary Runtime Mode:** Local Loopback Modular Monolith (`NEUROROUTE_AUTH_MODE=local`)

---

## 1. Architectural Principles

1. **Workload Separation:** The core AI gateway (`providers/`, `execution/`, `costs/`, `routing/`, `optimization/`, `dashboard/`) is decoupled from invoice-specific logic (`documents/`, `invoices/`, `validation/`, `adaptive/`). New enterprise workloads can plug into `ExecutionService`, `routing.service.run()`, `ExecutionHistory`, and `OptimizationService` without importing invoice schemas.
2. **Completion vs. Verification:** Task execution (`queued` / `running` / `completed` / `failed`) is strictly separated from domain quality (`VERIFIED` / `REVIEW_REQUIRED` / `REJECTED`) and ordinal confidence (`verification-v1`).
3. **Mode Isolation (`local` vs. `remote`):**
   - `local` mode mounts full loopback APIs (`/api/v1/documents/parse`, `/providers`, `/inference`, `/invoices/*`), optional LangGraph review workflows (`NEUROROUTE_WORKFLOWS_ENABLED=true`), and the optional MVP dashboard + analytics + agentic optimization routes (`NEUROROUTE_DASHBOARD_ENABLED=true`).
   - `remote` mode (`NEUROROUTE_AUTH_MODE=remote`) strips OpenAPI/docs and all local business, workflow, optimization, and dashboard routes via an explicit allowlist (`/health`, `/api/v1/health`, and opt-in `/api/v1/uploads*` + `/api/v1/documents/{id}` only when `NEUROROUTE_REMOTE_UPLOADS_ENABLED=true`).
4. **No Silent Policy Mutation:** The LangGraph Agentic Optimization workflow analyzes execution history, simulates counterfactual policy changes, pauses at human approval (`WAITING_FOR_APPROVAL`), and records advisory decisions (`applied_to_production=False`).

---

## 2. System Component Diagram

```mermaid
flowchart TB
    Human["Operator / Technical Evaluator"] -->|HTTP Loopback :8000| UI["MVP Web Dashboard (/dashboard)"]
    Host["Local MCP Client"] -->|STDIO| MCP["Local STDIO MCP (5 core tools + optional neuroroute_get_analytics)"]
    Host -->|STDIO / Streamable HTTP :8001| DemoMCP["NR-019 Isolated Synthetic Demo MCP (2 tools)"]
    Grants["Private SQLite Single-Use Grants"] -->|Consumed before sensitive MCP calls| MCP

    subgraph Monolith["NeuroRoute Modular Monolith (backend/neuroroute)"]
        UI --> DashAPI["Dashboard, Analytics & Demo APIs"]
        MCP -->|Loopback HTTPX| API["FastAPI v1 Gateway"]
        API --> Intake["Bounded PDF Intake (pypdf worker + selective CPU PaddleOCR)"]
        Intake --> DocStore["Process-Local DocumentStore (TTL 600s, max 8)"]
        API --> Invoices["Invoice Extraction, Evidence Binding & Financial Validation"]
        Invoices --> Adaptive["Adaptive Planner (invoice-v1 / routing-v2) & Confidence (verification-v1)"]
        API --> Router["Cost-Aware Router (COST_FIRST / QUALITY_FIRST / FIXED_MODEL)"]
        Router --> Gateway["ExecutionService (CapacityLimiter, JSON Schema validation)"]
        Gateway --> Providers["LocalOllama (loopback) / GroqCloud / Mock"]
        API --> Workflows["LangGraph Invoice Review Workflow (InMemorySaver)"]
        API --> History["ExecutionHistory Ring Buffer (sanitized telemetry)"]
        History --> OptGraph["LangGraph Agentic Optimization Workflow (Analyze -> Simulate -> Approve)"]
    end

    subgraph RemoteOptIn["Opt-In Remote Persistence & Auth (CI-Verified, Disabled in Local MVP)"]
        RemoteAuth["Auth0 RFC 9068 RS256 TokenVerifier + JWKS Cache"]
        DB[("Supabase PostgreSQL (Forced RLS, SKIP LOCKED Queue, AsyncPostgresSaver)")]
        Storage[("Private Supabase Storage (invoice-quarantine)")]
        Worker["Bounded Async Worker (nr_worker)"]
        RemoteAuth --> DB
        Worker <--> DB
        Worker --> Storage
    end
```

---

## 3. Package Inventory (`backend/neuroroute/`)

| Package | Purpose | Key Contracts / Entry Points |
|---|---|---|
| `main.py`, `__main__.py`, `mvp.py` | App factory, local/remote lifecycle, and `python -m neuroroute.mvp` launcher | `create_app()`, `lifespan()`, `remote_lifespan()` |
| `core/` | Environment `Settings`, base `Contract`, redacting `JsonFormatter` | `Settings`, `Contract`, `FiniteDecimal`, `CurrencyCode` |
| `api/` | FastAPI routers for health, documents, inference, invoices, workflows, uploads, dashboard/analytics/optimization | `health`, `documents`, `inference`, `invoices`, `workflows`, `uploads`, `dashboard` |
| `documents/` & `documents/ocr/` | Bounded PDF upload intake, subprocess `pypdf` worker, selective `pypdfium2` + `PaddleOCR` (`PP-OCRv6_small`) | `parse_upload()`, `DocumentStore`, `ParsedDocument` |
| `invoices/` | Extraction prompts, JSON Schema, literal citation binding, normalization, adaptive/static orchestration | `extract_invoice()`, `process()`, `ProcessRequest` |
| `validation/` | Independent source indexing (`Source`), Babel currency arithmetic (`ROUND_HALF_UP`), `verification-v1` confidence | `validate_invoice()`, `assess_verification()`, `VerificationConfidence` |
| `adaptive/` | `invoice-v1` deterministic complexity estimator and `routing-v2` declarative DAG planner | `estimate_complexity()`, `plan_invoice()`, `ExecutionPlan` |
| `execution/` & `costs/` | Task lifecycle metadata, decimal cost contract, bounded in-memory telemetry ledger & aggregator | `TaskExecutionMetadata`, `CostMeasurement`, `ExecutionHistory`, `AnalyticsSummary` |
| `providers/` | Shared async `ExecutionService`, `Draft202012Validator`, `LocalOllama` (loopback-only), `GroqCloud` | `ExecutionService`, `Inference`, `Completion` |
| `routing/` | `Catalog`, `RoutingPolicy`, eligibility filters, budget reservation, bounded 2-attempt cascade | `decide()`, `run()`, `Verdict` |
| `workflows/` | LangGraph invoice human-review state graph (`InMemorySaver` local, `AsyncPostgresSaver` remote durable) | `WorkflowService`, `DurableWorkflows` |
| `optimization/` | LangGraph agentic optimization workflow (analyze history, find inefficiencies, simulate, human interrupt) | `OptimizationService`, `analyze_executions()`, `simulate_policy_impact()` |
| `dashboard/` | Lightweight HTML/CSS/JS MVP UI and read-only benchmark snapshot loader | `render_dashboard_html()`, `load_benchmark_snapshots()` |
| `mcp/` & `mcp_server.py` | Local STDIO MCP server (5 core tools + opt-in `neuroroute_get_analytics`), allowlisted filesystem, SQLite grants | `create_server()`, `approval_cli`, `Config` |
| `hackathon/` | Standalone synthetic demo MCP server (`STDIO` + `Streamable HTTP`) and CLI (`demo all`, `benchmark`, `serve`, `live-local`) | `run_fixture()`, `create_http_app()` |
| `security/` | Auth0 RFC 9068 JWT verifier, bounded JWKS cache, `AuthorizationPolicy` | `TokenVerifier`, `KeyCache`, `require_scopes()` |
| `database/` & `worker.py` | Async `psycopg_pool` RLS context, private Supabase Storage HTTPX client, `SKIP LOCKED` worker, checkpoints | `resources()`, `DurableWorkflows`, `worker.main()` |
| `benchmarking/` | Synthetic `invoice-v1-seed-8007` generator, `Mock` adapter, paired runner, scorer, bootstrap, DocILE preflight, risk–coverage | `experiment()`, `report()`, `DocileSplit`, `risk_coverage()` |
| `quality/` | Reserved placeholder package (`__init__.py`) | — |
