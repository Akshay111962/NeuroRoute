"""Mocked unit tests for NR-024 independent client/backend TLS verification."""

from __future__ import annotations

import hashlib
import json
import os
import socket
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest

from neuroroute.database.password_input import PASSWORD_VARIABLE
from neuroroute.database.preflight import (
    FLAGS_SQL,
    SUPABASE_CA_SHA256,
    main,
    run_read_only_preflight,
    select_with_inventory,
)


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("NR-024 unit tests must never open real network sockets")

    monkeypatch.setattr(socket, "socket", fail)
    monkeypatch.setattr(socket, "getaddrinfo", fail)


class _FakeCursor:
    def __init__(self, *, one=None, many=None):
        self._one = one
        self._many = many if many is not None else []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return list(self._many)


class _FakeConnection:
    def __init__(
        self,
        *,
        ssl_in_use: bool = True,
        sslmode: str = "verify-full",
        sslrootcert: str = "",
        flags: dict | None = None,
        inventory: dict | None = None,
    ):
        self.pgconn = SimpleNamespace(ssl_in_use=ssl_in_use)
        self._params = {"sslmode": sslmode, "sslrootcert": sslrootcert}
        self.info = SimpleNamespace(get_parameters=lambda: dict(self._params))
        self.flags = flags or {
            "role": "postgres",
            "database": "postgres",
            "version": "17.12",
            "major": 17,
            "read_only": True,
            "tls": False,
            "database_create": True,
            "create_role": True,
            "owner_can_bypass_rls": True,
            "uuid_function": True,
        }
        self.inventory = inventory or {
            "server_version": "17.12",
            "current_role": "postgres",
            "tls": self.flags.get("tls", False),
            "search_path": '"$user", public',
            "statement_timeout": "0",
            "lock_timeout": "0",
            "migration_history_exists": False,
            "schemas": [],
            "roles": [],
            "tables": [],
            "functions": [],
            "policies": [],
        }
        self.commands: list[str] = []
        self.closed = False
        self.exited = False
        self.exit_exception: BaseException | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.exited = True
        self.exit_exception = exc_val
        self.close()
        return False

    def close(self):
        self.closed = True

    def execute(self, sql: str, params=()):
        normalized = " ".join(sql.split())
        self.commands.append(normalized)
        if normalized in ("begin read only", "rollback"):
            return _FakeCursor()
        if normalized == " ".join(FLAGS_SQL.split()):
            return _FakeCursor(one=dict(self.flags))
        if "existing_schemas" in normalized:
            return _FakeCursor(one={"existing_schemas": [], "existing_runtime_roles": []})
        if "pg_default_acl" in normalized:
            return _FakeCursor(many=[])
        if "pgrst.db_schemas" in normalized:
            return _FakeCursor(many=[])
        if "to_regclass('supabase_migrations.schema_migrations')" in normalized:
            return _FakeCursor(one={"present": False})
        if "nr024_inventory" in normalized:
            return _FakeCursor(one={"nr024_inventory": dict(self.inventory)})
        if "has_schema_privilege" in normalized:
            return _FakeCursor(many=[])
        raise AssertionError(f"Unexpected SQL in test: {normalized}")


def _write_pinned_ca(directory: Path, name: str = "supabase-ca.crt") -> tuple[Path, str]:
    ca_bytes = b"---BEGIN SYNTHETIC SUPABASE CA---\nNR024 TEST\n---END SYNTHETIC SUPABASE CA---\n"
    ca_path = directory / name
    ca_path.write_bytes(ca_bytes)
    return ca_path, hashlib.sha256(ca_bytes).hexdigest()


def _fake_resolve(*_args, **_kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", 5432))]


def test_session_pooler_passes_when_client_tls_active_and_backend_tls_false(tmp_path):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    conn = _FakeConnection(
        ssl_in_use=True,
        sslmode="verify-full",
        sslrootcert=str(ca_path),
        flags={
            "role": "postgres",
            "database": "postgres",
            "version": "17.12",
            "major": 17,
            "read_only": True,
            "tls": False,
            "database_create": True,
            "create_role": True,
            "owner_can_bypass_rls": True,
            "uuid_function": True,
        },
    )

    report = run_read_only_preflight(
        "synthetic-secret-token",
        ca_path=ca_path,
        direct=False,
        expected_ca_sha256=ca_sha,
        inventory_sql="select '{}'::jsonb as nr024_inventory",
        connect_fn=lambda **_kwargs: conn,
        resolve_fn=_fake_resolve,
    )

    assert report["status"] == "passed"
    assert report["blockers"] == []
    assert report["postgres"]["client_tls"] is True
    assert report["postgres"]["pooler_backend_tls"] is False
    assert report["postgres"]["sslmode"] == "verify-full"
    assert report["catalog_inventory"]["client_tls"] is True
    assert report["catalog_inventory"]["pooler_backend_tls"] is False
    assert conn.commands[0] == "begin read only"
    assert conn.commands[-1] == "rollback"
    assert conn.closed is True


def test_session_pooler_blocks_when_client_tls_false(tmp_path):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    conn = _FakeConnection(ssl_in_use=False, sslmode="verify-full", sslrootcert=str(ca_path))

    with pytest.raises(ValueError, match="Client TLS is not active"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: conn,
            resolve_fn=_fake_resolve,
        )

    assert conn.commands == ["begin read only", "rollback"]
    assert conn.exited is True
    assert conn.closed is True


@pytest.mark.parametrize("bad_sslmode", ["disable", "allow", "prefer", "require", "verify-ca", ""])
def test_blocks_on_incorrect_ssl_mode(tmp_path, bad_sslmode):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    conn = _FakeConnection(ssl_in_use=True, sslmode=bad_sslmode, sslrootcert=str(ca_path))

    with pytest.raises(ValueError, match="verify-full"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: conn,
            resolve_fn=_fake_resolve,
        )

    assert conn.commands == ["begin read only", "rollback"]
    assert conn.closed is True


def test_blocks_on_incorrect_ca_checksum_or_connection_ca_path(tmp_path):
    ca_path, ca_sha = _write_pinned_ca(tmp_path, "pinned.crt")
    other_ca, _ = _write_pinned_ca(tmp_path, "other.crt")
    other_ca.write_bytes(b"wrong-ca-contents")

    # 1. File digest fails existing SHA-256 verification.
    with pytest.raises(ValueError, match="CA checksum"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=other_ca,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: pytest.fail("Must fail before connect"),
            resolve_fn=_fake_resolve,
        )

    # 2. Live connection reports a different sslrootcert than the pinned CA.
    conn = _FakeConnection(ssl_in_use=True, sslmode="verify-full", sslrootcert=str(other_ca))
    with pytest.raises(ValueError, match="CA certificate"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: conn,
            resolve_fn=_fake_resolve,
        )

    assert conn.commands == ["begin read only", "rollback"]
    assert conn.closed is True


def test_direct_postgres_blocks_when_backend_tls_false_and_passes_when_true(tmp_path):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    conn_no_backend_tls = _FakeConnection(
        ssl_in_use=True,
        sslmode="verify-full",
        sslrootcert=str(ca_path),
    )

    with pytest.raises(ValueError, match="Direct PostgreSQL connection requires active backend TLS"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=ca_path,
            direct=True,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: conn_no_backend_tls,
            resolve_fn=_fake_resolve,
        )
    assert conn_no_backend_tls.commands[-1] == "rollback"
    assert conn_no_backend_tls.closed is True

    direct_flags = dict(conn_no_backend_tls.flags, tls=True)
    conn_both_tls = _FakeConnection(
        ssl_in_use=True,
        sslmode="verify-full",
        sslrootcert=str(ca_path),
        flags=direct_flags,
    )
    report = run_read_only_preflight(
        "synthetic-secret-token",
        ca_path=ca_path,
        direct=True,
        expected_ca_sha256=ca_sha,
        connect_fn=lambda **_kwargs: conn_both_tls,
        resolve_fn=_fake_resolve,
    )
    assert report["status"] == "passed"
    assert report["postgres"]["client_tls"] is True
    assert report["postgres"]["pooler_backend_tls"] is True
    assert conn_both_tls.closed is True


@pytest.mark.parametrize(
    "override",
    [
        {"database": "other_db"},
        {"role": "authenticator"},
        {"read_only": False},
    ],
)
def test_blocks_incorrect_database_role_or_non_readonly_and_rolls_back_and_closes(tmp_path, override):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    conn = _FakeConnection(ssl_in_use=True, sslmode="verify-full", sslrootcert=str(ca_path))
    conn.flags.update(override)
    report: dict = {"target": "anoqbluohuqqfstyaurs", "blockers": []}

    with pytest.raises(ValueError, match="Unexpected PostgreSQL identity, TLS, or transaction mode"):
        run_read_only_preflight(
            "synthetic-secret-token",
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=lambda **_kwargs: conn,
            resolve_fn=_fake_resolve,
            report=report,
        )

    assert report["postgres"]["client_tls"] is True
    assert report["postgres"]["pooler_backend_tls"] is False
    assert conn.commands[0] == "begin read only"
    assert conn.commands[-1] == "rollback"
    assert conn.exited is True
    assert isinstance(conn.exit_exception, ValueError)
    assert conn.closed is True


def test_select_with_inventory_consistency_and_no_secret_leak_in_cli(tmp_path, monkeypatch, capsys):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    # Verify default constant remains untouched.
    assert len(SUPABASE_CA_SHA256) == 64

    conn = _FakeConnection(ssl_in_use=True, sslmode="verify-full", sslrootcert=str(ca_path))
    report: dict = {}
    verified = select_with_inventory(
        conn,
        conn.flags,
        ca_path=ca_path,
        direct=False,
        expected_ca_sha256=ca_sha,
        report=report,
    )
    assert verified["client_tls"] is True
    assert verified["pooler_backend_tls"] is False

    # Verify CLI redacts passwords on connection errors and leaves no env credential behind.
    real_ca = tmp_path / "wrong-real.crt"
    real_ca.write_bytes(b"not-the-official-ca")
    report_path = tmp_path / "preflight-report.json"
    secret = "synthetic-password-marker-987!"
    monkeypatch.setenv(PASSWORD_VARIABLE, secret)

    exit_code = main(["--ca-cert", str(real_ca), "--report", str(report_path)])
    assert exit_code == 1
    assert PASSWORD_VARIABLE not in os.environ
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert secret not in json.dumps(saved)
    assert saved["status"] == "blocked"


def test_psycopg_error_redacts_password_without_leaking(tmp_path):
    ca_path, ca_sha = _write_pinned_ca(tmp_path)
    secret = "synthetic-pw-should-never-appear"

    def fail_connect(**_kwargs):
        raise psycopg.OperationalError(
            f'postgresql://postgres:{secret}@aws-1-ap-northeast-1.pooler.supabase.com:5432/postgres\n'
            f'FATAL:  password authentication failed for user "postgres" password {secret}'
        )

    report: dict = {"blockers": []}
    with pytest.raises(ValueError, match="PostgreSQL rejected password authentication"):
        run_read_only_preflight(
            secret,
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=fail_connect,
            resolve_fn=_fake_resolve,
            report=report,
        )

    serialized = json.dumps(report)
    assert secret not in serialized
    assert "<redacted>" in serialized

    def fail_connect_uri_only(**_kwargs):
        raise psycopg.OperationalError(
            f"connection failed: postgresql://postgres:{secret}@aws-1-ap-northeast-1.pooler.supabase.com:5432/postgres"
        )

    uri_report: dict = {"blockers": []}
    with pytest.raises(ValueError):
        run_read_only_preflight(
            secret,
            ca_path=ca_path,
            direct=False,
            expected_ca_sha256=ca_sha,
            connect_fn=fail_connect_uri_only,
            resolve_fn=_fake_resolve,
            report=uri_report,
        )

    uri_serialized = json.dumps(uri_report)
    assert secret not in uri_serialized
    assert "<redacted-connection>@" in uri_serialized
