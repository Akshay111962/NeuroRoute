from dataclasses import dataclass
from typing import Protocol

from neuroroute.providers.schemas import ProviderUsageMetadata


class ProviderUnavailable(Exception):
    pass


class InvalidOutput(Exception):
    pass


@dataclass(frozen=True)
class StructuredReply:
    content: str
    usage: ProviderUsageMetadata


class StructuredProvider(Protocol):
    async def generate(self, instructions: str, data: str, schema: dict) -> StructuredReply:
        """Generate JSON or raise ProviderUnavailable, TimeoutError, or InvalidOutput."""
        ...
