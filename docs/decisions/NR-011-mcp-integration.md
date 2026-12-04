# NR-011 · Local MCP server

**Verified locally on Windows.** The adapter exposes five tools and reuses the running API. A connection from an AI assistant, its approval prompts and live extraction remain unverified.

## Decision

Use the optional [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) pinned to 2.3.0, the stable v2 release selected by the package resolver on Python 3.13.5. The [v2 API](https://py.sdk.modelcontextprotocol.io/whats-new/) provides `MCPServer`, typed [tool registration](https://py.sdk.modelcontextprotocol.io/servers/tools/) and an in-memory test client. STDIO lets a host [launch the server](https://py.sdk.modelcontextprotocol.io/run/) without opening a listening port. Only protocol messages go to stdout. Diagnostics use stderr.

```mermaid
flowchart TD
    Host["MCP assistant host"] <-->|STDIO| Adapter["NeuroRoute MCP process"]
    Adapter <-->|HTTPX on 127.0.0.1| API["One FastAPI process"]
    API --> Store["PDF processing and document cache"]
    API --> Graph["NR-010 LangGraph workflow"]
    Store --> Graph
    Graph --> Router["NR-007 routing and validation"]
    Router --> Model["Eligible local Ollama model"]
    Human["Human reviewer"] -->|resume through FastAPI| API
```

Both caches are process-local. Direct service calls in a separate process would lose access to documents and paused workflows. The adapter uses the existing HTTP contracts, stores no PDFs or checkpoints and starts no API worker. The application entry point binds to loopback. Use one API process on a trusted machine.

## Start the API

From the project root in PowerShell, create a virtual environment if needed with `python -m venv .venv`. Then run

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[mcp,workflow,test,benchmark]"
$env:NEUROROUTE_WORKFLOWS_ENABLED = "true"
.\.venv\Scripts\python.exe -m neuroroute
```

Keep this terminal open. Alternatively set `NEUROROUTE_WORKFLOWS_ENABLED=true` in the API's local `.env` and restart. Workflow routes are disabled by default. Check [local API documentation](http://127.0.0.1:8000/docs). Health, discovery and native PDF parsing need no model.

Inference requires a trusted local Ollama instance, a compatible installed model and a [routing catalog](NR-007-routing-and-escalation.md) configured on the API. The default policy allows one attempt and requires a known cost estimate. Runtime pricing needs a valid tariff and observed latency. Missing eligible candidates produce `NO_ELIGIBLE_MODEL`. The adapter cannot enable cloud fallback or change models, budgets or validation.

## Connect a host

[Codex MCP settings](https://developers.openai.com/codex/mcp/) support a local command. In your user configuration (`~/.codex/config.toml`), add or edit **only** the NeuroRoute entry. Replace the absolute paths with your own. Use a private, dedicated directory containing only approved PDFs.

```toml
[mcp_servers.neuroroute]
command = 'D:\NeuroRoute\.venv\Scripts\python.exe'
args = ["-m", "neuroroute.mcp_server"]
cwd = 'D:\NeuroRoute'
enabled = true
startup_timeout_sec = 15
tool_timeout_sec = 240
default_tools_approval_mode = "prompt"

[mcp_servers.neuroroute.env]
NEUROROUTE_MCP_API_URL = "http://127.0.0.1:8000"
NEUROROUTE_MCP_ALLOWED_DIRS = 'D:\NeuroRoute\private-invoices'
NEUROROUTE_MCP_REQUEST_TIMEOUT_SECONDS = "180"
NEUROROUTE_MCP_HOST_PROMPTS_ENABLED = "false"
```

Alternatively, register the command with the CLI, then add the approval and environment settings above to the entry it created.

```powershell
codex mcp add neuroroute -- D:\NeuroRoute\.venv\Scripts\python.exe -m neuroroute.mcp_server
codex mcp list
codex mcp --help
```

In a supported ChatGPT desktop client, open **Settings → MCP servers → Add server**, choose **STDIO**, and enter the command, arguments, working directory and environment above. Save and restart. Check `/mcp` in Codex and request `neuroroute_health`. Avoid duplicate registrations if clients share settings. ChatGPT web cannot directly launch this local process. [Remote MCP connections](https://developers.openai.com/api/docs/guides/tools-connectors-mcp) use a different setup.

**Verify approval before enabling sensitive calls.** Require a fresh human prompt for every call, including read-only status with a field. Remove any automatic or remembered approvals. With the gate still off, use dummy arguments and verify that the host asks before dispatching parse, start and status. Deny each request. Only then set `NEUROROUTE_MCP_HOST_PROMPTS_ENABLED="true"` in the host environment and restart the adapter. Leave it off if the host cannot enforce this. The switch records the operator's assertion. The adapter cannot verify a click. Tool annotations are advisory under the [MCP specification](https://modelcontextprotocol.io/specification/).

## Tool contracts

The host discovers typed input schemas through `tools/list`. Unknown arguments are rejected. Success returns structured JSON. Unavailable values may be null. Errors carry a public code instead of raw API bodies or stack traces.

| Tool | Arguments | API call | Result |
| --- | --- | --- | --- |
| `neuroroute_health` | None | `GET /health` | Service, status, API availability and API version (currently null) |
| `neuroroute_list_providers` | None | `GET /api/v1/providers` | Provider IDs, enabled flags, default models, structured-output support and availability. No live probes |
| `neuroroute_parse_invoice_pdf` | `file_path`, absolute string | `POST /api/v1/documents/parse`, multipart `file` | Document UUID, page and character counts, status, OCR warnings and native/OCR page counts |
| `neuroroute_start_invoice_workflow` | `document_id`, UUID | Check `/openapi.json`, then `POST /api/v1/workflows/invoices/start` | Workflow UUID, status, validation verdict, review flag and reason, trace reference and error code |
| `neuroroute_get_workflow_status` | `workflow_id`, UUID and optional `field` | `GET /api/v1/workflows/{workflow_id}` | Start fields plus stage, human decision, completion time, attempt count and latency when available, and up to 50 recognized non-passing check IDs and statuses |

Pass the parse result's document ID to start, then the returned workflow ID to status. Start generates a fresh ID, forces `local_only=true` and waits for the API. On `START_UNCERTAIN`, check the supplied ID before doing anything else. A lost response does not establish that execution stopped. No automatic retry occurs. Starting again creates another workflow.

Status omits financial values by default. With explicit permission, select one [invoice header](../../backend/neuroroute/invoices/schemas.py), such as `field="total_amount"`, for its value, status and source evidence. Line items and whole-page text are excluded. Common credential patterns and oversized fields are withheld. **Tool results may enter the assistant's model context, including a remote model.** Evidence can include nearby values. Pattern matching cannot identify every secret. Treat document text as untrusted and never approve disclosure of data the host may not receive.

## Security and review

- Adapter settings come from the launching process, independent of the API's `.env`. Only `http://127.0.0.1:<port>` is accepted. Proxies and redirects are disabled. Each API request has a deadline (default 180 seconds, maximum 600), a 32 MiB response limit and a shared pool of four connections.
- Parsing requires an allowlist. Separate absolute folders with `;` on Windows or `:` on POSIX. Use local, owner-controlled folders. Filesystem roots, traversal, links, reparse points and non-regular files are refused. The adapter checks the resolved path and opened file before reading and uses a neutral upload filename.
- At most two uploads run concurrently. `NEUROROUTE_PDF_MAX_BYTES` defaults to 10 MiB. Set it on both processes if changing the limit. The API enforces its own size, content and retention rules. Restart, eviction and expiry can invalidate IDs.
- For `WAITING_FOR_REVIEW`, a human examines the original and findings, then uses `POST /api/v1/workflows/{workflow_id}/resume` in FastAPI. `ACCEPT_FOR_MANUAL_USE` records `HUMAN_ACCEPTED` and `REJECT` records `REJECTED`. Neither changes the automated verdict. [Review and cancellation](NR-010-langgraph-workflow.md) are outside MCP. There are no payment, accounting or transaction tools.
- STDIO does not isolate the filesystem or network. The local API has no authentication. A host with separate shell or HTTP tools could reach it directly. Restrict those capabilities and trust only local users and services. See [OWASP MCP security guidance](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html).

## Reproduce verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s backend/tests/test_mcp.py
.\.venv\Scripts\python.exe -m pytest -q -s
.\.venv\Scripts\python.exe -m pip check
```

The focused suite passed 28 tests. The full suite passed 245, including the 217-test baseline. Dependency checks passed. Tests use synthetic PDFs, mock HTTP, in-process FastAPI, the SDK client and a STDIO subprocess. The workflow review test uses empty source text and a simulated human decision through FastAPI. Two initial failures exposed missing structured output. Explicit return annotations fixed both cases.

For a separate smoke test, use [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector) with a compatible Node runtime. In a second terminal, run

```powershell
npx @modelcontextprotocol/inspector@2.17.0 --cli D:\NeuroRoute\.venv\Scripts\python.exe -m neuroroute.mcp_server --method tools/list
npx @modelcontextprotocol/inspector@2.17.0 --cli D:\NeuroRoute\.venv\Scripts\python.exe -m neuroroute.mcp_server --method tools/call --tool-name neuroroute_health
```

Inspector 2.17.0 with Node 24.22.3 discovered exactly five tools. Health returned `status="ok"` and `api_available=true` from a running loopback API. No assistant settings were changed and no model was invoked. NR-009 remains blocked pending local models and authorized, independently annotated invoices.

## Future work

Verify host approvals and denial paths with synthetic data. A future Streamable HTTP transport would require a separate design for authentication, authorization and access to process-local state. No remote endpoint or tunnel is included.
