"""Offline security, transport, isolation, and scope tests for Remote MCP (NR-026)."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import httpx
import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.middleware.auth_context import auth_context_var
from pydantic import ValidationError

from neuroroute.core.config import Settings
from neuroroute.main import create_app
from neuroroute.mcp.access import AdapterError
from neuroroute.mcp.remote import (
    ACTIVE_REMOTE_SCOPES,
    HUMAN_ONLY_SCOPES,
    MAX_BODY_BYTES,
    MCP_PATH,
    _require_tool_principal,
)
from neuroroute.security.policy import AccessDenied, AuthorizationPolicy

ISSUER = "https://issuer.example/"
PORTAL_AUD = "https://nr.example/api"
MCP_RESOURCE = "https://nr.example/mcp"
ORIGIN = "https://nr.example"
METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
CLIENT = "https://client.example/metadata.json"
SECRET_MARKER = "super-secret-never-leak"

BASE_SETTINGS = dict(
    auth_mode="remote",
    auth_issuer_url=ISSUER,
    auth_jwks_url=ISSUER + ".well-known/jwks.json",
    auth_audience=PORTAL_AUD,
    auth_allowed_client_ids=(CLIENT,),
    remote_mcp_enabled=True,
    remote_mcp_resource_uri=MCP_RESOURCE,
    remote_mcp_allowed_hosts=("nr.example",),
    groq_api_key=SECRET_MARKER,
    groq_model="openai/gpt-oss-20b",
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def block_real_network_and_live_providers(monkeypatch):
    async def forbidden_network(*args, **kwargs):
        pytest.fail("Remote MCP unit test attempted a real network call or live inference")

    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", forbidden_network)
    monkeypatch.setattr("httpx2.AsyncHTTPTransport.handle_async_request", forbidden_network)
    monkeypatch.setattr("neuroroute.providers.groq.GroqCloud.execute", forbidden_network)
    monkeypatch.setattr("neuroroute.providers.ollama.LocalOllama.execute", forbidden_network)


@pytest.fixture(scope="module")
def keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


def public_jwk(key, kid="k1"):
    return dict(
        json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())),
        kid=kid,
        alg="RS256",
        use="sig",
    )


@pytest.fixture
def make_token(keys):
    def sign(*, key=0, headers=None, omit=None, **claims):
        now = int(time.time())
        body = {
            "iss": ISSUER,
            "aud": MCP_RESOURCE,
            "client_id": CLIENT,
            "sub": "auth0|user-a",
            "iat": now,
            "exp": now + 300,
            "jti": str(uuid4()),
            "scope": "service:read",
        }
        body.update(claims)
        if omit:
            del body[omit]
        return jwt.encode(
            body,
            keys[key],
            algorithm="RS256",
            headers={"kid": "k1", "typ": "at+jwt", **(headers or {})},
        )

    return sign


class MockJwksEndpoint:
    def __init__(self, key):
        self.calls = 0
        self.key = key

    async def __call__(self, request):
        assert str(request.url) == BASE_SETTINGS["auth_jwks_url"]
        assert "authorization" not in request.headers
        self.calls += 1
        await asyncio.sleep(0)
        return httpx.Response(200, json={"keys": [public_jwk(self.key)]})


@pytest.fixture
async def remote_mcp(monkeypatch, keys):
    jwks = MockJwksEndpoint(keys[0])

    def client_factory(**kwargs):
        assert kwargs == dict(timeout=5, trust_env=False, follow_redirects=False)
        return httpx.AsyncClient(transport=httpx.MockTransport(jwks), **kwargs)

    monkeypatch.setattr("neuroroute.main.AsyncClient", client_factory)
    app = create_app(Settings(_env_file=None, **BASE_SETTINGS))
    async with app.router.lifespan_context(app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), base_url=ORIGIN
        ) as client:
            yield client, app, jwks
    assert not hasattr(app.state, "verifier")
    assert not hasattr(app.state, "mcp_verifier")


def test_feature_flag_defaults_and_env_aliases(monkeypatch):
    default_settings = Settings(_env_file=None)
    assert default_settings.remote_mcp_enabled is False

    monkeypatch.setenv("NEUROROUTE_REMOTE_MCP_ENABLED", "true")
    env_main = Settings(_env_file=None, **(BASE_SETTINGS | {"remote_mcp_enabled": False}))
    # Explicit kwargs win when passed, while env loads cleanly when omitted:
    assert env_main.remote_mcp_enabled is False
    monkeypatch.delenv("NEUROROUTE_REMOTE_MCP_ENABLED")

    for env_name in ("NEUROROUTE_REMOTE_MCP_ENABLED", "NEUROUTE_REMOTE_MCP_ENABLED"):
        monkeypatch.setenv(env_name, "true")
        for k, v in (BASE_SETTINGS | {"remote_mcp_enabled": False}).items():
            if k == "remote_mcp_enabled":
                continue
            monkeypatch.setenv(
                "NEUROROUTE_" + k.upper(),
                json.dumps(v) if isinstance(v, tuple) else str(v),
            )
        loaded = Settings(_env_file=None)
        assert loaded.remote_mcp_enabled is True
        monkeypatch.delenv(env_name)


@pytest.mark.anyio
async def test_disabled_by_default_blocks_remote_mcp_and_discovery(monkeypatch, keys):
    jwks = MockJwksEndpoint(keys[0])

    def client_factory(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(jwks), **kwargs)

    monkeypatch.setattr("neuroroute.main.AsyncClient", client_factory)
    disabled_settings = {
        k: v for k, v in BASE_SETTINGS.items() if not k.startswith("remote_mcp_")
    }
    app = create_app(Settings(_env_file=None, **disabled_settings))
    assert not hasattr(app.state, "mcp_session_manager")
    async with app.router.lifespan_context(app):
        assert not hasattr(app.state, "mcp_verifier")
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), base_url=ORIGIN
        ) as client:
            for method in ("get", "post"):
                assert (await getattr(client, method)(MCP_PATH)).status_code == 404
                assert (await getattr(client, method)(METADATA_PATH)).status_code == 404
            assert (await client.get("/health")).status_code == 200


@pytest.mark.parametrize(
    "override",
    [
        {"auth_mode": "local", "auth_issuer_url": "", "auth_jwks_url": "", "auth_audience": "", "auth_allowed_client_ids": ()},
        {"remote_mcp_resource_uri": ""},
        {"remote_mcp_resource_uri": "http://nr.example/mcp"},
        {"remote_mcp_resource_uri": "https://nr.example/mcp/"},
        {"remote_mcp_resource_uri": "https://nr.example/other"},
        {"remote_mcp_resource_uri": PORTAL_AUD, "auth_audience": PORTAL_AUD},
        {"remote_mcp_allowed_hosts": ()},
        {"remote_mcp_allowed_hosts": ("*",)},
        {"remote_mcp_allowed_hosts": ("NR.EXAMPLE",)},
        {"remote_mcp_allowed_hosts": ("other.example",)},
        {"remote_mcp_allowed_hosts": ("nr.example", "nr.example")},
        {"remote_mcp_allowed_origins": ("http://nr.example",)},
        {"remote_mcp_allowed_origins": ("https://*",)},
        {"remote_mcp_allowed_origins": ("https://nr.example/mcp",)},
    ],
)
def test_startup_fails_when_remote_mcp_security_config_invalid(override):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **(BASE_SETTINGS | override))


@pytest.mark.anyio
async def test_protected_resource_metadata_discovery(remote_mcp):
    client, _, _ = remote_mcp
    res = await client.get(METADATA_PATH)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    data = res.json()
    assert data["resource"] == MCP_RESOURCE
    assert data["authorization_servers"] == [ISSUER]
    assert data["bearer_methods_supported"] == ["header"]
    assert data["scopes_supported"] == list(ACTIVE_REMOTE_SCOPES)
    for forbidden_scope in (*HUMAN_ONLY_SCOPES, "workflow:start", "invoice:disclose"):
        assert forbidden_scope not in data["scopes_supported"]

    bad_host = await client.get(METADATA_PATH, headers={"Host": "untrusted.example"})
    assert bad_host.status_code == 421


@pytest.mark.anyio
async def test_transport_guards_init_discovery_and_read_only_tools(remote_mcp, make_token):
    client, _, _ = remote_mcp
    token = make_token(scope="service:read")
    accept = {"Accept": "application/json, text/event-stream"}
    auth = {"Authorization": f"Bearer {token}"}

    # Untrusted Host and spoofed Origin rejected with Cache-Control: no-store even without token.
    bad_host = await client.post(MCP_PATH, headers=accept | {"Host": "evil.example"}, json={})
    assert bad_host.status_code == 421 and bad_host.headers["cache-control"] == "no-store"

    bad_origin = await client.post(
        MCP_PATH, headers=accept | {"Origin": "https://evil.example"}, json={}
    )
    assert bad_origin.status_code == 403 and bad_origin.headers["cache-control"] == "no-store"

    # Oversized body (> 16 KiB) rejected before parsing/auth.
    oversized = await client.post(
        MCP_PATH,
        headers=accept | auth | {"Content-Type": "application/json"},
        content=b" " * (MAX_BODY_BYTES + 1),
    )
    assert oversized.status_code == 413 and oversized.headers["cache-control"] == "no-store"

    # Duplicate Authorization header rejected cleanly.
    dup = await client.post(
        MCP_PATH,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers=[*accept.items(), ("Authorization", f"Bearer {token}"), ("Authorization", f"Bearer {token}")],
    )
    assert dup.status_code == 400 and dup.headers["cache-control"] == "no-store"

    # Invalid HTTP method rejected cleanly.
    put_res = await client.put(MCP_PATH, headers=auth | accept)
    assert put_res.status_code == 405 and put_res.headers["cache-control"] == "no-store"
    del_res = await client.delete(MCP_PATH, headers=auth)
    assert del_res.status_code == 405 and del_res.headers["cache-control"] == "no-store"

    # Missing Origin permitted (server-to-server MCP client); explicit allowed Origin permitted too.
    for extra_headers in ({}, {"Origin": ORIGIN}):
        client.headers.clear()
        client.headers.update(auth | extra_headers)
        async with (
            streamable_http_client(MCP_RESOURCE, http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            init = await session.initialize()
            assert init.server_info.name == "NeuroRoute Remote MCP"
            assert init.protocol_version in ("2025-03-26", "2025-06-18", "2025-11-25")
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {
                "neuroroute_health",
                "neuroroute_list_providers",
                "neuroroute_get_workflow_status",
            }
            assert all(t.input_schema["additionalProperties"] is False for t in tools.values())
            assert all(t.annotations.read_only_hint is True for t in tools.values())

            health_res = await session.call_tool("neuroroute_health", {})
            assert not health_res.is_error
            assert health_res.structured_content == {
                "service": "NeuroRoute",
                "status": "ok",
                "mode": "remote",
                "contract_version": "1",
            }

            prov_res = await session.call_tool("neuroroute_list_providers", {})
            assert not prov_res.is_error
            assert SECRET_MARKER not in str(prov_res)
            providers = {p["provider_id"]: p for p in prov_res.structured_content["providers"]}
            assert providers["groq"]["enabled"] is True
            assert providers["groq"]["default_model"] == "openai/gpt-oss-20b"
            assert providers["ollama"]["enabled"] is False


@pytest.mark.anyio
async def test_authentication_rejections_and_portal_token_separation(remote_mcp, make_token, caplog):
    client, _, _ = remote_mcp
    accept = {"Accept": "application/json, text/event-stream"}
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}

    # Missing or non-header credentials -> 401 + resource_metadata challenge.
    valid = make_token()
    for kwargs in (
        {"headers": accept},
        {"headers": accept, "params": {"access_token": valid}},
        {"headers": accept | {"Cookie": f"token={valid}"}},
        {"headers": accept | {"Authorization": f"Basic {valid}"}},
    ):
        r = await client.post(MCP_PATH, json=req, **kwargs)
        assert r.status_code == 401
        assert r.headers["cache-control"] == "no-store"
        assert f'resource_metadata="{ORIGIN}{METADATA_PATH}"' in r.headers["www-authenticate"]

    # Invalid signature, expired, wrong issuer, wrong audience, Portal audience, machine token, missing client, malformed.
    now = int(time.time())
    cases = [
        ("not-a-jwt", 401),
        (make_token(key=1), 401),
        (make_token(iat=now - 200, exp=now - 100), 401),
        (make_token(iss="https://other-issuer.example/"), 401),
        (make_token(aud="https://other.example/mcp"), 401),
        (make_token(aud=PORTAL_AUD), 401),  # Portal token strictly rejected on /mcp!
        (make_token(omit="client_id"), 401),
        (make_token(client_id="unapproved-client"), 403),
        (make_token(sub="svc@clients", gty="client-credentials"), 401),
        (make_token(omit="scope"), 401),
        (make_token(scope="other:read"), 403),
        (make_token(scope="document:upload"), 403),  # Human-only scope rejected at /mcp edge!
        (make_token(scope="operation:approve workflow:review document:delete"), 403),
    ]
    for credential, expected_status in cases:
        r = await client.post(
            MCP_PATH, json=req, headers=accept | {"Authorization": f"Bearer {credential}"}
        )
        assert r.status_code == expected_status
        assert r.headers["cache-control"] == "no-store"
        assert SECRET_MARKER not in r.text
        assert credential not in r.text and credential not in caplog.text
        if expected_status == 403 and "scope" in r.json().get("error", ""):
            assert "insufficient_scope" in r.headers["www-authenticate"]

    # MCP token is also strictly rejected against Portal/API audience route (/api/v1/health).
    portal_attempt = await client.get(
        "/api/v1/health", headers={"Authorization": f"Bearer {valid}"}
    )
    assert portal_attempt.status_code == 401

    # Valid Portal token succeeds on /api/v1/health.
    portal_ok = await client.get(
        "/api/v1/health", headers={"Authorization": f"Bearer {make_token(aud=PORTAL_AUD)}"}
    )
    assert portal_ok.status_code == 200


@pytest.mark.anyio
async def test_per_tool_scope_and_tenant_ownership_enforcement(
    remote_mcp, make_token, monkeypatch
):
    client, app, _ = remote_mcp
    wf_a = UUID("11111111-1111-4111-8111-111111111111")
    wf_b = UUID("22222222-2222-4222-8222-222222222222")
    owners = {
        "auth0|tenant-a": {
            wf_a: {
                "id": wf_a,
                "status": "WAITING_FOR_REVIEW",
                "stage": "evaluate",
                "decision": None,
                "execution": {
                    "trace": {"total_attempts": 1, "total_latency_ms": 42},
                    "result": {
                        "invoice": {"fields": {"invoice_number": {"value": "SECRET-INV-1"}}},
                        "validation": {
                            "overall_status": "REVIEW_REQUIRED",
                            "checks": [{"check_id": "sum_lines:amounts", "status": "FAIL"}],
                        },
                    },
                },
            }
        },
        "auth0|tenant-b": {
            wf_b: {
                "id": wf_b,
                "status": "COMPLETED",
                "stage": "finished",
                "decision": None,
                "execution": {
                    "trace": {"total_attempts": 1, "total_latency_ms": 15},
                    "result": {"validation": {"overall_status": "VERIFIED", "checks": []}},
                },
            }
        },
    }

    @asynccontextmanager
    async def fake_owned(_connections, principal, *, read_only=False):
        assert read_only
        if principal.subject not in owners:
            raise AccessDenied
        yield principal.subject

    async def fake_one(subject, _query, params):
        return owners[subject].get(params[0])

    monkeypatch.setattr("neuroroute.mcp.remote.owned", fake_owned)
    monkeypatch.setattr("neuroroute.mcp.remote.one", fake_one)
    app.state.services = (None, object(), None, None)

    # Human-only scopes are rejected even if explicitly checked.
    policy = AuthorizationPolicy(Settings(_env_file=None, **BASE_SETTINGS))
    for human_scope in HUMAN_ONLY_SCOPES:
        with pytest.raises(AdapterError, match="SCOPE_NOT_PERMITTED"):
            _require_tool_principal(policy, human_scope)

    # 1. Token with service:read only cannot invoke workflow:read tool.
    client.headers["Authorization"] = f"Bearer {make_token(sub='auth0|tenant-a', scope='service:read')}"
    async with (
        streamable_http_client(MCP_RESOURCE, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        denied = await session.call_tool("neuroroute_get_workflow_status", {"workflow_id": str(wf_a)})
        assert denied.is_error and "INSUFFICIENT_SCOPE" in str(denied)

    # 2. Token with workflow:read only succeeds on owned workflow, fails on other tenant & service:read tools.
    client.headers["Authorization"] = f"Bearer {make_token(sub='auth0|tenant-a', scope='workflow:read')}"
    async with (
        streamable_http_client(MCP_RESOURCE, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        health_denied = await session.call_tool("neuroroute_health", {})
        assert health_denied.is_error and "INSUFFICIENT_SCOPE" in str(health_denied)

        own_res = await session.call_tool("neuroroute_get_workflow_status", {"workflow_id": str(wf_a)})
        assert not own_res.is_error
        assert own_res.structured_content["workflow_status"] == "WAITING_FOR_REVIEW"
        assert own_res.structured_content["validation_status"] == "REVIEW_REQUIRED"
        assert own_res.structured_content["review_required"] is True
        assert own_res.structured_content["findings"] == [
            {"check_id": "sum_lines:amounts", "status": "FAIL"}
        ]
        # Invoice fields must never appear in NR-026 read-only status output.
        assert "SECRET-INV-1" not in str(own_res) and "fields" not in own_res.structured_content

        cross_tenant = await session.call_tool("neuroroute_get_workflow_status", {"workflow_id": str(wf_b)})
        assert cross_tenant.is_error and "NOT_FOUND_OR_DENIED" in str(cross_tenant)

    # 3. Unlinked / unauthorized identity denied cleanly without leaking details.
    client.headers["Authorization"] = f"Bearer {make_token(sub='auth0|unknown-user', scope='workflow:read')}"
    async with (
        streamable_http_client(MCP_RESOURCE, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        denied = await session.call_tool("neuroroute_get_workflow_status", {"workflow_id": str(wf_a)})
        assert denied.is_error and "NOT_FOUND_OR_DENIED" in str(denied)


@pytest.mark.anyio
async def test_concurrent_request_context_and_stateless_isolation(
    remote_mcp, make_token, monkeypatch
):
    _, app, _ = remote_mcp
    wf_a = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    wf_b = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    observed = []

    @asynccontextmanager
    async def slow_owned(_connections, principal, *, read_only=False):
        assert read_only
        # Deliberately yield across event loop turns to detect any shared mutable state.
        await asyncio.sleep(0.01)
        observed.append(principal.subject)
        yield principal.subject

    async def fake_one(subject, _query, params):
        target = wf_a if subject == "auth0|user-a" else wf_b
        if params[0] != target:
            return None
        return {
            "id": target,
            "status": "COMPLETED",
            "stage": "finished",
            "decision": None,
            "execution": {"trace": {"total_attempts": 1, "total_latency_ms": 5}, "result": {}},
        }

    monkeypatch.setattr("neuroroute.mcp.remote.owned", slow_owned)
    monkeypatch.setattr("neuroroute.mcp.remote.one", fake_one)
    app.state.services = (None, object(), None, None)

    tok_a = make_token(sub="auth0|user-a", scope="service:read workflow:read")
    tok_b = make_token(sub="auth0|user-b", scope="service:read workflow:read")

    async def call_user(token_value: str, own_wf: UUID, other_wf: UUID, session_header: str):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app),
            base_url=ORIGIN,
            headers={"Authorization": f"Bearer {token_value}", "Mcp-Session-Id": session_header},
        ) as user_client:
            async with (
                streamable_http_client(MCP_RESOURCE, http_client=user_client) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                own_res = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(own_wf)}
                )
                other_res = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(other_wf)}
                )
                return own_res, other_res

    (a_own, a_other), (b_own, b_other) = await asyncio.gather(
        call_user(tok_a, wf_a, wf_b, "forged-session-b"),
        call_user(tok_b, wf_b, wf_a, "forged-session-a"),
    )
    assert not a_own.is_error and a_own.structured_content["workflow_id"] == str(wf_a)
    assert a_other.is_error and "NOT_FOUND_OR_DENIED" in str(a_other)
    assert not b_own.is_error and b_own.structured_content["workflow_id"] == str(wf_b)
    assert b_other.is_error and "NOT_FOUND_OR_DENIED" in str(b_other)
    assert set(observed) == {"auth0|user-a", "auth0|user-b"}
    assert auth_context_var.get() is None
