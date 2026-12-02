# NeuroRoute architecture

NeuroRoute aims to reduce the total cost of a successfully completed AI task while preserving quality, reliability, and latency. Financial document extraction is the first workload. A task can finish execution before anyone has evaluated the output.

## Module boundaries

One Python package under `backend/neuroroute` provides a FastAPI service and its disposable PDF parser. The application factory in `main.py` assembles the HTTP layer. The module entry point in `__main__.py` reads settings and starts Uvicorn.

| Module | Responsibility in the foundation |
| --- | --- |
| `api` | Health, bounded multipart intake, and HTTP error responses |
| `core` | Environment settings, structured logs, shared validation types |
| `documents` | Document references, native extraction, selective local OCR, page results, and excerpt evidence |
| `invoices` | Financial fields, line items, and the invoice result envelope |
| `execution` | Task identity, lifecycle state, elapsed time, and per-call usage |
| `providers` | Provider-neutral model and usage metadata |
| `costs` | Monetary measurements with a currency and a reported or estimated basis |
| `routing` | Reserved for selecting an execution strategy |
| `quality` | Reserved for evaluating workload outputs |
| `mcp` | Reserved for the MCP adapter |
| `workflows` | Reserved for agent orchestration |
| `database` | Reserved for persistence adapters |

The invoice module imports document evidence and task metadata. Task metadata imports provider usage, which imports cost measurements. The execution, provider, and cost modules can serve another workload without importing invoices. Future PostgreSQL and Redis integrations belong behind these module boundaries.

## Contract semantics

A document request pairs an opaque document UUID with a workload name such as `invoice_extraction`. The UUID identifies the input for a future resolver. Each result links that document to a separate task UUID and processing status. The legal states are `queued`, `running`, `completed`, and `failed`. A quality verdict will require workload-specific evaluation.

Each observed invoice field carries a typed value and can cite multiple verbatim excerpts. A page number, when available, is one-based and refers to the result's document. Line-item values use the same evidence format. For example, the following is a partial `ExtractedInvoiceFields` payload.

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

Omitted and null fields represent unknown values. A recorded zero is a value. Unknown line items serialize as null, while an observed empty list serializes as `[]`. An empty evidence list means no excerpt was supplied. Amounts and quantities use decimals and serialize as JSON strings. Currency codes accept three uppercase letters. Usage and cost also remain null until recorded. A provider retry can later contribute a separate usage record to the same task.

## HTTP and operational behavior

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Unversioned liveness probe, returns `200 {"status":"ok"}` |
| `GET /api/v1/health` | Same handler under the v1 API prefix, listed in OpenAPI |
| `POST /api/v1/documents/parse` | One multipart PDF input; returns a document UUID, selected metadata, and ordered page results |
| `GET /openapi.json`, `GET /docs`, `GET /redoc` | Contract discovery and FastAPI documentation |

The health probe checks that the process can respond. It has no downstream dependencies. Start the service with `python -m neuroroute` so Uvicorn uses the project logging configuration. Application and server log records carry a timestamp, severity, and a controlled event name. Request access logs are disabled. The client receives a generic validation, HTTP, or server error. The JSON formatter omits exception text, request contents, and settings.

The PDF route reserves one of two intake slots per application process, counts streamed bytes, validates the multipart form, and hands a seekable spool to the document service. A temporary worker checks the signature and parses the file. The parent closes the spool after collecting the result or handling an error. Each page retains its original one-based position. Consumers can use the document UUID and page number to attach future field-level evidence. The caller owns the returned text; the service has no document lookup or persistence layer. [PDF decision and limits](decisions/NR-002-pdf-processing.md)

After native extraction, the service selects eligible page numbers according to the request or configured OCR mode. A separate worker reads the same spool, opens PDFium once, and renders selected pages sequentially. It lazily creates one local OCR engine for the document. The HTTP event loop remains free while the intake thread waits. Each completed page is flushed independently so a timeout can retain both native evidence and previously completed OCR pages.

The engine interface accepts a rendered page and returns provider-independent text blocks. The Paddle adapter alone interprets Paddle-specific results. The document service selects one canonical text per page, recomputes the document count and status, and retains differing native evidence for review. [OCR fields, limits, and lifecycle](decisions/NR-003-ocr-engine.md)
