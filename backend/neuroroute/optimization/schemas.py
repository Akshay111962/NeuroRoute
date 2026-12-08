"""Contracts for the LangGraph agentic optimization workflow."""

from datetime import datetime
from decimal import Decimal
from typing import Literal, TypedDict
from uuid import UUID

from pydantic import Field

from neuroroute.core.contracts import Contract, Count, CurrencyCode, FiniteDecimal, Text

OptimizationStatus = Literal[
    "CREATED",
    "RUNNING",
    "WAITING_FOR_APPROVAL",
    "APPROVED_ADVISORY",
    "REJECTED",
    "CANCELLED",
    "FAILED",
]
OptimizationAction = Literal["APPROVE_ADVISORY", "REJECT"]


class OptimizationFinding(Contract):
    finding_id: str
    severity: Literal["INFO", "LOW", "MEDIUM", "HIGH"]
    category: Literal[
        "INSUFFICIENT_HISTORY",
        "FIXED_LARGE_OVERUSE",
        "UNPRODUCTIVE_RETRIES",
        "HIGH_REVIEW_RATE",
        "ROUTING_ELIGIBILITY_GAPS",
        "OPTIMAL_OR_BALANCED",
    ]
    summary: str
    evidence_count: Count
    denominator: Count


class PolicyRecommendation(Contract):
    recommendation_id: str
    title: str
    recommended_mode: Literal["COST_FIRST", "QUALITY_FIRST", "FIXED_MODEL"]
    allow_escalation: bool
    max_attempts: int = Field(ge=1, le=2, strict=True)
    adaptive_planning: bool = True
    rationale: str
    caveat: str
    applies_automatically: bool = False


class SimulationComparison(Contract):
    simulation_mode: Literal["COUNTERFACTUAL_SIMULATION"] = "COUNTERFACTUAL_SIMULATION"
    evaluated_executions: Count
    baseline_total_cost: FiniteDecimal | None = None
    projected_total_cost: FiniteDecimal | None = None
    projected_cost_delta: FiniteDecimal | None = None
    currency: CurrencyCode = "USD"
    cost_basis: str = "unknown"
    baseline_attempts: Count
    projected_attempts: Count
    projected_attempt_delta: int
    assumptions: list[str] = Field(default_factory=list)


class OptimizationStart(Contract):
    run_id: UUID | None = None
    include_benchmark_reference: bool = False


class OptimizationDecision(Contract):
    action: OptimizationAction
    reviewer_note: Text | None = Field(default=None, max_length=500)


class OptimizationDecisionRecord(Contract):
    run_id: str
    decided_at: datetime
    action: OptimizationAction
    status: Literal["APPROVED_ADVISORY", "REJECTED"]
    recommendation_ids: list[str]
    reviewer_note: str | None = None
    applied_to_production: bool = False


class OptimizationState(TypedDict):
    run_id: str
    status: OptimizationStatus
    current_stage: str
    include_benchmark_reference: bool
    analyzed_executions: int
    findings: list[dict]
    recommendations: list[dict]
    simulation: dict | None
    approval_required: bool
    human_decision: str | None
    reviewer_note: str | None
    applied_to_production: bool
    start_time: str
    completion_time: str | None
    error_code: str | None
