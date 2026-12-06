from typing import Literal, TypedDict
from uuid import UUID, uuid4

from pydantic import Field

from neuroroute.core.contracts import Contract
from neuroroute.invoices.process import ProcessRequest


Status = Literal[
    "CREATED",
    "RUNNING",
    "WAITING_FOR_REVIEW",
    "COMPLETED",
    "HUMAN_ACCEPTED",
    "REJECTED",
    "FAILED",
    "CANCELLED",
    "EXPIRED",
]
Action = Literal["ACCEPT_FOR_MANUAL_USE", "REJECT"]


class Start(ProcessRequest):
    workflow_id: UUID = Field(default_factory=uuid4)


class Decision(Contract):
    action: Action


class State(TypedDict):
    workflow_id: str
    document_id: str
    workload_type: str
    task_id: str | None
    current_stage: str
    workflow_status: Status
    routing_policy_reference: str
    execution_trace_reference: str | None
    validation_status: str | None
    review_required: bool
    review_reason: str | None
    human_decision: Action | None
    start_time: str
    completion_time: str | None
    error_code: str | None
