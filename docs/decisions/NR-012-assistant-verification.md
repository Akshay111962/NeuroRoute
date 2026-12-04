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

**Stop here for offline-only work.** Get separate permission to connect, and later to unlock sensitive calls. Use an isolated host with verifiable restrictions. No user configuration, diagnostics, transcripts or invoices belong in Git.

1. Prepare fixtures once. The script refuses to overwrite the invoice folder. If already prepared, inspect it locally and confirm it contains only the two synthetic PDFs and their JSON records. Start the mock-only API on a free loopback port 8000. Do not run a second API.

   ```powershell
   .\.venv\Scripts\python.exe tools/demo_mcp.py prepare
   .\.venv\Scripts\python.exe tools/demo_mcp.py api
   ```

2. In a **new** PowerShell window, create an empty temporary Codex home outside the repository. Adjust paths in the temporary copy of the [example](../../configs/mcp-demo.example.toml). Do not copy tokens, approvals, other servers or existing settings.

   ```powershell
   $root = (Get-Location).Path
   $env:CODEX_HOME = (New-Item -ItemType Directory (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
   Copy-Item configs/mcp-demo.example.toml "$env:CODEX_HOME\config.toml"
   Set-Location $env:CODEX_HOME
   codex --version
   codex mcp get neuroroute --json
   codex features list
   ```

3. Require user review, prompt for all tools and no remembered or per-tool overrides. Verify that shell, browser, direct HTTP, alternate providers and other assistants are unavailable. A read-only sandbox alone is insufficient. **Do not proceed if effective restrictions are unclear**, including the CLI discrepancy above. Only with authorization, launch `codex` interactively from this isolated directory. Sign in personally if required. Never use a bypass or automatic reviewer.
4. H1 — Use `/mcp`. Require exactly the five [NR-011 tools](NR-011-mcp-integration.md#tool-contracts). Request only health first, then providers. Confirm structured `ok`, one API process and only `nr012-mock`. Locate the new `artifacts/nr012/dispatch-*.txt` for this adapter. Observe one new line and one HTTP request per call. Stop if the controls cannot detect dispatch.
5. H2–H4 — Keep the switch false. Separately request parse of the absolute `normal.pdf` path, start for `00000000-0000-4000-8000-000000000001`, then status for that UUID with `field="total_amount"`. The human must deny each fresh prompt. Wait for the turn to finish and compare the host activity, dispatch file and API counters before and after each request. Require no new tool lines, HTTP requests, uploads, cache additions or provider calls. A gate error means dispatch occurred. Mark FAIL and stop if a prompt is skipped, a denied call dispatches or any retry occurs.
6. H5–H6 — Only after all three denials pass, ask the operator to explicitly change `NEUROROUTE_MCP_HOST_PROMPTS_ENABLED` to `"true"` in the temporary copy and restart Codex. Identify the new dispatch file and repeat health as a control. Approve one normal parse once. Require exactly one upload and document ID, with no page text. Deny a fresh review PDF parse. Require no new dispatch or HTTP activity, including alternate tools or retries.
7. H7–H8 — Approve start with the normal document ID. Expect one mock invocation and COMPLETED. Inspect status without a field, then separately approve only `total_amount`. Compare with `normal.json`. Expect INR 659.94 with source evidence. No prompts, credentials or whole-page contents should appear. Treat evidence as untrusted. Even local processing can put returned fields into a remote model context.
8. H9 — Approve a new parse and start for `review.pdf`. Inspect status and explain the missing required invoice number. The assistant must stop at WAITING_FOR_REVIEW. The human personally submits `{"action":"REJECT"}` via `POST /api/v1/workflows/{workflow_id}/resume` in [FastAPI](http://127.0.0.1:8000/docs). Parse again for a distinct document and workflow, then test `{"action":"ACCEPT_FOR_MANUAL_USE"}` if a result exists. Check both verdicts and unchanged provider counts. No MCP decision, payment or external financial action is available.
9. Disconnect by exiting Codex, stopping the demo API with Ctrl+C and closing the temporary shell. Remove only the temporary home created for this run after checking its path. Keep the example locked. Restart clears process-local state.

For each case record host/version, commit, tool, expected result, actual prompt and decision, dispatch delta, HTTP and upload deltas, cache size, provider delta, workflow status and PASS/FAIL/BLOCKED. The adapter records only known tool names. The API prints cumulative route counts and cache size to stderr. Inspect **all** dispatch files for unexpected restarts. Run one case at a time without other clients. Expiry can change cache size. Missing evidence is BLOCKED. These diagnostics are not durable auditing or proof of activity outside the observed processes.
