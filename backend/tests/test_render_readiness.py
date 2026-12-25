"""Render pre-deployment readiness tests: least-privilege MCP DB, failure modes, and PORT/0.0.0.0 startup."""

import json
import time
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import httpx2
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg_pool import PoolTimeout
from pydantic import ValidationError

from neuroroute.__main__ import main as cli_main
from neuroroute.core.config import Settings
from neuroroute.core.logging import JsonFormatter
from neuroroute.database import pool as database
from neuroroute.database.pool import McpDatabase, load_mcp_database, mcp_database_pool
from neuroroute.main import create_app

ISSUER = "https://issuer.example/"
PORTAL_AUD = "https://nr.example/api"
MCP_RESOURCE = "https://nr.example/mcp"
ORIGIN = "https://nr.example"
CLIENT = "claude-client-id"
SECRET_DSN = "postgresql://nr_web:super-secret-db-pass@db.example:5432/postgres"

REMOTE_MCP_SETTINGS = dict(
    auth_mode="remote",
    auth_issuer_url=ISSUER,
    auth_jwks_url=ISSUER + ".well-known/jwks.json",
    auth_audience=PORTAL_AUD,
    auth_allowed_client_ids=(CLIENT,),
    remote_uploads_enabled=False,
    remote_mcp_enabled=True,
    remote_mcp_resource_uri=MCP_RESOURCE,
    remote_mcp_allowed_hosts=("nr.example",),
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("Render readiness test attempted unexpected network access")

    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr("httpx2.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", forbidden)


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def sign_token(key, *, sub="auth0|owner-1", client_id=CLIENT, scope="service:read workflow:read"):
    now = int(time.time())
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": MCP_RESOURCE,
            "client_id": client_id,
            "sub": sub,
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid4()),
            "scope": scope,
        },
        key,
        algorithm="RS256",
        headers={"kid": "k1", "typ": "at+jwt"},
    )


def jwks_mock(key):
    jwk = dict(
        json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())),
        kid="k1",
        alg="RS256",
        use="sig",
    )

    async def handler(request):
        return httpx.Response(200, json={"keys": [jwk]})

    return handler


def test_mcp_database_requires_only_postgres_settings_and_explicit_ca(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.delenv("CHECKPOINT_DATABASE_URL", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    monkeypatch.delenv("DATABASE_SSL_MODE", raising=False)
    assert load_mcp_database() is None

    monkeypatch.setenv("DATABASE_URL", SECRET_DSN)
    with pytest.raises(RuntimeError, match="^mcp_database_invalid_config$"):
        load_mcp_database()
    cert = tmp_path / "root.crt"
    monkeypatch.setenv("PGSSLROOTCERT", str(cert))
    cfg = load_mcp_database()
    assert isinstance(cfg, McpDatabase)
    assert cfg.database_ssl_mode == "verify-full"
    assert cfg.ssl_root_cert == cert
    assert cfg.database_pool_max_size == 2

    with monkeypatch.context() as env:
        env.setenv("DATABASE_SSL_MODE", "require")
        with pytest.raises(RuntimeError, match="^mcp_database_invalid_config$"):
            load_mcp_database()

    # Libpq options are passed separately from the DSN.
    monkeypatch.setenv("DATABASE_URL", f"{SECRET_DSN}?sslmode=disable")
    with pytest.raises(RuntimeError, match="^mcp_database_invalid_config$"):
        load_mcp_database()
    monkeypatch.setenv("DATABASE_URL", "http://bad.example/db")
    with pytest.raises(RuntimeError, match="^mcp_database_invalid_config$"):
        load_mcp_database()


@pytest.mark.anyio
@pytest.mark.parametrize(("configuration", "failure"), [
    ("valid", None),
    ("wrong-ca", "mcp_database_ca_failed"),
    ("no-tls", "mcp_database_tls_failed"),
    ("set-rejected", "mcp_database_read_only_failed"),
    ("set-ignored", "mcp_database_read_only_failed"),
    ("effective-read-write", "mcp_database_read_only_failed"),
    ("unsafe-role", "mcp_database_role_failed"),
    ("missing-rls", "mcp_database_rls_failed"),
    ("timeout", "mcp_database_pool_not_ready"),
])
async def test_read_only_pool_checks_connection_and_closes(
    monkeypatch, tmp_path, caplog, configuration, failure,
):
    monkeypatch.chdir(tmp_path)
    cert = tmp_path / "root.crt"
    ca_fixture = b"synthetic CA fixture"
    cert.write_bytes(b"unexpected CA" if configuration == "wrong-ca" else ca_fixture)
    fingerprint = sha256(ca_fixture).hexdigest()
    monkeypatch.setattr(database, "verify_ca_certificate", partial(
        database.verify_ca_certificate, expected_sha256=fingerprint
    ))
    monkeypatch.setattr(database, "verify_client_tls", partial(
        database.verify_client_tls, expected_sha256=fingerprint
    ))
    monkeypatch.setenv("DATABASE_URL", SECRET_DSN)
    monkeypatch.setenv("PGSSLROOTCERT", str(cert))
    monkeypatch.delenv("DATABASE_SSL_MODE", raising=False)
    captured = {}
    opened = []

    class FakeConnection:
        def __init__(self, kwargs):
            self.session_default = "off"
            self.closed = False
            self.queries = []
            self.pgconn = SimpleNamespace(ssl_in_use=configuration != "no-tls")
            self.info = SimpleNamespace(get_parameters=lambda: kwargs)

        async def execute(self, query, params=()):
            self.queries.append(query)
            if query == "SET SESSION default_transaction_read_only = on":
                if configuration == "set-rejected":
                    raise psycopg.OperationalError(SECRET_DSN)
                if configuration != "set-ignored":
                    self.session_default = "on"
                return
            if "current_setting('default_transaction_read_only')" in query:
                row = {
                    "session_default": self.session_default,
                    "effective_mode": "off" if configuration == "effective-read-write" else self.session_default,
                }
            elif "pg_roles" in query:
                row = {"name": "nr_web", "unsafe": configuration == "unsafe-role"}
            elif "relforcerowsecurity" in query:
                row = {"n": 11, "safe": configuration != "missing-rls"}
            else:
                raise AssertionError("Unexpected connection validation query")

            async def fetchone():
                return row

            return SimpleNamespace(fetchone=fetchone)

        async def close(self):
            self.closed = True

    class FakeAsyncPool:
        check_connection = staticmethod(lambda conn: None)

        def __init__(self, dsn, **kwargs):
            captured["dsn"] = dsn
            captured["kwargs"] = kwargs
            captured["closed"] = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            captured["closed"] = True
            return False

        async def wait(self, timeout=None):
            captured["waited"] = timeout
            if configuration == "timeout":
                raise PoolTimeout(SECRET_DSN)
            for _ in range(2):
                connection = FakeConnection(captured["kwargs"]["kwargs"])
                opened.append(connection)
                await captured["kwargs"]["configure"](connection)

    monkeypatch.setattr("neuroroute.database.pool.AsyncConnectionPool", FakeAsyncPool)
    cfg = load_mcp_database()
    if failure:
        with pytest.raises(RuntimeError, match=f"^{failure}$") as error:
            async with mcp_database_pool(cfg):
                pytest.fail("A failed connection reached the pool")
        assert error.value.__suppress_context__
        assert all(conn.closed for conn in opened)
        if configuration == "no-tls":
            assert not opened[0].queries
        if configuration == "wrong-ca":
            assert not captured
        else:
            assert captured["closed"]
        event, = caplog.records
        result = JsonFormatter().format(event)
        assert json.loads(result)["event"] == failure
        assert SECRET_DSN not in str(error.value) and SECRET_DSN not in result
        return
    async with mcp_database_pool(cfg) as conn_pool:
        assert conn_pool is not None
        assert captured["closed"] is False
        assert len(opened) == 2
        for conn in opened:
            assert conn.queries[0] == "SET SESSION default_transaction_read_only = on"
            assert "current_setting('transaction_read_only')" in conn.queries[1]
            assert conn.session_default == "on"
    assert captured["closed"] is True
    assert captured["kwargs"]["max_size"] == 2
    assert captured["kwargs"]["kwargs"]["sslmode"] == "verify-full"
    assert captured["kwargs"]["kwargs"]["sslrootcert"] == str(cert.resolve())
    assert captured["kwargs"]["kwargs"]["autocommit"] is True
    assert "default_transaction_read_only" not in captured["kwargs"]["kwargs"]["options"]
    assert "search_path=pg_catalog,pg_temp" in captured["kwargs"]["kwargs"]["options"]


@pytest.mark.anyio
async def test_workflow_status_with_uploads_disabled_lifecycle_and_negative_cases(
    monkeypatch, signing_key
):
    wf_owner = UUID("11111111-1111-4111-8111-111111111111")
    wf_other = UUID("22222222-2222-4222-8222-222222222222")
    lifecycle = {"opened": 0, "closed": 0}
    queries = []

    class FakeResult:
        def __init__(self, row):
            self._row = row

        async def fetchone(self):
            return self._row

    class FakeDb:
        def __init__(self):
            self.tenant = None
            self.read_only = False

        async def execute(self, query, params=()):
            queries.append((query, params))
            if query == "SET TRANSACTION READ ONLY":
                self.read_only = True
                return FakeResult(None)
            assert self.read_only
            if "nr.resolve" in query:
                issuer, subject, client_id = params
                if (issuer, subject, client_id) == (ISSUER, "auth0|owner-1", CLIENT):
                    return FakeResult({"tenant_id": "t-1", "owner_id": "u-1"})
                if (issuer, subject, client_id) == (ISSUER, "auth0|owner-2", CLIENT):
                    return FakeResult({"tenant_id": "t-2", "owner_id": "u-2"})
                return FakeResult(None)
            if "set_config" in query:
                self.tenant = params[3]
                return FakeResult(None)
            if "from nr.workflows" in query:
                assert "(tenant_id, owner_id) in (select * from nr.context())" in query
                wid = params[0]
                if self.tenant == "t-1" and wid == wf_owner:
                    return FakeResult(
                        {
                            "id": wf_owner,
                            "status": "COMPLETED",
                            "stage": "finished",
                            "decision": None,
                            "execution": {
                                "trace": {"total_attempts": 1, "total_latency_ms": 21},
                                "result": {
                                    "invoice": {"fields": {"invoice_number": {"value": "HIDE-ME"}}},
                                    "validation": {"overall_status": "VERIFIED", "checks": []},
                                },
                            },
                        }
                    )
                if self.tenant == "t-2" and wid == wf_other:
                    return FakeResult(
                        {
                            "id": wf_other,
                            "status": "COMPLETED",
                            "stage": "finished",
                            "decision": None,
                            "execution": {"trace": {}, "result": {}},
                        }
                    )
                return FakeResult(None)
            raise AssertionError(f"Unexpected SQL: {query}")

        def transaction(self):
            class Tx:
                async def __aenter__(self_inner):
                    return None

                async def __aexit__(self_inner, *exc):
                    return False

            return Tx()

    class FakePool:
        def connection(self):
            class Conn:
                async def __aenter__(self_inner):
                    return FakeDb()

                async def __aexit__(self_inner, *exc):
                    return False

            return Conn()

    @asynccontextmanager
    async def fake_mcp_pool(cfg=None):
        lifecycle["opened"] += 1
        try:
            yield FakePool()
        finally:
            lifecycle["closed"] += 1

    monkeypatch.setattr("neuroroute.database.pool.load_mcp_database", lambda: object())
    monkeypatch.setattr("neuroroute.database.pool.mcp_database_pool", fake_mcp_pool)

    def disabled(*args, **kwargs):
        pytest.fail("Restricted MCP server initialized uploads or a provider")

    monkeypatch.setattr("neuroroute.database.storage.resources", disabled)
    monkeypatch.setattr("neuroroute.main.ExecutionService", disabled)
    monkeypatch.setattr(
        "neuroroute.main.AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(jwks_mock(signing_key)), **kwargs),
    )

    app = create_app(Settings(_env_file=None, **REMOTE_MCP_SETTINGS))
    async with app.router.lifespan_context(app):
        assert lifecycle == {"opened": 1, "closed": 0}
        assert not hasattr(app.state, "services")
        assert app.state.mcp_db is not None

        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app), base_url=ORIGIN
        ) as http:
            assert (await http.get("/health")).json() == {"status": "ok"}
            assert (await http.get("/api/v1/health")).status_code == 401
            metadata = await http.get("/.well-known/oauth-protected-resource/mcp")
            assert metadata.status_code == 200
            assert metadata.json()["resource"] == MCP_RESOURCE
            unauthenticated = await http.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert unauthenticated.status_code == 401
            assert not queries
            # Upload & human-only routes remain completely unexposed (404).
            for path in (
                "/dashboard",
                "/api/v1/inference",
                "/api/v1/providers",
                "/api/v1/documents/parse",
                "/api/v1/uploads",
                f"/api/v1/documents/{wf_owner}",
                f"/api/v1/workflows/{wf_owner}/resume",
                "/api/v1/workflows/invoices/start",
                "/docs",
                "/openapi.json",
            ):
                assert (await http.get(path)).status_code == 404
                assert (await http.post(path)).status_code == 404

            # 1. Authorized owner succeeds with uploads disabled.
            http.headers["Authorization"] = f"Bearer {sign_token(signing_key, sub='auth0|owner-1')}"
            async with (
                streamable_http_client(MCP_RESOURCE, http_client=http) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                ok = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(wf_owner)}
                )
                assert not ok.is_error
                assert ok.structured_content["workflow_status"] == "COMPLETED"
                assert ok.structured_content["validation_status"] == "VERIFIED"
                assert "HIDE-ME" not in str(ok)

                # 2. Cross-tenant access denied cleanly.
                denied_cross = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(wf_other)}
                )
                assert denied_cross.is_error and "NOT_FOUND_OR_DENIED" in str(denied_cross)

            # 3. Missing identity (nr.resolve returns None) denied fail-closed.
            http.headers["Authorization"] = f"Bearer {sign_token(signing_key, sub='auth0|missing')}"
            async with (
                streamable_http_client(MCP_RESOURCE, http_client=http) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                denied_missing = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(wf_owner)}
                )
                assert denied_missing.is_error and "NOT_FOUND_OR_DENIED" in str(denied_missing)

            # 4. Unavailable / timed-out database fails closed without leaking DSN or stack trace.
            class BrokenPool:
                def connection(self):
                    class BrokenConn:
                        async def __aenter__(self_inner):
                            raise psycopg.OperationalError(SECRET_DSN)

                        async def __aexit__(self_inner, *exc):
                            return False

                    return BrokenConn()

            app.state.mcp_db = BrokenPool()
            http.headers["Authorization"] = f"Bearer {sign_token(signing_key, sub='auth0|owner-1')}"
            async with (
                streamable_http_client(MCP_RESOURCE, http_client=http) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                down_res = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(wf_owner)}
                )
                assert down_res.is_error and "SERVICE_UNAVAILABLE" in str(down_res)
                assert SECRET_DSN not in str(down_res) and "super-secret-db-pass" not in str(down_res)

            class TimeoutPool:
                def connection(self):
                    class TimedOutConn:
                        async def __aenter__(self_inner):
                            raise PoolTimeout("pool exhausted")

                        async def __aexit__(self_inner, *exc):
                            return False

                    return TimedOutConn()

            app.state.mcp_db = TimeoutPool()
            async with (
                streamable_http_client(MCP_RESOURCE, http_client=http) as streams,
                ClientSession(*streams) as session,
            ):
                await session.initialize()
                timeout_res = await session.call_tool(
                    "neuroroute_get_workflow_status", {"workflow_id": str(wf_owner)}
                )
                assert timeout_res.is_error and "SERVICE_UNAVAILABLE" in str(timeout_res)

    # 5. Lifespan graceful shutdown closed the DB pool and cleaned up state.
    assert lifecycle == {"opened": 1, "closed": 1}
    assert not hasattr(app.state, "mcp_db")
    assert not hasattr(app.state, "mcp_verifier")
    assert not hasattr(app.state, "verifier")


def test_render_port_and_zero_bind_startup(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEUROROUTE_PORT", "8123")
    monkeypatch.setenv("PORT", "10000")
    monkeypatch.setenv("NEUROROUTE_HOST", "0.0.0.0")
    for k, v in REMOTE_MCP_SETTINGS.items():
        monkeypatch.setenv(
            "NEUROROUTE_" + k.upper(),
            json.dumps(v) if isinstance(v, tuple) else str(v).lower() if isinstance(v, bool) else str(v),
        )

    with patch("neuroroute.__main__.uvicorn.run") as run:
        cli_main()
    opts = run.call_args.kwargs
    assert opts["host"] == "0.0.0.0"
    assert opts["port"] == 10000
    assert opts["access_log"] is False
    assert opts["loop"] == "asyncio:SelectorEventLoop"

    # Binding 0.0.0.0 in unauthenticated local mode must fail closed.
    with pytest.raises(ValidationError, match="remote authentication"):
        Settings(_env_file=None, auth_mode="local", host="0.0.0.0")

    with monkeypatch.context() as env:
        env.setenv("PORT", "65536")
        with patch("neuroroute.__main__.uvicorn.run") as run:
            with pytest.raises(SystemExit, match="PORT must be"):
                cli_main()
        run.assert_not_called()

    monkeypatch.setenv("NEUROROUTE_AUTH_MODE", "local")
    monkeypatch.delenv("NEUROROUTE_HOST")
    monkeypatch.setenv("NEUROROUTE_REMOTE_MCP_ENABLED", "false")
    with patch("neuroroute.__main__.uvicorn.run") as run:
        cli_main()
    local = run.call_args.kwargs
    assert local["host"] == "127.0.0.1"
    assert local["port"] == 8123
    assert local["loop"] == "auto"
