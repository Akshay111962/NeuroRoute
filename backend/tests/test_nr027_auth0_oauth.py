"""Offline Auth0 discovery, RFC 9068 compatibility, and tenant mapping tests (NR-027)."""

import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from neuroroute.core.config import Settings
from neuroroute.database.pool import owned
from neuroroute.main import create_app
from neuroroute.security.auth0 import (
    build_authorize_url,
    fetch_auth0_discovery,
    pkce_challenge,
    verify_access_token_compatibility,
)
from neuroroute.security.policy import AccessDenied, SecurityPrincipal

AUTH0_ISSUER = "https://neuroroute-test.us.auth0.com/"
AUTH0_JWKS = AUTH0_ISSUER + ".well-known/jwks.json"
PORTAL_AUD = "https://nr.example/api"
MCP_RESOURCE = "https://nr.example/mcp"
CLAUDE_CLIENT_ID = "claude_oauth_client_12345"
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"

SETTINGS = dict(
    auth_mode="remote",
    auth_issuer_url=AUTH0_ISSUER,
    auth_jwks_url=AUTH0_JWKS,
    auth_audience=PORTAL_AUD,
    auth_allowed_client_ids=(CLAUDE_CLIENT_ID,),
    remote_mcp_enabled=True,
    remote_mcp_resource_uri=MCP_RESOURCE,
    remote_mcp_allowed_hosts=("nr.example",),
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def block_real_network(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("NR-027 offline test attempted real network access")

    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr("httpx2.AsyncHTTPTransport.handle_async_request", forbidden)


@pytest.fixture(scope="module")
def rsa_keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


def jwk_entry(key, kid="auth0-k1"):
    return dict(
        json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())),
        kid=kid,
        alg="RS256",
        use="sig",
    )


@pytest.fixture
def mint_auth0_token(rsa_keys):
    def sign(*, key=0, headers=None, omit=None, **claims):
        now = int(time.time())
        body = {
            "iss": AUTH0_ISSUER,
            "aud": [MCP_RESOURCE, AUTH0_ISSUER + "userinfo"],
            "sub": "auth0|6750user001",
            "client_id": CLAUDE_CLIENT_ID,
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid4()),
            "scope": "openid service:read workflow:read",
        }
        body.update(claims)
        if omit:
            del body[omit]
        return jwt.encode(
            body,
            rsa_keys[key],
            algorithm="RS256",
            headers={"kid": "auth0-k1", "typ": "at+jwt", **(headers or {})},
        )

    return sign


@pytest.mark.anyio
async def test_auth0_discovery_metadata_and_jwks_cache(rsa_keys):
    calls = {"oidc": 0, "jwks": 0}
    oidc_doc = {
        "issuer": AUTH0_ISSUER,
        "authorization_endpoint": AUTH0_ISSUER + "authorize",
        "token_endpoint": AUTH0_ISSUER + "oauth/token",
        "jwks_uri": AUTH0_JWKS,
        "code_challenge_methods_supported": ["plain", "S256"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "authorization_response_iss_parameter_supported": True,
    }

    async def handler(request):
        url = str(request.url)
        if url == AUTH0_ISSUER + ".well-known/openid-configuration":
            calls["oidc"] += 1
            return httpx.Response(200, json=oidc_doc)
        if url == AUTH0_JWKS:
            calls["jwks"] += 1
            return httpx.Response(200, json={"keys": [jwk_entry(rsa_keys[0])]})
        return httpx.Response(404)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False
    ) as client:
        summary = await fetch_auth0_discovery(AUTH0_ISSUER, client=client)
        assert summary["issuer"] == AUTH0_ISSUER
        assert summary["jwks_uri"] == AUTH0_JWKS
        assert summary["s256_pkce_supported"] is True
        assert summary["authorization_code_supported"] is True
        assert summary["refresh_token_supported"] is True
        assert summary["authorization_response_iss_parameter_supported"] is True
        assert summary["rs256_signing_key_count"] == 1
        assert calls == {"oidc": 1, "jwks": 1}

        # Missing RFC 9207 flag is reported accurately as None, never invented.
        del oidc_doc["authorization_response_iss_parameter_supported"]
        summary_no_iss = await fetch_auth0_discovery(AUTH0_ISSUER, client=client)
        assert summary_no_iss["authorization_response_iss_parameter_supported"] is None

        # Cross-domain JWKS URL in discovery is rejected fail-closed.
        oidc_doc["jwks_uri"] = "https://attacker.example/.well-known/jwks.json"
        with pytest.raises(ValueError, match="JWKS URI"):
            await fetch_auth0_discovery(AUTH0_ISSUER, client=client)


def test_claude_pkce_authorize_url_uses_s256_and_rfc8707_resource():
    verifier = "test-pkce-verifier-string"
    url = build_authorize_url(
        AUTH0_ISSUER + "authorize",
        client_id=CLAUDE_CLIENT_ID,
        redirect_uri=CLAUDE_CALLBACK,
        resource_uri=MCP_RESOURCE,
        state="state-123",
        code_challenge=pkce_challenge(verifier),
        offline_access=False,
    )
    parts = urlsplit(url)
    params = parse_qs(parts.query)
    assert params["client_id"] == [CLAUDE_CLIENT_ID]
    assert params["redirect_uri"] == [CLAUDE_CALLBACK]
    assert params["response_type"] == ["code"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["resource"] == [MCP_RESOURCE]
    assert params["scope"] == ["openid service:read workflow:read"]
    assert "offline_access" not in params["scope"][0]

    offline_url = build_authorize_url(
        AUTH0_ISSUER + "authorize",
        client_id=CLAUDE_CLIENT_ID,
        redirect_uri=CLAUDE_CALLBACK,
        resource_uri=MCP_RESOURCE,
        state="state-456",
        code_challenge=pkce_challenge(verifier),
        offline_access=True,
    )
    assert parse_qs(urlsplit(offline_url).query)["scope"] == [
        "openid service:read workflow:read offline_access"
    ]


@pytest.mark.anyio
async def test_auth0_rfc9068_compatibility_and_sanitized_report(rsa_keys, mint_auth0_token):
    jwks_calls = 0

    async def handler(request):
        nonlocal jwks_calls
        assert str(request.url) == AUTH0_JWKS
        jwks_calls += 1
        return httpx.Response(200, json={"keys": [jwk_entry(rsa_keys[0])]})

    settings = Settings(_env_file=None, **SETTINGS)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), trust_env=False, follow_redirects=False
    ) as client:
        valid_token = mint_auth0_token()
        report = await verify_access_token_compatibility(
            settings,
            valid_token,
            client=client,
            refresh_token_present=False,
            callback_iss=AUTH0_ISSUER,
        )
        assert report["header"]["alg"] == "RS256"
        assert report["header"]["typ"] == "at+jwt"
        assert all(report["claims"]["required_present"].values())
        assert report["claims"]["iss_matches"] is True
        assert report["claims"]["aud_includes_mcp_resource"] is True
        assert report["claims"]["client_id_matches"] is True
        assert report["claims"]["sub_has_provider_prefix"] is True
        assert report["claims"]["forbidden_claims_present"] == []
        assert report["claims"]["lifetime_seconds"] == 900
        assert report["oauth_flow"]["callback_iss_matches"] is True
        assert report["neuroroute_verification"]["mcp_verifier_passed"] is True
        assert report["neuroroute_verification"]["portal_verifier_rejected"] is True
        # Sanitized report must never contain raw token or raw sub PII.
        serialized = json.dumps(report)
        assert valid_token not in serialized
        assert "6750user001" not in serialized
        assert jwks_calls == 1

        # Auth0 default legacy profile (typ=JWT, azp only, gty set) must fail strictly.
        legacy_token = mint_auth0_token(
            headers={"typ": "JWT"},
            omit="client_id",
            azp=CLAUDE_CLIENT_ID,
            gty="authorization_code",
        )
        bad_report = await verify_access_token_compatibility(settings, legacy_token, client=client)
        assert bad_report["neuroroute_verification"]["mcp_verifier_passed"] is False
        assert bad_report["neuroroute_verification"]["mcp_error"] == "InvalidToken"

        # RFC 9068 application/at+jwt with optional azp/permissions alongside client_id+scope passes strictly.
        app_typ_token = mint_auth0_token(
            headers={"typ": "application/at+jwt"},
            azp=CLAUDE_CLIENT_ID,
            permissions=["service:read", "workflow:read"],
        )
        app_typ_report = await verify_access_token_compatibility(
            settings, app_typ_token, client=client
        )
        assert app_typ_report["claims"]["azp_present"] is True
        assert app_typ_report["claims"]["permissions_claim_present"] is True
        assert app_typ_report["neuroroute_verification"]["mcp_verifier_passed"] is True


@pytest.mark.anyio
async def test_auth0_tokens_against_remote_mcp_and_expiry_refresh(
    rsa_keys, mint_auth0_token, monkeypatch
):
    jwks_calls = 0

    async def handler(request):
        nonlocal jwks_calls
        jwks_calls += 1
        return httpx.Response(200, json={"keys": [jwk_entry(rsa_keys[0])]})

    def client_factory(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("neuroroute.main.AsyncClient", client_factory)
    app = create_app(Settings(_env_file=None, **SETTINGS))
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = {"Accept": "application/json, text/event-stream"}

    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url="https://nr.example") as http,
    ):
        # 1. Valid Auth0 RFC 9068 token succeeds on /mcp & fails on Portal /api/v1/health.
        tok = mint_auth0_token()
        ok = await http.post("/mcp", json=req, headers=accept | {"Authorization": f"Bearer {tok}"})
        assert ok.status_code == 200
        assert ok.headers["cache-control"] == "no-store"
        assert (
            await http.get("/api/v1/health", headers={"Authorization": f"Bearer {tok}"})
        ).status_code == 401

        # 2. Portal token fails on /mcp, succeeds on Portal /api/v1/health.
        portal_tok = mint_auth0_token(aud=PORTAL_AUD)
        assert (
            await http.post(
                "/mcp", json=req, headers=accept | {"Authorization": f"Bearer {portal_tok}"}
            )
        ).status_code == 401
        assert (
            await http.get("/api/v1/health", headers={"Authorization": f"Bearer {portal_tok}"})
        ).status_code == 200

        # 3. Expired token rejected; newly rotated token passes using cached JWKS (1 fetch total).
        now = int(time.time())
        expired = mint_auth0_token(iat=now - 1000, exp=now - 100)
        assert (
            await http.post(
                "/mcp", json=req, headers=accept | {"Authorization": f"Bearer {expired}"}
            )
        ).status_code == 401
        rotated = mint_auth0_token(jti=str(uuid4()), iat=now, exp=now + 900)
        refreshed_ok = await http.post(
            "/mcp", json=req, headers=accept | {"Authorization": f"Bearer {rotated}"}
        )
        assert refreshed_ok.status_code == 200
        assert jwks_calls == 1

        # 4. Machine client_credentials token, wrong issuer, wrong key, wrong client, missing scope.
        bad_cases = [
            (mint_auth0_token(key=1), 401),
            (mint_auth0_token(iss="https://wrong-tenant.us.auth0.com/"), 401),
            (mint_auth0_token(sub="client123@clients", gty="client-credentials"), 401),
            (mint_auth0_token(client_id="other_client"), 403),
            (mint_auth0_token(scope="openid profile"), 403),
        ]
        for bad_tok, expected_code in bad_cases:
            res = await http.post(
                "/mcp", json=req, headers=accept | {"Authorization": f"Bearer {bad_tok}"}
            )
            assert res.status_code == expected_code


@pytest.mark.anyio
async def test_auth0_identity_and_tenant_mapping_contract():
    """Verify owned() passes exact Auth0 (issuer, subject, client_id) to nr.resolve() fail-closed."""
    resolved_rows = {
        (AUTH0_ISSUER, "auth0|6750user001", CLAUDE_CLIENT_ID): {
            "tenant_id": "11111111-1111-4111-8111-111111111111",
            "owner_id": "22222222-2222-4222-8222-222222222222",
        },
        # Inactive/ambiguous/missing identity returns None from nr.resolve() -> AccessDenied.
    }
    recorded_set_config = []

    class FakeResult:
        def __init__(self, row):
            self._row = row

        async def fetchone(self):
            return self._row

    class FakeDb:
        async def execute(self, query, params=()):
            if "nr.resolve" in query:
                return FakeResult(resolved_rows.get(tuple(params)))
            if "set_config" in query:
                recorded_set_config.append(tuple(params))
                return FakeResult(None)
            raise AssertionError(f"Unexpected query: {query}")

        def transaction(self):
            class Tx:
                async def __aenter__(self_inner):
                    return None

                async def __aexit__(self_inner, *exc):
                    return False

            return Tx()

    class FakePool:
        def connection(self):
            class ConnCtx:
                async def __aenter__(self_inner):
                    return FakeDb()

                async def __aexit__(self_inner, *exc):
                    return False

            return ConnCtx()

    valid_principal = SecurityPrincipal(
        issuer=AUTH0_ISSUER,
        subject="auth0|6750user001",
        client_id=CLAUDE_CLIENT_ID,
        audience=MCP_RESOURCE,
        scopes=frozenset({"service:read", "workflow:read"}),
        issued_at=100,
        expires_at=1000,
    )
    async with owned(FakePool(), valid_principal):
        assert recorded_set_config == [
            (
                AUTH0_ISSUER,
                "auth0|6750user001",
                CLAUDE_CLIENT_ID,
                "11111111-1111-4111-8111-111111111111",
                "22222222-2222-4222-8222-222222222222",
            )
        ]

    # Unknown identity, wrong client_id, or ambiguous/inactive membership fails closed without auto-provisioning.
    for bad_principal in (
        SimpleNamespace(
            issuer=AUTH0_ISSUER,
            subject="auth0|unprovisioned",
            client_id=CLAUDE_CLIENT_ID,
        ),
        SimpleNamespace(
            issuer=AUTH0_ISSUER,
            subject="auth0|6750user001",
            client_id="unlinked-client",
        ),
        SimpleNamespace(
            issuer="https://other-tenant.us.auth0.com/",
            subject="auth0|6750user001",
            client_id=CLAUDE_CLIENT_ID,
        ),
    ):
        with pytest.raises(AccessDenied):
            async with owned(FakePool(), bad_principal):
                pytest.fail("Unresolved identity must never enter tenant transaction")
