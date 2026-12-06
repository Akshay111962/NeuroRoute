"""Adversarial MCP calls. Only test fixtures can issue grants in pytest's directory."""

import asyncio
import io
import os
import subprocess
import sys
from uuid import uuid4

import pytest

pytest.importorskip("mcp")
pytest.importorskip("langgraph.graph")
from mcp import Client

from neuroroute.mcp import approval_cli, approval_store, authorization as grants
from neuroroute.mcp.access import AdapterError, Config
from test_mcp_demo import anyio_backend, api, demo  # shared loopback fixtures


@pytest.mark.anyio
async def test_denied_calls_never_reach_api(api, demo, grant, monkeypatch, tmp_path):
    state, url = api
    folder = tmp_path / "invoices"
    demo.prepare(folder)
    file = folder / "normal.pdf"
    key = str(uuid4())
    config = Config(api_url=url, allowed_dirs=str(folder))
    grant(config, grants.parse(config, file))
    grant(config, grants.start(config, key))
    events = io.StringIO()
    async with Client(demo.demo_server(config, events)) as client:
        async def denied(tool, code, **args):
            result = await client.call_tool(tool, args)
            assert result.is_error and code in str(result)
            assert not result.structured_content and str(folder) not in str(result)
            assert state.counts["requests"] == 0
            assert not state.documents.entries and not state.workflows.records
            assert state.engine.adapters["ollama"].calls == 0

        # No filesystem reads at all for an unapproved path.
        with monkeypatch.context() as m:
            m.setattr(grants, "read_pdf", lambda *_: pytest.fail("Unapproved PDF read"))
            await denied(grants.PARSE, "GRANT_REQUIRED", file_path=str(folder / "review.pdf"))
        await denied(grants.START, "GRANT_REQUIRED", document_id=str(uuid4()))
        await denied(grants.STATUS, "GRANT_REQUIRED", workflow_id=key, field="total_amount")
        grant(config, grants.status(config, key, "total_amount"))
        await denied(grants.STATUS, "GRANT_REQUIRED", workflow_id=key, field="invoice_number")
        await denied(grants.STATUS, "GRANT_REQUIRED", workflow_id=str(uuid4()), field="total_amount")

        # Change bytes, retaining length and restoring mtime.
        original = file.stat()
        data = file.read_bytes()
        file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        os.utime(file, ns=(original.st_atime_ns, original.st_mtime_ns))
        await denied(grants.PARSE, "GRANT_MISMATCH", file_path=str(file))
        # A replacement with identical bytes is a distinct file.
        grant(config, grants.parse(config, file))
        clone = folder / "clone.pdf"
        clone.write_bytes(file.read_bytes())
        clone.replace(file)
        await denied(grants.PARSE, "GRANT_MISMATCH", file_path=str(file))

        with approval_store.transaction() as db:
            db.execute("UPDATE grants SET expires=created")
        await denied(grants.START, "GRANT_EXPIRED", document_id=key)
        store = approval_store.directory() / "grants.sqlite3"
        store.write_bytes(b"invalid SQLite")
        await denied(grants.STATUS, "GRANT_STORE_UNAVAILABLE", workflow_id=key, field="total_amount")
        store.unlink()
        await denied(grants.PARSE, "GRANT_STORE_UNAVAILABLE", file_path=str(file))
        assert not store.exists()
    assert len(events.getvalue().splitlines()) == 10


@pytest.mark.anyio
async def test_concurrent_consumers_and_replay(api, demo, grant, tmp_path):
    state, url = api
    folder = tmp_path / "invoices"
    demo.prepare(folder)
    file = folder / "normal.pdf"
    config = Config(api_url=url, allowed_dirs=str(folder))
    events = io.StringIO()
    # Independent server instances, clients and SQLite connections.
    async with Client(demo.demo_server(config, events)) as first, Client(
        demo.demo_server(config, events)
    ) as second:
        async def race(operation, **args):
            grant(config, operation)
            results = await asyncio.gather(*(
                c.call_tool(operation["tool"], args) for c in (first, second)
            ))
            winner, = [r for r in results if not r.is_error]
            loser, = [r for r in results if r.is_error]
            assert "GRANT_REQUIRED" in str(loser) and not loser.structured_content
            before = state.counts.copy()
            replay = await first.call_tool(operation["tool"], args)
            assert replay.is_error and not replay.structured_content
            assert state.counts == before
            return winner.structured_content

        document = await race(grants.parse(config, file), file_path=str(file))
        key = document["document_id"]
        workflow = await race(grants.start(config, key), document_id=key)
        key = workflow["workflow_id"]
        result = await race(grants.status(config, key, "total_amount"), workflow_id=key, field="total_amount")
        assert set(result["fields"]) == {"total_amount"}
    assert len(events.getvalue().splitlines()) == 9
    assert state.counts == {
        "requests": 4, "/api/v1/documents/parse": 1, "/openapi.json": 1,
        "/api/v1/workflows/invoices/start": 1, "status": 1, "cached": 1, "mock_calls": 1,
    }


def test_lifetime_scope_and_store_privacy(grant, tmp_path):
    config = Config()
    key = uuid4()
    op = grants.start(config, key)
    for invalid in (0, 301):
        with pytest.raises(AdapterError, match="INVALID_LIFETIME"):
            grants.issue(op, op, invalid)
    grant(config, op)
    grant(config, op)
    with approval_store.transaction() as db:
        row, = db.execute("SELECT * FROM grants").fetchall()
        assert row[5] - row[4] == 120 * grants.SECOND
        assert str(key) not in str(row) and len(row[1]) == 64
    other = Config(api_url="http://127.0.0.1:8999")
    with pytest.raises(AdapterError, match="GRANT_REQUIRED"):
        grants.consume(other, grants.start(other, key))
    grants.consume(config, op)
    with pytest.raises(AdapterError, match="GRANT_REQUIRED"):
        grants.consume(config, op)
    store = approval_store.directory() / "grants.sqlite3"
    os.link(store, tmp_path / "linked")
    with pytest.raises(AdapterError, match="GRANT_STORE_UNAVAILABLE"):
        grants.consume(config, op)


def test_unexpected_database_trigger_is_rejected(grant):
    config = Config()
    op = grants.start(config, uuid4())
    grant(config, op)
    with approval_store.transaction() as db:
        db.execute(
            "CREATE TRIGGER replay AFTER UPDATE ON grants BEGIN "
            "UPDATE grants SET consumed=0, fingerprint=old.fingerprint WHERE id=old.id; END"
        )
    with pytest.raises(AdapterError, match="GRANT_STORE_UNAVAILABLE"):
        grants.consume(config, op)


@pytest.mark.parametrize("piped", [True, False])
def test_cli_requires_terminal(piped):
    kwargs = {"input": "AUTHORIZE\n"} if piped else {"stdin": subprocess.DEVNULL}
    result = subprocess.run(
        [sys.executable, "-m", "neuroroute.mcp.approval_cli", "authorize", "start",
         "--document-id", str(uuid4())],
        capture_output=True, text=True, timeout=30, **kwargs,
    )
    assert result.returncode != 0 and "interactive terminal" in result.stderr


def test_cli_phrase_binding_in_test_terminal(grant, tmp_path, monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    file = tmp_path / "fixture.pdf"
    file.write_bytes(b"synthetic")
    monkeypatch.setenv("NEUROROUTE_MCP_ALLOWED_DIRS", str(tmp_path))
    config = Config()
    operation = grants.parse(config, file)
    details, _ = grants.inspect(config, operation)
    output = Terminal()
    monkeypatch.setattr(sys, "stdout", output)
    monkeypatch.setattr(sys, "stderr", Terminal())
    monkeypatch.setattr(sys, "argv", ["cli", "authorize", "parse", "--file", str(file)])
    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    with pytest.raises(SystemExit, match="No grant"):
        approval_cli.main()
    assert not approval_store.directory().exists()
    monkeypatch.setattr(sys, "stdin", Terminal("AUTHORIZE " + grants.fingerprint(details)[:12] + "\n"))
    approval_cli.main()
    assert "expires" in output.getvalue() and details["sha256"][:16] in output.getvalue()
    assert grants.consume(config, operation) == b"synthetic"
