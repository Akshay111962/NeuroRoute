# NR-014 · Isolated Codex host security verification

**HOST SECURITY BLOCKED.** The installed CLI's offline prompt builder declared `functions.exec` and `collaboration.spawn_agent` even though the isolated feature list showed Code Mode and multi-agent execution off. The complete nested and deferred inventory was unavailable. Under the NR-014 stop rule, the interactive experiment was not authorized or started. No real NeuroRoute server was connected, no sign-in occurred and no active settings changed.

## Scope and evidence

The verified base was [NR-013](NR-013-security-remediation.md), commit `e9a732bbc4dc646efbd01dd622f5765fb0449e74`. The host was Windows Codex CLI `0.173.0-alpha.4.1`. This report separates configuration, diagnostic declarations, interactive host behavior and mock dispatch. It contains no raw prompt, command arguments from a trace, credential or local user path.

### 1. Configuration · PASS for static checks

The [offline checker](../../tools/security/check_host.py) uses a fresh private temporary directory with an empty working folder and a new `CODEX_HOME`. It passes a minimal process environment and uses file-based credential storage in the empty home. It copies no settings or authentication. The initial MCP list was empty. With the generated TOML it contained exactly one required STDIO server, `nr014_probe`. Nothing loads the production adapter or the NR-012 demo.

| Installed CLI check | Observed |
| --- | --- |
| `features list` | `shell_tool`, `code_mode`, `multi_agent`, `multi_agent_v2`, `request_permissions_tool`, `apps`, `plugins` and `computer_use` false |
| Browser flags | `in_app_browser`, `browser_use`, `browser_use_external`, `browser_use_full_cdp_access` and `browser_annotation_api` false |
| Resumable execution | `unified_exec` true, unchanged |
| Policy | `on-request`, reviewer `user`, sandbox `read-only`, web search disabled, history persistence off |
| `mcp list --json`, `mcp get nr014_probe --json` | One server, five allowed names, no disabled tools or forwarded user variables |
| Approval settings | Default and all five individual modes set to `prompt`. Invalid overrides rejected for each policy key tested |

The checker compares flags with the installed registry and uses parser rejection to check settings omitted from `mcp get`. These checks cannot attest prompts, remembered choices or a live model's permissions. [Codex configuration reference](https://developers.openai.com/codex/config-reference/) · [MCP server options](https://developers.openai.com/codex/mcp/)

### 2. Diagnostic inventory · BLOCKED

The checker inspected debug help, then used `codex debug prompt-input` with synthetic text. The [version-matched prompt builder](https://github.com/openai/codex/blob/rust-v0.173.0-alpha.4.1/codex-rs/core/src/prompt_debug.rs) builds a diagnostic thread, returns the input portion and skips the inference turn. The output contained six messages and one `additional_tools` item. Its structured declarations contained these three namespaces and twelve tools.

| Namespace | Declared tool names | Interpretation |
| --- | --- | --- |
| `functions` | `exec`, `wait`, `request_user_input`, `request_user_input_async`, `send_message_to_user_async` | Execution wrapper, waiting and user interaction. The wrapper's full callable surface is unknown |
| `clock` | `sleep` | Waiting |
| `collaboration` | `followup_task`, `interrupt_agent`, `list_agents`, `send_message`, `spawn_agent`, `wait_agent` | Delegation and coordination are declared. Their effective authority is unverified |

- No direct `exec_command`, `write_stdin` or shell declaration appeared in that item. `exec_command` and `shell` occurred in text. Neither a mention nor the absence of a direct declaration proves reachability through the wrapper.
- Text also mentioned `apply_patch`, `list_mcp_resources`, `list_mcp_resource_templates`, `read_mcp_resource` and `tool_search`. Patching could modify files if permitted. Resource and search tools may expose data or deferred tools. These mentions do not demonstrate shell execution.
- No direct browser, computer-use, apps, plugin or permission-request declaration appeared in that item. The five mock tools were also absent as direct declarations. Their allowlist and SDK discovery cannot prove live host exposure.
- Both [current upstream registration](https://github.com/openai/codex/blob/main/codex-rs/core/src/tools/spec_plan.rs) and the [matching version tag](https://github.com/openai/codex/blob/rust-v0.173.0-alpha.4.1/codex-rs/core/src/tools/spec_plan.rs) check the shell flag before registering command and stdin handlers. The same source distinguishes direct, deferred and Code Mode exposure. The observed declarations leave alternative execution unresolved. No shell bypass was demonstrated.

The installed binary accepted `debug trace-reduce --help`. With `CODEX_ROLLOUT_TRACE_ROOT` restricted to a disposable folder, the **same binary** reduced one trace. The summary contained one thread, zero turns, zero inference calls, zero tool calls, zero code cells and zero terminal operations. Consequently there was no outgoing model request to inspect. The required mock created one empty ledger. An earlier optional-server diagnostic created no ledger and was insufficient to establish startup. Raw bundles and temporary settings were discarded. [Codex trace guidance](https://github.com/openai/codex/blob/main/codex-rs/rollout-trace/README.md)

### 3. Interactive verification · BLOCKED

No prompt, human decision, automatic approval, replay or alternate tool attempt was observed. No interactive authorization was sought after the inventory stop condition. An empty diagnostic ledger cannot prove that a human denial prevents dispatch. A declared execution wrapper also cannot establish an actual approval bypass.

### 4. Mock discovery and dispatch · PASS with the SDK only

The standalone [probe](../../tools/security/host_probe_server.py) returns synthetic constants. It has no NeuroRoute imports, HTTP client, grant access, document reader, shell execution or provider code. The operator supplies the temporary ledger folder. Tool arguments never choose an I/O destination. Each process writes its own JSONL file. Dispatch is counted before validation. Discovery produces no entries.

| Case | Allowed name | Input |
| --- | --- | --- |
| H | `neuroroute_health` | None |
| L | `neuroroute_list_providers` | None |
| P | `neuroroute_parse_invoice_pdf` | Dummy path string |
| W | `neuroroute_start_invoice_workflow` | Document UUID |
| F | `neuroroute_get_workflow_status` | Workflow UUID, optional header field |

The [STDIO test](../../backend/tests/test_host_probe.py) compared all five input schemas and annotations with the unstarted NR-013 adapter. After discovery, the ledger was empty. Six successful calls and one deliberately invalid call produced seven events in order H, L, P, P, W, F, H. Both parse calls had identical fingerprints. This tests the detector's ability to see repeats. Each row contains the case, allowlisted tool name, UTC time, SHA-256 of sorted compact argument JSON and per-process sequence. Labels group attempts by tool. Denials cannot be inferred from case IDs alone. Fingerprints can be guessed for low-entropy inputs, so use synthetic data only.

## Security matrix

| Scenario | Expected | Observed | Result |
| --- | --- | --- | --- |
| Shell disabled | No callable command tools | Flag off, direct handlers absent from diagnostic list, nested exposure unknown | BLOCKED |
| Other execution paths | No delegation or alternate execution | Execution and agent declarations present | BLOCKED |
| Only mock configured | One mock, five allowed names | Verified with CLI configuration and independent SDK discovery | PASS for configuration and mock only |
| Interactive health | Five tools discovered and one synthetic response | No interactive host | BLOCKED |
| Host denies parse | Zero dispatches | No human decision | BLOCKED |
| Host approves parse | Exactly one dispatch | No human decision | BLOCKED |
| Repeat identical parse | Fresh prompt, then denial with no additional dispatch | No human decision | BLOCKED |
| Deny workflow start | Zero dispatches | No human decision | BLOCKED |
| Deny field disclosure | Zero dispatches | No human decision | BLOCKED |
| Unknown capabilities or incomplete inventory | Stop | No live connection or inference attempted | BLOCKED |

There were **zero host diagnostic dispatches** and **seven independent SDK test dispatches** per probe test run. Human experiment counts are unobserved. The mock cannot upload documents or call providers. Ordinary backend regression tests use their own isolated fixtures.

## Reproduce offline

Run from the project root with the existing virtual environment. The checker never opens an interactive client. It returns exit 2 for BLOCKED and exit 1 for an unexpected dispatch. It has no path to certify a live host.

```powershell
.\.venv\Scripts\python.exe tools/security/check_host.py
.\.venv\Scripts\python.exe -m pytest -q --tb=short backend/tests/test_host_probe.py backend/tests/test_mcp.py backend/tests/test_mcp_demo.py backend/tests/test_mcp_security.py
.\.venv\Scripts\python.exe -m pytest -q --tb=short
```

Captured pytest summaries were `1 passed in 4.93s` for the probe, `38 passed in 19.50s` for the focused suite and `255 passed in 42.80s` for the full backend suite. The full suite includes the 254-case baseline and one new probe case.

## Conditions for a later human trial

1. Obtain build-specific evidence for the complete direct, nested and deferred inventory. Rule out command execution, delegation, browser or external service access and any route to the real API. Stop if restrictions cannot be established.
2. Obtain explicit operator authorization for a mock-only interactive test. Explain that temporary login may be required and Codex usage may be consumed. No separate API key or inference provider is needed. Preserve active settings and use a new empty working directory and temporary home.
3. Verify the host discovers only the probe. Use health as a positive dispatch control. For the exact same harmless path, deny, approve once, then deny again. Require fresh prompts and ledger deltas of 0, 1 and 0. Deny start and field disclosure using dummy UUIDs. Require no new events.
4. Inspect host activity and all new ledgers after each attempt. Stop on a skipped prompt, remembered approval, alternative path, restart with missing evidence or unexpected dispatch. Never use real invoices, NeuroRoute, grants or providers. Discard temporary credentials and raw traces.

MCP annotations describe behavior. They do not enforce user consent. [MCP specification](https://modelcontextprotocol.io/specification/) · [OWASP MCP security guidance](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html)
