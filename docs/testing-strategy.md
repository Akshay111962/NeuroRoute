# Testing strategy

## NR-014

Use `python tools/security/check_host.py` for mock-only offline diagnostics. Exit 2 means BLOCKED. Compare structured declarations with effective flags. Test the dispatch ledger independently with `python -m pytest -q backend/tests/test_host_probe.py`. SDK calls cannot establish host denial. [Host inventory and security matrix](decisions/NR-014-host-verification.md)

## NR-013

Run the three MCP test modules before the full suite. Use temporary grant stores, independent consumers and loopback HTTP counters. Server rejection after dispatch cannot prove host denial. The focused MCP and full backend runs both exited 0. Collection confirmed 37 focused and 254 total cases (247 baseline plus seven). The runner did not retain the final pytest summary lines. The failure cache was empty, all optional test imports were present and `pip check` passed. [Security matrix and manual procedure](decisions/NR-013-security-remediation.md)

## NR-012

**PASS** · 30 focused tests passed in 21.07 s and 247 backend tests passed in 55.79 s (245 baseline plus two). `pip check` found no broken requirements. Run `python -m pytest -q -s backend/tests/test_mcp_demo.py backend/tests/test_mcp.py` first. Compare SDK dispatch counts with API and mock calls. A dispatched call blocked by the adapter cannot prove host denial. Keep human observations separate. [Evidence and demo runbook](decisions/NR-012-assistant-verification.md)

## NR-011

With the MCP, workflow, benchmark and test extras, `python -m pytest -q -s backend/tests/test_mcp.py` passed 28 tests in 12.89 s. The full backend suite passed 245 in 50.38 s (217 baseline + 28). `pip check` passed. Inspector listed five tools and successfully called health against the local API. No model was used. [Decision and usage](decisions/NR-011-mcp-integration.md)

## NR-010

With the workflow extra installed, `python -m pytest -q -s backend/tests/test_workflows.py` passed 13 mocked tests in 6.21 s. The complete suite passed 217 in 32.59 s. Dependency checks passed. [Decision and usage](decisions/NR-010-langgraph-workflow.md)

## NR-009

The focused local and benchmark suites passed 25 cases. The full suite passed 204 in 22.93 s. Dependency checks passed. Use `python -m pytest -q backend/tests/test_local_eval.py` for mocked controls. [Decision and usage](decisions/NR-009-live-local-evaluation.md)

Run the following commands from the repository root in PowerShell with Python 3.11 or later. The application uses defaults when no environment file is present.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m neuroroute
```

To customize settings locally, copy `.env.example` to `.env` in the repository root. Environment variables take precedence over the file. `NEUROROUTE_PORT` defaults to 8000 and accepts 1–65535. `NEUROROUTE_LOG_LEVEL` defaults to INFO and accepts DEBUG, INFO, WARNING, ERROR, or CRITICAL. The server binds to loopback. In another terminal run `Invoke-RestMethod http://127.0.0.1:8000/health`. Stop the server with Ctrl+C.

## Coverage

- Run `python -m pytest -q backend/tests/test_benchmarking.py` for generation, checksums, independent scoring, repeated paired trials, false verification, unknown cost, bootstrap intervals, cloud and spending controls, and offline rescoring. Install the `benchmark` extra for the raster generation test. Model calls are simulated. [Reproduction](../README.md#reproduce-the-pilot)

- Run `python -m pytest -q backend/tests/test_routing.py backend/tests/test_providers.py` for selection, exclusion, price calculations, deadlines, accounting and mocked invoice cascades. Fixtures exercise first-pass acceptance, successful repair, repeated quality failure, and source contradictions.

- Run `python -m pytest -q backend/tests/test_providers.py` for mocked SDK compatibility, client reuse, concurrency, rate limits, redaction, schema failures and Groq invoice integration.

- `test_validation.py` exercises valid and inconsistent synthetic invoices, incomplete and conflicting evidence, OCR coordinates, source row alignment, payment and discount semantics, negative credits, currency precision and rounding. Run `python -m pytest -q backend/tests/test_validation.py` in the project environment. Integration tests pass a mocked extraction response directly to validation and assert that the provider runs only once. A partial invoice requires review. A complete supported fixture passes all checks.

- `test_api.py` exercises FastAPI lifespan events, both health URLs, OpenAPI versioning, and centralized errors. HTTPX's ASGI transport sends requests in process. Error-only routes exist inside the test application.
- `test_contracts.py` checks document identifiers, complete and partial invoice payloads, field evidence, decimal precision, status, usage, and invalid data. Fixtures use synthetic values.
- `test_configuration.py` checks defaults, dotenv precedence, setting validation, startup options, and log redaction. Temporary settings and synthetic markers keep the tests independent of developer credentials.
- `test_pdf_intake.py` generates PDFs in memory with pypdf. Unit cases verify metadata, Unicode currency symbols, native text counts, one-based page numbers, image-only and mixed documents, failed pages, and rejection at the output budget.
- PDF integration cases post multipart streams through the real route and launch the same disposable parser used by the service. They cover misleading filenames and MIME types, empty, invalid, corrupt and encrypted files, byte and page limits, parser and upload deadlines, interrupted multipart input, admission limits, and spool closure. The upload fixtures contain synthetic data only.
- `test_ocr.py` checks mode selection, page order, mixed content, native fallback, recognition-result normalization, model reuse, resource cleanup, and partial results after timeout. Recognition is mocked. For a separate real CPU check, prepare the local models and run `python tools/smoke_ocr.py` using the project environment. It generates an image-only invoice, prints observed text and timings, and exits unsuccessfully if the OCR path produces no recognized text. [CPU setup](../README.md#enable-local-ocr)

- `test_invoice_extraction.py` uses a mock provider and the real Ollama Python client with HTTPX MockTransport. Run `python -m pytest -q backend/tests/test_invoice_extraction.py`. It exercises parse-to-extract, value and evidence checks, OCR boxes, metadata, expiry, page selection, model errors, and redaction.

With a configured local model, run `python tools/smoke_invoice.py` separately. It uses synthetic parsed text, checks the invoice number, vendor, USD amount, missing tax, and evidence, and prints execution metadata. An unavailable model or unexpected value results in a nonzero exit. Follow the [setup instructions](../README.md#extract-invoice-fields-locally) for the live API.

Use `python -m pytest -q backend/tests/test_pdf_intake.py` for the PDF cases. Add `-m anyio` to select the HTTP integration cases or `-m "not anyio"` for direct parser tests. Use `python -m pytest --lf -q` to retest failures, then `python -m pytest -q` for the full suite. The suite needs local subprocess support and the Windows asyncio runtime uses an internal loopback socket pair. No external service or credentials are required. Invoice accuracy and cost per successful task require separate reference documents and measured outcomes.
