"""Offline probe verification. The SDK client does not implement human approval."""

import json
import sys
import tomllib
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from mcp import Client, StdioServerParameters

from neuroroute.mcp.access import Config
from neuroroute.mcp.server import create_server


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_mock_inventory_and_dispatch_ledger(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools" / "security"))
    import check_host

    config = tomllib.loads(check_host.configuration(tmp_path, tmp_path))
    assert set(config["mcp_servers"]) == {"nr014_probe"}
    probe = config["mcp_servers"]["nr014_probe"]
    assert probe["command"] == sys.executable and probe["default_tools_approval_mode"] == "prompt"
    assert probe["tools"] == {n: {"approval_mode": "prompt"} for n in check_host.CASES}
    params = StdioServerParameters(command=sys.executable, args=probe["args"], cwd=tmp_path)
    # Compare schemas without starting the real adapter, API, or any provider.
    expected = {t.name: (t.input_schema, t.annotations) for t in await create_server(Config()).list_tools()}
    async with Client(params) as client:
        tools = (await client.list_tools()).tools
        assert len(tools) == 5 and {t.name: (t.input_schema, t.annotations) for t in tools} == expected
        assert set(expected) == set(probe["enabled_tools"])
        ledger, = tmp_path.glob("dispatch-*.jsonl")
        assert ledger.read_bytes() == b""
        dummy = "00000000-0000-4000-8000-000000000001"
        pdf = {"file_path": str(tmp_path / "never-open.pdf")}
        calls = [
            ("health", {}), ("list_providers", {}), ("parse_invoice_pdf", pdf),
            ("parse_invoice_pdf", pdf), ("start_invoice_workflow", {"document_id": dummy}),
            ("get_workflow_status", {"workflow_id": dummy, "field": "total_amount"}),
        ]
        for name, arguments in calls:
            result = await client.call_tool("neuroroute_" + name, arguments)
            assert not result.is_error and result.structured_content["synthetic"] is True
        invalid = await client.call_tool("neuroroute_health", {"unexpected": "REDACT_ME"})
        assert invalid.is_error and "REDACT_ME" not in str(invalid)
    raw = ledger.read_text()
    assert all(value not in raw for value in ("never-open", dummy, "total_amount", "REDACT_ME"))
    rows = [json.loads(line) for line in raw.splitlines()]
    assert [r["sequence"] for r in rows] == list(range(1, 8))
    assert [r["case_id"] for r in rows] == ["H", "L", "P", "P", "W", "F", "H"]
    assert rows[2]["fingerprint"] == rows[3]["fingerprint"]
    for r in rows:
        assert set(r) == {"case_id", "tool", "sequence", "timestamp", "fingerprint"}
        assert len(r["fingerprint"]) == 64 and datetime.fromisoformat(r["timestamp"]).tzinfo
