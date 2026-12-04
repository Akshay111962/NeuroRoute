import json
from datetime import date
from decimal import Decimal
from time import perf_counter_ns

from neuroroute.routing.contracts import Catalog, Model, RoutingPolicy, Task


def cost(model, inputs=None, outputs=None, ms=None, cached=None, upper=False):
    p = model.pricing
    if not p or not (p.effective <= date.today() <= p.valid_through and p.verified <= date.today()):
        return None
    if p.method == "runtime":
        if ms is not None and p.per_second is not None:
            return p.fixed_charge + p.per_second * ms / 1000
        return None
    if None in (inputs, outputs, p.input_per_million, p.output_per_million):
        return None
    rate = p.input_per_million
    discount = Decimal(0)
    if p.cached_per_million is not None:
        if upper:
            rate = max(rate, p.cached_per_million)
        elif cached is not None:
            discount = cached * (rate - p.cached_per_million)
    return p.fixed_charge + (rate * inputs + p.output_per_million * outputs - discount) / 1000000


def decide(task: Task, policy: RoutingPolicy, catalog: Catalog, engine, tried=(), reserved=Decimal(0)):
    start = perf_counter_ns()
    size = sum(len(msg.content.encode()) + 64 for msg in task.messages)
    if task.response_schema is not None:
        size += len(json.dumps(task.response_schema).encode())
    inputs = size + 256
    outputs = min(task.expected_tokens or task.max_tokens, task.max_tokens)
    candidates = []
    ranked = []
    for m in catalog.models:
        adapter = engine.adapters.get(m.provider_id)
        p = m.pricing
        local = m.location == "local"
        context = min(m.context_window, 16384) if local else m.context_window
        estimate = cost(m, inputs, outputs, m.observed_latency_ms)
        # Reserve the entire enforced context for input, plus the entire output cap.
        bound = cost(m, context, task.max_tokens, upper=True) if p and p.bounded_tariff and not local else None
        structured = policy.require_structured or task.response_schema is not None
        reasons = [reason for excluded, reason in (
            (not m.enabled or m.available is False or not adapter or not adapter.enabled, "unavailable"),
            (m.key in tried, "already_attempted"),
            (not tried and policy.initial_model and m.key != policy.initial_model, "initial_model"),
            (task.workload not in m.workloads, "workload"),
            (policy.allowed_models is not None and m.key not in policy.allowed_models, "model_policy"),
            (policy.allowed_providers is not None and m.provider_id not in policy.allowed_providers, "provider_policy"),
            (policy.fixed_model and m.key != policy.fixed_model, "fixed_model"),
            (not set(policy.required_capabilities).issubset(m.capabilities), "capabilities"),
            (structured and (task.response_schema is None or not m.structured or not adapter
                             or not adapter.supports_schema(m.model_id)), "structured_output"),
            (inputs + task.max_tokens > context or task.max_tokens > m.maximum_output_tokens, "token_limit"),
            (not local and (task.local_only or policy.privacy == "local_only" or not policy.allow_cloud), "privacy"),
            (not local and policy.max_cost is None, "cloud_requires_budget"),
            (m.tier < policy.minimum_tier, "tier"),
            (p and p.currency != policy.currency, "currency"),
            (estimate is None and not policy.allow_unknown_cost, "unknown_price"),
            (policy.max_cost is not None and bound is None, "unbounded_cost"),
            (policy.max_cost is not None and bound is not None and bound + reserved > policy.max_cost, "budget"),
        ) if excluded]
        candidate = dict(model=m.key, provider_id=m.provider_id, model_id=m.model_id, excluded=reasons,
                         tier=m.tier, estimated_cost=estimate, maximum_cost=bound,
                         currency=p.currency if p else None, pricing_version=p.version if p else None,
                         expected_latency_ms=m.observed_latency_ms)
        candidates.append(candidate)
        if not reasons:
            pref = policy.preferred_fallbacks if tried else []
            rank = (-m.tier if policy.mode == "QUALITY_FIRST" else 0,
                    estimate is None, estimate or Decimal(0),
                    pref.index(m.key) if m.key in pref else len(pref), m.key)
            ranked.append((rank, m, candidate))
    _, model, selected = min(ranked) if ranked else (None, None, None)
    reason = {"QUALITY_FIRST": "Highest configured workload tier, then lowest known estimate",
              "COST_FIRST": "Lowest known estimate, unknown costs last",
              "FIXED_MODEL": "Explicit model"}[policy.mode]
    return model, dict(selected=selected, candidates=candidates, reason=reason if model else "No eligible model",
                       input_estimate="UTF-8 bytes plus framing margin", estimated_input_tokens=inputs,
                       expected_output_tokens=outputs, maximum_output_tokens=task.max_tokens,
                       latency_us=(perf_counter_ns() - start) // 1000)
