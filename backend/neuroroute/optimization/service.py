"""In-process optimization workflow service with LangGraph checkpoints and audit history."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langsmith import tracing_context
from pydantic_core import to_jsonable_python

from neuroroute.execution.history import ExecutionHistory
from neuroroute.optimization.graph import build_optimization_graph, now_iso
from neuroroute.optimization.schemas import (
    OptimizationDecision,
    OptimizationDecisionRecord,
    OptimizationStart,
    OptimizationState,
)


class OptimizationError(Exception):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.status = status


class OptimizationService:
    def __init__(self, history: ExecutionHistory, capacity: int = 16):
        self.history = history
        self.capacity = max(1, capacity)
        self.saver = InMemorySaver()
        self.cache: dict[str, tuple] = {}
        self.runs: dict[str, OptimizationState] = {}
        self.decisions: list[OptimizationDecisionRecord] = []
        self.graph = build_optimization_graph(self)

    def start(self, request: OptimizationStart) -> dict:
        run_uuid = request.run_id or uuid4()
        key = str(run_uuid)
        if key in self.runs:
            raise OptimizationError("DUPLICATE_OPTIMIZATION_RUN", 409)
        if len(self.runs) >= self.capacity:
            oldest = next(iter(self.runs))
            self.runs.pop(oldest, None)
            self.cache.pop(oldest, None)
            self.saver.delete_thread(oldest)

        initial: OptimizationState = {
            "run_id": key,
            "status": "CREATED",
            "current_stage": "analyze_history",
            "include_benchmark_reference": request.include_benchmark_reference,
            "analyzed_executions": 0,
            "findings": [],
            "recommendations": [],
            "simulation": None,
            "approval_required": False,
            "human_decision": None,
            "reviewer_note": None,
            "applied_to_production": False,
            "start_time": now_iso(),
            "completion_time": None,
            "error_code": None,
        }
        with tracing_context(enabled=False):
            result = self.graph.invoke(
                initial,
                config={"configurable": {"thread_id": key}, "recursion_limit": 12},
                durability="sync",
            )
        result.pop("__interrupt__", None)
        self.runs[key] = result
        return to_jsonable_python(result)

    def get(self, run_id: UUID) -> dict:
        key = str(run_id)
        if key not in self.runs:
            raise OptimizationError("OPTIMIZATION_RUN_NOT_FOUND", 404)
        return to_jsonable_python(self.runs[key])

    def list_runs(self) -> dict:
        return to_jsonable_python(
            {
                "runs": list(reversed(list(self.runs.values()))),
                "decisions": list(reversed(self.decisions)),
            }
        )

    def resume(self, run_id: UUID, decision: OptimizationDecision) -> dict:
        key = str(run_id)
        if key not in self.runs:
            raise OptimizationError("OPTIMIZATION_RUN_NOT_FOUND", 404)
        current = self.runs[key]
        if current["status"] != "WAITING_FOR_APPROVAL":
            raise OptimizationError("NOT_WAITING_FOR_APPROVAL", 409)
        decision = OptimizationDecision.model_validate(decision.model_dump())
        with tracing_context(enabled=False):
            result = self.graph.invoke(
                Command(resume=decision.model_dump()),
                config={"configurable": {"thread_id": key}, "recursion_limit": 12},
                durability="sync",
            )
        result.pop("__interrupt__", None)
        self.runs[key] = result
        self.saver.delete_thread(key)
        self.cache.pop(key, None)
        self.decisions.append(
            OptimizationDecisionRecord(
                run_id=key,
                decided_at=datetime.now(timezone.utc),
                action=decision.action,
                status=result["status"],
                recommendation_ids=[r["recommendation_id"] for r in result["recommendations"]],
                reviewer_note=decision.reviewer_note,
                applied_to_production=False,
            )
        )
        return to_jsonable_python(result)
