from enum import StrEnum
from uuid import UUID

from neuroroute.core.contracts import Contract, Count
from neuroroute.providers.schemas import ProviderUsageMetadata


class ProcessingStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskExecutionMetadata(Contract):
    """Execution state is independent of workload quality."""

    task_id: UUID
    status: ProcessingStatus
    elapsed_ms: Count | None = None
    input_characters: Count | None = None
    provider_usage: list[ProviderUsageMetadata] | None = None
