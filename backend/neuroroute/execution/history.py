"""In-process bounded execution telemetry ledger for analytics, dashboard, and optimization."""

from collections import Counter, deque
from datetime import datetime, timezone
from decimal import Decimal
from statistics import median
from threading import Lock
from typing import Literal
from uuid import UUID

from pydantic import Field

from neuroroute.core.contracts import Contract, Count, CurrencyCode, FiniteDecimal

RecordSource = Literal["api_inference", "invoice_process", "workflow", "synthetic_demo"]


class AttemptTelemetry(Contract):
    provider_id: str
    model_id: str
    routing_reason: str | None = None
    provider_outcome: str
    validation_outcome: str | None = None
    escalation_reason: str | None = None
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    cached_tokens: Count | None = None
    latency_ms: Count | None = None
    estimated_cost: FiniteDecimal | None = None
    observed_cost: FiniteDecimal | None = None
    external_api_charge: FiniteDecimal | None = None
    cost_basis: str = "unknown"
    pricing_version: str | None = None


class ExecutionRecord(Contract):
    task_id: UUID
    recorded_at: datetime
    source: RecordSource
    workload_type: str
    requested_mode: str | None = None
    effective_mode: str | None = None
    complexity_level: str | None = None
    complexity_score: Count | None = None
    selected_model: str | None = None
    provider_id: str | None = None
    final_status: str
    validation_status: str | None = None
    confidence_level: str | None = None
    retry_recommended: bool | None = None
    requires_human_review: bool = False
    workflow_id: str | None = None
    workflow_status: str | None = None
    human_decision: str | None = None
    total_attempts: Count = 0
    escalated: bool = False
    repaired: bool = False
    total_input_tokens: Count = 0
    total_output_tokens: Count = 0
    total_latency_ms: Count = 0
    currency: CurrencyCode = "USD"
    total_estimated_cost: FiniteDecimal | None = None
    total_observed_cost: FiniteDecimal | None = None
    retry_observed_cost: FiniteDecimal | None = None
    cost_basis: str = "unknown"
    simulated: bool = False
    attempts: list[AttemptTelemetry] = Field(default_factory=list)


class ProviderUsageSummary(Contract):
    model_key: str
    provider_id: str
    model_id: str
    attempts: Count
    completed_attempts: Count
    failed_attempts: Count
    input_tokens: Count
    output_tokens: Count
    avg_latency_ms: float | None = None
    observed_cost: FiniteDecimal | None = None
    unknown_cost_attempts: Count = 0


class AnalyticsSummary(Contract):
    total_executions: Count
    total_attempts: Count
    status_counts: dict[str, int]
    validation_counts: dict[str, int]
    confidence_counts: dict[str, int]
    routing_mode_counts: dict[str, int]
    workflow_status_counts: dict[str, int]
    human_decision_counts: dict[str, int]
    escalation_count: Count
    repair_count: Count
    review_required_count: Count
    total_input_tokens: Count
    total_output_tokens: Count
    avg_latency_ms: float | None = None
    median_latency_ms: float | None = None
    simulated_total_cost: FiniteDecimal
    estimated_live_total_cost: FiniteDecimal
    retry_total_cost: FiniteDecimal
    unknown_cost_executions: Count
    simulated_cost_per_accepted: FiniteDecimal | None = None
    provider_billing_performed: bool = False
    currency: CurrencyCode = "USD"
    models: list[ProviderUsageSummary] = Field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sum_optional(values: list[Decimal | None]) -> Decimal | None:
    if not values or any(v is None for v in values):
        return None
    return sum(values, Decimal(0))


def _confidence_from_trace(trace: dict) -> tuple[str | None, bool | None]:
    attempts = trace.get("attempts") or []
    for entry in reversed(attempts):
        ver = entry.get("verification")
        if isinstance(ver, dict):
            return ver.get("level"), ver.get("retry_recommended")
    ver = trace.get("verification")
    if isinstance(ver, dict):
        return ver.get("level"), ver.get("retry_recommended")
    return None, None


class ExecutionHistory:
    """Thread-safe bounded in-memory telemetry store. Stores zero raw invoice text or secrets."""

    def __init__(self, capacity: int = 200):
        self._capacity = max(1, capacity)
        self._records: deque[ExecutionRecord] = deque(maxlen=self._capacity)
        self._lock = Lock()

    def clear(self) -> None:
        with self._lock:
            self._records.clear()

    def append(self, record: ExecutionRecord) -> None:
        with self._lock:
            for idx, existing in enumerate(self._records):
                if (
                    existing.task_id == record.task_id
                    or (record.workflow_id and existing.workflow_id == record.workflow_id)
                ):
                    self._records[idx] = record
                    return
            self._records.append(record)

    def record_inference(self, completion) -> ExecutionRecord:
        provider_id = completion.provider_id
        model_id = completion.model_id
        attempt = AttemptTelemetry(
            provider_id=provider_id,
            model_id=model_id,
            routing_reason="Explicit inference request",
            provider_outcome="completed",
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            latency_ms=completion.latency_ms,
            external_api_charge=Decimal(0) if provider_id == "ollama" else None,
            cost_basis="unknown",
        )
        record = ExecutionRecord(
            task_id=completion.request_id,
            recorded_at=_now(),
            source="api_inference",
            workload_type="inference",
            requested_mode="DIRECT",
            effective_mode="DIRECT",
            selected_model=f"{provider_id}:{model_id}",
            provider_id=provider_id,
            final_status="COMPLETED",
            total_attempts=1,
            total_input_tokens=completion.input_tokens or 0,
            total_output_tokens=completion.output_tokens or 0,
            total_latency_ms=completion.latency_ms or 0,
            cost_basis="unknown",
            simulated=False,
            attempts=[attempt],
        )
        self.append(record)
        return record

    def record_routed(
        self,
        outcome: dict,
        *,
        source: RecordSource = "invoice_process",
        workflow_id: str | None = None,
        workflow_status: str | None = None,
        human_decision: str | None = None,
        simulated: bool = False,
    ) -> ExecutionRecord:
        trace = outcome["trace"]
        policy = trace.get("routing_policy")
        requested_mode = getattr(policy, "mode", None) if not isinstance(policy, dict) else policy.get("mode")
        adaptive = trace.get("adaptive") or {}
        effective_mode = adaptive.get("effective_mode") or requested_mode
        raw_attempts = trace.get("attempts") or []
        attempts: list[AttemptTelemetry] = []
        for item in raw_attempts:
            basis = item.get("cost_basis") or "unknown"
            if simulated and item.get("observed_cost") is not None:
                basis = "simulated_tariff"
            attempts.append(
                AttemptTelemetry(
                    provider_id=item["provider_id"],
                    model_id=item["model_id"],
                    routing_reason=item.get("routing_reason"),
                    provider_outcome=item["provider_outcome"],
                    validation_outcome=item.get("validation_outcome"),
                    escalation_reason=item.get("escalation_reason"),
                    input_tokens=item.get("input_tokens"),
                    output_tokens=item.get("output_tokens"),
                    cached_tokens=item.get("cached_tokens"),
                    latency_ms=item.get("latency_ms"),
                    estimated_cost=item.get("estimated_cost"),
                    observed_cost=item.get("observed_cost"),
                    external_api_charge=item.get("external_api_charge"),
                    cost_basis=basis,
                    pricing_version=item.get("pricing_version"),
                )
            )
        confidence_level, retry_rec = _confidence_from_trace(trace)
        selected_model = trace.get("selected_model")
        provider_id = selected_model.split(":", 1)[0] if selected_model and ":" in selected_model else None
        total_observed = trace.get("total_observed_cost")
        retry_cost = _sum_optional([a.observed_cost for a in attempts[1:]]) if len(attempts) > 1 else Decimal(0)
        if len(attempts) <= 1:
            retry_cost = Decimal(0)
        overall_basis = "unknown"
        if total_observed is not None:
            overall_basis = "simulated_tariff" if simulated else "observed_usage_estimate"
        record = ExecutionRecord(
            task_id=trace["task_id"],
            recorded_at=trace.get("end_time") or _now(),
            source=source,
            workload_type=trace.get("workload_type", "invoice"),
            requested_mode=requested_mode,
            effective_mode=effective_mode,
            complexity_level=adaptive.get("complexity_level"),
            complexity_score=adaptive.get("complexity_score"),
            selected_model=selected_model,
            provider_id=provider_id,
            final_status=trace["final_status"],
            validation_status=trace.get("validation_status"),
            confidence_level=confidence_level,
            retry_recommended=retry_rec,
            requires_human_review=bool(trace.get("requires_human_review", False)),
            workflow_id=workflow_id,
            workflow_status=workflow_status,
            human_decision=human_decision,
            total_attempts=trace.get("total_attempts", len(attempts)),
            escalated=len(attempts) > 1,
            repaired=len(attempts) > 1 and trace.get("validation_status") == "VERIFIED",
            total_input_tokens=sum(a.input_tokens or 0 for a in attempts),
            total_output_tokens=sum(a.output_tokens or 0 for a in attempts),
            total_latency_ms=trace.get("total_latency_ms") or 0,
            currency=trace.get("currency", "USD"),
            total_estimated_cost=trace.get("total_estimated_cost"),
            total_observed_cost=total_observed,
            retry_observed_cost=retry_cost,
            cost_basis=overall_basis,
            simulated=simulated,
            attempts=attempts,
        )
        self.append(record)
        return record

    def list_records(self, limit: int = 100) -> list[ExecutionRecord]:
        with self._lock:
            items = list(self._records)
        items.reverse()
        return items[: max(1, limit)]

    def summarize(self) -> AnalyticsSummary:
        with self._lock:
            items = list(self._records)

        status_counts: Counter[str] = Counter()
        validation_counts: Counter[str] = Counter()
        confidence_counts: Counter[str] = Counter()
        routing_mode_counts: Counter[str] = Counter()
        workflow_status_counts: Counter[str] = Counter()
        human_decision_counts: Counter[str] = Counter()
        latencies: list[int] = []
        model_buckets: dict[str, dict] = {}

        simulated_cost = Decimal(0)
        estimated_live_cost = Decimal(0)
        retry_cost = Decimal(0)
        unknown_cost_executions = 0
        simulated_accepted = 0
        escalations = 0
        repairs = 0
        reviews = 0
        total_attempts = 0
        total_in = 0
        total_out = 0

        for r in items:
            status_counts[r.final_status] += 1
            if r.validation_status:
                validation_counts[r.validation_status] += 1
            if r.confidence_level:
                confidence_counts[r.confidence_level] += 1
            if r.effective_mode:
                routing_mode_counts[r.effective_mode] += 1
            if r.workflow_status:
                workflow_status_counts[r.workflow_status] += 1
            if r.human_decision:
                human_decision_counts[r.human_decision] += 1
            latencies.append(r.total_latency_ms)
            total_attempts += r.total_attempts
            total_in += r.total_input_tokens
            total_out += r.total_output_tokens
            if r.escalated:
                escalations += 1
            if r.repaired:
                repairs += 1
            if r.requires_human_review:
                reviews += 1

            if r.total_observed_cost is None:
                unknown_cost_executions += 1
            elif r.simulated:
                simulated_cost += r.total_observed_cost
                if r.final_status == "ACCEPTED":
                    simulated_accepted += 1
            else:
                estimated_live_cost += r.total_observed_cost

            if r.retry_observed_cost is not None and r.escalated:
                retry_cost += r.retry_observed_cost

            for a in r.attempts:
                key = f"{a.provider_id}:{a.model_id}"
                bucket = model_buckets.setdefault(
                    key,
                    dict(
                        model_key=key,
                        provider_id=a.provider_id,
                        model_id=a.model_id,
                        attempts=0,
                        completed_attempts=0,
                        failed_attempts=0,
                        input_tokens=0,
                        output_tokens=0,
                        latencies=[],
                        observed_cost=Decimal(0),
                        has_cost=False,
                        unknown_cost_attempts=0,
                    ),
                )
                bucket["attempts"] += 1
                if a.provider_outcome == "completed":
                    bucket["completed_attempts"] += 1
                else:
                    bucket["failed_attempts"] += 1
                bucket["input_tokens"] += a.input_tokens or 0
                bucket["output_tokens"] += a.output_tokens or 0
                if a.latency_ms is not None:
                    bucket["latencies"].append(a.latency_ms)
                if a.observed_cost is not None:
                    bucket["observed_cost"] += a.observed_cost
                    bucket["has_cost"] = True
                else:
                    bucket["unknown_cost_attempts"] += 1

        models = [
            ProviderUsageSummary(
                model_key=b["model_key"],
                provider_id=b["provider_id"],
                model_id=b["model_id"],
                attempts=b["attempts"],
                completed_attempts=b["completed_attempts"],
                failed_attempts=b["failed_attempts"],
                input_tokens=b["input_tokens"],
                output_tokens=b["output_tokens"],
                avg_latency_ms=round(sum(b["latencies"]) / len(b["latencies"]), 2)
                if b["latencies"]
                else None,
                observed_cost=b["observed_cost"] if b["has_cost"] else None,
                unknown_cost_attempts=b["unknown_cost_attempts"],
            )
            for b in sorted(model_buckets.values(), key=lambda x: (-x["attempts"], x["model_key"]))
        ]

        return AnalyticsSummary(
            total_executions=len(items),
            total_attempts=total_attempts,
            status_counts=dict(status_counts),
            validation_counts=dict(validation_counts),
            confidence_counts=dict(confidence_counts),
            routing_mode_counts=dict(routing_mode_counts),
            workflow_status_counts=dict(workflow_status_counts),
            human_decision_counts=dict(human_decision_counts),
            escalation_count=escalations,
            repair_count=repairs,
            review_required_count=reviews,
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            avg_latency_ms=round(sum(latencies) / len(latencies), 2) if latencies else None,
            median_latency_ms=round(float(median(latencies)), 2) if latencies else None,
            simulated_total_cost=simulated_cost,
            estimated_live_total_cost=estimated_live_cost,
            retry_total_cost=retry_cost,
            unknown_cost_executions=unknown_cost_executions,
            simulated_cost_per_accepted=(
                (simulated_cost / Decimal(simulated_accepted)).quantize(Decimal("0.000001"))
                if simulated_accepted > 0
                else None
            ),
            provider_billing_performed=False,
            currency="USD",
            models=models,
        )
