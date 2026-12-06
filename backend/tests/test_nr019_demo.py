import json
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import httpx2
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from neuroroute.benchmarking.mock import Mock
from neuroroute.core.config import Settings
from neuroroute.hackathon.__main__ import demo
from neuroroute.hackathon.demo import run_fixture
from neuroroute.hackathon.server import (
    LIST_TOOL,
    PATH,
    PORT,
    RUN_TOOL,
    SCOPE,
    create_http_app,
)
from neuroroute.providers.base import ProviderUnavailable
from test_auth import AUD, ISSUER, SETTINGS, Endpoint
from test_auth import keys as keys  # noqa: PLC0414 - pytest fixture re-export
from test_auth import token as token  # noqa: PLC0414 - pytest fixture re-export

METADATA = "/.well-known/oauth-protected-resource/mcp"
ORIGIN = AUD.removesuffix(PATH)
LOOPBACK = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def disable_live_providers(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("A demo tool attempted live inference")

    def no_live_adapter(*args, **kwargs):
        pytest.fail("The synthetic app constructed a live provider")

    monkeypatch.setattr("neuroroute.main.GroqCloud", no_live_adapter)
    monkeypatch.setattr("neuroroute.main.LocalOllama", no_live_adapter)
    monkeypatch.setattr("neuroroute.providers.groq.GroqCloud.execute", forbidden)
    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr("httpx2.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr("neuroroute.providers.ollama.LocalOllama.execute", forbidden)


@pytest.mark.anyio
async def test_all_fixtures_through_streamable_http(monkeypatch):
    original = Mock.execute
    predictions = []

    async def record_prediction(self, request):
        result = await original(self, request)
        fields = json.loads(result.content)["fields"]
        predictions.append(
            (request.model_id, any(field["field"] == "invoice_number" for field in fields))
        )
        return result

    monkeypatch.setattr(Mock, "execute", record_prediction)
    execution = await demo("all")
    assert execution["transport"] == "streamable-http"
    assert execution["server"] == "NeuroRoute Hackathon"
    assert set(execution["tools"]) == {LIST_TOOL, RUN_TOOL}
    assert [(s["name"], s["fixture_index"]) for s in execution["scenarios"]] == [
        ("low_cost_success", 17),
        ("escalation_success", 15),
        ("human_review", 14),
    ]
    low, escalated, review = execution["reports"]

    for report in execution["reports"]:
        attempts = report["attempts"]
        assert report["mode"] == "DETERMINISTIC_SIMULATION"
        assert report["provider_billing_performed"] is False
        assert report["invoice_fields"]["total_amount"]["evidence"]
        assert any(
            c["check_type"] == "financial" and c["status"] == "PASS"
            for c in report["validation_checks"]
        )
        assert report["demonstration_latency_ms"] >= report["routing_latency_ms"] >= 0
        assert report["attempt_count"] == len(attempts)
        assert Decimal(report["total_cost"]) == sum(
            Decimal(attempt["cost"]) for attempt in attempts
        )
        assert all(
            attempt["input_tokens"] > 0 and attempt["output_tokens"] > 0 for attempt in attempts
        )

    assert [x["workflow_status"] for x in (low, escalated, review)] == [
        "COMPLETED",
        "COMPLETED",
        "WAITING_FOR_REVIEW",
    ]
    assert low["selected_model"] == "fixture-small" and low["attempt_count"] == 1
    assert [a["model"] for a in escalated["attempts"]] == ["fixture-small", "fixture-large"]
    assert escalated["attempts"][0]["escalation_reason"]
    assert escalated["validation_verdict"] == low["validation_verdict"] == "VERIFIED"
    assert review["attempt_count"] == 2 and review["validation_verdict"] == "REVIEW_REQUIRED"
    assert review["requires_human_review"] and review["human_review"]["findings"]
    assert review["invoice_fields"]["invoice_number"]["value"] is None
    assert predictions == [
        ("fixture-small", True),
        ("fixture-small", False),
        ("fixture-large", True),
        ("fixture-small", False),
        ("fixture-large", False),
    ]


@pytest.mark.anyio
async def test_only_fixture_inputs_and_routes(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("A rejected input reached execution")

    monkeypatch.setattr("neuroroute.hackathon.server.run_fixture", forbidden)
    app = create_http_app()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url=LOOPBACK) as client,
    ):
        for path in [
            "/health",
            "/docs",
            "/openapi.json",
            "/api/v1/inference",
            "/api/v1/providers",
            "/api/v1/uploads",
            "/api/v1/documents/parse",
            "/api/v1/workflows/invoices/start",
            "/mcp/",
            "/authorize",
            "/token",
            METADATA,
        ]:
            assert (await client.get(path)).status_code == 404
        header = {"Accept": "application/json, text/event-stream"}
        bad_host = await client.post(PATH, headers=header | {"Host": "untrusted.example"}, json={})
        assert bad_host.status_code == 421
        bad_origin = await client.post(
            PATH, headers=header | {"Origin": "https://untrusted.example"}, json={}
        )
        assert bad_origin.status_code == 403
        oversized = await client.post(
            PATH,
            headers=header | {"Content-Type": "application/json"},
            content=b" " * 8193,
        )
        assert oversized.status_code == 413
        async with (
            streamable_http_client(LOOPBACK + PATH, http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            tool = tools[RUN_TOOL]
            assert (await session.call_tool(LIST_TOOL, {"prompt": "SENSITIVE_MARKER"})).is_error
            assert tool.input_schema["additionalProperties"] is False
            assert set(tool.input_schema["properties"]) == {"scenario"}
            assert tool.input_schema["properties"]["scenario"]["enum"] == [
                "low_cost_success",
                "escalation_success",
                "human_review",
            ]
            for args in (
                {"scenario": "private"},
                {"scenario": "escalation_success", "file_path": "SENSITIVE_MARKER"},
                {"scenario": "low_cost_success", "prompt": "SENSITIVE_MARKER", "mode": "live"},
                {"scenario": "human_review", "url": "https://example.invalid"},
            ):
                rejected = await session.call_tool(tool.name, args)
                assert rejected.is_error and "SENSITIVE_MARKER" not in str(rejected)
            assert (await session.call_tool("parse_invoice_pdf", {})).is_error


@pytest.mark.anyio
async def test_protected_transport_metadata_and_verified_principal(monkeypatch, keys, token):
    calls = []

    async def execute(scenario):
        calls.append(scenario)
        return {"scenario": scenario}

    monkeypatch.setattr("neuroroute.hackathon.server.run_fixture", execute)
    jwks = Endpoint(keys[0])
    app = create_http_app(
        settings=Settings(_env_file=None, **SETTINGS),
        jwks_transport=httpx.MockTransport(jwks),
    )
    valid = token(scope=SCOPE)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url=ORIGIN) as client,
    ):
        metadata = (await client.get(METADATA)).json()
        assert metadata["resource"] == AUD
        assert metadata["authorization_servers"] == [ISSUER]
        assert metadata["scopes_supported"] == [SCOPE]
        assert metadata["bearer_methods_supported"] == ["header"]
        req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": RUN_TOOL, "arguments": {"scenario": "escalation_success"}},
        }
        accept = {"Accept": "application/json, text/event-stream"}
        missing = await client.post(PATH, json=req, headers=accept)
        assert missing.status_code == 401
        assert f'resource_metadata="{ORIGIN}{METADATA}"' in missing.headers["WWW-Authenticate"]
        assert missing.headers["cache-control"] == "no-store"
        for credential in (
            "invalid",
            token(scope=SCOPE, aud=ISSUER),
            token(scope=SCOPE, client_id="unknown"),
            token(scope=SCOPE, exp=1),
        ):
            response = await client.post(
                PATH,
                json=req,
                headers=accept
                | {
                    "Authorization": "Bearer " + credential,
                },
            )
            assert response.status_code == 401
        scope = await client.post(
            PATH, json=req, headers=accept | {"Authorization": f"Bearer {token()}"}
        )
        assert scope.status_code == 403
        assert "insufficient_scope" in scope.headers["WWW-Authenticate"]
        duplicate = await client.post(
            PATH,
            json=req,
            headers=[
                *accept.items(),
                ("Authorization", f"Bearer {valid}"),
                ("Authorization", f"Bearer {valid}"),
            ],
        )
        assert duplicate.status_code == 400
        assert (
            await client.post(PATH, json=req, headers=accept, params={"access_token": valid})
        ).status_code == 401
        assert not calls
        client.headers["Authorization"] = f"Bearer {valid}"
        async with (
            streamable_http_client(AUD, http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            reply = await session.call_tool(RUN_TOOL, {"scenario": "escalation_success"})
        assert reply.structured_content == {"scenario": "escalation_success"}
        assert calls == ["escalation_success"]


@pytest.mark.parametrize(
    "audience", ["api-id", "https://nr.example/api", "https://nr.example/mcp/"]
)
def test_noncanonical_audience_is_rejected(audience):
    with pytest.raises(ValueError):
        create_http_app(
            settings=Settings(_env_file=None, **(SETTINGS | {"auth_audience": audience}))
        )


@pytest.mark.anyio
async def test_live_local_failure_never_uses_scripted_provider(monkeypatch):
    calls = []

    async def unavailable(self, request):
        calls.append(request.model_id)
        raise ProviderUnavailable()

    async def forbid_simulation(*args):
        pytest.fail("The live command fell back to scripted inference")

    monkeypatch.setattr("neuroroute.hackathon.demo.LocalOllama.execute", unavailable)
    monkeypatch.setattr("neuroroute.hackathon.demo.Mock.execute", forbid_simulation)
    result = await run_fixture("low_cost_success", local_model="test-model:local")
    assert calls == ["test-model:local"]
    assert result["mode"] == "live_local"
    assert result["total_cost"] is None
    assert result["requires_human_review"] and result["invoice_fields"] is None


@pytest.mark.parametrize(
    "allowlist", [(), ("*",), ("demo.example:8001",), ("https://demo.example",)]
)
def test_non_loopback_hosts_need_exact_allowlist(allowlist):
    with pytest.raises(ValueError):
        create_http_app(bind_host="0.0.0.0", allowed_hostnames=allowlist)


@pytest.mark.anyio
async def test_non_loopback_http_uses_configured_host_and_origin():
    app = create_http_app(bind_host="0.0.0.0", allowed_hostnames=("demo.example",))
    url = f"http://demo.example:{PORT}"
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url=url) as client,
    ):
        headers = {"Accept": "application/json, text/event-stream"}
        assert (
            await client.post(PATH, headers=headers | {"Host": "other.example"}, json={})
        ).status_code == 421
        wrong_origin = await client.post(
            PATH, headers=headers | {"Origin": "https://other.example"}, json={}
        )
        assert wrong_origin.status_code == 403
        client.headers["Origin"] = url
        async with (
            streamable_http_client(url + PATH, http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            reply = await session.call_tool(LIST_TOOL, {})
        assert len(reply.structured_content["scenarios"]) == 3


@pytest.mark.anyio
async def test_standalone_stdio_entrypoint():
    root = Path(__file__).resolve().parents[2]
    script = root / "tools" / "nr019_demo_mcp.py"
    params = StdioServerParameters(
        command=sys.executable, args=[str(script), "--transport", "stdio"], cwd=root
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        assert {t.name for t in (await session.list_tools()).tools} == {LIST_TOOL, RUN_TOOL}
        scenarios = await session.call_tool(LIST_TOOL, {})
        assert [s["fixture_index"] for s in scenarios.structured_content["scenarios"]] == [
            17,
            15,
            14,
        ]
