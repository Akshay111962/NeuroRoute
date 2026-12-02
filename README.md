# NeuroRoute

NeuroRoute is an AI task execution platform under development. Its goal is to reduce the total cost of completing a task successfully while preserving quality, reliability, and latency. The first planned application is invoice extraction with field-level source evidence.

**Current implementation · NR-003 hybrid PDF processing.** The local FastAPI service reads digital text first and can recognize scanned pages with optional, local PaddleOCR models. It returns ordered page text, its source, and OCR evidence when available. Invoice-field extraction, financial validation, LLM calls, routing, and optimization are planned.

## The problem

An invoice can pass a schema check even when the extracted total comes from the wrong line. If a second attempt fixes that error, both calls contribute to the cost of the usable invoice. Teams comparing providers need to know which results met their acceptance criteria and how much they spent to get those results.

## Proposed approach

NeuroRoute will define success for each workload. For invoices, the plan is to check extracted values against reference documents, trace individual fields back to source text, and record missing values explicitly. For example, an invoice that omits tax should produce an unknown tax value. A printed tax of `0.00` should retain that zero.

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

### Available API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Stable liveness probe |
| GET | `/api/v1/health` | Same probe under the versioned API, listed in OpenAPI |
| POST | `/api/v1/documents/parse` | Upload one PDF in the multipart field `file` |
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

Pass the returned pages to the next processing step. Each call generates a fresh ID and closes the uploaded file. An encrypted or corrupt PDF returns HTTP 422 with a fixed error code. The [PDF decision record](docs/decisions/NR-002-pdf-processing.md) describes the limits, status rules, and other error responses.

### Enable local OCR

From the repository root, install the optional CPU stack and fetch the two official model archives once. The model-preparation command requires network access. Inference uses the local model directories. On Windows, PaddlePaddle also initializes a cache in the service account's user profile.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test,ocr]"
.\.venv\Scripts\python.exe tools/prepare_ocr_models.py
.\.venv\Scripts\python.exe tools/smoke_ocr.py
```

Start the service as above. Submit the same multipart `file` field with an optional query parameter, such as `POST /api/v1/documents/parse?ocr_mode=force`. In `auto` mode, the service selects pages with missing or unreadable native text, plus pages where native text coexists with a large painted image. Use `disabled` for native-only parsing and `force` to attempt OCR on all pages within the configured budgets.

Read `pages[].text` for the canonical page text and `extraction_method` for its source. OCR blocks may carry recognition confidence and pixel boxes measured from the rendered image's top-left corner. Look at `ocr_status` and `warnings` for skipped pages, resource limits, or failures. Digital pages continue to work without the OCR extra. A confidence score describes model recognition; invoice accuracy requires independent evaluation. [OCR contract and decision](docs/decisions/NR-003-ocr-engine.md)

## Architecture

NeuroRoute is a modular monolith. The HTTP service starts a short-lived native parser for each PDF and a separate OCR worker only when needed. The invoice and execution contracts can also be imported directly from Python.

```mermaid
flowchart TB
    subgraph runtime["Local HTTP service"]
        Entry["Python entry point"] -->|configures| Server["Uvicorn and FastAPI"]
        Server --> Health["Health routes"]
        Server --> Intake["Bounded multipart intake"]
        Intake --> Parser["pypdf worker"]
        Parser --> Pages["Per-page text and status"]
        Parser -->|selected pages| OCR["PDFium and local PaddleOCR"]
        OCR --> Pages
        Server --> Docs["OpenAPI and API documentation"]
    end
    subgraph contracts["Pydantic contracts"]
        Invoice["Invoice result"] --> Fields["Invoice fields and line items"]
        Fields -->|can cite| Evidence["Source excerpts and page numbers"]
        Invoice --> Task["Task execution metadata"]
        Task -->|can include| Usage["Per-call provider usage"]
        Usage -->|can include| Cost["Reported or estimated cost"]
    end
```

The invoice schema covers invoice number, vendor name, invoice date, currency, subtotal, tax, total amount, and line items. Monetary values use decimals. A task's `completed` status records the end of execution. Determining whether its output is correct requires a workload-specific evaluation. [Architecture and contract examples](docs/architecture.md)

### Technology stack

| Area | Implemented | Planned |
| --- | --- | --- |
| Service and contracts | Python, FastAPI, Uvicorn, Pydantic, Pydantic Settings | — |
| Document intake | pypdf, Starlette, python-multipart, AnyIO; optional pypdfium2 and PaddleOCR | Advanced layout analysis |
| Testing | pytest, HTTPX, AnyIO | Invoice reference cases and workload evaluation |
| Data and background work | — | PostgreSQL and Redis |
| AI and agent integrations | Provider-neutral usage and cost schemas | Multiple LLM providers, MCP Python SDK, LangGraph when orchestration is needed |
| Frontend | — | React and TypeScript |

### Repository structure

```text
backend/
  neuroroute/
    __main__.py    # Starts the configured server
    main.py        # FastAPI application factory
    api/           # Health, multipart PDF intake, and exception handlers
    core/          # Settings, logging, shared validation types
    documents/     # PDF parser, selective OCR, worker lifecycle, and evidence
    invoices/      # Invoice-specific result, fields, and line items
    execution/     # Task state and execution metadata
    providers/     # Provider usage contract
    costs/         # Cost measurement contract
    routing/       # Reserved for routing policies
    quality/       # Reserved for output evaluation
    database/      # Reserved for persistence
    mcp/           # Reserved for MCP integration
    workflows/     # Reserved for agent orchestration
  tests/           # API, configuration, and contract tests
docs/              # Architecture, roadmap, verification, and workflow
tools/             # Local OCR model preparation and synthetic smoke check
.env.example
.gitignore
pyproject.toml
README.md
```

## Testing

From the repository root, run the full suite using the environment created above.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux, use `.venv/bin/python -m pytest -q`. The suite exercises startup and shutdown, both health URLs, error responses, configuration, log redaction, and schema validation. Tests use synthetic data and in-process HTTP requests. They run without provider credentials, a database, or a worker. [Testing strategy](docs/testing-strategy.md)

## Implementation status and roadmap

| Status | Milestone | Deliverable |
| --- | --- | --- |
| Verified | NR-001 foundation | Local service, structured logging, centralized errors, typed contracts, and isolated tests |
| Verified | NR-002 PDF intake | Native text and metadata, per-page status, upload and parser limits, temporary-file cleanup |
| Verified | NR-003 local CPU OCR | Selective rendering, PP-OCRv6 small, block evidence, and native fallback |
| Planned | Invoice acceptance criteria | Define correct field values, missing-value behavior, and acceptable evidence using synthetic invoices |
| Planned | Extraction baseline | Implement one extraction path and measure it against the reference cases |
| Planned | Quality and cost evaluation | Associate verified outcomes with attempts, usage, cost, and elapsed time |
| Planned | Routing and optimization | Compare provider choices against the baseline under quality, reliability, and latency constraints |
| Planned | Integrations and interface | Add persistence, background processing, MCP tools, agent workflows, and a dashboard as workloads require them |

The verification record covers the foundation, PDF intake, and a local CPU OCR smoke check. Invoice-field accuracy, latency under load, and cost savings await a working extraction baseline. [Implementation status](docs/implementation-status.md) · [Development roadmap](docs/development-roadmap.md)

When a change affects setup, configuration, routes, architecture, or feature status, update this README alongside the implementation and its verification record. [Development workflow](docs/CODEX_WORKFLOW.md)
