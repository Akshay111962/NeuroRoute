"""Immutable, data-only contracts. A plan never grants execution authority."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator

from neuroroute.core.contracts import Contract, Count, CurrencyCode
from neuroroute.documents.schemas import Confidence, ExtractionStatus
from neuroroute.routing.contracts import Money

Level = Literal["LOW", "MEDIUM", "HIGH"]
Component = Literal[
    "pdf_parse", "ocr", "complexity_estimate", "invoice_extract", "evidence_validation",
    "financial_validation", "model_escalation", "human_review", "terminate",
]
Condition = Literal[
    "always", "eligible_within_limits", "blocked", "verified", "recoverable_and_eligible",
    "otherwise_unresolved", "review_handoff",
]


class Frozen(Contract):
    model_config = ConfigDict(frozen=True, revalidate_instances="always")


class ComplexityFeatures(Frozen):
    page_count: Count
    character_count: Count
    characters_per_page: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    status: ExtractionStatus
    incomplete: bool
    native_pages: Count
    ocr_pages: Count
    ocr_failed_pages: Count
    ocr_disabled_pages: Count
    ocr_min_confidence: Confidence | None
    ocr_unscored_pages: Count
    warning_count: Count
    tables: Count
    rows: Count
    table_ended: bool
    closed_layout: bool
    tax_exclusive: bool
    currency_markers: Count
    missing_headers: tuple[str, ...]
    repeated_headers: Count

    @model_validator(mode="after")
    def source_gate(self):
        if not self.incomplete and (
            self.status != ExtractionStatus.TEXT_EXTRACTED or not self.page_count
            or not self.character_count or self.warning_count or self.ocr_failed_pages
        ):
            raise ValueError("Unusable source must be marked incomplete")
        return self


class ComplexityEstimate(Frozen):
    version: Literal["invoice-v1"] = "invoice-v1"
    level: Level
    score: Count
    features: ComplexityFeatures
    reasons: tuple[str, ...]


class ModelPolicyRecommendation(Frozen):
    mode: Literal["COST_FIRST", "QUALITY_FIRST", "FIXED_MODEL"]
    max_attempts: Annotated[int, Field(strict=True, ge=1, le=2)]
    allow_escalation: bool
    max_cost: Money | None
    currency: CurrencyCode
    max_seconds: Annotated[float, Field(gt=0, le=300)]


class PlanNode(Frozen):
    component: Component
    state: Literal["completed", "skipped", "failed", "planned"] = "planned"


class PlanEdge(Frozen):
    source: Count
    target: Count
    condition: Condition

    @model_validator(mode="after")
    def forward(self):
        if self.target <= self.source:
            raise ValueError("Plan edges must point forward")
        return self


class ExecutionPlan(Frozen):
    plan_id: UUID
    workload: Literal["invoice"] = "invoice"
    complexity: ComplexityEstimate
    recommendation: ModelPolicyRecommendation
    nodes: Annotated[tuple[PlanNode, ...], Field(max_length=12)]
    edges: Annotated[tuple[PlanEdge, ...], Field(max_length=18)]
    components: tuple[Component, ...]
    stop_conditions: tuple[Condition, ...]
    review_conditions: tuple[Condition, ...]
    routing_explanations: tuple[str, ...]

    @model_validator(mode="after")
    def bounded_plan(self):
        from .complexity import assess
        from .planner import graph, strategy

        c, p = self.complexity, self.recommendation
        if c != assess(c.features):
            raise ValueError("Assessment differs from versioned rules")
        if p.mode not in (strategy(c.level), "FIXED_MODEL"):
            raise ValueError("Invalid recommendation")
        if p.allow_escalation != (p.max_attempts == 2) or (
            p.allow_escalation and (c.level != "MEDIUM" or p.mode == "FIXED_MODEL")
        ):
            raise ValueError("Invalid retry policy")
        # Exact templates reject dangling references and paths bypassing checks.
        for field, expected in graph(c.features, p).items():
            if getattr(self, field) != expected:
                raise ValueError("Invalid invoice plan structure")
        return self
