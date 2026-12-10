# Implementation status

**NR-024 Hosted Supabase · VERIFIED — HOSTED SUPABASE INTEGRATION COMPLETE · 2026-12-10.** Completed all hosted phases against `neuroroute-prod` (`anoqbluohuqqfstyaurs`, Tokyo `ap-northeast-1`): separated client `verify-full` TLS checks from Supavisor backend `pg_stat_ssl.ssl` in [preflight.py](../backend/neuroroute/database/preflight.py), applied `20261206000100_foundation.sql` and `20261206000200_worker.sql`, assigned distinct masked runtime passwords (`nr_web`, `nr_worker`, `nr_checkpoint`), provisioned and verified private `invoice-quarantine` Storage (`public: false`, PDF-only, `10 MiB`, SHA-256, overwrite & publishable-key denial), bootstrapped and verified LangGraph `nr_checkpoints` persistence, passed live 3-identity tenant isolation, worker lease recovery, and human-review reconnect verification (with synthetic principals, mocked inference, single cleanup worker, and zero leftover test records/objects), and passed **530 local backend + disposable PostgreSQL 17.5 tests in 106.23s** plus `pip check`. Live Auth0 and public deployment remain deferred. [NR-024 hosted verification & runbook](decisions/NR-024-hosted-supabase.md)

**MVP Release Candidate (Local Mode) · 2026-12-08.** Added the bounded `ExecutionHistory` telemetry ledger (`execution/history.py`), LangGraph Agentic Optimization workflow (`optimization/` with mandatory human approval and `applied_to_production=False`), opt-in `neuroroute_get_analytics` MCP tool (`mcp_server.py --analytics`), lightweight local `/dashboard` UI (`dashboard/`, `api/dashboard.py`, `mvp.py`) including MCP analytics visibility, and final MVP + SNH'26 documentation (`FINAL_ARCHITECTURE.md`, `FINAL_DEMO_RUNBOOK.md`, `FINAL_VERIFICATION.md`, `KNOWN_LIMITATIONS.md`, `RELEASE_READINESS.md`, `artifacts/submission/final/`). Post-edit verification passed **477 backend tests in 70.94s**, `pip check` clean, and `neuroroute.hackathon demo all` over Streamable HTTP. NR-021.3 independent evaluation remains **BLOCKED (0/8 gates)** with `NR-021.3` preregistration (`ffc3e170b7ee3a44f0edc394d199c3e9a340123436db76a815200a70e5b91b36`) and `NR-021.3.2` readiness matrix preserved untouched.

**NR-018 · closeout passed.** GitHub Actions verified the migrations, owner policies and private Storage on a disposable Supabase stack. [Setup and API](decisions/NR-018-persistence-ownership.md) · [Verification](decisions/NR-018-verification.md#github-actions-closeout)

## NR-019 · Hackathon demo

The standalone STDIO and Streamable HTTP server exposes two tools for three synthetic invoices. The internal PDF endpoint, validation, cost routing and review flow reuse the existing application. GitHub Actions passed the 366-test suite and reproduced all three demo outcomes. [Demo evidence and limits](decisions/NR-019-hackathon-mcp-mvp.md)

## NR-017

Remote health authentication implemented offline. Live Auth0, tenant isolation, remote MCP and deployment remain unverified or unimplemented. [Verification](decisions/NR-017-verification.md) [Authentication design](decisions/NR-017-api-authentication.md)

## NR-016

**Design complete, approval pending.** [Architecture and gates](decisions/NR-016-public-mcp-architecture.md) · [Research and costs](decisions/NR-016-technology-research.md) · [Threat model](decisions/NR-016-security-design.md). Remote authentication, storage, uploads, deployment and client trials are planned. No code, packages or active settings changed. No runtime tests or client connections were performed for this design.

## NR-015

**B · HOST INTEGRATION BLOCKED.** Stable Codex 0.174.0 and the installed alpha produced the same offline inventory and zero mock dispatches. Nested and delegated permissions remain unverified. Suspend Codex integration. The existing probe test passed in 4.65 s. No runtime or test infrastructure changed. [Assessment and evidence](decisions/NR-015-stable-host-assessment.md)

## NR-014

**HOST SECURITY BLOCKED.** The diagnostic input declared execution and agent tools despite the isolated flags. No interactive session was started. Captured pytest summaries were `1 passed in 4.93s` for the probe, `38 passed in 19.50s` for the focused suite and `255 passed in 42.80s` for the full backend suite. The full suite includes the 254-case baseline and one new probe case. [Host inventory and security matrix](decisions/NR-014-host-verification.md)

## NR-013

Server authorization PASS. Host security BLOCKED. The isolated CLI reports shell tools disabled. Runtime exposure, approval and denial remain unverified. The focused MCP and full backend runs both exited 0. Collection confirmed 37 focused and 254 total cases (247 baseline plus seven). The runner did not retain the final pytest summary lines. The failure cache was empty, all optional test imports were present and `pip check` passed. [Security matrix and manual procedure](decisions/NR-013-security-remediation.md)

## NR-012

**PASS** · 30 focused tests passed in 21.07 s and 247 backend tests passed in 55.79 s (245 baseline plus two). `pip check` found no broken requirements. SDK tools reached one loopback API. Separate synthetic workflows completed, were rejected and were accepted for manual use. **BLOCKED** for real host discovery, consent and manual review. The operator selected offline testing. [Evidence and demo runbook](decisions/NR-012-assistant-verification.md)

## NR-011

With the MCP, workflow, benchmark and test extras, `python -m pytest -q -s backend/tests/test_mcp.py` passed 28 tests in 12.89 s. The full backend suite passed 245 in 50.38 s (217 baseline + 28). `pip check` passed. Inspector listed five tools and successfully called health against the local API. No model was used. Verified locally on the NR-010 baseline `1dafa6b`. Five optional STDIO tools share the running API through loopback HTTPX. Workflows are local-only and human decisions stay in FastAPI. Assistant approval behavior is unverified and NR-009 live evaluation remains blocked. [Decision and usage](decisions/NR-011-mcp-integration.md)

## NR-010

With the workflow extra installed, `python -m pytest -q -s backend/tests/test_workflows.py` passed 13 mocked tests in 6.21 s. The complete suite passed 217 in 32.59 s. Dependency checks passed. Added an opt-in LangGraph invoice workflow on verified NR-009 commit 404ae34. Review resumption preserves the automated verdict and never redispatches inference. Live model evaluation remains blocked. [Decision and usage](decisions/NR-010-langgraph-workflow.md)

## NR-009

The focused local and benchmark suites passed 25 cases. The full suite passed 204 in 22.93 s. Dependency checks passed. Use `python -m pytest -q backend/tests/test_local_eval.py` for mocked controls. Added local discovery, paired Ollama trials, private annotation review and resource measurements to NR-008. Live evaluation is blocked by missing models and authorized invoices. [Decision and usage](decisions/NR-009-live-local-evaluation.md)

## NR-008 · Verified offline · 2026-12-04

13 focused tests passed in 12.73 s. All 192 backend tests passed in 35.08 s. Dependency checks and offline rescoring passed. Verified synthetic generation, local CPU OCR, mocked strategy comparison and independent scoring. Live model quality, billed costs, hardware efficiency and external dataset performance remain unverified. DocILE requires authorization. [Pilot results](decisions/NR-008-benchmarking-and-cost-intelligence.md)

Earlier entries describe scope and verification at their respective milestones.

## NR-007 · Verified with mocks

34 focused tests passed in 6.60 s. The full backend passed 179 in 29.94 s. Dependency checks passed. One synthetic two-model decision took 582 µs excluding inference and validation. No live model or billing measurements were obtained. Local Ollama refused the connection and no Groq credential was configured. Prior entries are historical. [Policy and limits](decisions/NR-007-routing-and-escalation.md)

## NR-006 · Verified with mocks

155 backend tests passed, including 10 provider cases. Live inference is blocked by unavailable local Ollama and missing Groq credentials. Earlier entries are historical. [Decision and verification](decisions/NR-006-provider-architecture.md)

## NR-005 · Financial validation · 2026-12-03

| Status | Scope |
| --- | --- |
| Verified | NR-001 service and contracts, NR-002 native PDF intake, NR-003 selective OCR tests and NR-004 mocked extraction. All 103 existing tests passed before the change. |
| Verified | NR-005 evidence, arithmetic, review outcomes and HTTP integration on synthetic data. All 42 focused cases passed. The full suite passed 145 cases in 15.40 s. |
| Implemented but unverified | NR-004 live extraction and NR-005 behavior on real invoices. NR-003 CPU smoke evidence is historical. GPU remains unverified. |
| Blocked | Previous live Ollama check lacked a local model and server. NR-005 validation needs neither. |
| In progress | None |
| Planned | Reference-set evaluation of missed discrepancies and review rates across invoice layouts. Routing and optimization remain unimplemented. |

[NR-005 decision, limits and file inventory](decisions/NR-005-financial-validation.md) · [API example](../README.md#validate-an-extraction)

Earlier entries describe the state at completion of each milestone.

## NR-004 · Invoice extraction · 2026-12-03

| Status | Scope |
| --- | --- |
| Verified | 67 prior backend tests passed before NR-004. The final suite passed 103 in 10.28 s, including 36 new invoice cases. Dependency checks passed. |
| Verified with mocks | Local Ollama request format, document lookup, schema validation, normalization, page evidence, model errors, and execution metadata |
| Implemented but unverified | Structured generation by a real local model and end-to-end model accuracy on digital and scanned invoices |
| Blocked | No configured local model or responding Ollama server. The synthetic smoke command exited 1 before inference. |
| In progress | None |
| Planned | NR-005 deterministic financial validation. Routing and optimization are future work. |

The previous provider module had usage contracts only. NR-004 adds the provider protocol, local adapter, and test double. [Design, changed files, and verification](decisions/NR-004-structured-invoice-extraction.md)

The following entries are historical snapshots. The CPU OCR smoke result below belongs to NR-003. GPU execution remains unverified.

## NR-003 · Verified on CPU · 2026-12-03

The existing multipart endpoint now supports automatic, disabled, and forced OCR. Native digital pages can bypass rendering. Candidate pages run through a bounded PDFium/PaddleOCR worker and keep their original page numbers. Results expose the extraction method, OCR outcome, optional text blocks and confidence, source differences, and processing time.

| Status | Scope |
| --- | --- |
| Verified | Native bypass, scanned and mixed-page selection, evidence normalization, native fallback, resource cleanup, the full backend suite, and real local CPU inference with PP-OCRv6 small |
| Implemented but unverified | Optional `gpu:0` device configuration |
| Planned | Ground-truth evaluation of financial documents, invoice-field extraction, routing, and optimization |
| In progress / Blocked | None for the CPU implementation |

**Verification.** The initial focused OCR and PDF suite passed 36 cases. Focused regression checks also passed for monetary-text differences, retained results on timeout, and worker startup failure. The complete backend suite ran once on the final code and passed **67 tests in 8.41 seconds**. `pip check` found no broken requirements. A separate real CPU smoke recognized three lines including `Total USD 42.50` in **14.732 seconds end to end**. The local engine reuses initialized models across selected pages in a document. A new request pays startup again.

**Files changed for NR-003.** Added `backend/neuroroute/documents/ocr/` (engine interface, Paddle adapter, renderer, worker, and result assembly), `backend/tests/test_ocr.py`, and the model preparation and smoke tools in `tools/`. Updated the document parser, service and schemas, multipart route, core settings, PDF regression tests, optional dependencies, example environment, and model-cache ignore rule. Updated the README, architecture, status, roadmap, testing strategy, and prompt log. Added the [OCR decision and observed output](decisions/NR-003-ocr-engine.md) and [verbatim NR-003 brief](prompts/NR-003.md).

## NR-002 history · Verified · 2026-12-03

| Status | Current scope |
| --- | --- |
| Verified | Multipart PDF intake, native page text and metadata, per-page and document status, configurable limits, deadlines, and temporary-file cleanup |
| Planned | Invoice-field extraction and evidence evaluation, OCR, model integrations, routing, and optimization |
| In progress | None |
| Implemented but unverified | None within the NR-002 acceptance criteria |
| Blocked | None |

The complete backend suite passed **49 tests in 8.33 seconds** on Windows with Python 3.13.5. This includes all 29 foundation cases and 20 PDF cases. The OpenAPI regression now checks both versioned routes and the multipart file contract. After the route inventory was updated, the isolated regression passed. A separate focused run following editable installation passed all 20 PDF cases in 7.24 seconds, including aggregate output limits and retry after intake saturation.

A real Uvicorn request returned HTTP 200 for a synthetic two-page PDF. It preserved `Total $12.30` on the digital page and flagged the image-only page for OCR. The 1,062-byte upload took 0.737 seconds on loopback, including parser startup. The installed runtime and test dependencies matched every project pin, and `pip check` reported no broken requirements.

The next proposed task is to define reference invoice fields and expected page evidence on synthetic parsed documents. The reusable parser returns text to the caller and stores no document for later retrieval. [Decision, limits, and error codes](decisions/NR-002-pdf-processing.md) · [Example request and result](../README.md#parse-a-pdf)

### NR-002 changed files

| Area | Added | Updated |
| --- | --- | --- |
| API and application | `backend/neuroroute/api/documents.py` | `backend/neuroroute/main.py`, `backend/neuroroute/__main__.py` |
| Document processing | `backend/neuroroute/documents/parser.py`, `service.py`, `errors.py` in the same directory | `backend/neuroroute/documents/schemas.py` |
| Configuration and dependencies | — | `backend/neuroroute/core/config.py`, `backend/neuroroute/core/logging.py`, `.env.example`, `pyproject.toml` |
| Tests | `backend/tests/test_pdf_intake.py` | `backend/tests/test_api.py` |
| Documentation | `docs/decisions/NR-002-pdf-processing.md` | `README.md` and the architecture, implementation status, prompt log, testing strategy, and roadmap in `docs/` |

## Foundation history

**NR-001 · Verified · 2026-12-02**

The initial workspace contained the product strategy blueprint. Inspection found no application source, dependency manifest, configuration, tests, or Git metadata. The blueprint supplied the modular-monolith decision and the distinction between task completion and verified quality. Its SHA-256 digest matched before and after implementation.

| Status | Current scope |
| --- | --- |
| Planned | Invoice acceptance criteria, extraction, providers, quality evaluation, routing, persistence, workers, agent and MCP integration, and the frontend |
| In progress | None |
| Implemented but unverified | None within the NR-001 acceptance criteria |
| Verified | Module boundaries, document and invoice contracts, field evidence, execution and usage metadata, both health routes, configuration, logging, and error responses |
| Blocked | None |

## Verification record

| Check | Observed result |
| --- | --- |
| Editable installation in a fresh virtual environment | Project and test extra installed successfully on Windows, Python 3.13.5 |
| First complete suite | 26 passed, 3 failed. The failures exposed excerpt whitespace loss, numeric date coercion, and private exception headers in responses |
| Focused retest | `python -m pytest --lf -q` ran the three failed cases. All three passed after fixes |
| Final complete suite | `python -m pytest -q` ran 29 tests. 29 passed in 1.40 seconds |
| Dependency consistency | `python -m pip check` reported no broken requirements |
| Local service | Started the installed module on loopback. Both health URLs returned HTTP 200 and `{"status":"ok"}`. Startup emitted JSON logs that excluded a synthetic query value |
| Module review | Inspected package imports, generated the invoice JSON Schema, and confirmed the versioned health route in OpenAPI |

The Windows sandbox prevented asyncio from creating its loopback socket pair. The completed suite used loopback permission and an in-process HTTP transport. The separate service smoke check used a temporary local port.

## File inventory

| Location | Files added |
| --- | --- |
| Repository root | `pyproject.toml`, `.env.example`, `.gitignore` |
| `backend/neuroroute` | `__init__.py`, `__main__.py`, `main.py` |
| `api` | `__init__.py`, `health.py`, `errors.py` |
| `core` | `__init__.py`, `config.py`, `contracts.py`, `logging.py` |
| `documents`, `invoices`, `execution`, `providers`, `costs` | `__init__.py` and `schemas.py` in each package |
| `routing`, `quality`, `mcp`, `workflows`, `database` | One `__init__.py` documenting each reserved boundary |
| `backend/tests` | `test_api.py`, `test_contracts.py`, `test_configuration.py` |
| `docs` | `architecture.md`, `development-roadmap.md`, `implementation-status.md`, `CODEX_WORKFLOW.md`, `PROMPT_LOG.md`, `testing-strategy.md` |

**Task 7 addendum.** Added the root [README](../README.md) as the public project guide. Verified its local links, package layout, configuration defaults, and API route table. The documented Windows test command passed all 29 backend tests in 1.08 seconds.

At the end of NR-001 the runtime served health and API documentation. Document IDs were opaque references. Source evidence and provider measurements were supplied data. Local verification covered Python 3.13.5. The declared Python minimum is 3.11.
