# NeuroRoute

NeuroRoute is an AI task execution platform under development. Its goal is to reduce the total cost of completing a task successfully while preserving quality, reliability, and latency. The first planned application is invoice extraction with field-level source evidence.

**Current release · 0.1.0 · NR-001 foundation.** You can run a local FastAPI service, check its health, and validate document, invoice, and execution data with Pydantic. OCR, invoice extraction, model calls, automatic routing, and optimization are planned.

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

### Available API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Stable liveness probe |
| GET | `/api/v1/health` | Same probe under the versioned API, listed in OpenAPI |
| GET | `/openapi.json` | Machine-readable API definition |
| GET | `/docs` | Interactive Swagger UI |
| GET | `/redoc` | ReDoc API reference |

## Architecture

NeuroRoute is a modular monolith. Its HTTP service runs in one Python process. The invoice and execution contracts can also be imported directly from Python. The diagram shows the running service and the relationships between the implemented data models.

```mermaid
flowchart TB
    subgraph runtime["Local HTTP service"]
        Entry["Python entry point"] -->|configures| Server["Uvicorn and FastAPI"]
        Server --> Health["Health routes"]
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
    api/           # Health routes and exception handlers
    core/          # Settings, logging, shared validation types
    documents/     # Processing request and source evidence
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
| Planned | Invoice acceptance criteria | Define correct field values, missing-value behavior, and acceptable evidence using synthetic invoices |
| Planned | Extraction baseline | Implement one extraction path and measure it against the reference cases |
| Planned | Quality and cost evaluation | Associate verified outcomes with attempts, usage, cost, and elapsed time |
| Planned | Routing and optimization | Compare provider choices against the baseline under quality, reliability, and latency constraints |
| Planned | Integrations and interface | Add persistence, background processing, MCP tools, agent workflows, and a dashboard as workloads require them |

The verification record covers the foundation. Extraction accuracy, latency under load, and cost savings await a working extraction baseline. [Implementation status](docs/implementation-status.md) · [Development roadmap](docs/development-roadmap.md)

When a change affects setup, configuration, routes, architecture, or feature status, update this README alongside the implementation and its verification record. [Development workflow](docs/CODEX_WORKFLOW.md)
