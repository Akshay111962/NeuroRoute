from time import perf_counter
from uuid import UUID

from pydantic import Field

from neuroroute.adaptive.planner import plan_invoice, strategy
from neuroroute.core.contracts import Contract
from neuroroute.invoices.service import INSTRUCTIONS, SCHEMA, InvoiceInputError, finish, prepare
from neuroroute.providers.base import InvalidOutput, StructuredReply
from neuroroute.providers.schemas import ProviderUsageMetadata
from neuroroute.routing.contracts import RoutingPolicy, Task
from neuroroute.routing.service import Verdict, run
from neuroroute.validation.confidence import assess_verification
from neuroroute.validation.evidence import Source
from neuroroute.validation.financial import ADJUSTMENTS
from neuroroute.validation.service import REQUIRED, validate_invoice


class ProcessRequest(Contract):
    document_id: UUID
    local_only: bool = True
    policy: RoutingPolicy = Field(default_factory=RoutingPolicy)
    max_tokens: int = Field(4096, gt=0, le=8192, strict=True)


def _apply_plan(document, policy, source, recoverable):
    plan = plan_invoice(document, policy, source=source)
    c, rec = plan.complexity, plan.recommendation
    if rec.mode != strategy(c.level, policy.mode):
        raise ValueError("Plan conflicts with the requested ranking")
    effective = RoutingPolicy.model_validate({
        **policy.model_dump(),
        "mode": rec.mode,
        "max_attempts": min(policy.max_attempts, rec.max_attempts),
        "allow_escalation": policy.allow_escalation and rec.allow_escalation,
    })
    summary = dict(
        enabled=True, status="blocked" if c.features.incomplete else "applied",
        plan_id=str(plan.plan_id), estimator_version=c.version,
        complexity_level=c.level, complexity_score=c.score, complexity_reasons=c.reasons,
        requested_mode=policy.mode, effective_mode=effective.mode,
        recommended_max_attempts=effective.max_attempts,
        allow_escalation=effective.allow_escalation,
        recoverable_source=recoverable and not c.features.incomplete,
        routing_reasons=plan.routing_explanations, components=plan.components,
    )
    return effective, summary, c.features.incomplete


def _annotate_trace(trace, summary):
    trace["adaptive"] = summary
    # No verdict exists on a blocked dispatch or a provider-level failure.
    # Annotate after routing so UNKNOWN cannot alter provider recovery.
    for entry in trace["attempts"] or [trace]:
        if "verification" not in entry:
            entry["verification"] = assess_verification(None).model_dump(mode="json")


async def process(document, body, catalog, engine, tolerance, *, on_prediction=None, adaptive: bool = True):
    issue = None
    policy = body.policy
    task = Task(workload="invoice", messages=[], response_schema=SCHEMA, max_tokens=body.max_tokens,
                local_only=body.local_only)
    try:
        prepared = prepare(document)
        if prepared[3] or any(p.warnings for p in document.pages):
            issue = "INCOMPLETE_DOCUMENT"
    except InvoiceInputError as exc:
        issue = str(exc)
    if issue:
        outcome = await run(task, policy, catalog, engine, None, issue)
        if adaptive:
            _annotate_trace(outcome["trace"], dict(enabled=True, status="blocked",
                                                  requested_mode=policy.mode, reason=issue))
        return outcome

    source = Source(document)
    mandatory = (REQUIRED - {"currency"}) | {"tax", "subtotal", "shipping_charges", "discount",
                                               "amount_paid", "balance_due"}
    recoverable = (mandatory <= source.headers.keys() and bool(source.marks)
                   and source.closed_layout and source.tax_exclusive and source.tables == 1
                   and source.end_of_table and bool(source.rows)
                   and all(len(lines) == 1 for lines in source.headers.values())
                   and not any(ADJUSTMENTS.search(s) for s in source.keys))
    if adaptive:
        try:
            policy, summary, incomplete = _apply_plan(document, policy, source, recoverable)
            if incomplete:
                issue = "INCOMPLETE_DOCUMENT"
        except Exception:
            # Planning is pre-dispatch. Never retry with a fallback policy or expose the exception.
            issue = "ADAPTIVE_PLANNING_FAILED"
            summary = dict(enabled=True, status="blocked", requested_mode=policy.mode, reason=issue)
    task = Task(workload="invoice", response_schema=SCHEMA, max_tokens=body.max_tokens,
                local_only=body.local_only, recoverable_source=recoverable,
                messages=[{"role": "system", "content": INSTRUCTIONS},
                          {"role": "user", "content": prepared[0]}])

    def validate(reply):
        usage = ProviderUsageMetadata(provider=reply.provider_id, model=reply.model_id,
                                      input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                                      model_time_ms=reply.metadata.get("model_time_ms"))
        try:
            invoice = finish(document, prepared, StructuredReply(reply.content, usage),
                             perf_counter() - reply.latency_ms / 1000)
        except InvoiceInputError:
            raise InvalidOutput() from None
        validation_start = perf_counter()
        report = validate_invoice(invoice, document, tolerance)
        validation_ms = (perf_counter() - validation_start) * 1000
        if on_prediction is not None:
            on_prediction(str(reply.request_id), invoice.fields)
        # Arithmetic failures use verified printed operands. Re-reading cannot repair the document.
        contradiction = any(c.check_type == "financial" and c.status == "FAIL" for c in report.checks)
        row_count_mismatch = len(invoice.fields.line_items or []) != len(source.rows)
        repairable = (bool(invoice.warnings) or row_count_mismatch
                      or any(c.check_type == "evidence" and c.status != "PASS"
                             or c.check_id.startswith("alignment:") for c in report.checks))
        retry = repairable and not contradiction
        verification = None
        if adaptive:
            confidence = assess_verification(report, recoverable_source=recoverable,
                                             repairable=retry, row_count_mismatch=row_count_mismatch)
            retry = retry and confidence.retry_recommended
            verification = confidence.model_dump(mode="json")
        return Verdict(report.outcome, report.outcome == "VERIFIED", retry,
                       dict(invoice=invoice, validation=report), validation_ms, verification)

    outcome = await run(task, policy, catalog, engine, validate, issue)
    if adaptive:
        _annotate_trace(outcome["trace"], summary)
    return outcome
