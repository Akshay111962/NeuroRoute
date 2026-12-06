"""Remote security tests use ephemeral RSA keys and no external services."""

import asyncio
import json
import time
from dataclasses import FrozenInstanceError, replace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError

from neuroroute.core.config import Settings
from neuroroute.main import create_app
from neuroroute.security import jwks
from neuroroute.security.policy import AccessDenied, InvalidToken

ISSUER = "https://issuer.example/"
AUD = "https://nr.example/mcp"
CLIENT = "https://client.example/metadata.json"
SETTINGS = dict(
    auth_mode="remote", auth_issuer_url=ISSUER, auth_jwks_url=ISSUER + ".well-known/jwks.json",
    auth_audience=AUD, auth_allowed_client_ids=(CLIENT,), workflows_enabled=True,
)
PATH = "/api/v1/health"
MARKER = "private-value-never-echo"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


def public(key, kid="a"):
    return dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())),
                kid=kid, alg="RS256", use="sig")


@pytest.fixture
def token(keys):
    def sign(*, key=0, headers=None, omit=None, **claims):
        now = int(time.time())
        body = dict(iss=ISSUER, aud=AUD, client_id=CLIENT, sub="auth0|" + MARKER,
                    iat=now, exp=now + 120, jti="test-id", scope="service:read")
        body.update(claims)
        if omit:
            del body[omit]
        return jwt.encode(body, keys[key], algorithm="RS256",
                          headers={"kid": "a", "typ": "at+jwt", **(headers or {})})
    return sign


class Endpoint:
    def __init__(self, key):
        self.calls = 0
        self.reply = {"keys": [public(key)]}

    async def __call__(self, request):
        assert str(request.url) == SETTINGS["auth_jwks_url"]
        assert "authorization" not in request.headers
        self.calls += 1
        await asyncio.sleep(0)
        if isinstance(self.reply, Exception):
            raise self.reply
        if isinstance(self.reply, httpx.Response):
            return self.reply
        return httpx.Response(200, json=self.reply)


@pytest.fixture
async def remote(monkeypatch, keys):
    endpoint = Endpoint(keys[0])

    def client_factory(**kwargs):
        assert kwargs == dict(timeout=5, trust_env=False, follow_redirects=False)
        return httpx.AsyncClient(transport=httpx.MockTransport(endpoint), **kwargs)

    monkeypatch.setattr("neuroroute.main.AsyncClient", client_factory)
    app = create_app(Settings(_env_file=None, **SETTINGS))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://test") as client:
            yield client, endpoint, app
    assert not hasattr(app.state, "verifier")


async def check(client, value):
    return await client.get(PATH, headers={"Authorization": "Bearer " + value})


@pytest.mark.anyio
@pytest.mark.parametrize("claims,status,challenge", [
    *[({"jti": value}, 401, 'Bearer error="invalid_token"')
      for value in (None, True, 123, [], {}, "", " ", "a b", "a\n", "\x00", "\x7f", "é", "a" * 257)],
    ({"scope": "other:read"}, 403, 'Bearer error="insufficient_scope"'),
    ({"client_id": "unknown"}, 403, None),
])
async def test_denied_before_endpoint(remote, token, claims, status, challenge, monkeypatch):
    client, _, app = remote
    route = next(r for r in app.routes if r.path == PATH)
    called = []

    async def sentinel(**kwargs):
        called.append(True)

    monkeypatch.setattr(route.dependant, "call", sentinel)
    result = await check(client, token(**claims))
    assert result.status_code == status
    assert result.headers.get("www-authenticate") == challenge
    assert result.headers["cache-control"] == "no-store"
    assert MARKER not in result.text and not called


def test_modes_and_env(monkeypatch):
    assert Settings(_env_file=None).auth_mode == "local"
    for key, value in SETTINGS.items():
        monkeypatch.setenv("NEUROROUTE_" + key.upper(), json.dumps(value) if isinstance(value, tuple) else str(value))
    settings = Settings(_env_file=None)
    assert settings.auth_mode == "remote" and settings.auth_allowed_client_ids == (CLIENT,)
    assert settings.auth_clock_skew_seconds == 30 and settings.auth_max_token_lifetime_seconds == 3600


@pytest.mark.parametrize("invalid", [
    {"auth_mode": "typo"}, {"auth_issuer_url": ""}, {"auth_audience": ""},
    {"auth_audience": ISSUER + "userinfo"}, {"auth_audience": CLIENT},
    {"auth_issuer_url": "http://issuer.example/"}, {"auth_jwks_url": "http://issuer.example/keys"},
    {"auth_jwks_url": ""}, {"auth_jwks_url": "https://other.example/keys"},
    {"auth_jwks_url": ISSUER + "?secret=" + MARKER}, {"auth_jwks_url": "https://user@issuer.example"},
    {"auth_jwks_url": ISSUER + "../keys"}, {"auth_allowed_client_ids": ()},
    {"auth_allowed_client_ids": ["*"]}, {"auth_allowed_client_ids": ["abc*"]},
    {"auth_allowed_client_ids": [" "]}, {"auth_allowed_client_ids": [CLIENT, CLIENT]},
    {"auth_http_timeout_seconds": 0}, {"auth_clock_skew_seconds": 61},
    {"auth_jwks_cache_ttl_seconds": 0}, {"auth_max_token_lifetime_seconds": 0},
])
def test_bad_configuration(invalid):
    with pytest.raises(ValidationError) as exc:
        Settings(_env_file=None, **(SETTINGS | invalid))
    assert MARKER not in str(exc.value)


@pytest.mark.anyio
async def test_allowlist_and_credentials(remote, token):
    client, endpoint, app = remote
    assert {route.path for route in app.routes} == {"/health", PATH}
    assert not any(hasattr(app.state, name) for name in ("documents", "engine", "workflows"))
    assert (await client.get("/health")).json() == {"status": "ok"}
    for path in ["/api/v1/documents/parse", "/api/v1/inference", "/api/v1/providers",
                 "/api/v1/invoices/process", "/api/v1/workflows/invoices/start",
                 "/docs", "/redoc", "/openapi.json", "/mcp"]:
        assert (await client.get(path)).status_code == (await client.post(path)).status_code == 404
    value = token()
    for kwargs in [{}, {"params": {"access_token": value}}, {"headers": {"Cookie": "token=" + value}},
                   {"headers": {"Authorization": "Basic " + value}},
                   {"headers": [("Authorization", "Bearer " + value)] * 2}]:
        r = await client.get(PATH, **kwargs)
        assert r.status_code == 401 and r.headers["WWW-Authenticate"] == "Bearer"
    assert endpoint.calls == 0
    for aud in [AUD, [AUD], [ISSUER + "userinfo", AUD]]:
        r = await check(client, token(aud=aud))
        assert r.status_code == 200 and r.json() == {"status": "ok"}
        assert r.headers["cache-control"] == "no-store"
    assert endpoint.calls == 1


@pytest.mark.anyio
@pytest.mark.parametrize("claims,code", [
    ({"key": 1}, 401), ({"iss": ISSUER.rstrip("/")}, 401), ({"aud": "wrong"}, 401),
    ({"aud": [AUD, "other"]}, 401), ({"aud": [ISSUER + "userinfo"]}, 401),
    ({"omit": "exp"}, 401), ({"omit": "iat"}, 401), ({"omit": "sub"}, 401),
    ({"omit": "jti"}, 401), ({"omit": "client_id", "azp": CLIENT}, 401),
    ({"client_id": "unapproved"}, 403), ({"client_id": []}, 401),
    ({"omit": "scope", "permissions": ["service:read"]}, 401), ({"scope": ["service:read"]}, 401),
    ({"scope": "other", "permissions": ["service:read"]}, 403),
    ({"scope": "service:read:all"}, 403), ({"sub": "abc@clients"}, 401),
    ({"sub": "agt_123"}, 401), ({"sub_profile": "ai_agent"}, 401),
    ({"gty": "client-credentials"}, 401), ({"act": {"sub": "agent"}}, 401),
    ({"headers": {"kid": "unknown"}}, 401), ({"iat": True}, 401), ({"nbf": "123"}, 401),
])
async def test_token_denial(remote, token, claims, code, caplog):
    client, _, _ = remote
    value = token(**claims)
    r = await check(client, value)
    assert r.status_code == code
    assert r.json() == {"detail": "Unauthorized" if code == 401 else "Forbidden"}
    assert all(x not in r.text + caplog.text for x in (MARKER, value, "Signature", "DecodeError"))


@pytest.mark.anyio
async def test_dates(remote, token):
    client, _, _ = remote
    now = int(time.time())
    for claims in [dict(iat=now-120, exp=now-60), dict(iat=now+60), dict(nbf=now+60),
                   dict(iat=now, exp=now+3601), dict(iat=now, exp=now), dict(exp=str(now+90))]:
        assert (await check(client, token(**claims))).status_code == 401
    assert (await check(client, token(iat=now+10, nbf=now+10))).status_code == 200


@pytest.mark.anyio
async def test_unsafe_headers_rejected_before_network(remote, token):
    client, endpoint, _ = remote
    values = [token(headers=hdr) for hdr in [
        {"kid": ""}, {"typ": "JWT"}, {"jku": "https://untrusted.example"},
        {"x5u": "https://untrusted.example"}, {"jwk": {}},
    ]]
    values += [jwt.encode({}, b"x" * 32, algorithm="HS256"), "eyJhbGciOiJub25lIn0.e30.", "broken"]
    for value in values:
        assert (await check(client, value)).status_code == 401
    assert endpoint.calls == 0


@pytest.mark.anyio
async def test_rotation_and_single_refresh(remote, token, keys, monkeypatch):
    client, endpoint, _ = remote
    clock = [1000]
    monkeypatch.setattr(jwks, "monotonic", lambda: clock[0])

    async def batch(value, expected):
        responses = await asyncio.gather(*(check(client, value) for _ in range(10)))
        assert {r.status_code for r in responses} == {expected}

    await batch(token(), 200)
    assert endpoint.calls == 1
    endpoint.reply = {"keys": [public(keys[1], "b")]}
    await batch(token(key=1, headers={"kid": "b"}), 200)
    assert endpoint.calls == 2
    await batch(token(), 401)
    assert endpoint.calls == 2
    clock[0] += 31
    await batch(token(headers={"kid": "c"}), 401)
    assert endpoint.calls == 3
    clock[0] += 301
    endpoint.reply = httpx.ReadTimeout(MARKER)
    await batch(token(key=1, headers={"kid": "b"}), 503)
    assert endpoint.calls == 4
    clock[0] += 31
    endpoint.reply = {"keys": [public(keys[0])]}
    assert (await check(client, token())).status_code == 200 and endpoint.calls == 5


@pytest.mark.anyio
async def test_refresh_failure_preserves_unexpired_key(remote, token):
    client, endpoint, _ = remote
    assert (await check(client, token())).status_code == 200
    endpoint.reply = httpx.ConnectError(MARKER)
    assert (await check(client, token(headers={"kid": "unknown"}))).status_code == 503
    assert (await check(client, token())).status_code == 200 and endpoint.calls == 2


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["timeout", "redirect", "500", "json", "size", "empty",
                                  "duplicate", "encryption", "algorithm", "sign", "weak"])
async def test_unusable_jwks(remote, token, keys, case, caplog):
    client, endpoint, _ = remote
    k = public(keys[0])
    endpoint.reply = {
        "timeout": httpx.ReadTimeout(MARKER),
        "redirect": httpx.Response(302, headers={"Location": "https://untrusted.example"}),
        "500": httpx.Response(500, text=MARKER), "json": httpx.Response(200, text=MARKER),
        "size": httpx.Response(200, content=b"x" * (jwks.MAX_BYTES + 1), headers={"Content-Length": "1"}),
        "empty": {"keys": []}, "duplicate": {"keys": [k, k]}, "encryption": {"keys": [k | {"use": "enc"}]},
        "algorithm": {"keys": [k | {"alg": "RS512"}]}, "sign": {"keys": [k | {"key_ops": ["sign"]}]},
        "weak": {"keys": [k | {"n": "AQAB"}]},
    }[case]
    value = token()
    for _ in range(2):
        r = await check(client, value)
        assert r.status_code == 503 and r.json() == {"detail": "Authentication unavailable"}
        assert MARKER not in caplog.text and value not in caplog.text
    assert endpoint.calls == 1


@pytest.mark.anyio
async def test_principal_and_reusable_policy(remote, token):
    _, _, app = remote
    verifier = app.state.verifier
    principal = await verifier.verify(token(scope="openid service:read"))
    assert principal.client_id == CLIENT and principal.audience == AUD
    assert verifier.policy.require(principal, "service:read") is principal
    assert principal.scopes == frozenset({"openid", "service:read"})
    assert MARKER not in repr(principal)
    with pytest.raises(FrozenInstanceError):
        principal.subject = "changed"
    with pytest.raises(InvalidToken):
        verifier.policy.require(None)
    with pytest.raises(AccessDenied):
        verifier.policy.require(replace(principal, client_id="other"))
    with pytest.raises(AccessDenied):
        verifier.policy.require(principal, "service:read", "workflow:start")
