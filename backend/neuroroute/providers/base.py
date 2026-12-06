from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import Field, JsonValue

from neuroroute.core.contracts import Contract, Count, Text

from neuroroute.providers.schemas import ProviderUsageMetadata


class Message(Contract):
    role: Literal["system", "user"]
    content: str = Field(min_length=1, max_length=64000)


class Inference(Contract):
    request_id: UUID = Field(default_factory=uuid4)
    provider_id: Text
    model_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,159}$")
    messages: list[Message] = Field(min_length=1, max_length=32)
    temperature: float = Field(0, ge=0, le=2)
    max_tokens: int = Field(4096, ge=1, le=8192, strict=True)
    response_schema: dict | None = None
    metadata: dict[str, JsonValue] | None = None


class Completion(Contract):
    request_id: UUID
    provider_id: Text
    model_id: Text
    content: str = Field(min_length=1)
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    total_tokens: Count | None = None
    finish_reason: str | None = None
    latency_ms: Count | None = None
    provider_request_id: str | None = None
    structured_output_used: bool
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class ProviderError(Exception):
    def __init__(self, code, status=422, retry_after=None):
        super().__init__(code)
        self.code, self.status, self.retry_after = code, status, retry_after


class ProviderUnavailable(Exception):
    pass


class InvalidOutput(Exception):
    pass


@dataclass(frozen=True)
class StructuredReply:
    content: str
    usage: ProviderUsageMetadata


class ProviderAdapter(Protocol):
    model: str
    enabled: bool
    timeout: float

    def supports_schema(self, model: str) -> bool: ...
    async def execute(self, request: Inference) -> Completion: ...
    async def close(self) -> None: ...


class StructuredProvider(Protocol):
    async def generate(self, instructions: str, data: str, schema: dict) -> StructuredReply:
        """Generate JSON or raise ProviderUnavailable, TimeoutError, or InvalidOutput."""
        ...
