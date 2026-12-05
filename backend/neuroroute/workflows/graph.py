from datetime import datetime, timezone
from time import perf_counter

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from neuroroute.invoices.process import process
from neuroroute.workflows.schemas import Decision, State


def now():
    return datetime.now(timezone.utc).isoformat()


def build(service, *, persisted=False):
    def record(state):
        return service.records[state["workflow_id"]]

    async def execute(state):
        entry = record(state)
        document = service.documents.get(entry.request.document_id)
        if not document:
            return {"error_code": "DOCUMENT_NOT_FOUND"}
        if entry.dispatched:
            return {"error_code": "DUPLICATE_EXECUTION_BLOCKED"}
        entry.dispatched = True
        entry.state["current_stage"] = "execute"
        start = perf_counter()
        try:
            entry.execution = await process(
                document, entry.request, service.catalog, service.engine, service.tolerance
            )
        except Exception:
            # Never let provider details reach the checkpointer. Dispatch may have incurred cost.
            return {"error_code": "EXECUTION_UNCERTAIN"}
        finally:
            entry.routed_ms = (perf_counter() - start) * 1000
        return execution_reference(state)

    def execution_reference(state):
        trace = record(state).execution["trace"]
        return dict(
            task_id=str(trace["task_id"]),
            execution_trace_reference=str(trace["task_id"]),
            validation_status=trace["validation_status"],
            current_stage="evaluate",
        )

    async def evaluate(state):
        if state["error_code"]:
            return {"workflow_status": "FAILED"}
        execution = record(state).execution
        trace = execution["trace"]
        status = trace["final_status"]
        if status == "ACCEPTED":
            if (
                not trace["requires_human_review"]
                and state["validation_status"] == "VERIFIED"
                and execution["result"]
                and execution["result"]["validation"].outcome == "VERIFIED"
            ):
                return {"workflow_status": "COMPLETED"}
            return {"workflow_status": "FAILED", "error_code": "INCONSISTENT_OUTCOME"}
        if status == "REVIEW_REQUIRED":
            return dict(
                workflow_status="WAITING_FOR_REVIEW",
                current_stage="review",
                review_required=True,
                review_reason=trace.get("source_issue") or trace["validation_status"] or status,
            )
        return {"workflow_status": "FAILED", "error_code": status}

    async def review(state):
        decision = Decision.model_validate(interrupt({"workflow_id": state["workflow_id"]}))
        return dict(
            human_decision=decision.action,
            review_required=False,
            workflow_status="REJECTED" if decision.action == "REJECT" else "HUMAN_ACCEPTED",
        )

    async def finalize(state):
        return dict(current_stage="finished", completion_time=now())

    graph = StateGraph(State)
    graph.add_node("execute", execution_reference if persisted else execute)
    graph.add_node("evaluate", evaluate)
    graph.add_node("review", review)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "execute")
    graph.add_edge("execute", "evaluate")
    graph.add_conditional_edges("evaluate", lambda s: "review" if s["review_required"] else "finalize")
    graph.add_edge("review", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=service.saver)
