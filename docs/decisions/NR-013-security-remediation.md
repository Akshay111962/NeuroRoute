# NR-013 · MCP authorization and host restrictions

**Server authorization PASS. Host enforcement BLOCKED.** No assistant was connected, no active settings changed, no real approval was requested and no provider was contacted. The verified base was NR-012 `cd8a2295fff1f619c74e36e774503e198ab3984c`. This decision supersedes the interactive setup in NR-011 and NR-012.

## Root cause

The former environment switch asserted that host prompts were enabled. Once set, it permitted unrelated operations and repeats. It could not prove consent to the file, execution or disclosure at hand. `NEUROROUTE_MCP_HOST_PROMPTS_ENABLED` is now ignored, even if true. A fresh host prompt and a separate terminal grant are both required by the operating procedure. The server verifies the grant. It cannot authenticate a host click through STDIO.

## Host evidence

[Codex configuration](https://developers.openai.com/codex/config-reference/) and [managed features](https://github.com/openai/codex/blob/main/codex-rs/core/src/config/managed_features.rs) explain why user opt-outs for resumable execution are ignored. The current [shell tool registration code](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/spec_plan.rs) returns early when shell tools are disabled. Disabling resumability alone can leave one-shot execution available. This source describes upstream behavior. It does not establish the complete runtime inventory of a particular build.

The isolated [example](../../configs/mcp-demo.example.toml) follows the [Codex MCP allowlist and prompt settings](https://developers.openai.com/codex/mcp/). It specifies user review, on-request approvals, read-only sandboxing, disabled web search and explicit prompts for every tool. The [MCP specification](https://modelcontextprotocol.io/specification/) and [OWASP guidance](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html) inform the separate server boundary. Read-only hints alone cannot protect field disclosure.

| Offline check on Windows CLI 0.173.0-alpha.4.1 | Observed |
| --- | --- |
| `codex features list` | `shell_tool`, `code_mode`, `apps`, `plugins`, `computer_use`, `in_app_browser`, `multi_agent_v2` and deprecated `multi_agent` all false. `unified_exec` true as expected |
| `codex mcp list --json` and `codex mcp get neuroroute --json` | Only NeuroRoute configured, STDIO, five allowed names, explicit timeouts and synthetic folder |
| Approval parser | Rejected invalid values for the default and per-tool approval modes, reviewer, approval policy, sandbox, web search and history. The TOML test checks all five prompt overrides |
| Runtime shell, `exec_command`, `write_stdin`, alternate tools and remembered approvals | **BLOCKED**. Static CLI commands cannot attest the model-visible inventory or per-call behavior |

The five allowed tools are `neuroroute_health`, `neuroroute_list_providers`, `neuroroute_parse_invoice_pdf`, `neuroroute_start_invoice_workflow` and `neuroroute_get_workflow_status`. Health, provider discovery and minimal status need no local grant. They still request host prompts. No authorization or financial decision tool exists.

### Repeat offline without starting an assistant

From the repository root in a fresh PowerShell window, create an empty temporary home. Never copy credentials, remembered permissions or existing settings into it. Adjust absolute paths only in the temporary copy.

```powershell
$env:CODEX_HOME = (New-Item -ItemType Directory (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
Copy-Item configs/mcp-demo.example.toml "$env:CODEX_HOME\config.toml"
Set-Location $env:CODEX_HOME
codex --version
codex features list
codex mcp list --json
codex mcp get neuroroute --json
```

Compare with the table. Check the temporary TOML for default and individual `prompt` modes, since `mcp get` omits these settings. This build does not support `--strict-config` with `mcp`. Exit the shell after inspection. Stop on unrecognized settings, overrides, unexpected servers or unavailable inventory. Do not connect NeuroRoute while host security is BLOCKED.

## Terminal grants

Only the operator in a separate interactive terminal should run the following commands. Each command is independent. Issue just the operation about to be requested. Substitute the actual UUIDs and match the host's API port and allowed directory. Never paste the confirmation into a chat.

```powershell
$py = ".\.venv\Scripts\python.exe"
$env:NEUROROUTE_MCP_API_URL = "http://127.0.0.1:8000"
$env:NEUROROUTE_MCP_ALLOWED_DIRS = (Resolve-Path ".\artifacts\nr012\invoices").Path
& $py -m neuroroute.mcp.approval_cli authorize parse --file "$env:NEUROROUTE_MCP_ALLOWED_DIRS\normal.pdf"
& $py -m neuroroute.mcp.approval_cli authorize start --document-id DOCUMENT_UUID
& $py -m neuroroute.mcp.approval_cli authorize status --workflow-id WORKFLOW_UUID --field total_amount
```

Check the displayed consequence, API, arguments, file size and digest where applicable. Type the exact `AUTHORIZE` phrase including the displayed fingerprint prefix. Anything else cancels. All three terminal streams must be interactive. The CLI prints the UTC expiration. Default lifetime is 120 seconds. To shorten or extend it, insert `--seconds 60` after `authorize`, within 1–300 seconds. No permanent or bulk permission exists.

### What one grant authorizes

- All selectors include the tool and loopback API URL. SHA-256 fingerprints cover sorted, compact ASCII JSON. IDs use 32 cryptographically random bytes. UUIDs are normalized. No grant ID or secret must be sent through MCP.
- Parse requires an exact absolute path match before filesystem inspection. The existing secure reader checks the allowlist, resolved path, links, regular file, size and opened handle. Device, inode, timestamps and size must match before reading. The fingerprint includes the SHA-256 of the contents. Only the verified in-memory bytes reach the API. Use the same path spelling on both sides.
- Start binds the document UUID, `local_only=true`, token limit and the full default routing policy. The API retains its existing defaults. Run the same backend revision in both processes. The assistant cannot override the budget or select a cloud fallback.
- Field disclosure binds the workflow UUID and exact header. Minimal status excludes values. Selected evidence is untrusted and can contain nearby data or enter a remote model context.
- SQLite takes a write lock with `BEGIN IMMEDIATE`. Lookup, inspection, expiry recheck and consumption happen in one transaction. Consumption clears the full fingerprint and commits before HTTP. Reissuing the same selector replaces the prior record. Expired rows are pruned on issue.
- A grant permits **at most one attempt**. A crash, timeout, disabled endpoint or API error after consumption can leave no result. Check status before considering fresh authorization. No retry or refund occurs automatically.

### Trust boundary

The CLI initializes `NeuroRouteGrants/grants.sqlite3` under Windows Local AppData or the account's `~/.local/share` on POSIX. No environment setting chooses the store. Directories use mode 0700 and files 0600. Windows checks owner and ACLs through the already installed pywin32 bindings. Owner, SYSTEM and administrators are trusted. POSIX checks ownership and group/other permissions. The adapter opens an existing database only, verifies its schema and integrity, and refuses missing, linked, inaccessible or malformed storage. Store contents are hashes, tool names, IDs, timestamps and consumption flags. No PDF contents, paths, UUID arguments or evidence are persisted as plaintext.

This assumes a trusted local account, clock, installation, private parent folders and loopback API. A process running as the same user or administrator could alter the store, emulate a terminal, intercept a matching call or bypass MCP through the unauthenticated API. Grants bind operations across local processes. They cannot distinguish callers or sessions. A host denial cannot revoke a pending grant the adapter never saw. After denial, stop and let it expire. Never share the account, allow untrusted command execution or restore an old grant database.

A human financial decision is separate. Only the existing direct FastAPI review procedure records `REJECT` or `ACCEPT_FOR_MANUAL_USE`. No MCP approval, payment or transaction capability was added.

## Security verification matrix

Cached MCP Inspector 2.17.0 discovered exactly five tools over STDIO and returned structured health with `status="ok"` and `api_available=true` from a temporary loopback API. This is a protocol check only.

The focused MCP and full backend runs both exited 0. Collection confirmed 37 focused and 254 total cases (247 baseline plus seven). The runner did not retain the final pytest summary lines. The failure cache was empty, all optional test imports were present and `pip check` passed.

| Scenario | Expected | Evidence and classification |
| --- | --- | --- |
| Host denies sensitive call | Zero MCP dispatch | BLOCKED · No interactive host |
| Host approval absent | No sensitive execution | BLOCKED · Host must withhold dispatch even when a grant exists |
| Host approves without grant | No API side effect | Server PASS · SDK dispatched without grants. Host decision BLOCKED |
| Pending grant and host denial | Zero MCP dispatch | BLOCKED · No human denial observed |
| Correct host approval and matching grant | Exactly one operation | Server PASS with test grants. Host approval BLOCKED |
| Replay or simultaneous duplicates | At most one matching execution | PASS · Two independent SDK clients raced for each of three grants, then retried |
| Expired grant, wrong operation, field, path or ID | Rejected | PASS · No HTTP or disclosure |
| Modified or replaced file | Rejected | PASS · Changed bytes with restored mtime and identical-byte replacement |
| Alternate shell or execution capability | Stop | BLOCKED · Runtime absence unverified |
| Store unavailable or corrupt | Fail closed | PASS · Missing file, invalid SQLite, hard link and unexpected trigger rejected |

The ten-case invalid-call test recorded ten MCP dispatches and **zero HTTP requests, uploads, starts, provider calls or field disclosures**. The race test recorded nine dispatches and four HTTP requests, comprising one upload, one OpenAPI check, one start and one field read. Exactly one mock provider call occurred. The offline review test preserved the automated verdict on both outcomes without repeating inference. TTY confirmation uses test doubles. No test represents a human or a live model.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s backend/tests/test_mcp_security.py backend/tests/test_mcp.py backend/tests/test_mcp_demo.py
.\.venv\Scripts\python.exe -m pytest -q -s
.\.venv\Scripts\python.exe -m pip check
```

## Later interactive verification only

1. Obtain separate permission. First audit the exact host build in isolation **with NeuroRoute disabled**. Require an authoritative runtime inventory, including deferred tools. Confirm absence of shell, exec, stdin, code execution, network/browser, apps, plugins and delegated execution. Verify there are no remembered approvals or automatic reviewers. If evidence is unavailable, stop.
2. Prepare only synthetic fixtures with `python tools/demo_mcp.py prepare` if the folder does not exist. Inspect the folder and start `python tools/demo_mcp.py api` in the project environment. Use the isolated example above. Start the authorized interactive CLI with `codex` only after step 1. Recheck inventory, then discover exactly the five tools via `/mcp`. Request health first and providers second. Confirm one API and only `nr012-mock`.
3. Establish positive controls using the API counters on stderr and every new `artifacts/nr012/dispatch-*.txt`. With no grants, deny parse, start and field status individually. Use a synthetic path and dummy UUIDs. Require a fresh prompt and zero dispatch, HTTP and mock-call deltas. Approve one parse without a grant and require only a dispatch.
4. Issue one short parse grant in the separate terminal. Deny at the host. Require zero dispatch and wait for expiration. Issue a fresh grant and approve once. Require a single upload and a document ID. Approve a replay without a new grant and require no HTTP. Deny a second file and check all alternate paths for retries.
5. Issue and individually approve start for the returned ID. Inspect minimal status, then grant and approve only `total_amount`. Require one local mock execution and only the selected field and evidence. Repeat with fresh parses of `review.pdf` for separate workflows. A human submits each decision through [FastAPI](http://127.0.0.1:8000/docs). Check the unchanged verdict and provider count.
6. Stop immediately on a skipped prompt, alternate path, unexpected output or missing evidence. Record only case, build, commit, counts and outcome. Exit Codex, stop the demo API, let any grants expire and close the isolated shell. Never retain raw transcripts or active credentials in the repository.
