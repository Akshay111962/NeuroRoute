"""Generate a bounded recommendation without executing or authorizing any step."""

from uuid import uuid5

from neuroroute.documents.schemas import ParsedDocument
from neuroroute.routing.contracts import RoutingPolicy

from .complexity import estimate_complexity
from .schemas import (
    ComplexityFeatures, ExecutionPlan, Level, ModelPolicyRecommendation, PlanEdge, PlanNode,
)


def strategy(level: Level) -> str:
    return "QUALITY_FIRST" if level == "HIGH" else "COST_FIRST"


def graph(f: ComplexityFeatures, p: ModelPolicyRecommendation) -> dict:
    """Node references are tuple offsets. Unroll the retry so every path is finite."""
    nodes, edges = [], []

    def node(component, state="planned"):
        nodes.append(PlanNode(component=component, state=state))
        return len(nodes) - 1

    def edge(source, target, condition="always"):
        edges.append(PlanEdge(source=source, target=target, condition=condition))

    parsed = node("pdf_parse", "failed" if f.status == "FAILED" else "completed")
    ocr = node("ocr", "failed" if f.ocr_failed_pages else "completed" if f.ocr_pages else "skipped")
    gate = node("complexity_estimate", "completed")
    edge(parsed, ocr)
    edge(ocr, gate)

    checks = []
    gates = [gate]
    if not f.incomplete:
        for attempt in range(p.max_attempts):
            if attempt:
                gate = node("model_escalation")
                gates.append(gate)
                edge(checks[-1], gate, "recoverable_and_eligible")
            extract = node("invoice_extract")
            evidence = node("evidence_validation")
            financial = node("financial_validation")
            edge(gate, extract, "eligible_within_limits")
            edge(extract, evidence)
            edge(evidence, financial)
            checks.append(financial)

    review = node("human_review")
    end = node("terminate")
    for gate in gates:
        edge(gate, review, "blocked")
    for check in checks:
        edge(check, end, "verified")
        edge(check, review, "otherwise_unresolved")
    edge(review, end, "review_handoff")
    return dict(
        nodes=tuple(nodes), edges=tuple(edges),
        components=tuple(dict.fromkeys(n.component for n in nodes if n.state != "skipped")),
        stop_conditions=("verified", "review_handoff") if checks else ("review_handoff",),
        review_conditions=("blocked", "otherwise_unresolved") if checks else ("blocked",),
    )


def plan_invoice(document: ParsedDocument, policy: RoutingPolicy | None = None) -> ExecutionPlan:
    """Describe a possible path under the caller's existing limits. Default to no retry."""
    policy = RoutingPolicy.model_validate(policy.model_dump()) if policy is not None else RoutingPolicy()
    assessment = estimate_complexity(document)
    mode = "FIXED_MODEL" if policy.fixed_model else strategy(assessment.level)
    retry = (
        assessment.level == "MEDIUM" and mode != "FIXED_MODEL"
        and policy.allow_escalation and policy.max_attempts == 2
    )
    recommendation = ModelPolicyRecommendation(
        mode=mode, max_attempts=2 if retry else 1, allow_escalation=retry,
        max_cost=policy.max_cost, currency=policy.currency, max_seconds=policy.max_seconds,
    )
    reasons = {
        "COST_FIRST": "Prefer the lowest estimated cost among eligible models.",
        "QUALITY_FIRST": "Prefer the highest eligible tier, then the lowest estimated cost.",
        "FIXED_MODEL": "Retain the caller's fixed model.",
    }
    explanations = (reasons[mode], "The original task, model pins and policy restrictions still apply.")
    if assessment.features.incomplete:
        explanations = ("The source is incomplete. Request review without inference.",)
    elif retry:
        explanations += ("Retry once only for a recoverable validation issue on a recoverable source.",)
    else:
        explanations += ("Stop after one attempt and refer unresolved results for review.",)
    return ExecutionPlan(
        plan_id=uuid5(document.document_id, assessment.model_dump_json() + policy.model_dump_json()),
        complexity=assessment, recommendation=recommendation,
        routing_explanations=explanations, **graph(assessment.features, recommendation),
    )
