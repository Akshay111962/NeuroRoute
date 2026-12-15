import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def trusted_origin(value: str) -> str:
    """Constrain issuer/key URLs without normalizing the signed issuer string."""
    parts = urlsplit(value)
    label = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    if (
        not re.fullmatch(r"https://[a-zA-Z0-9./_~-]+", value)
        or not re.fullmatch(rf"{label}(?:\.{label})+", parts.netloc)
        or any(segment in {".", ".."} for segment in parts.path.split("/"))
    ):
        raise ValueError("Expected an HTTPS domain and path")
    return parts.netloc.lower()


class Settings(BaseSettings):
    remote_uploads_enabled: bool = False
    remote_mcp_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "remote_mcp_enabled",
            "NEUROROUTE_REMOTE_MCP_ENABLED",
            "NEUROUTE_REMOTE_MCP_ENABLED",
        ),
    )
    remote_mcp_resource_uri: str = ""
    remote_mcp_allowed_hosts: tuple[str, ...] = ()
    remote_mcp_allowed_origins: tuple[str, ...] = ()

    @model_validator(mode="after")
    def require_remote_upload_mode(self):
        if self.remote_uploads_enabled and self.auth_mode != "remote":
            raise ValueError("Persistent uploads require remote authentication")
        return self

    model_config = SettingsConfigDict(
        populate_by_name=True,
        env_prefix="NEUROROUTE_",
        env_file=".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        extra="ignore",
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    host: Literal["127.0.0.1", "::1", "0.0.0.0"] = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    auth_mode: Literal["local", "remote"] = "local"
    auth_issuer_url: str = ""
    auth_jwks_url: str = ""
    auth_audience: str = ""
    auth_allowed_client_ids: tuple[str, ...] = ()
    auth_jwks_cache_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    auth_clock_skew_seconds: int = Field(default=30, ge=0, le=60)
    auth_http_timeout_seconds: float = Field(default=5, gt=0, le=30)
    auth_max_token_lifetime_seconds: int = Field(default=3600, ge=1, le=86400)
    pdf_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0, le=50 * 1024 * 1024)
    pdf_max_pages: int = Field(default=100, gt=0, le=1000)
    pdf_timeout_seconds: float = Field(default=15, gt=0, le=300)
    ocr_mode: Literal["auto", "disabled", "force"] = "auto"
    ocr_model_root: Path = Path(".ocr-models")
    ocr_device: Literal["cpu", "gpu:0"] = "cpu"
    ocr_dpi: int = Field(default=300, ge=72, le=600)
    ocr_max_dimension: int = Field(default=5000, ge=128, le=10000)
    ocr_max_pixels: int = Field(default=12_000_000, ge=16384, le=30_000_000)
    ocr_max_pages: int = Field(default=8, ge=1, le=32)
    ocr_timeout_seconds: float = Field(default=90, gt=0, le=300)
    document_ttl_seconds: int = Field(default=600, ge=0, le=3600)
    groq_api_key: SecretStr | None = Field(None, validation_alias="GROQ_API_KEY", repr=False)
    groq_model: str | None = Field(None, validation_alias="GROQ_MODEL")
    groq_timeout_seconds: float = Field(90, gt=0, le=300)
    provider_connect_seconds: float = Field(5, gt=0, le=60)
    provider_concurrency: int = Field(2, ge=1, le=32)
    routing_catalog: Path | None = None
    workflows_enabled: bool = False
    dashboard_enabled: bool = False
    workflow_ttl_seconds: int = Field(default=600, ge=1, le=3600)
    invoice_provider: Literal["ollama", "groq"] = Field("ollama", validation_alias="INVOICE_EXTRACTION_PROVIDER")
    invoice_model: str | None = Field(None, validation_alias="INVOICE_EXTRACTION_MODEL")
    ollama_model: str | None = None
    ollama_port: int = Field(default=11434, ge=1, le=65535)
    ollama_timeout_seconds: float = Field(default=90, gt=0, le=300)
    validation_tolerance_minor_units: int = Field(default=0, ge=0, le=5)

    @model_validator(mode="after")
    def validate_auth(self):
        if self.auth_mode == "local":
            return self
        if trusted_origin(self.auth_issuer_url) != trusted_origin(self.auth_jwks_url):
            raise ValueError("JWKS must use the issuer domain")
        clients = self.auth_allowed_client_ids
        if not clients or len(set(clients)) != len(clients):
            raise ValueError("Configure distinct allowed client IDs")
        for client in clients:
            if client.startswith("https://"):
                trusted_origin(client)
            elif not re.fullmatch(r"[A-Za-z0-9._~-]+", client):
                raise ValueError("Expected an exact OAuth client ID")
        if (
            not re.fullmatch(r"[!-~]+", self.auth_audience)
            or "*" in self.auth_audience
            or self.auth_audience in (*clients, self.auth_issuer_url.rstrip("/") + "/userinfo")
        ):
            raise ValueError("Configure a distinct API audience")
        return self

    @model_validator(mode="after")
    def require_remote_bind_auth(self):
        if self.host == "0.0.0.0" and self.auth_mode != "remote":
            raise ValueError("Public interface binding requires remote authentication")
        return self

    @model_validator(mode="after")
    def validate_remote_mcp(self):
        if not self.remote_mcp_enabled:
            return self
        if self.auth_mode != "remote":
            raise ValueError("Remote MCP requires remote authentication")
        resource = self.remote_mcp_resource_uri
        resource_host = trusted_origin(resource)
        if resource != f"https://{resource_host}/mcp":
            raise ValueError("Remote MCP resource URI must be canonical HTTPS ending in /mcp")
        if resource in (
            self.auth_audience,
            *self.auth_allowed_client_ids,
            self.auth_issuer_url.rstrip("/") + "/userinfo",
        ):
            raise ValueError("Remote MCP resource URI must be distinct from portal/client audiences")
        hosts = self.remote_mcp_allowed_hosts
        if not hosts or len(set(hosts)) != len(hosts):
            raise ValueError("Configure distinct allowed hosts for remote MCP")
        host_pattern = re.compile(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+(?::[1-9][0-9]{0,4})?"
        )
        bare_hosts = set()
        for host in hosts:
            if not host_pattern.fullmatch(host):
                raise ValueError("Use exact lowercase hostnames (optional port) for remote MCP")
            name, _, port_str = host.partition(":")
            if port_str and int(port_str) > 65535:
                raise ValueError("Invalid port in remote MCP allowed host")
            bare_hosts.add(name)
        if resource_host not in bare_hosts:
            raise ValueError("Remote MCP allowed hosts must include the resource URI host")
        for origin in self.remote_mcp_allowed_origins:
            origin_parts = urlsplit(origin)
            if (
                origin_parts.scheme != "https"
                or not origin_parts.netloc
                or origin_parts.path
                or origin_parts.query
                or origin_parts.fragment
                or "*" in origin
                or origin != f"https://{origin_parts.netloc.lower()}"
            ):
                raise ValueError("Use canonical HTTPS origins without wildcards or paths for remote MCP")
        return self
