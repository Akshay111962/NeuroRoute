"""Disposable PostgreSQL cluster. Never reads application DSNs."""

import asyncio
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from anyio import CapacityLimiter
from neuroroute import worker
from neuroroute.core.config import Settings
from neuroroute.database.checkpoints import setup
from neuroroute.database.pool import one, owned, pool
from neuroroute.database.storage import Storage
from neuroroute.main import create_app
from neuroroute.security.dependencies import get_current_principal
from neuroroute.security.policy import AccessDenied, AuthorizationPolicy
from neuroroute.workflows.durable import DurableWorkflows
from neuroroute.workflows.schemas import Decision, Start
from psycopg import sql
from pypdf import PdfWriter


def enable_tls(data):
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), False
        )
        .sign(key, hashes.SHA256())
    )
    (data / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (data / "server.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (data / "server.key").chmod(0o600)


@pytest.fixture(scope="module")
def cluster():
    binary = Path(os.environ["PG_BIN"])
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as env:
        root = Path(tmp)
        secret = secrets.token_hex(32)
        pw = root / "pw"
        pw.write_text(secret)
        data = root / "data"
        subprocess.run(
            [
                binary / "initdb",
                "-D",
                data,
                "-U",
                "postgres",
                "-A",
                "scram-sha-256",
                "--pwfile",
                pw,
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
        )
        pw.unlink()
        enable_tls(data)
        env.setenv("PGSSLROOTCERT", str(data / "server.crt"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        ctl = [binary / "pg_ctl", "-D", data, "-w"]
        with (data / "postgresql.conf").open("a") as conf:
            conf.write("\nunix_socket_directories=''\nssl=on\n")
        if subprocess.run(
            [*ctl, "-l", root / "log", "-o", f"-h 127.0.0.1 -p {port}", "start"]
        ).returncode:
            pytest.fail((root / "log").read_text())
        try:

            def dsn(role):
                return f"postgresql://{role}:{secret}@127.0.0.1:{port}/postgres"

            with psycopg.connect(dsn("postgres"), autocommit=True) as db:
                for path in sorted(Path("supabase/migrations").glob("*.sql")):
                    db.execute(path.read_text())
                for role in ("nr_web", "nr_worker", "nr_checkpoint"):
                    db.execute(
                        sql.SQL("alter role {} password {}").format(
                            sql.Identifier(role), sql.Literal(secret)
                        )
                    )
                yield db, dsn
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


def test_schema(cluster):
    db, dsn = cluster
    assert db.execute("""select count(*) from pg_class where relnamespace='nr'::regnamespace
        and relkind='r' and relrowsecurity and relforcerowsecurity
        and relowner not in ('nr_web'::regrole,'nr_worker'::regrole)""").fetchone() == (11,)
    with psycopg.connect(dsn("nr_web")) as web:
        assert web.execute(
            "select rolsuper,rolbypassrls from pg_roles where rolname=current_user"
        ).fetchone() == (False, False)
        assert web.execute("select * from nr.context()").fetchall() == []


def run(coro):
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(coro)


def provision(db, tenant=None):
    import time

    from neuroroute.security.policy import SecurityPrincipal

    user = uuid4()
    if tenant is None:
        tenant = uuid4()
        db.execute("insert into nr.tenants(id,name) values(%s,'demo')", (tenant,))
    db.execute("insert into nr.app_users(id) values(%s)", (user,))
    subject = f"auth0|{user}"
    db.execute(
        "insert into nr.user_identities values('https://issuer.test/',%s,%s)", (subject, user)
    )
    db.execute("insert into nr.memberships values(%s,%s,'member')", (tenant, user))
    db.execute("insert into nr.connected_clients values(%s,%s,'demo')", (tenant, user))
    now = int(time.time())
    return (
        SecurityPrincipal(
            "https://issuer.test/",
            subject,
            "demo",
            "api",
            frozenset(["document:upload", "document:read", "workflow:start", "workflow:resume"]),
            now,
            now + 600,
        ),
        tenant,
        user,
    )


def config(dsn, role="nr_web"):
    from neuroroute.database.pool import Persistence

    settings = Persistence(
        _env_file=None,
        database_url=dsn(role),
        checkpoint_database_url=dsn("nr_checkpoint"),
        supabase_url="https://storage.test",
        supabase_secret_key="synthetic",
        document_retention_days=1,
        database_pool_max_size=1,
    )
    return settings


import io
import json


class Objects(dict):
    fail = False
    public = False

    def respond(self, r):
        key = r.url.path.split("/")[-1]
        if "/bucket/" in r.url.path:
            return httpx.Response(
                200,
                json=dict(
                    id="invoice-quarantine",
                    public=self.public,
                    allowed_mime_types=["application/pdf"],
                    file_size_limit=10485760,
                ),
            )
        if r.method == "POST":
            assert r.headers["x-upsert"] == "false"
            if key in self:
                return httpx.Response(409)
            self[key] = r.content
            return httpx.Response(503 if self.fail else 200)
        if r.method == "DELETE":
            self.pop(json.loads(r.content)["prefixes"][0], None)
            return httpx.Response(200)
        return httpx.Response(200, content=self[key])


@asynccontextmanager
async def environment(cluster):
    db, dsn = cluster
    db.execute("truncate nr.app_users,nr.tenants cascade")
    await setup(dsn("postgres"))
    a, t, u = provision(db)
    b = provision(db, t)[0]
    c = provision(db)[0]
    objects = Objects()
    cfg = config(dsn)
    wc = config(dsn, "nr_worker").model_copy(update={"database_pool_max_size": 2})
    settings = Settings(
        _env_file=None,
        auth_mode="remote",
        auth_issuer_url=a.issuer,
        auth_jwks_url=a.issuer + "keys",
        auth_allowed_client_ids=("demo", "alternate", "unlinked"),
        auth_audience="api",
        remote_uploads_enabled=True,
        ocr_mode="disabled",
    )
    app = create_app(settings)
    policy = AuthorizationPolicy(settings)
    app.state.verifier = SimpleNamespace(policy=policy)
    app.state.pdf_slots = CapacityLimiter(2)
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    async with (
        pool(cfg, "nr_web") as web,
        pool(wc, "nr_worker") as workers,
        pool(cfg, "nr_checkpoint") as cp,
        httpx.AsyncClient(
            transport=httpx.MockTransport(objects.respond), base_url="https://storage.test/"
        ) as sc,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://test/api/v1/"
        ) as client,
    ):
        storage = Storage(sc, cfg)
        services = app.state.services = (cfg, web, storage, cp)
        x = SimpleNamespace(**locals(), principal=a, worker=(wc, workers, storage, cp))

        async def identity():
            return x.principal

        app.dependency_overrides[get_current_principal] = identity
        yield x


async def reserve(x, **body):
    r = await x.client.post("uploads", json=body)
    assert r.status_code == 201
    return r.json()


async def submit(x, i, data=None, mime="application/pdf", field="file"):
    return await x.client.post(
        f"uploads/{i['upload_id']}/content",
        headers={"X-NeuroRoute-Upload-Token": i["upload_token"]},
        files={field: ("demo.pdf", x.buf.getvalue() if data is None else data, mime)},
    )


def counts(x):
    return x.db.execute(
        "select (select count(*) from nr.documents),(select count(*) from nr.jobs)"
    ).fetchone()


async def queued(x, data=None):
    r = await submit(x, await reserve(x), data)
    assert r.status_code == 202
    return UUID(r.json()["document_id"])


def test_result_commit_before_checkpoint_and_disconnect(cluster, monkeypatch):
    calls = []

    async def infer(doc, *args):
        calls.append(True)
        task = uuid4()
        validation = dict(
            document_id=doc.document_id,
            task_id=task,
            outcome="VERIFIED",
            requires_human_review=False,
            elapsed_ms=1,
            checks=[],
        )
        return dict(
            result={"validation": validation},
            trace=dict(
                task_id=task,
                validation_status="VERIFIED",
                requires_human_review=False,
                final_status="ACCEPTED",
            ),
        )

    monkeypatch.setattr("neuroroute.workflows.durable.process", infer)

    async def interrupt(*args):
        raise asyncio.CancelledError

    async def exercise():
        async with environment(cluster) as x:
            doc = await queued(x)
            await worker.process(x.worker, x.settings, await worker.claim(x.workers, x.wc))
            svc = DurableWorkflows(x.services, x.policy)
            monkeypatch.setattr(svc, "restore", interrupt)
            args = (x.a, Start(document_id=doc), None, None, None)
            with pytest.raises(asyncio.CancelledError):
                await svc.start(*args)
            x.db.execute(
                "select pg_terminate_backend(pid) from pg_stat_activity where usename='nr_web'"
            )
            fresh = DurableWorkflows(x.services, x.policy)
            flow = await fresh.start(*args)
            assert flow["status"] == "RUNNING"
            assert (await fresh.restore(x.a, flow["id"]))["status"] == "COMPLETED"
            assert calls == [True]

    run(exercise())


def test_fencing(cluster):
    async def exercise():
        async with environment(cluster) as x:
            doc = await queued(x)
            jobs = await asyncio.gather(*(worker.claim(x.workers, x.wc) for _ in range(2)))
            assert jobs.count(None) == 1
            first = next(j for j in jobs if j)
            x.db.execute("update nr.jobs set lease_until=now()")
            second = await worker.claim(x.workers, x.wc)
            assert not await worker.process(x.worker, x.settings, dict(second, version=uuid4()))
            assert not await worker.advance(x.workers, x.wc, first, "INVALID_PDF")
            assert not await worker.advance(
                x.workers, x.wc.model_copy(update={"worker_id": "wrong"}), second, "INVALID_PDF"
            )
            assert x.db.execute("select status from nr.documents").fetchone() == ("QUEUED",)
            assert await worker.process(x.worker, x.settings, second)
            r = await x.client.get(f"documents/{doc}")
            assert r.json()["status"] == "READY" and r.json()["page_count"] == 1
            assert set(r.json()) == {
                "document_id",
                "status",
                "page_count",
                "created_at",
                "error_code",
            }

    run(exercise())


def test_existing_object(cluster):
    async def exercise():
        async with environment(cluster) as x:
            i = await reserve(x)
            key = (
                str(x.db.execute("select object_key from nr.upload_intents").fetchone()[0]) + ".pdf"
            )
            x.objects[key] = b"existing"
            assert (await submit(x, i)).status_code == 503
            x.db.execute("update nr.upload_intents set consumed_at=now()-interval '1 hour'")
            assert await worker.cleanup(x.worker)
            assert x.objects == {key: b"existing"} and counts(x) == (0, 0)

    run(exercise())


def test_lifecycle_and_ambiguous_membership(cluster, monkeypatch):
    from neuroroute.database import storage

    async def exercise():
        async with environment(cluster) as x:
            other = x.db.execute("select id from nr.tenants where id<>%s", (x.t,)).fetchone()[0]
            x.db.execute("insert into nr.memberships values(%s,%s,'member')", (other, x.u))
            x.db.execute("insert into nr.connected_clients values(%s,%s,'demo')", (other, x.u))
            assert (await x.client.post("uploads", json={})).status_code == 403
            assert not x.objects and x.db.execute(
                "select count(*) from nr.upload_intents"
            ).fetchone() == (0,)
            app = create_app(x.settings)
            monkeypatch.setattr(storage, "Persistence", lambda: x.cfg)
            factory = httpx.AsyncClient
            monkeypatch.setattr(
                storage.httpx,
                "AsyncClient",
                lambda **kwargs: factory(
                    transport=httpx.MockTransport(x.objects.respond), **kwargs
                ),
            )
            async with app.router.lifespan_context(app):
                db = app.state.services[1]
                async with db.connection() as conn:
                    assert conn.pgconn.ssl_in_use
            assert db.closed and not hasattr(app.state, "services")
            x.objects.public = True
            with pytest.raises(storage.IntegrityError):
                async with app.router.lifespan_context(app):
                    pytest.fail("public bucket accepted")
            assert not hasattr(app.state, "services") and not x.objects

    run(exercise())


def test_strict_serializer():
    from neuroroute.database.checkpoints import saver

    async def serializer():
        return saver(None).serde

    serde = asyncio.run(serializer())
    assert not serde.pickle_fallback and not serde._allowed_msgpack_modules
    with pytest.raises(NotImplementedError):
        serde.loads_typed(("pickle", b""))


async def restore_child():
    import time

    from neuroroute.security.policy import SecurityPrincipal

    web_url, cp_url, subject, key = json.load(sys.stdin)
    cfg = config({"nr_web": web_url, "nr_checkpoint": cp_url}.__getitem__)
    now = int(time.time())
    who = SecurityPrincipal(
        "https://issuer.test/", subject, "demo", "api", frozenset(["workflow:start"]), now, now + 60
    )
    policy = AuthorizationPolicy(
        Settings(
            _env_file=None,
            auth_mode="remote",
            auth_issuer_url=who.issuer,
            auth_jwks_url=who.issuer + "keys",
            auth_allowed_client_ids=("demo",),
            auth_audience="api",
        )
    )
    async with pool(cfg, "nr_web") as web, pool(cfg, "nr_checkpoint") as cp:
        print(
            (await DurableWorkflows((None, web, None, cp), policy).restore(who, UUID(key)))[
                "status"
            ]
        )


@pytest.mark.parametrize(
    "failure", ["expired", "invalid", "mime", "missing", "size", "storage", "database", "public"]
)
def test_rejected_upload(cluster, failure):
    async def exercise():
        async with environment(cluster) as x:
            i = await reserve(x)
            if failure == "expired":
                x.db.execute("update nr.upload_intents set expires_at=now()")
            if failure == "database":
                x.db.execute("alter table nr.jobs add constraint deny_test check(false)")
            x.objects.fail = failure == "storage"
            x.objects.public = failure == "public"
            options = {
                "invalid": {"data": b"bad"},
                "mime": {"mime": "image/png"},
                "missing": {"field": "other"},
                "size": {"data": b"%PDF-" + b"x" * 10485760},
            }
            try:
                r = await submit(x, i, **options.get(failure, {}))
                assert (
                    r.status_code
                    == dict(
                        expired=404,
                        invalid=422,
                        mime=422,
                        missing=400,
                        size=413,
                        storage=503,
                        database=503,
                        public=503,
                    )[failure]
                )
                assert counts(x) == (0, 0)
                assert bool(x.objects) == (failure in ("database", "storage"))
                assert (await submit(x, i)).status_code == 404
                x.db.execute(
                    "update nr.upload_intents set consumed_at=consumed_at-interval '1 hour'"
                )
                assert await worker.cleanup(x.worker)
                assert not x.objects and counts(x) == (0, 0)
            finally:
                if failure == "database":
                    x.db.execute("alter table nr.jobs drop constraint deny_test")

    run(exercise())


@pytest.mark.parametrize("failure", ["INTEGRITY", "INVALID_PDF", "EXHAUSTED"])
def test_job_failure(cluster, failure):
    async def exercise():
        async with environment(cluster) as x:
            doc = await queued(x, b"%PDF-broken" if failure == "INVALID_PDF" else None)
            if failure == "INTEGRITY":
                x.objects[next(iter(x.objects))] = b"bad"
            job = await worker.claim(x.workers, x.wc)
            if failure == "EXHAUSTED":
                assert await worker.advance(x.workers, x.wc, job, "RETRY")
                assert await worker.claim(x.workers, x.wc) is None
                x.db.execute("update nr.jobs set attempts=max_attempts,available_at=now()")
                job = await worker.claim(x.workers, x.wc)
            assert await worker.process(x.worker, x.settings, job)
            assert (await x.client.get(f"documents/{doc}")).json()["error_code"] == failure
            assert x.db.execute("select parsed from nr.documents").fetchone() == (None,)
            assert not await worker.claim(x.workers, x.wc)

    run(exercise())


def test_owner_and_replay(cluster):
    async def exercise():
        async with environment(cluster) as x:
            x.db.execute("insert into nr.connected_clients values(%s,%s,'alternate')", (x.t, x.u))
            key = str(uuid4())
            i = await reserve(x, idempotency_key=key)
            assert (
                await x.client.post("uploads", json={"idempotency_key": key})
            ).status_code == 409
            assert (await x.client.post("uploads", json={"tenant_id": str(x.t)})).status_code == 422
            assert x.db.execute("select count(*) from nr.upload_intents").fetchone() == (1,)
            for who, code in [
                (x.b, 404),
                (x.c, 404),
                (replace(x.a, client_id="alternate"), 404),
                (replace(x.a, client_id="unlinked"), 403),
                (replace(x.a, scopes=frozenset()), 403),
            ]:
                x.principal = who
                assert (await submit(x, i)).status_code == code
                assert not x.objects and counts(x) == (0, 0)
            x.principal = x.a
            replies = await asyncio.gather(submit(x, i), submit(x, i))
            assert sorted(r.status_code for r in replies) == [202, 404]
            path = (
                "documents/"
                + next(r for r in replies if r.status_code == 202).json()["document_id"]
            )
            assert len(x.objects) == 1 and counts(x) == (1, 1)
            for who in (x.b, x.c):
                x.principal = who
                assert (await x.client.get(path)).status_code == 404
                async with owned(x.web, who) as conn:
                    assert not await one(conn, "select * from nr.jobs")
                    for query in (
                        "update nr.documents set status='bad'",
                        "delete from nr.documents",
                        "delete from nr.audit_events",
                        "update nr.audit_events set action='bad'",
                    ):
                        with pytest.raises(psycopg.errors.InsufficientPrivilege):
                            async with conn.transaction():
                                await conn.execute(query)
            x.principal = x.a
            assert (await x.client.get(path)).json()["status"] == "QUEUED"
            assert x.db.execute("select action from nr.audit_events").fetchall() == [("uploaded",)]
            async with x.web.connection() as conn:
                assert not await one(conn, "select * from nr.documents")
            x.db.execute("update nr.memberships set active=false where user_id=%s", (x.u,))
            assert (await x.client.get(path)).status_code == 403
            assert await worker.claim(x.workers, x.wc) is None
            assert counts(x) == (1, 1)

    run(exercise())


def test_nr028_remote_mcp_workflow_ownership(cluster, monkeypatch):
    """Exercise authenticated MCP and the runtime pool against disposable PostgreSQL."""
    import time
    from functools import partial
    from hashlib import sha256

    import httpx2
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from psycopg.types.json import Jsonb

    from neuroroute.database import pool as database

    db, dsn = cluster
    a, tenant_a, owner_a = provision(db)
    b, _, owner_b = provision(db, tenant_a)
    c, tenant_c, owner_c = provision(db)
    db.execute("insert into nr.memberships values(%s,%s,'member')", (tenant_c, owner_a))
    db.execute(
        "insert into nr.connected_clients values(%s,%s,'secondary')", (tenant_c, owner_a)
    )
    db.execute(
        "insert into nr.connected_clients values(%s,%s,'ambiguous'),(%s,%s,'ambiguous')",
        (tenant_a, owner_a, tenant_c, owner_a),
    )

    private_value = "synthetic-invoice-value-nr028"

    def workflow(principal, tenant, owner):
        upload, document, version, wid = (uuid4() for _ in range(4))
        execution = Jsonb({"result": {
            "invoice": {"fields": {"invoice_number": {"value": private_value}}},
            "validation": {"overall_status": "VERIFIED"},
        }})
        db.execute(
            """insert into nr.upload_intents
            (id,tenant_id,owner_id,issuer,subject,client_id,token_hash,expires_at,state,object_key)
            values(%s,%s,%s,%s,%s,%s,%s,now(),'completed',%s)""",
            (
                upload, tenant, owner, principal.issuer,
                principal.subject, principal.client_id, bytes(32), version,
            ),
        )
        db.execute(
            """insert into nr.documents
            (id,tenant_id,owner_id,upload_id,version,digest,size,retain_until)
            values(%s,%s,%s,%s,%s,%s,1,now()+interval '1 day')""",
            (document, tenant, owner, upload, version, bytes(32)),
        )
        db.execute(
            """insert into nr.workflows
            (id,tenant_id,owner_id,document_id,version,status,stage,execution)
            values(%s,%s,%s,%s,%s,'COMPLETED','finished',%s)""",
            (wid, tenant, owner, document, version, execution),
        )
        return wid

    own = workflow(a, tenant_a, owner_a)
    same_tenant = workflow(b, tenant_a, owner_b)
    other_tenant = workflow(c, tenant_c, owner_c)
    other_tenant_same_owner = workflow(replace(a, client_id="secondary"), tenant_c, owner_a)
    unknown = uuid4()
    resource = "https://mcp.test/mcp"
    settings = Settings(
        _env_file=None,
        auth_mode="remote",
        auth_issuer_url=a.issuer,
        auth_jwks_url=a.issuer + "keys",
        auth_allowed_client_ids=("demo", "unlinked", "ambiguous"),
        auth_audience="https://mcp.test/api",
        remote_mcp_enabled=True,
        remote_mcp_resource_uri=resource,
        remote_mcp_allowed_hosts=("mcp.test",),
        remote_uploads_enabled=False,
    )
    ca = Path(os.environ["PGSSLROOTCERT"])
    cfg = database.McpDatabase(
        _env_file=None, database_url=dsn("nr_web"), PGSSLROOTCERT=ca,
        database_pool_min_size=1, database_pool_max_size=1, database_ssl_mode="verify-full",
    )
    # Substitute only the CA pin. Retain the real TLS, role and RLS checks.
    pin = sha256(ca.read_bytes()).hexdigest()
    monkeypatch.setattr(
        database, "verify_ca_certificate", partial(database.verify_ca_certificate, expected_sha256=pin),
    )
    monkeypatch.setattr(
        database, "verify_client_tls", partial(database.verify_client_tls, expected_sha256=pin),
    )
    monkeypatch.setattr(database, "load_mcp_database", lambda: cfg)

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = dict(
        json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), kid="nr028", use="sig", alg="RS256",
    )

    def jwks(request):
        assert str(request.url) == settings.auth_jwks_url
        return httpx.Response(200, json={"keys": [jwk]})

    monkeypatch.setattr(
        "neuroroute.main.AsyncClient",
        lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(jwks), **kwargs),
    )

    def token(signing_key=key, **overrides):
        now = int(time.time())
        claims = dict(
            iss=a.issuer, aud=resource, sub=a.subject, client_id=a.client_id,
            iat=now-120, exp=now+600, jti=str(uuid4()), scope="workflow:read",
        )
        return jwt.encode(
            claims | overrides, signing_key, algorithm="RS256", headers={"kid": "nr028", "typ": "at+jwt"},
        )

    @asynccontextmanager
    async def session(app, credential):
        async with (
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app), base_url="https://mcp.test",
                headers={"Authorization": f"Bearer {credential}"},
            ) as http,
            streamable_http_client(resource, http_client=http) as streams,
            ClientSession(*streams) as client,
        ):
            await client.initialize()
            yield client

    async def status(client, wid):
        return await client.call_tool("neuroroute_get_workflow_status", {"workflow_id": str(wid)})

    async def exercise():
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            assert not hasattr(app.state, "services")
            pool = app.state.mcp_db
            # Exercise RLS without the MCP query's additional owner/tenant filter.
            async with owned(pool, a, read_only=True) as conn:
                assert await one(conn, "show transaction_read_only") == {"transaction_read_only": "on"}
                rows = await conn.execute(
                    "select id from nr.workflows where id=any(%s)",
                    ([own, same_tenant, other_tenant, other_tenant_same_owner],),
                )
                assert await rows.fetchall() == [{"id": own}]

            async with session(app, token()) as client:
                ok = await status(client, own)
                assert not ok.is_error
                assert ok.structured_content["workflow_id"] == str(own)
                assert ok.structured_content["workflow_status"] == "COMPLETED"
                assert ok.structured_content["validation_status"] == "VERIFIED"
                assert "fields" not in ok.structured_content and private_value not in str(ok)
                nonexistent = await status(client, unknown)
                assert nonexistent.is_error and "NOT_FOUND_OR_DENIED" in str(nonexistent)
                for wid in (same_tenant, other_tenant, other_tenant_same_owner):
                    denied = await status(client, wid)
                    assert denied.is_error and denied.content == nonexistent.content
                    assert denied.structured_content == nonexistent.structured_content
                malformed = await status(client, "not-a-workflow-uuid")
                assert malformed.is_error and "not-a-workflow-uuid" not in str(malformed)

            for principal, wid in ((b, same_tenant), (c, other_tenant)):
                async with session(app, token(sub=principal.subject)) as client:
                    assert not (await status(client, wid)).is_error
                    assert (await status(client, own)).is_error
            for credential in (
                token(sub="auth0|unprovisioned"), token(client_id="unlinked"), token(client_id="ambiguous"),
            ):
                async with session(app, credential) as client:
                    denied = await status(client, own)
                    assert denied.is_error and denied.content == nonexistent.content
            async with session(app, token(scope="service:read")) as client:
                denied = await status(client, own)
                assert denied.is_error and "INSUFFICIENT_SCOPE" in str(denied)

            # Check authenticators before any tool dispatch using the same HTTP endpoint.
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app), base_url="https://mcp.test",
                headers={"Accept": "application/json, text/event-stream"},
            ) as http:
                for credential, expected in (
                    (None, 401),
                    (token(wrong_key), 401),
                    (token(iss="https://different-issuer.test/"), 401),
                    (token(aud=settings.auth_audience), 401),
                    (token(exp=int(time.time())-60), 401),
                    (token(client_id="unapproved"), 403),
                ):
                    headers = {} if credential is None else {"Authorization": f"Bearer {credential}"}
                    response = await http.post("/mcp", headers=headers, json={
                        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "neuroroute_get_workflow_status", "arguments": {"workflow_id": str(own)}},
                    })
                    assert response.status_code == expected
                    assert str(own) not in response.text and private_value not in response.text
                assert (await http.post("/api/v1/uploads")).status_code == 404
                assert (await http.post("/api/v1/inference")).status_code == 404

            # The one-connection pool has served several owners. No identity survives checkout.
            async with pool.connection() as conn:
                assert await one(conn, "show default_transaction_read_only") == {"default_transaction_read_only": "on"}
                assert await one(conn, "show transaction_read_only") == {"transaction_read_only": "on"}
                assert await one(conn, "select * from nr.context()") is None
                assert await one(conn, "select id from nr.workflows where id=%s", (own,)) is None
        assert not hasattr(app.state, "mcp_db")

    run(exercise())


@pytest.mark.parametrize("uncertain", [False, True])
def test_restart(cluster, monkeypatch, uncertain):
    calls = []

    async def infer(*args):
        calls.append(True)
        if uncertain:
            raise asyncio.CancelledError
        return dict(
            result=None,
            trace=dict(
                task_id=uuid4(), validation_status="UNKNOWN", final_status="REVIEW_REQUIRED"
            ),
        )

    monkeypatch.setattr("neuroroute.workflows.durable.process", infer)

    async def exercise():
        async with environment(cluster) as x:
            doc = await queued(x)
            await worker.process(x.worker, x.settings, await worker.claim(x.workers, x.wc))
            svc = DurableWorkflows(x.services, x.policy)
            args = (x.a, Start(document_id=doc), None, None, None)
            if uncertain:
                with pytest.raises(asyncio.CancelledError):
                    await svc.start(*args)
            else:
                assert (await svc.start(*args))["status"] == "WAITING_FOR_REVIEW"
            async with pool(x.cfg, "nr_web") as web, pool(x.cfg, "nr_checkpoint") as cp:
                fresh = DurableWorkflows((None, web, None, cp), x.policy)
                flow = await fresh.start(*args)
                key = flow["id"]
                child = subprocess.run(
                    [sys.executable, __file__],
                    text=True,
                    timeout=60,
                    capture_output=True,
                    input=json.dumps(
                        [x.dsn("nr_web"), x.dsn("nr_checkpoint"), x.a.subject, str(key)]
                    ),
                )
                assert child.returncode == 0, child.stderr
                assert child.stdout.strip() == flow["status"]
                for who in (x.b, x.c):
                    with pytest.raises(AccessDenied):
                        await fresh.restore(who, key, Decision(action="REJECT"))
                assert await fresh.restore(x.a, key) == flow
                if uncertain:
                    assert flow["status"] == "UNCERTAIN"
                else:
                    assert flow["status"] == "WAITING_FOR_REVIEW"
                    assert (await fresh.restore(x.a, key, Decision(action="REJECT")))[
                        "status"
                    ] == "REJECTED"
                assert calls == [True]
            x.db.execute("update nr.documents set retain_until=now()-interval '1 day'")
            assert (await x.client.get(f"documents/{doc}")).status_code == 404
            assert await worker.cleanup(x.worker)
            assert not await worker.cleanup(x.worker)
            assert counts(x) == (0, 0) and not x.objects
            assert x.db.execute(
                "select count(*) from nr_checkpoints.checkpoints where thread_id=%s", (str(key),)
            ).fetchone() == (0,)

    run(exercise())


if __name__ == "__main__":
    run(restore_child())
