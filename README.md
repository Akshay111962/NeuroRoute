# NeuroRoute

**MVP Release Candidate (Local Mode) · NR-021.3.2 Blocked (0/8 independent gates).** NeuroRoute is a Hybrid AI Task Delegation and Inference Optimization Platform that reduces the total cost of successfully completed AI tasks subject to quality, reliability, privacy, and latency constraints. Financial invoice extraction with field-level source evidence is its first workload.

> See [FINAL_ARCHITECTURE.md](docs/FINAL_ARCHITECTURE.md), [FINAL_DEMO_RUNBOOK.md](docs/FINAL_DEMO_RUNBOOK.md), [FINAL_VERIFICATION.md](docs/FINAL_VERIFICATION.md), [KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md), and [RELEASE_READINESS.md](docs/RELEASE_READINESS.md) for the complete MVP release-candidate documentation.

**NR-018 · closeout passed.** GitHub Actions verified the migrations, owner policies and private Storage on a disposable Supabase stack. [Setup and API](docs/decisions/NR-018-persistence-ownership.md) · [Verification](docs/decisions/NR-018-verification.md#github-actions-closeout)

**NR-017 · API authentication verified offline.** Local mode remains the default. By default, remote mode exposes only public and scope-protected health checks. [Configuration and limitations](docs/decisions/NR-017-api-authentication.md)

NeuroRoute is an AI task execution platform under development. Its goal is to reduce the cost of successful tasks while preserving quality, reliability, and latency. Its first application is invoice extraction with field-level source evidence.

**NR-016 · Public remote MCP design only.** The proposal covers authenticated access, secure browser uploads and durable invoice workflows. No remote endpoint is available. [Architecture and roadmap](docs/decisions/NR-016-public-mcp-architecture.md) · [Security](docs/decisions/NR-016-security-design.md) · [Technology and costs](docs/decisions/NR-016-technology-research.md)

**NR-015 · Codex integration suspended.** Stable 0.174.0 and the installed alpha produced identical offline tool inventories. Neither established the full permissions of nested or delegated tools. Keep NeuroRoute disconnected. [Stable compatibility assessment](docs/decisions/NR-015-stable-host-assessment.md)

**NR-014 · Host security blocked.** An isolated Codex diagnostic declared execution and delegation tools despite disabled flags. The complete runtime inventory and human approval behavior remain unverified. Keep NeuroRoute disconnected. [Mock-only checks, evidence and stop conditions](docs/decisions/NR-014-host-verification.md)

**NR-013 · MCP security.** PDF uploads, workflow starts and individual field disclosures require separate, single-use terminal grants. The isolated Codex example requests human approval for all five tools. **Host security remains blocked** until runtime restrictions and real denial behavior are verified. [Security matrix, CLI and current runbook](docs/decisions/NR-013-security-remediation.md)

**NR-012 · Offline approval testing.** A synthetic demo measures tool dispatches, API requests and mock provider calls. No human approval or denial was observed. [Historical evidence](docs/decisions/NR-012-assistant-verification.md)

**NR-011 · Local MCP adapter.** Five tools can query a running NeuroRoute API, parse an approved PDF, start a local-only workflow and inspect its status. Verified with MCP Inspector and synthetic tests. [Setup, tool contracts and host approval settings](docs/decisions/NR-011-mcp-integration.md)

**NR-010 · Optional invoice review workflow.** A local LangGraph workflow can pause for a human decision after routed processing. It preserves the original extraction and validation. [Enable the workflow](#review-an-invoice-workflow)

**NR-009 · Local evaluation readiness.** The benchmark supports local model discovery, authorized annotations and paired evaluation. Live inference is blocked by missing models and invoices. [Setup, measurements and permissions](docs/decisions/NR-009-live-local-evaluation.md)

**NR-008 · Paired invoice evaluation.** NeuroRoute reads PDFs, supports selective OCR, routes extraction under explicit privacy and spending policies, and checks evidence and arithmetic. The benchmark compares four strategies against independent answers. The pilot used real PDF processing and CPU OCR with scripted inference and synthetic tariffs.

## MVP Web Dashboard & Agentic Optimization

Launch the complete local MVP (FastAPI gateway, LangGraph invoice review, execution telemetry ledger, Agentic Optimization workflow, and browser dashboard) on loopback:

```powershell
.\.venv\Scripts\python.exe -m neuroroute.mvp
```

Open [http://127.0.0.1:8000/dashboard](http://127.0.0.1:8000/dashboard). Setting `NEUROROUTE_WORKFLOWS_ENABLED=true` and `NEUROROUTE_DASHBOARD_ENABLED=true` with `python -m neuroroute` enables the same local UI and APIs. Both stay disabled by default and are strictly excluded when `NEUROROUTE_AUTH_MODE=remote`.

- **Dashboard capabilities:** Overview KPIs, execution status, provider/model usage, separated cost views (`DETERMINISTIC_SIMULATION` vs estimated vs unknown local compute cost), routing decisions, latency, `verification-v1` quality/confidence, local PDF upload & processing, live LangGraph human review (`ACCEPT_FOR_MANUAL_USE` / `REJECT`), offline NR-020.4/NR-021.2 benchmark snapshots, execution history, and the LangGraph **Agentic Optimization** workflow (analyzes execution history, simulates counterfactual policy impact, pauses at `WAITING_FOR_APPROVAL`, and records advisory decisions without silently modifying live policies).
- **Opt-in MCP analytics:** Pass `--analytics` (`python -m neuroroute.mcp_server --analytics`) or set `NEUROROUTE_MCP_ANALYTICS_ENABLED=true` to add the read-only `neuroroute_get_analytics` tool alongside the five core STDIO tools.

## Hackathon MCP demo

Install the existing MCP and workflow extras, then run the self-contained Streamable HTTP demo.

```sh
python -m pip install -e ".[mcp,workflow]"
python -m neuroroute.hackathon demo all
```

This command uses the official Python SDK on both sides of an in-process HTTP connection. It renders synthetic PDFs, extracts their text, routes scripted model responses, verifies evidence and arithmetic, and returns JSON reports. It requires no provider credentials, GPU, Docker or Supabase.

| Scenario | Demonstrated outcome |
| --- | --- |
| `low_cost_success` | Fixture 17 verifies on the first attempt |
| `escalation_success` | In fixture 15 the smaller model omits the invoice number and the stronger model verifies it |
| `human_review` | In fixture 14 neither model recovers the invoice number and the workflow pauses |

Start the standalone synthetic server with either transport.

```sh
python tools/nr019_demo_mcp.py --transport stdio
python tools/nr019_demo_mcp.py --transport streamable-http --host 127.0.0.1 --port 8001
```

The HTTP endpoint is `http://127.0.0.1:8001/mcp`. Non-loopback hosting requires an explicit hostname allowlist via `--allow-host`. This synthetic service runs independently of the production API. It passes generated PDF bytes to the existing parser through an internal ASGI client. Its in-memory app uses only the existing scripted provider.

| Tool | Input | Output |
| --- | --- | --- |
| `neuroroute_demo_list_scenarios` | Empty object | The three synthetic fixtures |
| `neuroroute_demo_run_scenario` | One required `scenario` enum value | Invoice fields and evidence, validation checks, model sequence, routing reasons, simulated tokens and costs, demonstration latency and review status |

The demo reports a review pause and discards the ephemeral workflow when the report returns. Private remote operations and persistent approvals remain proposed.

The separate `python -m neuroroute.hackathon serve --protected` command supports NR-017 bearer checks with `NEUROROUTE_AUTH_MODE=remote`, a canonical HTTPS audience ending in `/mcp` and scope `demo:run`. It binds loopback and serves SDK resource metadata for the configured host. Its tests use a simulated issuer.

For an explicitly authorized Ollama model already installed on this machine, run `python -m neuroroute.hackathon live-local low_cost_success --model MODEL_NAME`. This separate CLI command uses the loopback adapter and reports actual token usage when supplied. Compute cost remains unknown. Local model errors produce no scripted result. The MCP tool always uses scripted responses and accepts no model, prompt, URL, path or private document input.

`python -m neuroroute.hackathon benchmark` runs the NR-008 comparison on these three text PDFs. It prices approximate mock token counts with synthetic tariffs and sums all attempts. The cascade averaged 0.002297 simulated USD per task versus 0.001922 for the fixed stronger model. Both matched two of three invoices. [Execution evidence and limits](docs/decisions/NR-019-hackathon-mcp-mvp.md)

## The problem

An invoice can pass a schema check even when the extracted total comes from the wrong line. If a second attempt fixes that error, both calls contribute to the cost of the usable invoice. Teams comparing providers need to know which results met their acceptance criteria and how much they spent to get those results.

## Proposed approach

NeuroRoute traces fields to printed text and distinguishes a missing tax from a printed `0.00`. When a layout establishes the financial relationships, it compares the printed amounts with decimal calculations. Future evaluation will measure performance against reference invoices.

The longer-term objective is to compare execution strategies using the total cost of all attempts, the number of tasks that meet the quality criteria, and the latency and reliability of each strategy. Keeping those measurements independent of invoice fields will let future agents and industry workloads reuse the same execution model.

## Run locally

Use **Python 3.11 or later** and run these commands from the repository root. The `test` extra installs the tools used by the backend suite.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m neuroroute
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m neuroroute
```

Open [the local health endpoint](http://127.0.0.1:8000/health). A running instance returns HTTP 200 with `{"status":"ok"}`. The service binds to loopback. Press Ctrl+C in the server terminal to stop it.

### Environment configuration

Defaults work for local development. To override them, copy [.env.example](.env.example) to `.env` in the repository root, edit the values, and restart the server. Variables set in the process environment take precedence over the file.

| Variable | Default | Accepted values |
| --- | --- | --- |
| `NEUROROUTE_WORKFLOWS_ENABLED` | `false` | `true` or `false` (local mode) |
| `NEUROROUTE_DASHBOARD_ENABLED` | `false` | `true` or `false` (local mode only; mounts `/dashboard`, `/api/v1/analytics/*`, `/api/v1/optimization/*`, `/api/v1/dashboard/*`) |
| `NEUROROUTE_PORT` | `8000` | Integer from 1 through 65535 |
| `NEUROROUTE_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `NEUROROUTE_PDF_MAX_BYTES` | `10485760` (10 MiB) | 1–52428800 bytes per file |
| `NEUROROUTE_PDF_MAX_PAGES` | `100` | 1–1000 pages per file |
| `NEUROROUTE_PDF_TIMEOUT_SECONDS` | `15` | Positive, up to 300 seconds, applied separately to upload and parsing |
| `NEUROROUTE_OCR_MODE` | `auto` | `auto`, `disabled`, or `force`; overridable per request |
| `NEUROROUTE_OCR_MODEL_ROOT` | `.ocr-models` | Local directory containing the prepared detection and recognition models |
| `NEUROROUTE_OCR_DEVICE` | `cpu` | `cpu` or `gpu:0` with a compatible GPU runtime |
| `NEUROROUTE_OCR_DPI` | `300` | 72–600 DPI |
| `NEUROROUTE_OCR_MAX_DIMENSION` | `5000` | 128–10000 pixels per side |
| `NEUROROUTE_OCR_MAX_PIXELS` | `12000000` | 16384–30000000 pixels per page |
| `NEUROROUTE_OCR_MAX_PAGES` | `8` | 1–32 OCR pages per document |
| `NEUROROUTE_OCR_TIMEOUT_SECONDS` | `90` | Positive, up to 300 seconds for the entire OCR worker |
| `NEUROROUTE_DOCUMENT_TTL_SECONDS` | `600` | 0–3600 seconds. Zero disables retention and ID-based extraction |
| `NEUROROUTE_OLLAMA_MODEL` | Unset | Installed local text model tag, required only for extraction |
| `NEUROROUTE_OLLAMA_PORT` | `11434` | 1–65535 on IPv4 loopback |
| `NEUROROUTE_OLLAMA_TIMEOUT_SECONDS` | `90` | Positive, up to 300 seconds for preflight and inference |
| `NEUROROUTE_VALIDATION_TOLERANCE_MINOR_UNITS` | `0` | Inclusive arithmetic tolerance of 0–5 currency minor units |

### Available API endpoints

The inventory below applies to local mode. With `NEUROROUTE_AUTH_MODE=remote` and uploads disabled, only `GET /health` and `GET /api/v1/health` exist. The latter requires a verified bearer token with `service:read`. See the [required issuer settings](docs/decisions/NR-017-api-authentication.md#configuration).

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Stable liveness probe |
| GET | `/api/v1/health` | Same probe under the versioned API, listed in OpenAPI |
| POST | `/api/v1/documents/parse` | Upload one PDF in the multipart field `file` |
| GET | `/api/v1/providers` | Configuration and default-model capabilities |
| POST | `/api/v1/inference` | Explicit provider and model inference |
| POST | `/api/v1/invoices/extract` | Extract from a recent document UUID, optionally selecting pages |
| POST | `/api/v1/invoices/validate` | Check a completed extraction against the same cached document |
| POST | `/api/v1/invoices/process` | Route, extract, validate and optionally escalate once |
| POST | `/api/v1/workflows/invoices/start` | Start processing and wait for completion or review, when enabled |
| GET | `/api/v1/workflows/{workflow_id}` | Retrieve status, review details and result, when enabled |
| POST | `/api/v1/workflows/{workflow_id}/resume` | Submit a review decision, when enabled |
| POST | `/api/v1/workflows/{workflow_id}/cancel` | Cancel a paused review, when enabled |
| GET | `/openapi.json` | Machine-readable API definition |
| GET | `/docs` | Interactive Swagger UI |
| GET | `/redoc` | ReDoc API reference |

### Parse a PDF

With the server running, use the file picker in `/docs` or run this PowerShell command with a local PDF.

```powershell
curl.exe -F "file=@invoice.pdf;type=application/pdf" http://127.0.0.1:8000/api/v1/documents/parse
```

The following excerpt shows the original NR-002 response fields for a digital page and an image-only page with OCR disabled.

```json
{
  "document_id": "d8f1f530-3102-4e10-8daa-5925ff27d692",
  "metadata": {"Title": "Synthetic invoice", "Producer": "pypdf"},
  "page_count": 2,
  "character_count": 12,
  "status": "PARTIALLY_EXTRACTED",
  "pages": [
    {"page_number": 1, "text": "Total $12.30", "character_count": 12, "status": "TEXT_EXTRACTED"},
    {"page_number": 2, "text": "", "character_count": 0, "status": "OCR_REQUIRED"}
  ]
}
```

Keep the returned `document_id` for extraction. Each parse creates a fresh ID and closes the upload. Encrypted or corrupt PDFs return HTTP 422. [PDF limits and error codes](docs/decisions/NR-002-pdf-processing.md)

### Enable local OCR

From the repository root, install the optional CPU stack and fetch the two official model archives once. The model-preparation command requires network access. Inference uses the local model directories. On Windows, PaddlePaddle also initializes a cache in the service account's user profile.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test,ocr]"
.\.venv\Scripts\python.exe tools/prepare_ocr_models.py
.\.venv\Scripts\python.exe tools/smoke_ocr.py
```

Start the service as above. Submit the same multipart `file` field with an optional query parameter, such as `POST /api/v1/documents/parse?ocr_mode=force`. In `auto` mode, the service selects pages with missing or unreadable native text, plus pages where native text coexists with a large painted image. Use `disabled` for native-only parsing and `force` to attempt OCR on all pages within the configured budgets.

Read `pages[].text` for the canonical page text and `extraction_method` for its source. OCR blocks may carry recognition confidence and pixel boxes measured from the rendered image's top-left corner. Look at `ocr_status` and `warnings` for skipped pages, resource limits, or failures. Digital pages continue to work without the OCR extra. A confidence score describes model recognition; invoice accuracy requires independent evaluation. [OCR contract and decision](docs/decisions/NR-003-ocr-engine.md)

### Extract invoice fields locally

1. Install [Ollama](https://ollama.com/download) and an on-device text model supporting structured output and a 16,384-token context. Disable cloud features on the Ollama server with `OLLAMA_NO_CLOUD=1` and restart it. Check installed tags with `ollama list`.
2. Set `NEUROROUTE_OLLAMA_MODEL` in the project's `.env` to the exact installed tag. Restart NeuroRoute. No API key is required.
3. Run `.\.venv\Scripts\python.exe tools/smoke_invoice.py` to check a synthetic example. For the HTTP flow, parse an invoice and use its actual ID in [Swagger UI](http://127.0.0.1:8000/docs).

Example request to `POST /api/v1/invoices/extract`. Omit `pages` to include every page.

```json
{"document_id":"d8f1f530-3102-4e10-8daa-5925ff27d692","pages":[1]}
```

Illustrative response excerpt for the first page above.

```json
{
  "fields": {
    "total_amount": {"status":"FOUND","value":"12.30","evidence":[{"quote":"Total $12.30","page_number":1}]},
    "currency": {"status":"AMBIGUOUS","value":null,"evidence":[{"quote":"Total $12.30","page_number":1}]},
    "tax": {"status":"NOT_FOUND","value":null,"evidence":[]}
  },
  "warnings": ["PAGE_SUBSET"]
}
```

The response also includes the document ID and execution metadata. Check warnings and original evidence before using a result. A match confirms that the text appeared on the cited page. It cannot guarantee that the model assigned the right meaning.

**Privacy and limits.** Use one local server process. It holds up to eight parsed documents in memory for ten minutes by default, even if no model is configured. Anyone with access to the service and an ID can request extraction. Restart, expiry, or eviction requires a new upload. The Ollama adapter sends selected text once to loopback. Use a trusted local Ollama server. Large prompts return HTTP 413 so you can select fewer pages. [Contracts, errors, and limits](docs/decisions/NR-004-structured-invoice-extraction.md)

### Choose a provider

Ollama remains the invoice default. To send invoice text to **Groq Cloud**, set `GROQ_API_KEY`, `GROQ_MODEL`, and `INVOICE_EXTRACTION_PROVIDER=groq` in the ignored local environment file and restart. Only use data approved for external processing. `INVOICE_EXTRACTION_MODEL` overrides the selected provider's default. Keep the service on loopback. Anyone with access can invoke enabled providers.

For general inference, send an explicit model and provider to `POST /api/v1/inference`. Example for a configured Groq account.

```json
{"provider_id":"groq","model_id":"openai/gpt-oss-20b","messages":[{"role":"user","content":"Say hello."}],"max_tokens":256}
```

Illustrative response excerpt.

```json
{"provider_id":"groq","model_id":"openai/gpt-oss-20b","content":"Hello!","finish_reason":"stop","structured_output_used":false}
```

Optional `response_schema` enables independent schema checks. Provider discovery describes configuration without contacting either backend. [Supported models, timeouts and errors](docs/decisions/NR-006-provider-architecture.md)

### Route an invoice

Set `NEUROROUTE_ROUTING_CATALOG` to a trusted JSON catalog and restart. Without configured candidates, routing returns `NO_ELIGIBLE_MODEL`. The default policy permits local execution only, one attempt and known costs. [Catalog, request example and pricing rules](docs/decisions/NR-007-routing-and-escalation.md)

Send the recent document ID and policy to `POST /api/v1/invoices/process`. Read `trace.final_status`, candidate exclusions and attempt costs alongside the validation report. Only a passing validation yields `ACCEPTED`. Cloud routing requires explicit permission, a spending cap and verified tariff bounds. These rules apply to the process endpoint only.

### Validate an extraction

In [Swagger UI](http://127.0.0.1:8000/docs), paste the entire successful extraction response into `POST /api/v1/invoices/validate`. Keep decimal values as JSON strings. The document must still be available in the same process. Validation makes no model call and does not reparse the PDF.

The following partial request assumes the previously illustrated ID and first page. Replace the IDs and fields with your actual extraction.

```json
{
  "document_id": "d8f1f530-3102-4e10-8daa-5925ff27d692",
  "execution": {"task_id": "e5c66bae-a40d-44c3-b16c-620b82fb4ff1", "status": "completed"},
  "fields": {
    "total_amount": {"status":"FOUND","value":"12.30","evidence":[{"quote":"Total $12.30","page_number":1}]}
  },
  "warnings": ["PAGE_SUBSET"]
}
```

Selected response fields for that request.

```json
{
  "outcome": "REVIEW_REQUIRED",
  "requires_human_review": true,
  "checks": [
    {"check_id":"source:total_amount","status":"PASS","actual_value":"12.30"},
    {"check_id":"net_total:total_amount","status":"NOT_CHECKABLE","expected_value":null}
  ]
}
```

The source supports the printed amount. The partial record cannot establish its currency or how it was calculated. A definite contradiction yields `REJECTED`. Only a report with all checks passing yields `VERIFIED`. These outcomes apply to the supported checks. They do not establish authenticity, legal validity, or payment authorization.

**Supported layouts.** The strictest checks require explicit English labels, a headed item table and a tax-exclusive summary. Unresolved adjustments, unknown currencies, incomplete pages and unsupported layouts require review. [Rules, examples and limitations](docs/decisions/NR-005-financial-validation.md)

### Review an invoice workflow

Install `python -m pip install -e ".[test,workflow]"` in the project environment. Set `NEUROROUTE_WORKFLOWS_ENABLED=true`, configure the [routing catalog](#route-an-invoice), and restart the local server. Existing endpoints work independently of LangGraph.

In Swagger UI, submit a recent document ID and routing policy to the workflow start endpoint. If the response says `WAITING_FOR_REVIEW`, inspect the source, findings and allowed actions. Submit `{"action":"REJECT"}` or, when permitted, `{"action":"ACCEPT_FOR_MANUAL_USE"}` to resume. Human acceptance preserves the validation verdict.

Use one trusted local process. Workflows and results disappear on restart. The default review window is 600 seconds and requires the original cached document to remain available. No authentication, transaction authorization or background queue is provided. [Graph, API examples and safety limits](docs/decisions/NR-010-langgraph-workflow.md)

### Connect a local MCP host

Use the [NR-014 offline mock probe](docs/decisions/NR-014-host-verification.md) first. Do not connect a host until its runtime inventory rules out alternate execution and the operator authorizes the session.

Install the optional adapter and workflow in the project environment. In PowerShell, run

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[mcp,workflow]"
$env:NEUROROUTE_WORKFLOWS_ENABLED = "true"
.\.venv\Scripts\python.exe -m neuroroute
```

The standard STDIO entry point is `python -m neuroroute.mcp_server`. For verification, the [isolated example](configs/mcp-demo.example.toml) uses the demo wrapper and mock-only API. Do not run both APIs at once. Sensitive calls require a [terminal grant](docs/decisions/NR-013-security-remediation.md#terminal-grants) in addition to a host prompt. The old environment switch has no effect. PDF parsing also requires an explicitly allowed folder. Tool results can enter the host model's context. Human financial decisions remain in FastAPI.

## Architecture

NeuroRoute is a modular monolith. The HTTP service starts a short-lived native parser for each PDF and a separate OCR worker only when needed. The invoice and execution contracts can also be imported directly from Python.

```mermaid
flowchart TB
    Host["Optional MCP host"] -->|STDIO| Adapter["Five tools, local-only workflows"]
    Operator["Operator terminal"] -->|one exact operation| Grants["Private SQLite grants"]
    Adapter -->|consume before sensitive calls| Grants
    Adapter -->|HTTPX on loopback| Server
    subgraph runtime["Local HTTP service"]
        Entry["Python entry point"] -->|configures| Server["Uvicorn and FastAPI"]
        Server --> Health["Health routes"]
        Server --> Intake["Bounded multipart intake"]
        Intake --> Parser["pypdf worker"]
        Parser --> Pages["Per-page text and status"]
        Parser -->|selected pages| OCR["PDFium and local PaddleOCR"]
        OCR --> Pages
        Pages --> Recent["Recent documents in memory"]
        Server --> Extract["Invoice extraction by document ID"]
        Recent --> Extract
        Extract --> Engine["Explicit provider and model"]
        Server --> Engine
        Server --> Router["Policy and budget checks"]
        Router --> Engine
        Validate -->|eligible second attempt| Router
        Engine --> Ollama["Local Ollama or Groq Cloud"]
        Ollama --> Check["Validate literals against page text"]
        Recent --> Check
        Recent --> Validate["Evidence and financial checks"]
        Validate --> Report["Validation report"]
        Server --> Docs["OpenAPI and API documentation"]
    end
    subgraph contracts["Pydantic contracts"]
        Check --> Invoice
        Invoice --> Validate
        Invoice["Invoice result"] --> Fields["Invoice fields and line items"]
        Fields -->|can cite| Evidence["Source excerpts and page numbers"]
        Invoice --> Task["Task execution metadata"]
        Task -->|can include| Usage["Per-call provider usage"]
        Usage -->|can include| Cost["Reported or estimated cost"]
    end
```

The invoice contract covers identifiers, dates, parties, taxes, charges, payment balances, and line items. Decimal amounts serialize as strings. Task completion and financial correctness are separate assessments. [Architecture and contracts](docs/architecture.md)

### Technology stack

| Area | Implemented | Planned |
| --- | --- | --- |
| Service and contracts | Python, FastAPI, Uvicorn, Pydantic, Pydantic Settings | — |
| Document intake | pypdf, Starlette, python-multipart, AnyIO; optional pypdfium2 and PaddleOCR | Advanced layout analysis |
| Financial validation | Python Decimal, Babel currency precision, deterministic rules | Broader layout and tax support |
| Testing | pytest, HTTPX, AnyIO | Invoice reference cases and workload evaluation |
| Data and background work | PostgreSQL queue (`nr`), LangGraph checkpoints (`nr_checkpoints`), and private Storage (`invoice-quarantine`) verified on hosted Supabase (`neuroroute-prod`) | Live Auth0 OIDC and public deployment |
| AI and agent integrations | Ollama and Groq adapters, structured output, optional LangGraph review & optimization workflows, MCP SDK 2.3.0 over STDIO (with opt-in analytics) and isolated Streamable HTTP demo | Live evaluation, remote MCP and assistant verification |
| Frontend | Lightweight server-served HTML/CSS/JS MVP Dashboard (`/dashboard`, opt-in local mode) | Production React and TypeScript SPA |

### Repository structure

```text
backend/
  neuroroute/
    __main__.py    # Starts the configured server
    mvp.py         # Local MVP launcher (workflows + dashboard enabled on loopback)
    main.py        # FastAPI application factory
    api/           # Health, PDF intake, inference, invoices, workflows, uploads, and opt-in dashboard/optimization
    core/          # Settings, logging, shared validation types
    security/      # JWT verification, JWKS cache and authorization policy
    documents/     # PDF parser, selective OCR, worker lifecycle, and evidence
    invoices/      # Contracts, prompts, evidence, normalization, and extraction
    validation/    # Source checks, financial rules, confidence (verification-v1), and validation reports
    adaptive/      # Rule-based complexity estimator (invoice-v1) and declarative planner (routing-v2)
    execution/     # Task state, execution metadata, and bounded telemetry ledger (ExecutionHistory)
    providers/     # Structured provider interface, Ollama and Groq, usage metadata
    costs/         # Cost measurement contract
    routing/       # Catalog, pricing, eligibility, execution trace and bounded escalation
    benchmarking/  # Frozen datasets, runner, scoring, paired statistics, DocILE preflight, and risk-coverage
    quality/       # Reserved for output evaluation
    database/      # PostgreSQL pools, checkpoints and private storage
    mcp/           # Access controls, tools, SQLite grants, and filtered API results
    mcp_server.py  # Local STDIO entry point (optional --analytics)
    hackathon/     # Isolated NR-019 synthetic demo server & CLI
    optimization/  # Optional LangGraph agentic optimization workflow (analyze -> simulate -> approve)
    dashboard/     # Lightweight MVP dashboard UI and read-only benchmark snapshot loader
    workflows/     # Optional invoice graph, bounded state and manual review
  tests/           # API, configuration, and contract tests
configs/           # Held-out mock benchmark configuration
docs/              # Architecture, roadmap, verification, and workflow
tools/             # OCR model preparation and synthetic OCR and invoice checks
.env.example
.gitignore
pyproject.toml
README.md
```

## Reproduce the pilot

The NR-021.2 confidence evaluation found 23 exact HIGH predictions and three partial LOW predictions on the 28-document synthetic cohort. Two documents produced no prediction. [Risk–coverage results, retry costs and reproduction command](docs/decisions/NR-021.2-confidence-risk-coverage.md)

NeuroRoute also includes a read-only native DocILE preflight. It checks local PDF and annotation pairs and reports aggregate coverage. Verification on authorized DocILE data is **ACCESS_PENDING**. [Adapter, command and field compatibility](docs/decisions/NR-021.1-docile-dataset-adapter.md)

From the repository root with the project environment activated, install the benchmark extra. Generate the dataset once. The runner refuses to overwrite existing runs. For the three image-only invoices, prepare the [optional CPU OCR stack](#enable-local-ocr) first. Missing OCR remains visible in the results.

```shell
python -m pip install -e ".[test,benchmark]"
python -m neuroroute.benchmarking generate
python -m neuroroute.benchmarking dry-run --config configs/pilot.json
python -m neuroroute.benchmarking mock --config configs/pilot.json --out artifacts/benchmarks/demo
python -m neuroroute.benchmarking score --out artifacts/benchmarks/demo
```

Open `artifacts/benchmarks/demo/final_report.md`. The last command rescores saved predictions offline. Generated data and results stay outside Git. Raw traces and journal entries may contain document text.

The held-out simulation matched 24 of 28 documents with escalation and 16 with cost-first alone. The fixed baseline also matched 24. The cost difference between escalation and the baseline was uncertain even with synthetic prices. [Pilot results, methodology and live-run safeguards](docs/decisions/NR-008-benchmarking-and-cost-intelligence.md)

## Testing

From the repository root, run the full suite using the environment created above.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use `.venv/bin/python -m pytest -q`. The suite exercises the local parser, mocked OCR and Ollama, HTTP flow, redaction, configuration, and contracts. It requires no downloaded models or external services. [Testing strategy](docs/testing-strategy.md)

## Implementation status and roadmap

| Status | Milestone | Deliverable |
| --- | --- | --- |
| Verified | NR-001 foundation | Local service, structured logging, centralized errors, typed contracts, and isolated tests |
| Verified | NR-002 PDF intake | Native text and metadata, per-page status, upload and parser limits, temporary-file cleanup |
| Verified | NR-003 local CPU OCR | Selective rendering, PP-OCRv6 small, block evidence, and native fallback |
| Implemented, verified with mocks | NR-004 invoice extraction | Local adapter, evidence checks, normalized invoice, and usage metadata. Live model check blocked |
| Verified on synthetic invoices | NR-005 validation | Page and field checks, conditional decimal calculations, and human review outcomes |
| Planned | Live evaluation | Measure invoice accuracy and cost with authorized real data and observed usage |
| Verified with mocks | NR-006 inference | Two async providers, explicit selection, independent schema checks |
| Verified with mocks | NR-007 routing | Deterministic selection and bounded quality escalation |
| Verified in simulation | NR-008 benchmarking | Frozen annotations, paired strategy comparisons and cost per correct result |
| Blocked for live trials | NR-009 local evaluation | Model preflight and authorization workflow tested offline |
| Verified with mocks | NR-010 review workflow | Local interruption, validated resumption and cancellation |
| Verified locally | NR-011 MCP | Five tools, Inspector discovery and live API health. Assistant connection unverified |
| Offline PASS, interactive BLOCKED | NR-012 host verification | Synthetic parsing, local mock workflow, field disclosure and separate review outcomes tested. Human consent unverified |
| Server PASS, host BLOCKED | NR-013 MCP security | Expiring grants, atomic replay protection and file integrity checks. Effective CLI flags inspected, runtime tool inventory unverified |
| Host BLOCKED | NR-014 isolated Codex verification | Five mock schemas verified. Execution and delegation declarations require investigation before human approval testing |
| Integration BLOCKED | NR-015 stable Codex assessment | Side-by-side diagnostics completed. Nested permissions and human denial remain unverified |
| Design | NR-016 public remote MCP | Multi-user storage and remote clients remain planned |
| Verified offline | NR-017 API security | Restricted remote health routes. Live Auth0 untested |
| Verified in CI | NR-018 Persistence & Storage | PostgreSQL RLS, `SKIP LOCKED` worker, and private Storage on disposable Supabase stack |
| Verified (Simulation) | NR-019 Hackathon MCP MVP | Standalone synthetic STDIO/Streamable HTTP demo (`low_cost_success`, `escalation_success`, `human_review`) |
| Verified in Simulation | NR-020 Adaptive Pipeline & NR-021.2 | `invoice-v1` complexity, `routing-v2` plans, `verification-v1` confidence, 5-arm pilot & risk–coverage |
| Blocked (0/8 gates) | NR-021.3 Independent Evaluation | Native DocILE adapter ready (`ACCESS_PENDING`); independent data, models, runtime & truth blocked |
| Verified locally | MVP Dashboard & Agentic Optimization | Execution telemetry ledger, LangGraph optimization workflow (`WAITING_FOR_APPROVAL`), opt-in MCP analytics, `/dashboard` UI |
| Verified (Hosted Supabase) | NR-024 Hosted Supabase Integration | Migrations, restricted runtime roles, private `invoice-quarantine` Storage, `nr_checkpoints`, 3-identity isolation, worker lease & review restore on `neuroroute-prod` (synthetic harness, mocked inference) |

Combined local verification passed **530 backend and disposable PostgreSQL 17.5 tests in 106.23s** (`pip check` clean). Hosted integration checks passed against `neuroroute-prod` (`anoqbluohuqqfstyaurs`, Tokyo) using synthetic principals and mocked inference. [NR-024 record](docs/decisions/NR-024-hosted-supabase.md) · [NR-018 record](docs/decisions/NR-018-verification.md)

When a change affects setup, configuration, routes, architecture, or feature status, update this README alongside the implementation and its verification record. [Development workflow](docs/CODEX_WORKFLOW.md)
