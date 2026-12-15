import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from psycopg import Error
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from pydantic import Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError

from neuroroute.core.config import trusted_origin
from neuroroute.database.preflight import verify_ca_certificate, verify_client_tls
from neuroroute.security.policy import AccessDenied


logger = logging.getLogger(__name__)


def _mcp_startup_failure(event: str) -> RuntimeError:
    logger.error("MCP database initialization failed", extra={"event": event})
    return RuntimeError(event)


class Persistence(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr = Field(min_length=1)
    database_pool_min_size: int = Field(1, ge=1)
    database_pool_max_size: int = Field(4, ge=1, le=16)
    database_ssl_mode: Literal["verify-full"] = "verify-full"
    supabase_url: str
    supabase_secret_key: SecretStr = Field(min_length=1)
    supabase_storage_bucket: Literal["invoice-quarantine"] = "invoice-quarantine"
    checkpoint_database_url: SecretStr = Field(min_length=1)
    checkpoint_schema: Literal["nr_checkpoints"] = "nr_checkpoints"
    worker_id: str = Field("worker", pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    worker_concurrency: int = Field(1, ge=1, le=4)
    worker_poll_interval: float = Field(2, ge=0.2, le=60)
    worker_lease_seconds: int = Field(120, ge=30, le=600)
    worker_max_attempts: int = Field(3, ge=1, le=10)
    max_document_size: int = Field(10485760, ge=1, le=10485760)
    document_retention_days: int = Field(ge=1, le=3650)
    upload_token_ttl_seconds: int = Field(120, ge=1, le=120)

    @model_validator(mode="after")
    def validate_services(self):
        trusted_origin(self.supabase_url)
        if urlsplit(self.supabase_url).path not in ("", "/"):
            raise ValueError("Expected a storage origin")
        if self.database_pool_min_size > self.database_pool_max_size:
            raise ValueError("Invalid pool bounds")
        for secret in (self.database_url, self.checkpoint_database_url):
            url = urlsplit(secret.get_secret_value())
            if url.scheme != "postgresql" or not url.hostname or url.query or url.fragment:
                raise ValueError("Expected a direct PostgreSQL URL")
        return self


class McpDatabase(BaseSettings):
    """Minimal PostgreSQL settings for read-only remote MCP access (no Storage/checkpoint secrets)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr = Field(min_length=1)
    database_pool_min_size: int = Field(1, ge=1)
    database_pool_max_size: int = Field(2, ge=1, le=16)
    database_ssl_mode: Literal["verify-full"] = "verify-full"
    ssl_root_cert: Path | None = Field(None, validation_alias="PGSSLROOTCERT")

    @model_validator(mode="after")
    def validate_database(self):
        if self.database_pool_min_size > self.database_pool_max_size:
            raise ValueError("Invalid pool bounds")
        url = urlsplit(self.database_url.get_secret_value())
        if url.scheme != "postgresql" or not url.hostname or url.query or url.fragment:
            raise ValueError("Expected a direct PostgreSQL URL")
        if self.ssl_root_cert is None:
            raise ValueError("PGSSLROOTCERT is required for the MCP database")
        return self


def load_mcp_database() -> McpDatabase | None:
    """Return McpDatabase when DATABASE_URL is configured; raise on invalid DB config."""
    try:
        return McpDatabase()
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False)
        if errors and all(e.get("type") == "missing" and e.get("loc") == ("database_url",) for e in errors):
            return None
        raise _mcp_startup_failure("mcp_database_invalid_config") from None
    except SettingsError:
        raise _mcp_startup_failure("mcp_database_invalid_config") from None


async def one(db, query, params=()):
    return await (await db.execute(query, params)).fetchone()


@asynccontextmanager
async def pool(config, role, *, read_only: bool = False):
    checkpoint = role == "nr_checkpoint"
    url = config.checkpoint_database_url if checkpoint else config.database_url
    path = "nr_checkpoints,pg_temp" if checkpoint else "pg_catalog,pg_temp"
    options = f"-c search_path={path} -c statement_timeout=10000 -c lock_timeout=3000"
    try:
        ssl_root_cert = verify_ca_certificate(config.ssl_root_cert) if read_only else None
    except (OSError, ValueError):
        raise _mcp_startup_failure("mcp_database_ca_failed") from None
    tls_kwargs = {"sslrootcert": str(ssl_root_cert)} if ssl_root_cert is not None else {}

    async def check(db):
        event = "mcp_database_tls_failed"
        try:
            if ssl_root_cert is not None:
                verify_client_tls(db, ssl_root_cert)
                event = "mcp_database_read_only_failed"
                # Session poolers can drop this startup option. Apply it on the
                # autocommit connection before any checkout or transaction.
                await db.execute("SET SESSION default_transaction_read_only = on")
                flags = await one(
                    db,
                    """select current_setting('default_transaction_read_only') as session_default,
                              current_setting('transaction_read_only') as effective_mode""",
                )
                if flags != {"session_default": "on", "effective_mode": "on"}:
                    raise RuntimeError("Database session is not read-only")
            event = "mcp_database_role_failed"
            row = await one(
                db,
                """select current_user as name,
                rolsuper or rolbypassrls or rolcreaterole or rolcreatedb or rolreplication
                or exists(select from pg_auth_members where member=r.oid)
                or exists(select from pg_class where relowner=r.oid) as unsafe
                from pg_roles r where rolname=current_user""",
            )
            if row is None or row["name"] != role or row["unsafe"]:
                raise RuntimeError("Unsafe database role")
            if not checkpoint:
                event = "mcp_database_rls_failed"
                row = await one(
                    db,
                    """select count(*) as n, bool_and(relrowsecurity and relforcerowsecurity)
                    as safe from pg_class where relnamespace='nr'::regnamespace and relkind='r'""",
                )
                if row != {"n": 11, "safe": True}:
                    raise RuntimeError("Missing ownership controls")
        except (Error, OSError, RuntimeError, ValueError):
            if not read_only:
                raise
            with suppress(Error, OSError):
                await db.close()
            raise _mcp_startup_failure(event) from None

    async with AsyncConnectionPool(
        url.get_secret_value(),
        min_size=config.database_pool_min_size,
        max_size=config.database_pool_max_size,
        open=False,
        timeout=10,
        max_waiting=32,
        kwargs=dict(
            row_factory=dict_row,
            autocommit=True,
            connect_timeout=5,
            sslmode=config.database_ssl_mode,
            gssencmode="disable",
            options=options,
            **tls_kwargs,
        ),
        configure=check,
        check=AsyncConnectionPool.check_connection,
    ) as connections:
        try:
            await connections.wait(timeout=12)
        except PoolTimeout:
            if not read_only:
                raise
            raise _mcp_startup_failure("mcp_database_pool_not_ready") from None
        yield connections


@asynccontextmanager
async def mcp_database_pool(cfg: McpDatabase | None = None):
    """Use the existing RLS-constrained web login with read-only pool sessions."""
    cfg = cfg or load_mcp_database()
    if cfg is None:
        raise _mcp_startup_failure("mcp_database_invalid_config")
    async with pool(cfg, "nr_web", read_only=True) as connections:
        yield connections


@asynccontextmanager
async def owned(connections, principal, *, read_only: bool = False):
    identity = principal.issuer, principal.subject, principal.client_id
    async with connections.connection() as db, db.transaction():
        if read_only:
            await db.execute("SET TRANSACTION READ ONLY")
        row = await one(db, "select * from nr.resolve(%s,%s,%s)", identity)
        if row is None:
            raise AccessDenied
        await db.execute(
            """select set_config('nr.issuer',%s,true),set_config('nr.subject',%s,true),
            set_config('nr.client',%s,true),set_config('nr.tenant',%s,true),set_config('nr.owner',%s,true)""",
            (*identity, str(row["tenant_id"]), str(row["owner_id"])),
        )
        yield db
