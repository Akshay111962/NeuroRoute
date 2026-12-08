"""Deterministic execution-history analysis, policy recommendation, and counterfactual simulation."""

from decimal import Decimal
import json
from pathlib import Path

from neuroroute.execution.history import ExecutionHistory, ExecutionRecord
from neuroroute.optimization.schemas import (
    OptimizationFinding,
    PolicyRecommendation,
    SimulationComparison,
)

NR0204_COMPARISON = Path(__file__).resolve().parents[3] / "artifacts/benchmarks/nr0204/comparison.json"


def _load_benchmark_note() -> dict | None:
    if not NR0204_COMPARISON.is_file():
        return None
    try:
        data = json.loads(NR0204_COMPARISON.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        return None
    return None


def analyze_executions(
    history: ExecutionHistory, *, include_benchmark_reference: bool = False
) -> tuple[list[OptimizationFinding], list[PolicyRecommendation], SimulationComparison]:
    records: list[ExecutionRecord] = history.list_records(limit=200)
    summary = history.summarize()
    n = summary.total_executions
    findings: list[OptimizationFinding] = []
    recommendations: list[PolicyRecommendation] = []

    if n == 0:
        findings.append(
            OptimizationFinding(
                finding_id="opt-insufficient-history",
                severity="INFO",
                category="INSUFFICIENT_HISTORY",
                summary="No runtime executions have been recorded yet in this process.",
                evidence_count=0,
                denominator=0,
            )
        )
        recommendations.append(
            PolicyRecommendation(
                recommendation_id="rec-collect-baseline",
                title="Run synthetic or authorized baseline workload before tuning policies",
                recommended_mode="COST_FIRST",
                allow_escalation=True,
                max_attempts=2,
                adaptive_planning=True,
                rationale=(
                    "Enable COST_FIRST with bounded 2-attempt adaptive escalation once baseline executions "
                    "are recorded so low-complexity tasks avoid unnecessary high-tier calls."
                ),
                caveat="Advisory only. Requires observed runtime telemetry before operational changes.",
            )
        )
    else:
        fixed_simple = [
            r
            for r in records
            if r.effective_mode in ("FIXED_MODEL", "QUALITY_FIRST")
            and r.complexity_level in ("LOW", "MEDIUM", None)
            and r.final_status == "ACCEPTED"
            and not r.escalated
        ]
        if fixed_simple:
            findings.append(
                OptimizationFinding(
                    finding_id="opt-fixed-overuse",
                    severity="MEDIUM",
                    category="FIXED_LARGE_OVERUSE",
                    summary=(
                        f"{len(fixed_simple)} of {n} executions used FIXED_MODEL/QUALITY_FIRST on "
                        "non-HIGH complexity inputs that succeeded without escalation."
                    ),
                    evidence_count=len(fixed_simple),
                    denominator=n,
                )
            )
            recommendations.append(
                PolicyRecommendation(
                    recommendation_id="rec-cost-first-cascade",
                    title="Prefer COST_FIRST with bounded 2-attempt escalation for LOW/MEDIUM tasks",
                    recommended_mode="COST_FIRST",
                    allow_escalation=True,
                    max_attempts=2,
                    adaptive_planning=True,
                    rationale=(
                        "Route LOW/MEDIUM tasks to the lowest-cost eligible model first and escalate once "
                        "only on recoverable validation or provider failures."
                    ),
                    caveat="Retain VERIFIED validation as sole acceptance gate and respect privacy/budget pins.",
                )
            )

        unproductive_retries = [r for r in records if r.escalated and not r.repaired]
        if unproductive_retries:
            findings.append(
                OptimizationFinding(
                    finding_id="opt-unproductive-retries",
                    severity="MEDIUM",
                    category="UNPRODUCTIVE_RETRIES",
                    summary=(
                        f"{len(unproductive_retries)} of {summary.escalation_count} escalated tasks "
                        "did not achieve VERIFIED repair after a second attempt."
                    ),
                    evidence_count=len(unproductive_retries),
                    denominator=max(1, summary.escalation_count),
                )
            )
            recommendations.append(
                PolicyRecommendation(
                    recommendation_id="rec-selective-confidence-review",
                    title="Preserve confidence-vetoed early human review on non-repairable failures",
                    recommended_mode="COST_FIRST",
                    allow_escalation=True,
                    max_attempts=2,
                    adaptive_planning=True,
                    rationale=(
                        "Stop retries on financial contradictions or non-recoverable sources and hand off "
                        "to human review immediately instead of spending a second attempt."
                    ),
                    caveat=(
                        "Independent causal savings of confidence veto remain unverified (NR-021.3.2 BLOCKED)."
                    ),
                )
            )

        eligibility_or_fail = [
            r for r in records if r.final_status in ("NO_ELIGIBLE_MODEL", "EXECUTION_FAILED", "DEADLINE_EXCEEDED")
        ]
        if eligibility_or_fail:
            findings.append(
                OptimizationFinding(
                    finding_id="opt-eligibility-failures",
                    severity="HIGH",
                    category="ROUTING_ELIGIBILITY_GAPS",
                    summary=(
                        f"{len(eligibility_or_fail)} of {n} executions failed model selection, dispatch, or deadline."
                    ),
                    evidence_count=len(eligibility_or_fail),
                    denominator=n,
                )
            )
            recommendations.append(
                PolicyRecommendation(
                    recommendation_id="rec-catalog-verification",
                    title="Audit model catalog capabilities, unknown-cost flags, and timeout ceilings",
                    recommended_mode="COST_FIRST",
                    allow_escalation=True,
                    max_attempts=2,
                    adaptive_planning=True,
                    rationale=(
                        "Ensure at least one eligible local model meets context/structured-output constraints "
                        "and set explicit allow_unknown_cost or max_seconds bounds."
                    ),
                    caveat="Never relax privacy flags or send unapproved data to cloud providers.",
                )
            )

        if summary.review_required_count > 0:
            findings.append(
                OptimizationFinding(
                    finding_id="opt-review-rate",
                    severity="LOW" if summary.review_required_count < max(2, n // 2) else "MEDIUM",
                    category="HIGH_REVIEW_RATE",
                    summary=(
                        f"{summary.review_required_count} of {n} executions required human review."
                    ),
                    evidence_count=summary.review_required_count,
                    denominator=n,
                )
            )

        if not findings:
            findings.append(
                OptimizationFinding(
                    finding_id="opt-balanced",
                    severity="INFO",
                    category="OPTIMAL_OR_BALANCED",
                    summary="Observed executions match current bounded routing and verification policies.",
                    evidence_count=n,
                    denominator=n,
                )
            )
        if not recommendations:
            recommendations.append(
                PolicyRecommendation(
                    recommendation_id="rec-retain-adaptive-cascade",
                    title="Retain current adaptive COST_FIRST cascade policy",
                    recommended_mode="COST_FIRST",
                    allow_escalation=True,
                    max_attempts=2,
                    adaptive_planning=True,
                    rationale="Observed tasks passed with bounded attempts and no detected retry waste.",
                    caveat="Advisory confirmation only; live policy remains unchanged.",
                )
            )

    simulation = simulate_policy_impact(
        records, include_benchmark_reference=include_benchmark_reference
    )
    return findings, recommendations, simulation


def simulate_policy_impact(
    records: list[ExecutionRecord], *, include_benchmark_reference: bool = False
) -> SimulationComparison:
    """Counterfactual simulation over observed telemetry without modifying live routing."""
    assumptions = [
        "Counterfactual simulation only; no live inference was executed.",
        "Live production routing policies remain unchanged pending explicit deployment configuration.",
    ]
    if not records:
        if include_benchmark_reference and _load_benchmark_note() is not None:
            assumptions.append(
                "Offline NR-020.4 benchmark snapshot exists on disk (simulated 28-doc cohort), "
                "but runtime history is empty."
            )
        return SimulationComparison(
            evaluated_executions=0,
            baseline_total_cost=None,
            projected_total_cost=None,
            projected_cost_delta=None,
            cost_basis="unknown",
            baseline_attempts=0,
            projected_attempts=0,
            projected_attempt_delta=0,
            assumptions=assumptions,
        )

    baseline_attempts = sum(r.total_attempts for r in records)
    projected_attempts = baseline_attempts
    comparable_costs: list[Decimal] = []
    projected_costs: list[Decimal] = []
    all_simulated = all(r.simulated and r.total_observed_cost is not None for r in records)
    all_estimated = all((not r.simulated) and r.total_observed_cost is not None for r in records)

    for r in records:
        cost_val = r.total_observed_cost
        proj_val = cost_val
        # Counterfactual: unproductive second attempt avoided when retry_recommended is False
        # or source is non-recoverable.
        if r.escalated and not r.repaired and r.retry_recommended is False and len(r.attempts) > 1:
            projected_attempts -= len(r.attempts) - 1
            if cost_val is not None and r.retry_observed_cost is not None:
                proj_val = max(Decimal(0), cost_val - r.retry_observed_cost)
                assumptions.append(
                    f"Task {str(r.task_id)[:8]}: counterfactual avoids unproductive retry where retry_recommended=False."
                )
        if cost_val is not None:
            comparable_costs.append(cost_val)
        if proj_val is not None:
            projected_costs.append(proj_val)

    has_comparable_cost = len(comparable_costs) == len(records) and (all_simulated or all_estimated)
    if has_comparable_cost:
        base_sum = sum(comparable_costs, Decimal(0))
        proj_sum = sum(projected_costs, Decimal(0))
        delta = proj_sum - base_sum
        basis = "simulated_tariff" if all_simulated else "observed_usage_estimate"
    else:
        base_sum = None
        proj_sum = None
        delta = None
        basis = "unknown"
        assumptions.append(
            "Monetary delta withheld because one or more executions have unknown or mixed cost bases."
        )

    return SimulationComparison(
        evaluated_executions=len(records),
        baseline_total_cost=base_sum,
        projected_total_cost=proj_sum,
        projected_cost_delta=delta,
        currency="USD",
        cost_basis=basis,
        baseline_attempts=baseline_attempts,
        projected_attempts=projected_attempts,
        projected_attempt_delta=projected_attempts - baseline_attempts,
        assumptions=assumptions,
    )
