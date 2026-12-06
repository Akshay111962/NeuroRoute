# NeuroRoute architecture

**NR-018 · partially complete.** Opt-in uploads, owner policies, a parsing worker and internal workflow recovery are implemented. Real Supabase verification is pending. [Setup and API](decisions/NR-018-persistence-ownership.md) [Verification](decisions/NR-018-verification.md)

## NR-017

Local mode is unchanged. By default, remote mode registers only two health handlers and initializes a bounded issuer key cache. API dependencies use shared token verification and scope checks. [Authentication design](decisions/NR-017-api-authentication.md)

## NR-016 · Proposed public service

The [remote architecture](decisions/NR-016-public-mcp-architecture.md) proposes authenticated Streamable HTTP, a separate browser upload and review flow, shared service authorization and durable work. The [security design](decisions/NR-016-security-design.md) defines ownership and one-use approvals. The [technology review](decisions/NR-016-technology-research.md) compares identity, storage and hosting choices.

This is a design pending approval. The implemented service below remains local. [NR-014](decisions/NR-014-host-verification.md) and [NR-015](decisions/NR-015-stable-host-assessment.md) left Codex integration suspended.

## NR-013

The five MCP tools retain their inputs. A separate interactive CLI writes expiring, operation-specific grants to private local SQLite storage. The adapter atomically consumes one before a PDF upload, workflow preflight or financial disclosure. Financial decisions remain in FastAPI. [Security matrix and manual procedure](decisions/NR-013-security-remediation.md)

## NR-012

The opt-in demo wraps the existing MCP server and FastAPI app. It counts tool dispatches separately from HTTP requests and uses the NR-008 scripted provider exclusively. Both ordinary entry points and the five tool contracts are unchanged. [Evidence and demo runbook](decisions/NR-012-assistant-verification.md)

## NR-011

Verified locally on the NR-010 baseline `1dafa6b`. Five optional STDIO tools share the running API through loopback HTTPX. Workflows are local-only and human decisions stay in FastAPI. Assistant approval behavior is unverified and NR-009 live evaluation remains blocked. [Decision and usage](decisions/NR-011-mcp-integration.md)

## NR-010

Added an opt-in LangGraph invoice workflow on verified NR-009 commit 404ae34. Review resumption preserves the automated verdict and never redispatches inference. Live model evaluation remains blocked. [Decision and usage](decisions/NR-010-langgraph-workflow.md)

## NR-009

Added local discovery, paired Ollama trials, private annotation review and resource measurements to NR-008. Live evaluation is blocked by missing models and authorized invoices. [Decision and usage](decisions/NR-009-live-local-evaluation.md)

NeuroRoute aims to reduce the total cost of a successfully completed AI task while preserving quality, reliability, and latency. Financial document extraction is the first workload. A task can finish execution before anyone has evaluated the output.

## Module boundaries

One Python package under `backend/neuroroute` provides a FastAPI service and its disposable PDF parser. The application factory in `main.py` assembles the HTTP layer. The module entry point in `__main__.py` reads settings and starts Uvicorn.

| Module | Responsibility |
| --- | --- |
| `api` | Health, bounded multipart intake, invoice extraction route, and HTTP errors |
| `core` | Environment settings, structured logs, shared validation types |
| `documents` | Document references, native extraction, selective local OCR, page results, and excerpt evidence |
| `invoices` | Financial contracts, instructions, extraction service, normalization, and evidence checks |
| `validation` | Invoice evidence, source layout, decimal rules, consistency checks and report aggregation |
| `execution` | Task identity, lifecycle state, elapsed time, and per-call usage |
| `providers` | Shared async execution, registry, Ollama and Groq adapters, usage metadata |
| `costs` | Monetary measurements with a currency and a reported or estimated basis |
| `routing` | Model catalog, Decimal pricing, deterministic selection and bounded execution via a workload validator |
| `benchmarking` | Local experiment runner, independent annotation scoring, paired statistics and reporting |
| `quality` | Reserved for evaluating workload outputs |
| `mcp` | Optional STDIO adapter, local file access checks and filtered loopback HTTP responses |
| `workflows` | Optional state graph, in-memory checkpoints and human decisions |
| `database` | PostgreSQL pools, checkpoints and private storage |

The invoice module imports document evidence and task metadata. Task metadata imports provider usage, which imports cost measurements. The execution, provider, and cost modules can serve another workload without importing invoices. Persistent services remain behind these module boundaries.

## Contract semantics

The generic document request pairs a UUID with a workload name. The invoice route accepts the UUID and optional page numbers. Each successful extraction generates a separate task UUID with status `completed`. The reusable execution contract also accepts `queued`, `running`, and `failed`. A quality verdict requires workload-specific evaluation.

The standalone invoice contract still accepts partial records from NR-001, including this example.

```json
{
  "invoice_number": {"value": "INV-0007"},
  "total_amount": {
    "value": "12.30",
    "evidence": [{"quote": "Total EUR 12.30", "page_number": 2}]
  },
  "tax": null
}
```

The HTTP extraction service populates every header and each field of an observed item. A found value cites at least one literal excerpt from a one-based page. Unknown values carry `NOT_FOUND` with no evidence. Ambiguous values carry `AMBIGUOUS` and their excerpts. Both serialize the value as null. Unknown line items serialize as null. Decimal values serialize as strings, preserving a printed zero.

A single provider call proposes fields and their printed literals using numbered source lines. The service validates the JSON, checks citations against the selected pages, normalizes values, and attaches original OCR boxes where available. Task metadata carries character count, elapsed time, and model usage. Cost stays null for local inference. [NR-004 design and limits](decisions/NR-004-structured-invoice-extraction.md)

`GET /api/v1/providers` reports configuration. `POST /api/v1/inference` and invoice extraction use the same [execution service](decisions/NR-006-provider-architecture.md).

`POST /api/v1/invoices/process` prepares the cached document once. The generic runner rechecks eligibility after queueing, invokes the shared execution engine and passes each valid response to the invoice validator. [Routing decision](decisions/NR-007-routing-and-escalation.md)

The [NR-008 benchmark](decisions/NR-008-benchmarking-and-cost-intelligence.md) is a CLI client of the existing PDF service and routed invoice workflow. Each strategy sees the same parsed pages. An optional observation callback captures intermediate predictions for offline scoring. Ground truth never enters the router or provider request. The runner creates no new HTTP endpoints.

## Validation boundary

Validation reads the submitted extraction and the cached document. It indexes canonical lines, labels, and table columns once. Only values with passing evidence checks reach the financial rules. A separate report links back to both IDs and retains original excerpts and available box references. The validator uses the shared invoice normalizers, with no provider or OCR invocation. The API runs it in a worker thread. [NR-005 rules](decisions/NR-005-financial-validation.md)

## HTTP and operational behavior

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Unversioned liveness probe, returns `200 {"status":"ok"}` |
| `GET /api/v1/health` | Same handler under the v1 API prefix, listed in OpenAPI |
| `POST /api/v1/documents/parse` | Return a fresh document UUID, selected metadata, and ordered page results |
| `POST /api/v1/invoices/extract` | Resolve a recent parse result in memory and extract fields from canonical page text |
| `POST /api/v1/invoices/validate` | Check a completed extraction against the same cached document |
| `GET /openapi.json`, `GET /docs`, `GET /redoc` | Contract discovery and FastAPI documentation |

The health probe checks that the process can respond. It has no downstream dependencies. Start the service with `python -m neuroroute` so Uvicorn uses the project logging configuration. Application and server log records carry a timestamp, severity, and a controlled event name. Request access logs are disabled. The client receives a generic validation, HTTP, or server error. The JSON formatter omits exception text, request contents, and settings.

The PDF route reserves one of two intake slots per process, counts streamed bytes, validates the multipart form, and hands a seekable spool to the document service. The parent closes the spool on success or error. A process-local store holds up to eight parsed results, with timed expiry and cleanup on shutdown. The extraction route never reopens the PDF or reruns OCR. [PDF limits](decisions/NR-002-pdf-processing.md)

After native extraction, the service selects eligible page numbers according to the request or configured OCR mode. A separate worker reads the same spool, opens PDFium once, and renders selected pages sequentially. It lazily creates one local OCR engine for the document. The HTTP event loop remains free while the intake thread waits. Each completed page is flushed independently so a timeout can retain both native evidence and previously completed OCR pages.

The engine interface accepts a rendered page and returns provider-independent text blocks. The Paddle adapter alone interprets Paddle-specific results. The document service selects one canonical text per page, recomputes the document count and status, and retains differing native evidence for review. [OCR fields, limits, and lifecycle](decisions/NR-003-ocr-engine.md)
