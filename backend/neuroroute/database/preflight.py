"""Read-only NR-024 PostgreSQL preflight and independent TLS verification."""

from __future__ import annotations

import hashlib
import re
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from neuroroute.database.password_input import take_validated_password

SUPABASE_CA_SHA256 = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
APPROVED_PROJECT_REF = "anoqbluohuqqfstyaurs"
APPROVED_POOLER_HOST = "aws-1-ap-northeast-1.pooler.supabase.com"
APPROVED_DIRECT_HOST = f"db.{APPROVED_PROJECT_REF}.supabase.co"
APPROVED_PORT = 5432
EXPECTED_ROLE = "postgres"
EXPECTED_DATABASE = "postgres"
EXPECTED_MAJOR_VERSION = 17
EXPECTED_SCHEMAS = ("nr", "nr_checkpoints")
EXPECTED_RUNTIME_ROLES = ("nr_web", "nr_worker", "nr_checkpoint")

FLAGS_SQL = """
    select current_user as role, current_database() as database,
           current_setting('server_version') as version,
           current_setting('server_version_num')::int / 10000 as major,
           current_setting('transaction_read_only') = 'on' as read_only,
           (select ssl from pg_stat_ssl where pid=pg_backend_pid()) as tls,
           has_database_privilege(current_user,current_database(),'CREATE') as database_create,
           rolcreaterole or rolsuper as create_role,
           rolbypassrls or rolsuper as owner_can_bypass_rls,
           to_regprocedure('pg_catalog.gen_random_uuid()') is not null as uuid_function
    from pg_roles where rolname=current_user
"""

OBJECTS_SQL = """
    select array(select nspname::text from pg_namespace where nspname=any(%s) order by 1) as existing_schemas,
           array(select rolname::text from pg_roles where rolname=any(%s) order by 1) as existing_runtime_roles
"""

DEFAULT_GRANTS_SQL = """
    select d.defaclobjtype::text as object_type,
           case when a.grantee=0 then 'PUBLIC' else pg_get_userbyid(a.grantee) end as grantee,
           a.privilege_type, a.is_grantable
    from pg_default_acl d cross join lateral aclexplode(d.defaclacl) a
    where d.defaclrole=current_user::regrole and d.defaclnamespace=0
      and d.defaclobjtype in ('r','f','n') and a.grantee<>d.defaclrole
    order by 1,2,3
"""

DATA_API_OVERRIDES_SQL = """
    select coalesce(r.rolname::text, 'all roles') as role, c as configuration
    from pg_db_role_setting s
    left join pg_roles r on r.oid=s.setrole
    cross join lateral unnest(s.setconfig) c
    where c like 'pgrst.db_schemas=%%'
      and (s.setrole=0 or r.rolname='authenticator')
      and (s.setdatabase=0 or s.setdatabase=(select oid from pg_database where datname=current_database()))
"""

EFFECTIVE_SCHEMA_GRANTS_SQL = """
    select n.nspname::text as schema, r.rolname::text as role,
           has_schema_privilege(r.oid,n.oid,'USAGE') as usage,
           has_schema_privilege(r.oid,n.oid,'CREATE') as create
    from pg_namespace n cross join pg_roles r
    where n.nspname in ('nr','nr_checkpoints')
      and r.rolname in ('anon','authenticated','service_role','nr_web','nr_worker','nr_checkpoint')
    order by 1,2
"""


def verify_ca_certificate(ca_path: Path, expected_sha256: str = SUPABASE_CA_SHA256) -> Path:
    """Verify that the CA certificate exists and matches the pinned SHA-256 digest."""
    if not ca_path.is_file():
        raise ValueError("Supabase CA certificate file was not found")
    digest = hashlib.sha256(ca_path.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError("Supabase CA checksum does not match the official certificate")
    return ca_path.resolve()


def verify_client_tls(
    db: Any,
    ca_path: Path,
    expected_sha256: str = SUPABASE_CA_SHA256,
) -> dict[str, Any]:
    """Verify client-side TLS, verify-full SSL mode, and pinned CA configuration on a live Psycopg connection."""
    expected_ca = verify_ca_certificate(ca_path, expected_sha256)

    pgconn = getattr(db, "pgconn", None)
    ssl_in_use = getattr(pgconn, "ssl_in_use", None)
    if not isinstance(ssl_in_use, (bool, int)) or not bool(ssl_in_use):
        raise ValueError("Client TLS is not active on the PostgreSQL connection")

    info = getattr(db, "info", None)
    get_parameters = getattr(info, "get_parameters", None)
    params = get_parameters() if callable(get_parameters) else {}
    if not isinstance(params, dict) or params.get("sslmode") != "verify-full":
        raise ValueError("PostgreSQL connection SSL mode must be verify-full")

    configured_ca = params.get("sslrootcert")
    if not configured_ca:
        raise ValueError("PostgreSQL connection CA certificate is not configured")

    configured_path = Path(configured_ca)
    if not configured_path.is_file() or configured_path.resolve() != expected_ca:
        raise ValueError("PostgreSQL connection CA certificate does not match the verified Supabase CA")
    verify_ca_certificate(configured_path, expected_sha256)

    return {
        "client_tls": True,
        "sslmode": "verify-full",
        "ca_sha256": expected_sha256,
    }


def verify_postgres_flags(
    flags: dict[str, Any] | None,
    *,
    direct: bool,
    client_tls_info: dict[str, Any],
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate PostgreSQL identity, transaction read-only mode, backend TLS policy, and privileges."""
    if not flags:
        raise ValueError("Unexpected PostgreSQL identity, TLS, or transaction mode")

    pooler_backend_tls = flags.get("tls") is True
    client_tls_active = client_tls_info.get("client_tls") is True and client_tls_info.get("sslmode") == "verify-full"

    enriched = dict(flags)
    enriched["client_tls"] = client_tls_active
    enriched["pooler_backend_tls"] = pooler_backend_tls
    enriched["sslmode"] = client_tls_info.get("sslmode")
    if report is not None:
        report["postgres"] = enriched

    if (
        not client_tls_active
        or flags.get("read_only") is not True
        or flags.get("role") != EXPECTED_ROLE
        or flags.get("database") != EXPECTED_DATABASE
    ):
        raise ValueError("Unexpected PostgreSQL identity, TLS, or transaction mode")

    # Supavisor terminates client TLS and may use a plaintext pooler->Postgres backend leg unless
    # SSL Enforcement is enabled; direct Postgres connections have no pooler hop and require backend TLS.
    if direct and not pooler_backend_tls:
        raise ValueError("Direct PostgreSQL connection requires active backend TLS")

    required_privileges = ("database_create", "create_role", "owner_can_bypass_rls", "uuid_function")
    if flags.get("major") != EXPECTED_MAJOR_VERSION or not all(flags.get(k) is True for k in required_privileges):
        raise ValueError("Unexpected PostgreSQL version or migration privileges")

    return enriched


def sanitize_psycopg_error(exc: psycopg.Error, password: str | None = None) -> tuple[list[str], str | None, str]:
    """Redact credentials from a psycopg error and classify a safe diagnostic message."""
    raw_error = str(exc)
    clean_error = raw_error.replace(password, "<redacted>") if password else raw_error
    clean_error = re.sub(r"(?i)\b(?:postgres(?:ql)?|https?)://[^\s@]+@", "<redacted-connection>@", clean_error)
    fatal = re.findall(r"\b(?:FATAL|ERROR):[^\r\n]+", clean_error)
    error_lines = list(dict.fromkeys(fatal)) if fatal else clean_error.splitlines()[:3]

    reason = raw_error.lower()
    state = getattr(exc, "sqlstate", None)
    if state is None:
        match = re.search(r"\b(?:sqlstate\s*)?(28p01|28000|08001|08p01)\b", reason)
        state = match[1].upper() if match else None

    if "circuit breaker" in reason or "too many authentication failures" in reason:
        detail = "Supavisor temporarily blocked authentication attempts (circuit breaker)"
    elif "tenant or user not found" in reason:
        detail = "Supavisor did not recognize the project and database login combination"
    elif state == "28P01" or "password authentication failed" in reason or "wrong password" in reason:
        detail = "PostgreSQL rejected password authentication for the configured pooler login"
    elif "certificate" in reason or "ssl" in reason or "tls" in reason:
        detail = "TLS negotiation or certificate verification failed"
    elif "sasl" in reason or "scram" in reason:
        detail = "SCRAM/SASL authentication did not complete"
    elif "timeout" in reason or "timed out" in reason:
        detail = "PostgreSQL connection timed out"
    else:
        detail = "PostgreSQL connection failed; no safe server error category was identifiable"

    return error_lines, state, detail


def run_read_only_preflight(
    password: str,
    *,
    ca_path: Path,
    direct: bool = False,
    project_ref: str = APPROVED_PROJECT_REF,
    pooler_host: str = APPROVED_POOLER_HOST,
    direct_host: str = APPROVED_DIRECT_HOST,
    port: int = APPROVED_PORT,
    expected_ca_sha256: str = SUPABASE_CA_SHA256,
    inventory_sql: str | None = None,
    connect_fn: Callable[..., Any] = psycopg.connect,
    resolve_fn: Callable[..., Any] = socket.getaddrinfo,
    report: dict[str, Any] | None = None,
    on_update: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute one read-only PostgreSQL preflight check and guarantee rollback and connection closure."""
    out = report if report is not None else {"target": project_ref, "status": "starting", "blockers": []}
    out.setdefault("blockers", [])

    def _notify() -> None:
        if on_update is not None:
            on_update(out)

    verified_ca = verify_ca_certificate(ca_path, expected_ca_sha256)
    host, user = (direct_host, EXPECTED_ROLE) if direct else (pooler_host, f"{EXPECTED_ROLE}.{project_ref}")
    out["connection"] = {
        "mode": "direct" if direct else "Supavisor session",
        "host": host,
        "port": port,
        "sslmode": "verify-full",
    }
    _notify()

    try:
        address = resolve_fn(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        out["database_login_attempts"] = 1
        _notify()
        db = connect_fn(
            host=host,
            hostaddr=address,
            port=port,
            user=user,
            password=password,
            dbname=EXPECTED_DATABASE,
            sslmode="verify-full",
            sslrootcert=str(verified_ca),
            gssencmode="disable",
            connect_timeout=8,
            autocommit=True,
            row_factory=dict_row,
        )
    except psycopg.Error as exc:
        error_lines, state, detail = sanitize_psycopg_error(exc, password)
        out["postgresql_error"] = error_lines
        if state is not None:
            out["connection_sqlstate"] = state
        raise ValueError(detail) from None

    with db:
        db.execute("begin read only")
        try:
            client_tls_info = verify_client_tls(db, verified_ca, expected_ca_sha256)
            raw_flags = db.execute(FLAGS_SQL).fetchone()
            out["postgres"] = select_with_inventory(
                db,
                raw_flags,
                ca_path=verified_ca,
                direct=direct,
                expected_ca_sha256=expected_ca_sha256,
                inventory_sql=inventory_sql,
                report=out,
                client_tls_info=client_tls_info,
            )
            _notify()

            nr_objects = db.execute(
                OBJECTS_SQL,
                (list(EXPECTED_SCHEMAS), list(EXPECTED_RUNTIME_ROLES)),
            ).fetchone()
            out["objects"] = nr_objects
            if nr_objects and any(nr_objects.values()):
                out["blockers"].append("One or more migration schema or role names already exist")

            out["default_grants"] = db.execute(DEFAULT_GRANTS_SQL).fetchall()
            if any(
                (a["object_type"], a["grantee"], a["privilege_type"]) != ("f", "PUBLIC", "EXECUTE")
                for a in out["default_grants"]
            ):
                out["blockers"].append("Unexpected global default privileges for the migration role")

            out["data_api_overrides"] = db.execute(DATA_API_OVERRIDES_SQL).fetchall()
            if any(
                set(x["configuration"].partition("=")[2].replace('"', "").split(",")) & set(EXPECTED_SCHEMAS)
                or any(
                    part.strip().strip('"') in EXPECTED_SCHEMAS
                    for part in x["configuration"].partition("=")[2].split(",")
                )
                for x in out["data_api_overrides"]
            ):
                out["blockers"].append("A PostgreSQL PostgREST override exposes an NR schema")

            history = db.execute(
                "select to_regclass('supabase_migrations.schema_migrations') is not null as present"
            ).fetchone()
            out["remote_versions"] = (
                [
                    x["version"]
                    for x in db.execute(
                        "select version::text from supabase_migrations.schema_migrations order by version"
                    ).fetchall()
                ]
                if history and history["present"]
                else []
            )
            if out["remote_versions"]:
                out["blockers"].append("Remote migration history changed since the expected empty inventory")

            out["catalog_scope"] = (
                "Objects are absent; effective schema, table, column and function grants "
                "must be checked after approved creation."
            )
        finally:
            db.execute("rollback")

    out["status"] = "blocked" if out["blockers"] else "passed"
    return out


def validate_password_from_env() -> str:
    """Take and validate the masked password from the process environment without storing it."""
    return take_validated_password()


def select_with_inventory(
    db: Any,
    flags: dict[str, Any] | None,
    *,
    ca_path: Path,
    direct: bool = False,
    expected_ca_sha256: str = SUPABASE_CA_SHA256,
    inventory_sql: str | None = None,
    report: dict[str, Any] | None = None,
    client_tls_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate client TLS, backend TLS policy, and optional catalog inventory on an open connection."""
    tls_info = client_tls_info if client_tls_info is not None else verify_client_tls(db, ca_path, expected_ca_sha256)
    verified_flags = verify_postgres_flags(flags, direct=direct, client_tls_info=tls_info, report=report)
    if report is not None:
        report["postgres"] = verified_flags
        if inventory_sql:
            observed = db.execute(inventory_sql).fetchone()["nr024_inventory"]
            report["catalog_inventory"] = {
                key: observed[key]
                for key in (
                    "server_version",
                    "current_role",
                    "tls",
                    "search_path",
                    "statement_timeout",
                    "lock_timeout",
                    "migration_history_exists",
                    "schemas",
                    "roles",
                    "tables",
                    "functions",
                )
            }
            report["catalog_inventory"]["pooler_backend_tls"] = observed["tls"]
            report["catalog_inventory"]["client_tls"] = tls_info["client_tls"]
            report["catalog_inventory"]["policies"] = [
                {k: p[k] for k in ("schemaname", "tablename", "policyname", "permissive", "roles", "cmd")}
                for p in observed["policies"]
            ]
            report["catalog_inventory"]["effective_schema_grants"] = db.execute(
                EFFECTIVE_SCHEMA_GRANTS_SQL
            ).fetchall()
    return verified_flags


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for a single authorized read-only NR-024 hosted preflight check."""
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Run one authorized NR-024 read-only PostgreSQL preflight check.")
    parser.add_argument("--ca-cert", type=Path, required=True, help="Path to the official Supabase CA certificate.")
    parser.add_argument("--report", type=Path, required=True, help="Path for sanitized JSON preflight output.")
    parser.add_argument("--inventory-sql", type=Path, default=None, help="Optional catalog SQL file to capture.")
    parser.add_argument("--direct", action="store_true", help="Connect directly instead of Supavisor session mode.")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {
        "target": APPROVED_PROJECT_REF,
        "status": "waiting for masked PostgreSQL password",
        "database_login_attempts": 0,
        "blockers": [],
    }

    def _save(state: dict[str, Any]) -> None:
        tmp = args.report.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp.replace(args.report)

    _save(report)
    try:
        password = validate_password_from_env()
    except ValueError as exc:
        report["status"] = "blocked"
        report["blockers"].extend(str(exc).splitlines())
        _save(report)
        print(str(exc), flush=True)
        return 2

    report["password_input"] = "VALID_INPUT"
    report["status"] = "checking PostgreSQL"
    _save(report)
    print("VALID_INPUT", flush=True)

    inventory_query = args.inventory_sql.read_text(encoding="utf-8") if args.inventory_sql else None
    try:
        run_read_only_preflight(
            password,
            ca_path=args.ca_cert,
            direct=args.direct,
            inventory_sql=inventory_query,
            report=report,
            on_update=_save,
        )
        _save(report)
    except ValueError as exc:
        report["status"] = "blocked"
        report["blockers"].append(str(exc))
        _save(report)
        for message in report.get("postgresql_error", report["blockers"]):
            print(message, flush=True)
        return 1
    except Exception as exc:
        report["status"] = "blocked"
        report["blockers"].append(f"Read-only preflight stopped ({type(exc).__name__})")
        _save(report)
        print(report["blockers"][-1], flush=True)
        return 1

    print(json.dumps(report, indent=2), flush=True)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
