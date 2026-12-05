# Prompt log

## NR-017

[Full request](prompts/NR-017.md). Implemented a restricted remote API and tested signed synthetic tokens without creating a tenant or connecting an assistant. [Authentication design](decisions/NR-017-api-authentication.md)

## NR-016

[Full request](prompts/NR-016.md). Reviewed local contracts and primary sources. Proposed a four-tool remote adapter, a human upload and review page, an external issuer and owner-scoped persistence. [Decision and implementation gates](decisions/NR-016-public-mcp-architecture.md). Await architecture approval before NR-017.

## NR-015

[Full request](prompts/NR-015.md). The operator authorized a temporary official stable binary and offline mock test after initially selecting source review only. Verified the archive digest, compared both builds and removed the temporary binary. No assistant connection or human approval test occurred. [Decision and evidence](decisions/NR-015-stable-host-assessment.md)

## NR-014

[Full request](prompts/NR-014.md). Inspected the installed CLI using a disposable mock-only configuration. Stopped before human approval testing because the runtime inventory was incomplete. Production code and active settings are unchanged. [Host inventory and security matrix](decisions/NR-014-host-verification.md)

## NR-013

[Full request](prompts/NR-013.md). Replaced the global permission switch with short-lived single-use grants. Restricted the isolated example and tested the server offline without connecting an assistant or modifying active settings. [Security matrix and manual procedure](decisions/NR-013-security-remediation.md)

## NR-012

[Full request](prompts/NR-012.md). The operator chose offline preparation and testing only. Verified the synthetic workflow, added dispatch counters and checked an isolated example with the installed CLI. Real assistant approval and denial are BLOCKED. [Evidence and demo runbook](decisions/NR-012-assistant-verification.md)

## NR-011

[Full request](prompts/NR-011.md). Verified locally on the NR-010 baseline `1dafa6b`. Five optional STDIO tools share the running API through loopback HTTPX. Workflows are local-only and human decisions stay in FastAPI. Assistant approval behavior is unverified and NR-009 live evaluation remains blocked. [Decision and usage](decisions/NR-011-mcp-integration.md)

## NR-010

[Full request](prompts/NR-010.md). Added an opt-in LangGraph invoice workflow on verified NR-009 commit 404ae34. Review resumption preserves the automated verdict and never redispatches inference. Live model evaluation remains blocked. [Decision and usage](decisions/NR-010-langgraph-workflow.md)

## NR-009

[Full request](prompts/NR-009.md). Added local discovery, paired Ollama trials, private annotation review and resource measurements to NR-008. Live evaluation is blocked by missing models and authorized invoices. [Decision and usage](decisions/NR-009-live-local-evaluation.md)

## NR-008 · Benchmarking and cost intelligence

[Complete request](prompts/NR-008.md). Confirmed the clean NR-007 base a432dc5 on GitHub. Added independent answer keys and a paired benchmark client with offline scoring. The experiment used real PDF parsing and selective CPU OCR, scripted responses and fixture prices. The baseline was fixed before the test run. No live inference or restricted dataset access occurred. [Methods, results and limitations](decisions/NR-008-benchmarking-and-cost-intelligence.md)

## NR-007 · Cost-aware routing

[Complete request](prompts/NR-007.md). Built on the pushed NR-006 commit bf40e13. Added explicit eligibility, versioned pricing, conservative budget reservations and a two-attempt quality gate. All 179 backend tests passed. [Decision](decisions/NR-007-routing-and-escalation.md)

## NR-006 · Multi-provider execution

[Original request](prompts/NR-006.md). Extended invoice generation with explicit asynchronous provider selection and added inference and discovery endpoints. Fixed async Groq response parsing and retested all 155 cases. [Decision](decisions/NR-006-provider-architecture.md)

## NR-005 — Financial Validation & Evidence Verification Engine

The [original request](prompts/NR-005.md) calls for independent source checks and conditional arithmetic on the extraction response. Inspection and a 103-test regression run confirmed the existing contracts, recent-document store, and mocked provider path. No extraction contract changes were necessary.

Added a validation module, a versioned endpoint, Babel currency precision, and configurable minor-unit tolerance. Review identified the risk of counting a discount twice. A source-order guard and regression case cover discounts printed before the subtotal. The final backend run passed 145 cases. [Decision, test evidence and Git history](decisions/NR-005-financial-validation.md)

## NR-004 — AI-Powered Financial Invoice Extraction

The [original request](prompts/NR-004.md) is preserved verbatim. The task adds local structured invoice extraction, deterministic evidence checks, a recent-document lookup, and usage reporting. Inspection found the foundation on main and working PDF/OCR changes outside Git history. The prerequisite commit on the feature branch preserves that work separately. The earlier provider module contained usage metadata only.

Two symbol-only fixtures initially triggered the empty-text guard. Adding printed context preserved the guard and allowed both currency checks to run. The complete suite passed 103 cases. Live inference remains blocked by the unavailable local model. [Decision and verification](decisions/NR-004-structured-invoice-extraction.md)

Earlier entries describe scope and results at the time of each task.

## NR-003 — Intelligent OCR and Scanned Document Processing

**Completed** 2026-12-03 · **Verified on CPU**

The [original development prompt](prompts/NR-003.md) is preserved verbatim. It requested a Paddle-independent OCR interface, selective local rendering and inference, compatible page contracts, configurable modes and limits, mocked tests, and one real synthetic invoice check.

Kept the NR-002 native worker and added a document-scoped OCR worker. Verified the Windows CPU dependency set before installation and provisioned the official PP-OCRv6 small model pair. The CPU smoke returned all three printed lines after the runtime received normal user-cache access. Runtime limitations, observations, and verification details are in the [OCR decision](decisions/NR-003-ocr-engine.md) and [implementation status](implementation-status.md).

## NR-001 — NeuroRoute Project Foundation

**Date** 2026-12-02  
**Status** Verified

**Request.** Inspect the repository and establish a reusable Python, FastAPI, and Pydantic modular monolith for an AI task execution platform. Define contracts for the first financial document workload, add health and configuration infrastructure, run isolated tests, and document the permanent development loop.

**Scope.** The task covered architecture and contracts through a working local service. The user reserved live providers, OCR, extraction, automatic routing, MCP tools, LangGraph agents, the React dashboard, authentication, billing, and production deployment for later tasks.

**Decisions.** Use document and task UUIDs, nullable invoice fields with field-level excerpts, decimal monetary values, and a provider-neutral usage contract. Keep the liveness URL stable and expose the same handler under the v1 prefix.

**Outcome.** A clean editable installation succeeded. The final backend suite reported 29 passes. Both health URLs responded during a real loopback check. The implementation status records the three initial failures, their fixes, the retest, and the file inventory.

[Implementation status](implementation-status.md) · [Architecture](architecture.md) · [Permanent workflow](CODEX_WORKFLOW.md) · [Testing and local setup](testing-strategy.md)

### Task 7 — Public GitHub README

Added the [project README](../README.md) with the product objective, implemented architecture, local setup, API reference, and planned capabilities. Checked its relative links, package layout, environment defaults, and test command against the repository. The backend suite reported 29 passes. The development workflow now calls for README updates when public project details change.

## NR-002 — Financial Document Intake & PDF Processing

**Completed** 2026-12-03 · **Verified**

The request called for native PDF text and metadata extraction with bounded upload and parsing, page-level OCR detection, safe rejection, and synthetic tests. Verified the pypdf 7.2.0 release and its parser configuration against official documentation. Implemented one multipart endpoint in the document module, reused the foundation contracts and settings, and kept invoice logic outside the parser.

The first focused run caught a PDF-fixture API mismatch. The first full run then identified a foundation test whose OpenAPI inventory needed the new route. Corrected both and retained the original health and lifecycle assertions. The final suite passed 49 tests. A loopback request verified the response for mixed digital and image-only pages. OCR, invoice extraction, and subsequent development tasks remain planned. [Implementation status](implementation-status.md) · [PDF decision](decisions/NR-002-pdf-processing.md)
