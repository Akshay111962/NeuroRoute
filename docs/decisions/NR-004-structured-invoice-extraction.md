# NR-004 · Structured invoice extraction

## Decision

Use one local Ollama model behind a provider-neutral async protocol. The invoice service operates on canonical page text from the existing parser and OCR pipeline. The HTTP route resolves a recent document ID in memory. This keeps provider code independent of invoice fields and avoids a second upload, PDF parse, or OCR pass.

A database would allow cross-process lookup but add setup and durable storage of sensitive text. A hosted provider or gateway would change the privacy and operational requirements. Free-form JSON and model-written evidence would require trusting the model to produce valid fields and accurate citations.

## Research and compatibility

[Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) describes the JSON Schema format parameter and temperature zero. [Pydantic](https://docs.pydantic.dev/latest/) supplies schema generation and validation. The adapter uses local inference only. See the [Ollama FAQ](https://docs.ollama.com/faq) for disabling cloud features.

Checked [Ollama Python 0.6.4](https://pypi.org/project/ollama/0.6.4/) and [Pydantic 2.14.4](https://pypi.org/project/pydantic/2.14.4/). The client works with the existing Pydantic 2.13.4 and HTTPX 0.28.1 pins. Kept the tested Pydantic version and moved HTTPX into runtime dependencies. Installation and dependency verification used Python 3.13.5, FastAPI 0.139.0, and pytest 9.1.0.

## Structured output and evidence

1. Resolve the ID in the same API process. Select unique one-based pages in document order. Warn on subsets and incomplete text. Send numbered lines as data, separately from instructions.
2. Check the configured model on IPv4 loopback before sending invoice text. Reject cloud suffixes, remote metadata, and missing local model information. Disable redirects and HTTP environment proxies, and strip authorization. Use a trusted server with cloud features disabled.
3. Send `InvoiceProposals.model_json_schema()` as `format` with temperature zero. Each proposal identifies a field, source line, and printed literal. Line items group proposals by row.
4. Require a completed response, validate with `model_validate_json()`, and reject duplicate JSON keys. Check literal boundaries, source references, and recognized labels. Build excerpts and page numbers directly from source lines. Include boxes from matching OCR blocks only, in rendered-image pixels.
5. Normalize calendar dates, supported currency codes and symbols, and decimals. A percent rate of 5% is returned as `"5"`. The existing names `tax` and item `amount` mean tax amount and line total. Do not calculate missing values.
6. Deduplicate identical observations and rows. Compare labelled amounts and repeated matching headers. Conflicting values or unsupported formats yield null with `AMBIGUOUS` and evidence. Missing fields yield null with `NOT_FOUND`. Rejected citations produce field-specific warnings when other observations survive.

## Limits and errors

The process retains up to eight parsed documents for 600 seconds by default. Retention includes page text and metadata, excludes uploaded PDF bytes, and ends on eviction, expiry, or shutdown. Setting retention to zero disables ID lookup. Run a single process on loopback. The UUID is not an access control mechanism.

The combined instructions and serialized lines are limited to 11,000 UTF-8 bytes. The client requests a context of 16,384 tokens and up to 4,096 output tokens. Model capacity and tokenization vary. There is no automatic chunking or retry. The proposal schema allows 128 header observations and 100 rows at most.

| HTTP | Error or cause |
| --- | --- |
| 404 | `DOCUMENT_NOT_FOUND` for unknown, expired, or evicted IDs |
| 413 | `INPUT_TOO_LARGE`. Select fewer pages. |
| 422 | Request validation, `INVALID_PAGES`, `NO_DOCUMENT_TEXT`, or `NO_INVOICE_FIELDS` |
| 502 | `INVALID_MODEL_OUTPUT` for invalid, truncated, or entirely unsupported proposals |
| 503 | `MODEL_UNAVAILABLE` for missing configuration, refused connection, or unsuitable model |
| 504 | `MODEL_TIMEOUT` |

A literal match cannot prove field meaning, row alignment, or completeness. Repeated-label checks cover a limited set of English labels. Unrecognized conflicts can be missed. OCR mistakes persist in canonical text. Bare dollar signs, ambiguous date orders, and ambiguous numeric separators require review. The service does not reconcile arithmetic or assign a confidence score.

## Verification

On 2026-12-03, the pre-change suite passed 67 tests in 9.27 s. The final invoice suite passed 36 in 2.72 s and the complete backend suite passed 103 in 10.28 s. `pip check` found no broken requirements. The SDK integration tests used mocked HTTP responses.

The local tags endpoint refused the connection. No model was configured. `python tools/smoke_invoice.py` exited 1 before inference. Live compatibility, accuracy, timing, and cost remain unverified.

Successful responses report selected text characters, total extraction time excluding parsing, and model identity. Ollama token counts and its total generation duration in milliseconds are included when available. The duration may include model loading. Cost stays null without reliable pricing. Mock timings and test runtimes are not inference benchmarks.

## File inventory

Paths below are relative to the repository root. Package paths start in `backend/neuroroute/`.

| Area | Created | Modified |
| --- | --- | --- |
| API and documents | `api/invoices.py`, `documents/store.py` | `api/documents.py`, `documents/schemas.py`, `core/config.py`, `main.py` |
| Invoices | `invoices/evidence.py`, `normalize.py`, `prompts.py`, `service.py` in the same directory | `invoices/schemas.py` |
| Providers and execution | `providers/base.py`, `providers/ollama.py` | `providers/schemas.py`, `execution/schemas.py` |
| Verification | `backend/tests/test_invoice_extraction.py`, `tools/smoke_invoice.py` | `backend/tests/test_api.py` |
| Setup | — | `.env.example`, `.gitignore`, `pyproject.toml` |
| Documentation | This decision and `docs/prompts/NR-004.md` | `README.md`, the architecture, workflow, roadmap, prompt log, testing strategy, and implementation status under `docs/` |
