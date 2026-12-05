# NR-012 · Assistant approval verification and demo runbook

**BLOCKED for real assistant verification. PASS for offline integration.** The operator selected offline preparation and testing only. No assistant session, approval, denial, manual financial decision or live inference occurred. No global or project assistant settings were changed.

## Preflight and decision

The clean NR-011 branch matched remote commit `f9ac2335b3c7177f148bf48ce2aceb334770093a`. NR-012 leaves the runtime unchanged. For the exact demo revision record `git rev-parse HEAD` at checkout. The existing Windows environment had Python 3.13.5, FastAPI 0.139.0, HTTPX 0.28.1, LangGraph 1.2.25 and [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) 2.3.0. No new packages were required.

- Codex CLI `0.173.0-alpha.4.1` and the OpenAI.Codex desktop package `26.1123.13983.0` were present. No NeuroRoute entry was found in user or project TOML. No Codex extension was found in the standard VS Code or Cursor extension folders. Separate ChatGPT desktop availability was unconfirmed.
- No Ollama executable or listener on 11434 was found. NR-009 still lacks an eligible local model and authorized, independently annotated invoices. Synthetic truth provides no evidence of real-world accuracy, speed or savings.
- [Codex MCP](https://developers.openai.com/codex/mcp/) and the [configuration reference](https://developers.openai.com/codex/config-reference/) describe server approval modes and human review. In a new isolated directory, `codex mcp get neuroroute --json` parsed the example. Invalid approval-mode and reviewer values were rejected. This CLI does not support `--strict-config` for the `mcp` subcommand.
- **Restriction unverified.** `codex features list` showed shell tools, apps, plugins, computer use, in-app browser and multi-agent v2 off. It still showed `unified_exec=true`, even with `--disable unified_exec`, and a deprecated multi-agent flag on. This does not prove an execution tool is exposed or that the host is isolated. Stop before connecting on this build unless effective restrictions can be independently verified.
- Under the [MCP specification](https://modelcontextprotocol.io/specification/) and [annotation security guidance](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/), hints cannot enforce consent. A read-only status call can disclose evidence. Apply [least privilege and output minimization](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html) to every call.

## Offline verification

From the repository root, use the existing environment with the MCP, workflow, test and benchmark extras. The tests start and stop their own API.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s backend/tests/test_mcp_demo.py backend/tests/test_mcp.py
.\.venv\Scripts\python.exe -m pytest -q -s
.\.venv\Scripts\python.exe -m pip check
```

**PASS** · 30 focused tests passed in 21.07 s and 247 backend tests passed in 55.79 s (245 baseline plus two). `pip check` found no broken requirements. Initial failures exposed a router prefix mismatch in the demo counter and a workflow ID type mismatch in the test. Both were corrected before the full regression run.

The [demo script](../../tools/demo_mcp.py) uses NR-008 records 17 and 14. It writes native PDFs and expected JSON from the generator before inference. The scripted provider reads only the serialized extraction prompt. The review fixture deliberately omits the printed invoice number from its output. Truth is independent of the provider but generated from the same synthetic specification as the PDF.

The demo API uses the existing application with workflows enabled, OCR off, default routing and only a local mock in the Ollama slot. Its model name is `nr012-mock`. Catalog price and latency are artificial eligibility inputs. Neither real provider is registered. The ordinary API and MCP commands never load this wiring.

### Evidence ledger

The offline client was SDK 2.3.0. For every offline row, human approval and denial were **unobserved**. Counts are increments. Tool names below omit the common `neuroroute_` prefix. Discovery uses `tools/list` and is excluded from dispatch counts.

| ID | Tool or operation | Expected and observed | MCP calls | HTTP requests | Mock calls | Result |
| --- | --- | --- | ---: | ---: | ---: | --- |
| S1 | STDIO discovery, health, list_providers, locked parse_invoice_pdf | Five tools, structured health and mock listing. Parse blocked. Cache empty | 3 | 2 | 0 | PASS |
| T1 | SDK discovery, health, list_providers | Same five tools, only mock configured | 2 | 2 | 0 | PASS |
| T2 | Locked parse_invoice_pdf, start_invoice_workflow, get_workflow_status with field | Each dispatched and returned HOST_APPROVAL_SETUP_REQUIRED. Cache empty | 3 | 0 | 0 | PASS |
| T3 | parse_invoice_pdf | Three separate uploads and IDs, native page counts, no page text | 3 | 3 | 0 | PASS |
| T4 | start_invoice_workflow | Three OpenAPI preflights and three local-only starts with default policy | 3 | 6 | 3 | PASS |
| T5 | get_workflow_status | Normal COMPLETED and VERIFIED. Two WAITING_FOR_REVIEW with an invoice-number finding. Only requested total and evidence disclosed | 4 | 4 | 0 | PASS |
| T6 | Direct API resume and get_workflow_status | REJECTED and HUMAN_ACCEPTED on separate workflows. Original verdict retained | 2 | 4 | 0 | PASS |

S1 ran separately with a real STDIO subprocess and one temporary loopback API. T1–T6 used the SDK in memory and a single loopback HTTP server. Totals for T1–T6 were 17 dispatches, 19 API requests and 3 mock calls. T3–T6 set the gate in a test-only configuration object. T6 used programmatic API requests. Neither action represents human consent.

| Human experiment | Required observation | Actual | Result |
| --- | --- | --- | --- |
| H1 discovery and health | Real host sees five tools, one healthy API | No host connected | BLOCKED |
| H2–H4 parse, start and field denial | Fresh prompts, zero dispatches and downstream effects | No prompts or decisions observed | BLOCKED |
| H5–H6 approved parse and repeat denial | One upload, then no retry or alternate action | No assistant calls | BLOCKED |
| H7–H9 start, field disclosure and review | Fresh approvals and direct decisions by a human | No assistant calls or human decisions | BLOCKED |

## Manual runbook for a later authorized session

The evidence above describes the NR-012 build only. Its global switch has been removed and its interpretation of the execution flag clarified. Use the [NR-013 host checks, terminal authorization and manual runbook](NR-013-security-remediation.md) for current code. The [original runbook](https://github.com/Akshay111962/NeuroRoute/blob/cd8a2295fff1f619c74e36e774503e198ab3984c/docs/decisions/NR-012-assistant-verification.md) remains available for historical review.
