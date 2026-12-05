import json
import os
import subprocess
import sys
from uuid import uuid4

import httpx
import pytest

pytest.importorskip("mcp")
from mcp import Client
from neuroroute.core.config import Settings
from neuroroute.main import create_app
from neuroroute.mcp import authorization as grants
from neuroroute.mcp.access import AdapterError, Config
from neuroroute.mcp.server import START, create_server
from test_pdf_intake import pdf

NAMES = {"health", "list_providers", "parse_invoice_pdf", "start_invoice_workflow", "get_workflow_status"}
MARKER = "SENSITIVE_MARKER"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def clean_config(monkeypatch):
    for key in list(os.environ):
        if key.startswith("NEUROROUTE_MCP_"):
            monkeypatch.delenv(key)


async def call(client, name, **args):
    return await client.call_tool("neuroroute_" + name, args)


@pytest.mark.parametrize(
    "url",
    [
        "https://public.test",
        "http://localhost:8000",
        "http://127.0.0.1:80@public.test",
        "http://127.0.0.1:0",
        "http://127.0.0.1:65536",
        "http://127.0.0.1:80/api",
    ],
)
def test_destination(url):
    with pytest.raises(ValueError):
        Config(api_url=url)


@pytest.mark.anyio
async def test_discovery_and_api(tmp_path, grant):
    app = create_app(Settings(workflows_enabled=False))
    config = Config(allowed_dirs=str(tmp_path))
    server = create_server(config, httpx.ASGITransport(app))
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == {"neuroroute_" + n for n in NAMES}
        assert all(t.input_schema["additionalProperties"] is False for t in tools)
        assert sum(t.annotations.read_only_hint for t in tools) == 3
        assert (await call(client, "health")).structured_content["api_available"]
        assert len((await call(client, "list_providers")).structured_content["providers"]) == 2
        file = tmp_path / "sample.pdf"
        file.write_bytes(pdf(MARKER))
        grant(config, grants.parse(config, file))
        result = await call(client, "parse_invoice_pdf", file_path=str(file))
        assert not result.is_error, result
        assert result.structured_content["page_count"] == 1 and MARKER not in str(result)
        key = result.structured_content["document_id"]
        grant(config, grants.start(config, key))
        assert "WORKFLOWS_DISABLED" in str(await call(client, "start_invoice_workflow", document_id=key))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case",
    [
        "denied",
        "unset",
        "traversal",
        "outside",
        "link",
        "hardlink",
        "size",
        "missing",
        "suffix",
        "directory",
        "relative",
        "extra",
        "type",
    ],
)
async def test_pdf_guards(tmp_path, case, grant):
    allowed = tmp_path / "safe"
    allowed.mkdir()
    outside = tmp_path / "other"
    outside.mkdir()
    target = outside / "bill.pdf"
    target.write_bytes(b"x")
    file = allowed / "bill.pdf"
    if case == "link":
        try:
            (allowed / "alias").symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            import _winapi

            _winapi.CreateJunction(str(outside), str(allowed / "alias"))
        file = allowed / "alias" / "bill.pdf"
    elif case == "hardlink":
        os.link(target, file)
    elif case == "directory":
        file.mkdir()
    elif case != "missing":
        file.write_bytes(b"123")
    arg = {
        "traversal": str(allowed / ".." / "safe" / "bill.pdf"),
        "outside": str(target),
        "relative": "bill.pdf",
        "suffix": str(file.with_suffix(".exe")),
        "type": 123,
    }.get(case, str(file))
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    config = Config(
        allowed_dirs="" if case == "unset" else str(allowed),
        NEUROROUTE_PDF_MAX_BYTES=2 if case == "size" else 100,
    )
    if case in {"extra", "type"}:
        grant(config, grants.parse(config, file))
    elif case != "denied":
        with pytest.raises(AdapterError):
            grant(config, grants.parse(config, arg))
    async with Client(create_server(config, httpx.MockTransport(handler))) as client:
        response = await call(
            client, "parse_invoice_pdf", file_path=arg, **({"extra": 1} if case == "extra" else {})
        )
        assert response.is_error and str(tmp_path) not in str(response) and not calls


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case,code",
    [
        ("timeout", "API_TIMEOUT"),
        ("down", "API_UNAVAILABLE"),
        ("redirect", "API_ERROR"),
        ("invalid", "INVALID_INPUT_OR_API_RESPONSE"),
    ],
)
async def test_safe_errors(case, code, caplog):
    def handler(req):
        assert req.url.host == "127.0.0.1"
        if case == "timeout":
            raise httpx.ReadTimeout(MARKER)
        if case == "down":
            raise httpx.ConnectError(MARKER)
        if case == "redirect":
            return httpx.Response(302, headers={"location": "https://external.invalid"})
        return httpx.Response(200, text=MARKER)

    async with Client(create_server(Config(), httpx.MockTransport(handler))) as client:
        response = await call(client, "health")
        assert response.is_error and code in str(response)
        assert MARKER not in str(response) + caplog.text


@pytest.mark.anyio
async def test_minimal_workflow_requests(grant):
    doc = str(uuid4())
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path == "/openapi.json":
            return httpx.Response(200, json={"paths": {START: {"post": {}}}})
        if req.url.path == "/api/v1/providers":
            return httpx.Response(
                200,
                json=[
                    dict(
                        provider_id="groq",
                        enabled=True,
                        availability="unchecked",
                        api_key=MARKER,
                        default_model="gsk_" + MARKER,
                    )
                ],
            )
        if req.url.path == START:
            body = json.loads(req.content)
            key = body["workflow_id"]
            assert body == dict(local_only=True, document_id=doc, workflow_id=key)
        else:
            key = req.url.path.split("/")[-1]
        result = dict(
            invoice=dict(
                fields=dict(
                    invoice_number=dict(
                        value="INV-42", evidence=[dict(quote="Invoice No: INV-42", page_number=1)]
                    ),
                    vendor_name=dict(value="Bearer " + MARKER),
                )
            ),
            validation=dict(checks=[dict(check_id="source:tax", status="FAIL", actual_value=MARKER)]),
        )
        return httpx.Response(
            200,
            json=dict(
                workflow_id=key,
                workflow_status="WAITING_FOR_REVIEW",
                review_required=True,
                review_reason="REJECTED",
                validation_status="REJECTED",
                api_key=MARKER,
                execution=dict(result=result, trace=dict(total_attempts=1, prompt=MARKER)),
            ),
        )

    config = Config()
    grant(config, grants.start(config, doc))
    async with Client(create_server(config, httpx.MockTransport(handler))) as client:
        for args in [dict(document_id=doc, local_only=False), dict(document_id=MARKER)]:
            r = await call(client, "start_invoice_workflow", **args)
            assert r.is_error and MARKER not in str(r)
        assert not calls
        assert MARKER not in str(await call(client, "list_providers"))
        r = await call(client, "start_invoice_workflow", document_id=doc)
        key = r.structured_content["workflow_id"]
        assert r.structured_content["review_required"] and MARKER not in str(r)
        r = await call(client, "get_workflow_status", workflow_id=key)
        assert r.structured_content["findings"] and MARKER not in str(r) and "INV-42" not in str(r)
        grant(config, grants.status(config, key, "invoice_number"))
        r = await call(client, "get_workflow_status", workflow_id=key, field="invoice_number")
        assert "INV-42" in str(r) and MARKER not in str(r)
        grant(config, grants.status(config, key, "vendor_name"))
        r = await call(client, "get_workflow_status", workflow_id=key, field="vendor_name")
        assert r.is_error and MARKER not in str(r)
        assert calls.count(START) == 1


@pytest.mark.anyio
async def test_uncertain_start_no_retry(grant):
    keys = []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json={"paths": {START: {"post": {}}}})
        keys.append(json.loads(req.content)["workflow_id"])
        raise httpx.ReadTimeout(MARKER)

    config = Config()
    key = str(uuid4())
    grant(config, grants.start(config, key))
    async with Client(create_server(config, httpx.MockTransport(handler))) as client:
        r = await call(client, "start_invoice_workflow", document_id=key)
        assert r.is_error and len(keys) == 1 and keys[0] in str(r)
        assert (await call(client, "start_invoice_workflow", document_id=key)).is_error
        assert len(keys) == 1


@pytest.mark.anyio
async def test_shared_api_workflow_and_human_only_review(grant):
    pytest.importorskip("langgraph.graph")
    from test_invoice_extraction import doc

    app = create_app(Settings(workflows_enabled=True))
    source = doc("")
    app.state.documents.add(source)
    transport = httpx.ASGITransport(app)
    config = Config()
    grant(config, grants.start(config, source.document_id))
    server = create_server(config, transport)
    async with app.router.lifespan_context(app), Client(server) as client:
        result = await call(client, "start_invoice_workflow", document_id=str(source.document_id))
        key = result.structured_content["workflow_id"]
        assert result.structured_content["workflow_status"] == "WAITING_FOR_REVIEW"
        assert (await call(client, "get_workflow_status", workflow_id=key, action="REJECT")).is_error
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as human:
            response = await human.post(f"/api/v1/workflows/{key}/resume", json={"action": "REJECT"})
            assert response.status_code == 200
        status = (await call(client, "get_workflow_status", workflow_id=key)).structured_content
        assert status["human_decision"] == "REJECT" and status["workflow_status"] == "REJECTED"


def test_stdio_clean():
    request = dict(
        jsonrpc="2.0",
        id=1,
        method="initialize",
        params=dict(
            protocolVersion="2025-11-25", capabilities={}, clientInfo=dict(name="isolated-test", version="1")
        ),
    )
    result = subprocess.run(
        [sys.executable, "-m", "neuroroute.mcp_server"],
        input=json.dumps(request) + "\n",
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    assert messages and all(m["jsonrpc"] == "2.0" for m in messages)
    assert messages[0]["result"]["serverInfo"]["name"] == "NeuroRoute"
