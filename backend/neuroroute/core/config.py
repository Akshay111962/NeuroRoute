from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        populate_by_name=True,
        env_prefix="NEUROROUTE_",
        env_file=".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        extra="ignore",
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    port: int = Field(default=8000, ge=1, le=65535)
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
    workflow_ttl_seconds: int = Field(default=600, ge=1, le=3600)
    invoice_provider: Literal["ollama", "groq"] = Field("ollama", validation_alias="INVOICE_EXTRACTION_PROVIDER")
    invoice_model: str | None = Field(None, validation_alias="INVOICE_EXTRACTION_MODEL")
    ollama_model: str | None = None
    ollama_port: int = Field(default=11434, ge=1, le=65535)
    ollama_timeout_seconds: float = Field(default=90, gt=0, le=300)
    validation_tolerance_minor_units: int = Field(default=0, ge=0, le=5)
