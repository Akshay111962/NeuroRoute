from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from neuroroute.core.contracts import Contract, CurrencyCode, Text
from neuroroute.providers.base import Message


def exact(value):
    if isinstance(value, float):
        raise ValueError("Use a decimal string")
    return value


Money = Annotated[Decimal, BeforeValidator(exact), Field(ge=0, max_digits=18, decimal_places=10)]
Tokens = Annotated[int, Field(strict=True, gt=0, le=10_000_000)]


class Price(Contract):
    version: Text
    source: Text
    currency: CurrencyCode
    effective: date
    verified: date
    valid_through: date
    method: Literal["tokens", "runtime"]
    input_per_million: Money | None = None
    cached_per_million: Money | None = None
    output_per_million: Money | None = None
    per_second: Money | None = None
    fixed_charge: Money = Decimal(0)
    bounded_tariff: bool = False


class Model(Contract):
    provider_id: Literal["ollama", "groq"]
    model_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,159}$")
    location: Literal["local", "cloud"]
    enabled: bool = True
    available: bool | None = None
    capabilities: list[str] = ["text"]
    structured: bool = False
    workloads: list[Text]
    tier: int = Field(ge=1)
    source: Text
    context_window: Tokens
    maximum_output_tokens: Tokens
    observed_latency_ms: Tokens | None = None
    pricing: Price | None = None

    @property
    def key(self):
        return f"{self.provider_id}:{self.model_id}"

    @model_validator(mode="after")
    def consistent(self):
        if (self.location == "local") != (self.provider_id == "ollama"):
            raise ValueError("Incorrect execution location")
        if self.pricing and (self.pricing.method == "runtime") != (self.location == "local"):
            raise ValueError("Incorrect cost method")
        return self


class Catalog(Contract):
    models: list[Model] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def unique(self):
        if len({m.key for m in self.models}) != len(self.models):
            raise ValueError("Duplicate model")
        return self


class RoutingPolicy(Contract):
    mode: Literal["COST_FIRST", "QUALITY_FIRST", "FIXED_MODEL"] = "COST_FIRST"
    fixed_model: Text | None = None
    initial_model: Text | None = None
    allowed_providers: list[str] | None = None
    allowed_models: list[str] | None = None
    required_capabilities: list[str] = ["text"]
    require_structured: bool = True
    privacy: Literal["local_only", "cloud_permitted"] = "local_only"
    allow_cloud: bool = False
    currency: CurrencyCode = "USD"
    max_cost: Money | None = None
    allow_unknown_cost: bool = False
    max_attempts: int = Field(1, ge=1, le=2, strict=True)
    max_seconds: float = Field(90, gt=0, le=300)
    minimum_tier: int = Field(1, ge=1)
    allow_escalation: bool = False
    preferred_fallbacks: list[str] = []

    @model_validator(mode="after")
    def fixed(self):
        if (self.mode == "FIXED_MODEL") != bool(self.fixed_model):
            raise ValueError("Specify a fixed model only in fixed mode")
        return self


class Task(Contract):
    workload: Text
    messages: list[Message]
    response_schema: dict | None = None
    max_tokens: int = Field(4096, gt=0, le=8192)
    expected_tokens: Tokens | None = None
    local_only: bool = True
    recoverable_source: bool = True
