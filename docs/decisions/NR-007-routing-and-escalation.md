# NR-007 · Routing and quality gates

## Design

[LLMRouterBench](https://aclanthology.org/2026.findings-acl.1881/), [Cluster, Route, Escalate](https://arxiv.org/abs/2606.27457), and [Smart Model Routing](https://arxiv.org/abs/2611.15911) motivate evaluating cost alongside task outcomes and reserving additional calls for potentially recoverable problems. Our implementation uses deterministic constraints and a workload callback. It needs no trained classifier, historical dataset, or inference to choose a model. Research results do not establish NeuroRoute savings.

## Setup

Set `NEUROROUTE_ROUTING_CATALOG=routing.local.json` in the local environment and restart. The default catalog is empty. Replace the example tag, limits and source with verified details of an installed local model. Never include secrets. The catalog configures routing only. Manual inference and extraction retain their own settings and permissions.

```json
{"models":[{
  "provider_id":"ollama","model_id":"replace-with-installed-tag","location":"local",
  "workloads":["invoice"],"tier":1,"source":"operator configuration",
  "context_window":16384,"maximum_output_tokens":4096,"structured":true
}]}
```

Send the recent document ID to `POST /api/v1/invoices/process`. For this unpriced local model, explicitly allow unknown cost. For fixed selection use `mode: FIXED_MODEL` and `fixed_model` equal to the provider, a colon and the model tag.

```json
{"document_id":"d8f1f530-3102-4e10-8daa-5925ff27d692","local_only":true,
 "policy":{"mode":"COST_FIRST","allow_unknown_cost":true,"allow_escalation":true,"max_attempts":2}}
```

A successful response contains `result.invoice`, `result.validation` and `trace`. The trace links the last validated result to its attempt, even if a later attempt failed. The result is null when no attempt produced a validated extraction. No trace is persisted.

## Eligibility and pricing

Model entries specify workload permissions, capability source, tier, context and output limits, enabled and available flags and optional pricing. Provider configuration and [Groq strict schema support](https://console.groq.com/docs/structured-outputs) remain authoritative. Input estimates count UTF-8 bytes including the schema plus 256 framing tokens and 64 per message. Expected output defaults to the maximum. These are conservative heuristics. Expected latency stays unknown unless the operator supplies observed_latency_ms for comparable work.

COST_FIRST orders known estimates before unknown costs. QUALITY_FIRST prioritizes configured workload tier, then cost. Tiers express operator judgment. Fallback preferences break ties before the lexical provider and model key. FIXED_MODEL never cascades. Every exclusion is recorded.

Cloud routing requires a Groq key, local_only=false, privacy=cloud_permitted, allow_cloud=true, max_cost and a current bounded tariff. These permissions apply to this request. The caller supplies document classification. Use trusted callers and keep the service local. Selected page text goes to Groq when authorized.

Attach a pricing object to each model with version, source, currency, effective, verified and valid_through dates in ISO format. Verify [Groq rates and limits](https://console.groq.com/docs/models) against actual account terms. For method=tokens set input_per_million, output_per_million and any cached_per_million or fixed_charge as decimal strings. Set bounded_tariff=true only if the configured context is a provider-enforced upper bound and the tariff covers all applicable charges. No prices ship with the service.

Strict budgets reserve the entire context at the higher input rate plus the full output cap and fixed charge for every attempt, including failures. Unused reservations are retained. This can exclude affordable requests. Bounds depend on accurate operator data and provider enforcement. Different currencies are never combined. Time-based local cost has no enforceable runtime bound and is excluded from strict budgets.

Local external API charge is zero. Infrastructure cost stays unknown without method=runtime and per_second. Expected cost also needs observed latency. Actual usage estimates use [Ollama duration](https://docs.ollama.com/api/usage) or cloud token counts including reported cached tokens. Missing cache counts use the standard rate. Observed cost means a tariff estimate from observed usage. Billed cost remains unknown. A missing attempt cost makes its corresponding task total unknown.

## Escalation and limits

The generic runner accepts a workload validator. Invoice preparation happens once. NR-005 VERIFIED is the sole acceptance gate. Incomplete pages stop before inference. Missing printed inputs, unsupported layouts and contradictions among verified printed amounts cannot justify another call. Missing extraction fields on an otherwise supported source, invalid output, rate limits and unavailable providers can justify one distinct alternative. Both escalation permission and two allowed attempts are required. Authentication errors and ambiguous timeouts stop execution.

The monotonic deadline covers routing, provider queueing, inference and validation after document preparation. Cancellation cannot guarantee remote work stops. Eligibility is checked again before dispatch. The trace separates decision microseconds, adapter latency and task latency. ACCEPTED does not establish authenticity, ground truth or payment authorization.

[Verification record](../implementation-status.md) · [Feature branch history](https://github.com/Akshay111962/NeuroRoute/commits/feature/NR-007-cost-aware-routing)
