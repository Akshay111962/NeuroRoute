"""Single-process, single-event-loop workflow service."""

import asyncio
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langsmith import tracing_context
from pydantic_core import to_jsonable_python

from neuroroute.workflows.graph import build, now
from neuroroute.workflows.schemas import Decision, Start, State


class WorkflowError(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.status = status


@dataclass
class Entry:
    request: Start
    state: State
    execution: dict | None = None
    dispatched: bool = False
    routed_ms: float = 0
    orchestration_ms: float = 0
    busy: bool = False
    expiry: asyncio.TimerHandle | None = None


class WorkflowService:
    def __init__(
        self,
        documents,
        catalog,
        engine,
        tolerance,
        ttl=600,
        capacity=8,
        *,
        history=None,
        simulated_history: bool = False,
    ):
        self.documents = documents
        self.catalog = catalog
        self.engine = engine
        self.tolerance = tolerance
        self.ttl = ttl
        self.capacity = capacity
        self.history = history
        self.simulated_history = simulated_history
        self.records: dict[str, Entry] = {}
        self.expired: dict[str, None] = {}
        self.saver = InMemorySaver()
        self.graph = build(self)

    def _record_history(self, entry: Entry) -> None:
        if self.history is None or entry.execution is None:
            return
        self.history.record_routed(
            entry.execution,
            source="synthetic_demo" if self.simulated_history else "workflow",
            workflow_id=entry.state["workflow_id"],
            workflow_status=entry.state["workflow_status"],
            human_decision=entry.state.get("human_decision"),
            simulated=self.simulated_history,
        )

    def _expire(self, key):
        entry = self.records.pop(key, None)
        if not entry:
            return
        if entry.expiry:
            entry.expiry.cancel()
        self.saver.delete_thread(key)
        self.expired[key] = None
        if len(self.expired) > self.capacity:
            self.expired.pop(next(iter(self.expired)))

    def close(self):
        for key in list(self.records):
            self._expire(key)
        self.expired.clear()

    def _get(self, key):
        entry = self.records.get(key)
        if (
            entry
            and not entry.busy
            and (
                (entry.expiry and entry.expiry.when() <= asyncio.get_running_loop().time())
                or self.documents.get(entry.request.document_id) is None
                or (entry.state["execution_trace_reference"] and entry.execution is None)
            )
        ):
            self._expire(key)
            entry = None
        if not entry:
            if key in self.expired:
                raise WorkflowError("EXPIRED", 410)
            raise WorkflowError("WORKFLOW_NOT_FOUND", 404)
        return entry

    def status(self, workflow_id: UUID):
        key = str(workflow_id)
        try:
            entry = self._get(key)
        except WorkflowError as exc:
            if exc.status == 410:
                return dict(workflow_id=key, workflow_status="EXPIRED", execution=None, review=None)
            raise
        review = None
        if entry.state["review_required"] and not entry.busy:
            result = entry.execution["result"]
            actions = ["REJECT"]
            if result:
                actions.append("ACCEPT_FOR_MANUAL_USE")
            findings = (
                [
                    dict(check_id=c.check_id, status=c.status, explanation=c.explanation)
                    for c in result["validation"].checks
                    if c.status != "PASS"
                ]
                if result
                else []
            )
            review = dict(
                workflow_id=key,
                reason=entry.state["review_reason"],
                allowed_actions=actions,
                findings=findings,
                result_reference=entry.state["execution_trace_reference"],
            )
        return to_jsonable_python(
            dict(
                **entry.state,
                execution=entry.execution,
                review=review,
                routing_policy=entry.request.policy,
                orchestration_ms=entry.orchestration_ms,
                routed_ms=entry.routed_ms,
            )
        )

    async def start(self, request: Start):
        request = Start.model_validate(request.model_dump())
        key = str(request.workflow_id)
        if (
            key in self.records
            or key in self.expired
            or any(item.request.document_id == request.document_id for item in self.records.values())
        ):
            raise WorkflowError("DUPLICATE_START")
        if self.documents.get(request.document_id) is None:
            raise WorkflowError("DOCUMENT_NOT_FOUND", 404)
        if len(self.records) >= self.capacity:
            raise WorkflowError("WORKFLOW_CAPACITY", 429)
        state = State(
            workflow_id=key,
            document_id=str(request.document_id),
            workload_type="invoice",
            task_id=None,
            workflow_status="CREATED",
            current_stage="resolve",
            routing_policy_reference=key,
            execution_trace_reference=None,
            validation_status=None,
            review_required=False,
            review_reason=None,
            human_decision=None,
            start_time=now(),
            completion_time=None,
            error_code=None,
        )
        entry = self.records[key] = Entry(request, state)
        await self._invoke(key, entry, None)
        self._record_history(entry)
        return self.status(request.workflow_id)

    def _waiting(self, key):
        entry = self._get(key)
        if entry.busy or entry.state["workflow_status"] != "WAITING_FOR_REVIEW":
            raise WorkflowError("NOT_WAITING")
        return entry

    async def resume(self, workflow_id: UUID, decision: Decision):
        decision = Decision.model_validate(decision.model_dump())
        key = str(workflow_id)
        entry = self._waiting(key)
        if decision.action == "ACCEPT_FOR_MANUAL_USE" and entry.execution["result"] is None:
            raise WorkflowError("NO_RESULT_TO_ACCEPT")
        await self._invoke(key, entry, Command(resume=decision.model_dump()))
        self._record_history(entry)
        return self.status(workflow_id)

    def cancel(self, workflow_id: UUID):
        key = str(workflow_id)
        entry = self._waiting(key)
        entry.state.update(
            workflow_status="CANCELLED",
            review_required=False,
            current_stage="finished",
            completion_time=now(),
        )
        self.saver.delete_thread(key)
        self._record_history(entry)
        return self.status(workflow_id)

    async def _invoke(self, key, entry, command):
        # No await between eligibility, reservation and setting busy on this event loop.
        entry.busy = True
        entry.state["workflow_status"] = "RUNNING"
        loop = asyncio.get_running_loop()
        expires = entry.expiry.when() if entry.expiry else None
        if entry.expiry:
            entry.expiry.cancel()
        start = perf_counter()
        try:
            with tracing_context(enabled=False):
                response = await self.graph.ainvoke(
                    command if command is not None else entry.state.copy(),
                    config={"configurable": {"thread_id": key}, "recursion_limit": 10},
                    durability="sync",
                )
            paused = bool(response.pop("__interrupt__", None))
            if paused != (response["workflow_status"] == "WAITING_FOR_REVIEW"):
                raise RuntimeError("Unexpected graph state")
            entry.state = response
        except (Exception, asyncio.CancelledError) as exc:
            entry.state.update(
                workflow_status="FAILED",
                error_code="WORKFLOW_UNCERTAIN",
                review_required=False,
                current_stage="finished",
                completion_time=now(),
            )
            if isinstance(exc, asyncio.CancelledError):
                raise
        finally:
            entry.busy = False
            entry.orchestration_ms += max(
                0, (perf_counter() - start) * 1000 - (entry.routed_ms if command is None else 0)
            )
            entry.expiry = loop.call_at(expires or loop.time() + self.ttl, self._expire, key)
            if entry.state["workflow_status"] != "WAITING_FOR_REVIEW":
                self.saver.delete_thread(key)
