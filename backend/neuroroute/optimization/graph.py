"""LangGraph workflow for agentic optimization analysis, simulation, and human approval."""

from datetime import datetime, timezone

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from neuroroute.optimization.analyzer import analyze_executions
from neuroroute.optimization.schemas import OptimizationDecision, OptimizationState


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_optimization_graph(service):
    def analyze_history(state: OptimizationState):
        records = service.history.list_records(limit=200)
        return {
            "status": "RUNNING",
            "current_stage": "analyze_history",
            "analyzed_executions": len(records),
        }

    def identify_inefficiencies(state: OptimizationState):
        findings, recommendations, simulation = analyze_executions(
            service.history,
            include_benchmark_reference=state["include_benchmark_reference"],
        )
        service.cache[state["run_id"]] = (findings, recommendations, simulation)
        return {
            "current_stage": "identify_inefficiencies",
            "findings": [f.model_dump(mode="json") for f in findings],
        }

    def recommend_policy(state: OptimizationState):
        _, recommendations, _ = service.cache[state["run_id"]]
        return {
            "current_stage": "recommend_policy",
            "recommendations": [r.model_dump(mode="json") for r in recommendations],
        }

    def simulate_impact(state: OptimizationState):
        _, _, simulation = service.cache[state["run_id"]]
        return {
            "current_stage": "simulate_impact",
            "simulation": simulation.model_dump(mode="json"),
            "status": "WAITING_FOR_APPROVAL",
            "approval_required": True,
        }

    def human_approval(state: OptimizationState):
        decision = OptimizationDecision.model_validate(
            interrupt({"run_id": state["run_id"], "recommendations": state["recommendations"]})
        )
        final_status = "APPROVED_ADVISORY" if decision.action == "APPROVE_ADVISORY" else "REJECTED"
        return {
            "current_stage": "record_decision",
            "approval_required": False,
            "human_decision": decision.action,
            "reviewer_note": decision.reviewer_note,
            "status": final_status,
            # Safety invariant: optimization workflow NEVER mutates live production policies silently.
            "applied_to_production": False,
        }

    def record_decision(state: OptimizationState):
        return {
            "current_stage": "finished",
            "completion_time": now_iso(),
            "applied_to_production": False,
        }

    graph = StateGraph(OptimizationState)
    graph.add_node("analyze_history", analyze_history)
    graph.add_node("identify_inefficiencies", identify_inefficiencies)
    graph.add_node("recommend_policy", recommend_policy)
    graph.add_node("simulate_impact", simulate_impact)
    graph.add_node("human_approval", human_approval)
    graph.add_node("record_decision", record_decision)

    graph.add_edge(START, "analyze_history")
    graph.add_edge("analyze_history", "identify_inefficiencies")
    graph.add_edge("identify_inefficiencies", "recommend_policy")
    graph.add_edge("recommend_policy", "simulate_impact")
    graph.add_edge("simulate_impact", "human_approval")
    graph.add_edge("human_approval", "record_decision")
    graph.add_edge("record_decision", END)
    return graph.compile(checkpointer=service.saver)
