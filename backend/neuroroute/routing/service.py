from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from time import perf_counter
from uuid import uuid4

import anyio

from neuroroute.providers.base import Completion, Inference, InvalidOutput, ProviderError, ProviderUnavailable
from neuroroute.routing.policy import cost, decide


@dataclass
class Verdict:
    status: str
    accepted: bool
    recoverable: bool
    result: object
    validation_ms: float | None = None
    verification: dict | None = None


def now():
    return datetime.now(timezone.utc)


def total(attempts, name):
    values = [a[name] for a in attempts]
    return None if None in values else sum(values, Decimal(0))


async def run(task, policy, catalog, engine, validate: Callable[[Completion], Verdict], source_issue=None):
    start = perf_counter()
    deadline = start + policy.max_seconds
    tried, decisions, attempts = set(), [], []
    trace = dict(task_id=uuid4(), workload_type=task.workload, routing_policy=policy, start_time=now(),
                 decisions=decisions, attempts=attempts, selected_model=None, validation_status=None,
                 source_issue=source_issue, currency=policy.currency)
    status = "REVIEW_REQUIRED" if source_issue else "NO_ELIGIBLE_MODEL"
    reserved = Decimal(0)
    result = None
    for _ in range(0 if source_issue else policy.max_attempts):
        model, decision = decide(task, policy, catalog, engine, tried, reserved)
        decisions.append(decision)
        if perf_counter() >= deadline:
            status = "DEADLINE_EXCEEDED"
            break
        if not model:
            if any(c["excluded"] == ["budget"] for c in decision["candidates"]):
                status = "BUDGET_EXHAUSTED"
            break

        selected = decision["selected"]
        attempt = dict(attempt_id=uuid4(), start_time=now(), routing_reason=decision["reason"],
                       provider_id=model.provider_id, model_id=model.model_id, provider_request_id=None,
                       pricing_version=selected["pricing_version"], estimated_cost=selected["estimated_cost"],
                       maximum_cost=selected["maximum_cost"], observed_cost=None, billed_cost=None,
                       external_api_charge=Decimal(0) if model.location == "local" else None,
                       cost_basis="unknown", input_tokens=None, output_tokens=None, cached_tokens=None,
                       provider_latency_ms=None, provider_outcome="not_started", validation_outcome=None,
                       escalation_reason=None, billing_uncertain=False)
        attempts.append(attempt)
        trace["selected_model"] = model.key
        started = perf_counter()

        def before_call():
            current, recheck = decide(task, policy, catalog, engine, tried, reserved)
            attempt["recheck_us"] = recheck["latency_us"]
            if current != model or recheck["selected"] != selected:
                raise ProviderError("ELIGIBILITY_CHANGED")
            if perf_counter() >= deadline:
                raise TimeoutError()
            attempt["provider_outcome"] = "started"

        def observe(reply):
            if reply.provider_id != model.provider_id or (
                model.location == "cloud" and reply.model_id != model.model_id
            ):
                attempt.update(input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                               billing_uncertain=True)
                raise ProviderError("MODEL_MISMATCH")
            cached = reply.metadata.get("cached_tokens")
            if type(cached) is not int or not 0 <= cached <= (reply.input_tokens or 0):
                cached = None
            observed = cost(model, reply.input_tokens, reply.output_tokens,
                            reply.metadata.get("model_time_ms"), cached)
            attempt.update(provider_outcome="completed", input_tokens=reply.input_tokens,
                           load_ms=reply.metadata.get("load_ms"), decode_ms=reply.metadata.get("decode_ms"),
                           prefill_ms=reply.metadata.get("prefill_ms"),
                           output_tokens=reply.output_tokens, cached_tokens=cached, observed_cost=observed,
                           provider_latency_ms=reply.latency_ms, provider_request_id=reply.provider_request_id)
            if observed is not None:
                attempt["cost_basis"] = "observed_usage_estimate"

        recoverable = False
        status = "EXECUTION_FAILED"
        try:
            request = Inference(request_id=attempt["attempt_id"], provider_id=model.provider_id,
                                model_id=model.model_id, messages=task.messages, max_tokens=task.max_tokens,
                                response_schema=task.response_schema)
            with anyio.fail_after(max(0, deadline - perf_counter())):
                reply = await engine.execute(request, observe=observe, before_call=before_call)
                validation_start = perf_counter()
                try:
                    verdict = await anyio.to_thread.run_sync(validate, reply, abandon_on_cancel=True)
                finally:
                    attempt["quality_gate_ms"] = (perf_counter() - validation_start) * 1000
                result = verdict.result
                attempt["validation_ms"] = verdict.validation_ms
                if verdict.verification is not None:
                    attempt["verification"] = verdict.verification
                trace["result_attempt_id"] = attempt["attempt_id"]
                trace["validation_status"] = attempt["validation_outcome"] = verdict.status
                status = "ACCEPTED" if verdict.accepted else "REVIEW_REQUIRED"
                recoverable = verdict.recoverable and not verdict.accepted
        except TimeoutError:
            attempt["billing_uncertain"] = attempt["provider_outcome"] == "started"
            if attempt["provider_outcome"] != "completed":
                attempt["provider_outcome"] = "timeout"
        except InvalidOutput:
            attempt["provider_outcome"] = "invalid_output"
            recoverable = True
        except ProviderUnavailable:
            attempt["provider_outcome"] = "unavailable"
            recoverable = True
        except ProviderError as exc:
            attempt["provider_outcome"] = exc.code
            recoverable = exc.code == "RATE_LIMITED"
        if model.location == "cloud" and attempt["observed_cost"] is None:
            attempt["billing_uncertain"] = True
        attempt["latency_ms"] = round((perf_counter() - started) * 1000)
        tried.add(model.key)
        reserved += selected["maximum_cost"] or Decimal(0)
        if perf_counter() >= deadline:
            status = "DEADLINE_EXCEEDED"
            break
        if policy.max_cost is not None and (
            (attempt["observed_cost"] or 0) > selected["maximum_cost"]
            or (attempt["input_tokens"] or 0) > model.context_window
            or (attempt["output_tokens"] or 0) > task.max_tokens
        ):
            status = "BUDGET_EXHAUSTED"
            break
        if not (recoverable and task.recoverable_source and policy.allow_escalation
                and len(attempts) < policy.max_attempts and policy.mode != "FIXED_MODEL"):
            break
        attempt["escalation_reason"] = attempt["validation_outcome"] or attempt["provider_outcome"]

    trace.update(end_time=now(), final_status=status, total_attempts=len(attempts),
                 total_estimated_cost=total(attempts, "estimated_cost"),
                 total_observed_cost=total(attempts, "observed_cost"),
                 total_reserved_cost=total(attempts, "maximum_cost"),
                 total_latency_ms=round((perf_counter() - start) * 1000),
                 requires_human_review=status != "ACCEPTED")
    return dict(trace=trace, result=result)
