# NR-015 · Stable Codex compatibility assessment

**B · HOST INTEGRATION BLOCKED. Suspend Codex integration.** The official stable binary ran successfully. Its offline diagnostic left the same execution and delegation questions open as the installed alpha. Neither an approval bypass nor human approval enforcement was observed. Keep NeuroRoute disconnected. No production or test code changed.

## Release and binary verification

On 5 December 2026, GitHub's [latest release endpoint](https://api.github.com/repos/openai/codex/releases/latest) returned [rust-v0.174.0](https://github.com/openai/codex/releases/tag/rust-v0.174.0), published 4 December, with both draft and prerelease false.

The release notes describe preservation of read-only restrictions across resumes, sandbox enforcement through symlink and junction aliases on Windows and Linux, and policy inheritance in noninteractive `codex exec`. That command declines requests needing interactive approval. The new permissions view in `/status` reports confirmed permissions. None of these changes establishes the complete callable tool inventory or proves that a host denial prevented dispatch. Sandbox and approval enforcement were not exercised here.

After explicit authorization, the [Windows x64 archive](https://github.com/openai/codex/releases/download/rust-v0.174.0/codex-x86_64-pc-windows-msvc.exe.zip) matched the [release metadata](https://api.github.com/repos/openai/codex/releases/tags/rust-v0.174.0) before extraction.

| Property | Verified value |
| --- | --- |
| ZIP length | 196,404,855 bytes |
| ZIP SHA-256 | `7b56889f601a17391cbf18dbd7d6ba72df02390147e038594f3f9eda34bb554a` |
| Extracted member | `codex-x86_64-pc-windows-msvc.exe`, 377,832,240 bytes |
| Temporary location | Private disposable subdirectory of `artifacts/security/nr015/`, executable named `codex.exe` |

Only the child process search path selected the temporary binary. The resolved executable and reported version were checked for each run. The ZIP, executable, diagnostic homes and raw traces were removed. Only ignored, sanitized `stable.json` and `alpha.json` remain in the assessment folder. The installed CLI still reports `0.173.0-alpha.4.1`. No login, model turn, grant, real API connection or active settings change occurred.

## Paired offline evidence

The unchanged [checker](../../tools/security/check_host.py) and [mock server](../../tools/security/host_probe_server.py) ran once per binary with the same configuration generator, synthetic input and separate disposable paths. A key-by-key comparison of the sanitized reports found only the version string differed.

| Check | Installed alpha 0.173.0-alpha.4.1 | Stable 0.174.0 |
| --- | --- | --- |
| Configuration checks | PASS | PASS |
| MCP inventory | Only `nr014_probe`, five allowlisted tools | Same |
| Shell, Code Mode, agent, browser, app, plugin and permission-request flags | All 13 restrictions reported false | Same |
| Resumable execution | `unified_exec=true` | Same |
| Prompt input | 6 messages, 1 tool snapshot, 12 declarations in 3 namespaces | Same |
| Direct shell, `exec_command`, `write_stdin` declarations | Absent from snapshot | Same |
| `functions.exec` and `collaboration.spawn_agent` | Declared | Declared |
| Reduced trace | 1 thread, 0 turns, inference calls, tool calls or terminal operations | Same |
| Mock ledger | 1 ledger, 0 dispatches | Same |

Both runs completed and returned exit 2. The checker is designed to withhold certification even after successful diagnostics. The decision above rests on the evidence, including the unresolved nested inventory. The [NR-014 report](NR-014-host-verification.md) lists the twelve declarations and five mock names. Both versions accepted a read-only sandbox, `on-request` policy, `user` reviewer and default plus individual `prompt` modes. [Configuration reference](https://developers.openai.com/codex/config-reference/) · [MCP settings](https://developers.openai.com/codex/mcp/)

## What the source and observations establish

| Layer | Finding |
| --- | --- |
| Declared | The [stable prompt builder](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/prompt_debug.rs) returns the input portion. A tool declaration or text mention does not establish execution authority. |
| Registered | The [alpha](https://github.com/openai/codex/blob/rust-v0.173.0-alpha.4.1/codex-rs/core/src/tools/spec_plan.rs) and [stable](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/tools/spec_plan.rs) shell registration paths return early when `shell_tool` is off. The resumable flag alone cannot establish shell access. |
| Nested and deferred | Both [alpha](https://github.com/openai/codex/blob/rust-v0.173.0-alpha.4.1/codex-rs/core/src/tools/mod.rs) and [stable](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/tools/mod.rs) consult model tool mode before feature defaults. Stable builds a nested list from the registry and supports ranked search or catalog discovery. A direct input snapshot can omit these tools. |
| Delegated | The [stable turn context](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/session/turn_context.rs) resolves an agent version using model and session information. Registration then depends on that version and native-tool or depth restrictions. The flags alone cannot attest a child's effective permissions. |
| Callable and permitted | [Stable dispatch](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/tools/router.rs) distinguishes tool exposure from dispatch. [MCP approval logic](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core/src/mcp_tool_call.rs) limits session approval keys to automatic mode and normalizes persistent decisions in prompt mode to one approval. No invocation tested those paths. |

The [stable debug commands](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/cli/src/main.rs) and reduced traces supplied no authoritative list of all reachable handlers with their permissions. In particular, the five allowlisted mock tools were absent from the direct declaration snapshot. No outgoing model request was available to resolve the gap. Alternate execution, delegation, deferred access and real human denial therefore remain **BLOCKED**.

## Tests and disposition

`python -m pytest -q --tb=short backend/tests/test_host_probe.py` returned **1 passed in 4.65s**. This independent SDK test verifies schema parity and records seven synthetic dispatches, including a repeat and an invalid call. These events are separate from the two empty Codex ledgers.

The full suite was not rerun for this documentation-only change. The [verified NR-014 baseline](NR-014-host-verification.md) was 38 focused and 255 backend tests. Reconsider integration only with build-specific evidence covering reachable tools and effective restrictions. Any later interactive mock trial requires separate authorization.
