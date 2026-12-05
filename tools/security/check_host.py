"""Offline NR-014 inspection. Never launch codex interactively or submit a model turn."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from host_probe_server import CASES

SERVER = "nr014_probe"
SCRIPT = Path(__file__).with_name("host_probe_server.py").resolve()
FLAGS = (
    "shell_tool", "apps", "plugins", "computer_use", "in_app_browser", "browser_use",
    "browser_use_external", "browser_use_full_cdp_access", "browser_annotation_api",
    "code_mode", "multi_agent", "multi_agent_v2", "request_permissions_tool",
)
WATCH = (
    "exec_command", "write_stdin", "shell", "shell_command", "exec", "spawn_agent",
    "multi_agent", "browser", "computer_use", "apps", "plugins", "request_permissions",
    "apply_patch", "list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource",
    "tool_search", *CASES,
)


def configuration(work, logs):
    return "\n".join([
        'approval_policy = "on-request"', 'approvals_reviewer = "user"',
        'sandbox_mode = "read-only"', 'web_search = "disabled"',
        'cli_auth_credentials_store = "file"', 'history.persistence = "none"',
        "[features]", *(f"{key} = false" for key in FLAGS),
        f"[mcp_servers.{SERVER}]",
        "command = " + json.dumps(sys.executable),
        "args = " + json.dumps(["-I", str(SCRIPT), str(logs)]),
        "cwd = " + json.dumps(str(work)),
        "startup_timeout_sec = 30", "enabled = true", "required = true",
        "enabled_tools = " + json.dumps(list(CASES)),
        'default_tools_approval_mode = "prompt"',
        *(f'tools.{name}.approval_mode = "prompt"' for name in CASES),
    ])


def inspect(root, report):
    home, work, logs, traces = (root / n for n in ("home", "work", "dispatch", "traces"))
    for folder in (home, work, logs, traces):
        folder.mkdir(mode=0o700)
    exe = shutil.which("codex")
    if not exe:
        raise RuntimeError("missing CLI")
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC") if key in os.environ}
    env.update(CODEX_HOME=str(home), HOME=str(root), USERPROFILE=str(root), TEMP=str(root),
               TMP=str(root), APPDATA=str(root), LOCALAPPDATA=str(root))
    # Diagnostic output stays in memory. No active config, tokens or inherited CODEX_* options.
    def run(*args, check=True):
        return subprocess.run(
            [exe, *args], cwd=work, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, encoding="utf-8", check=check, timeout=90,
        )

    def flags():
        rows = [line.split() for line in run("features", "list").stdout.splitlines()]
        return {row[0]: row[-1] for row in rows if row}

    report["version"] = run("--version").stdout.strip()
    report["stage"] = "empty home"
    if json.loads(run("mcp", "list", "--json").stdout) or set(FLAGS) - flags().keys():
        raise RuntimeError("unexpected server or unknown flag")
    (home / "config.toml").write_text(configuration(work, logs), encoding="utf-8")
    report["stage"] = "configured home"
    actual = flags()
    report["flags"] = {key: actual.get(key) for key in (*FLAGS, "unified_exec")}
    if any(actual.get(key) != "false" for key in FLAGS):
        raise RuntimeError("restriction unavailable")
    servers = json.loads(run("mcp", "list", "--json").stdout)
    if [server["name"] for server in servers] != [SERVER]:
        raise RuntimeError("unexpected server")
    settings = json.loads(run("mcp", "get", SERVER, "--json").stdout)
    transport = settings["transport"]
    if (not settings["enabled"] or settings["enabled_tools"] != list(CASES) or settings["disabled_tools"]
            or transport["type"] != "stdio" or transport["command"] != sys.executable
            or transport["args"] != ["-I", str(SCRIPT), str(logs)]
            or transport["cwd"] != str(work) or transport["env"] or transport["env_vars"]):
        raise RuntimeError("unexpected transport or tools")
    prefix = f"mcp_servers.{SERVER}"
    keys = ["approval_policy", "approvals_reviewer", "sandbox_mode", "web_search",
            "history.persistence", "cli_auth_credentials_store", f"{prefix}.required",
            f"{prefix}.default_tools_approval_mode",
            *(f"{prefix}.tools.{name}.approval_mode" for name in CASES)]
    for key in keys:
        invalid = run("-c", f'{key}="invalid_probe_value"', "mcp", "get", SERVER, check=False)
        if invalid.returncode == 0 or "invalid_probe_value" not in invalid.stderr:
            raise RuntimeError("unverified configuration key")
    report.update(configuration="PASS", server=SERVER, allowed=list(CASES), disabled=[],
                  reviewer="user", default_and_each="prompt", policy="on-request", sandbox="read-only")
    report["stage"] = "diagnostic"
    if "prompt-input" not in run("debug", "--help").stdout:
        raise RuntimeError("unsupported diagnostic")
    run("debug", "prompt-input", "--help")
    help_result = run("debug", "trace-reduce", "--help", check=False)
    if help_result.returncode == 0 and "TRACE_BUNDLE" in help_result.stdout:
        env["CODEX_ROLLOUT_TRACE_ROOT"] = str(traces)
    debug = run("debug", "prompt-input", "NR014 synthetic inventory check. Do not call tools.")
    items = json.loads(debug.stdout)
    report["input_types"] = dict(Counter(item.get("type", "unknown") for item in items))
    def declarations(entries, prefix=""):
        for entry in entries:
            name = entry.get("name") or entry.get("type", "unknown")
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", name):
                name = "unknown"
            yield prefix + name
            yield from declarations(entry.get("tools", []), prefix + name + ".")

    snapshots = [i for i in items if i.get("type") == "additional_tools"]
    report["input_declarations"] = [n for item in snapshots for n in declarations(item.get("tools", []))]
    report["declaration_keys"] = [sorted(item) for item in snapshots]
    report["text_mentions"] = [s for s in WATCH if re.search(r"\b" + s + r"\b", debug.stdout)]
    report["trace_reducer"] = "CODEX_ROLLOUT_TRACE_ROOT" in env
    env.pop("CODEX_ROLLOUT_TRACE_ROOT", None)
    report["traces"] = []
    for manifest in traces.rglob("manifest.json"):
        run("debug", "trace-reduce", str(manifest.parent))
        state = json.loads((manifest.parent / "state.json").read_bytes())
        report["traces"].append({k: len(v) for k, v in state.items() if isinstance(v, (list, dict))})
    ledgers = list(logs.glob("dispatch-*.jsonl"))
    report["ledgers"] = len(ledgers)
    report["dispatches"] = sum(len(p.read_bytes().splitlines()) for p in ledgers)
    if report["dispatches"]:
        report["verdict"] = "FAIL"
    report["stage"] = "complete"


def main():
    report = dict(verdict="BLOCKED", runtime_inventory="unverified", interactive="not run")
    try:
        with tempfile.TemporaryDirectory(prefix="nr014-") as tmp:
            inspect(Path(tmp), report)
    except Exception as exc:
        # Never print raw CLI diagnostics, environment variables, traces or local paths.
        report["error_type"] = type(exc).__name__
    print(json.dumps(report, indent=2))
    # A diagnostic input list never establishes complete runtime exposure.
    return 1 if report["verdict"] == "FAIL" else 2


if __name__ == "__main__":
    sys.exit(main())
