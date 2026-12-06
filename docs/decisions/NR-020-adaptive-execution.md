# NR-020.2 — Adaptive invoice execution

NR-020.1 generated advisory plans. NR-020.2 applies the ranking and retry limits inside invoice processing. It supersedes the [original single-attempt rules](NR-020-adaptive-inference-planner.md) for LOW and HIGH. The estimator and its `invoice-v1` weights are unchanged. Plan IDs use a new `routing-v2` prefix in their derivation to distinguish the changed policy semantics.

## Research and decision

A one-shot policy must commit to a model before seeing the answer. [BEST-Route (ICML 2025)](https://proceedings.mlr.press/v267/ding25d.html) examines selecting models and sample counts by difficulty and quality targets. [RLCascadeRouter (August 2026 preprint)](https://arxiv.org/abs/2608.15817) learns when to stop and which model to try next. A small synthetic invoice corpus cannot establish a reliable learned stopping rule. We use deterministic structural features for the initial ranking and actual validation findings to decide whether another attempt is justified. No classifier, auxiliary inference or dependency was added.

## Execution boundary

The [LangGraph Graph API](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/graph-api.mdx) supports conditional transitions. [Interrupts](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/interrupts.mdx) restart the interrupted node on resume, so dispatch remains separate from review.

1. The existing invoice preflight rejects unusable text, warnings and oversized prompts. A preflight block skips planning and returns review with no dispatch.
2. Invoice processing builds one source index and determines whether a second extraction could repair a failure. The planner reuses this index. An additional completeness failure produces a review-only plan. An unexpected planner or policy-validation failure returns `ADAPTIVE_PLANNING_FAILED` without disclosing an exception.
3. Processing copies the entire caller policy, applies the permitted mode and intersects the retry limits, then revalidates the policy. The original task still supplies the local-only flag, token ceiling and response schema.
4. The existing router selects and rechecks an eligible model, reserves cost and enforces its deadline. The invoice validator checks source evidence and financial arithmetic.
5. LangGraph continues to execute, evaluate and conditionally review or finalize. The same execution report survives review and resume. No provider nodes, MCP tools or public request fields were added.

## Ranking and recovery

| Requested mode | LOW or MEDIUM | HIGH |
|---|---|---|
| COST_FIRST | Lowest eligible cost estimate | Highest eligible tier, then lowest estimate |
| QUALITY_FIRST | Highest eligible tier, then lowest estimate | Same |
| FIXED_MODEL | Pinned model only | Pinned model only |

An initial pin still restricts the first selection. Privacy, provider/model allowlists, capabilities, structured output, minimum tier, price currency, unknown-cost handling, cost and time ceilings and preferred fallbacks remain unchanged. Planning grants no cloud access. A configured tier is an ordering preference, not a guarantee of quality.

For complete inputs the caller controls both the attempt ceiling and escalation permission. Both must allow a retry. A fixed model never escalates. The existing router also requires a recoverable source, a recoverable validation failure or recognized provider failure, an untried eligible candidate, remaining budget and time. Contradictory printed arithmetic cannot be repaired by another extraction. After a highest-tier first attempt, a fallback can have a lower tier. All attempts face the same validation rules.

## Trace

`trace.adaptive` records whether planning was applied or blocked. An applied plan includes its ID, estimator version, level, score, contributing rules, requested and effective modes, retry limits, source recoverability, explanations and possible components. An early block has only the enabled flag, status, requested mode and safe reason. No original text, invoice values, private metadata or warning messages enter the summary.

The plan describes possible paths. Consult `decisions`, `attempts`, `selected_model`, `source_issue`, `validation_status`, `final_status` and `requires_human_review` for observed execution. The routing deadline and latency start inside the router, after preprocessing and planning.

A synthetic invoice with injected OCR confidence of 0.85 scored 5. The router changed COST_FIRST to QUALITY_FIRST and dispatched fixture-large once. The validator returned VERIFIED. A fixed small model stayed pinned on the same input. No OCR engine or live provider was needed for this check.

## Static benchmark and verification

The internal keyword-only switch `adaptive=False` skips planning and preserves the original trace and policy. Every existing benchmark arm uses it, including additional fixed models. The preflight call bounds, sample integrity checks and spending caps are unchanged.

The three-invoice static replay reproduced these NR-019 results. Prices and model outputs are synthetic.

| Arm | Exact matches | Simulated USD per task |
|---|---:|---:|
| Fixed large | 2/3 | 0.001922 |
| Cost first | 1/3 | 0.000950 |
| Quality first | 2/3 | 0.001922 |
| Cascade | 2/3 | 0.002297 |

The regression suite checks that the static runner never calls the planner and retains the 40-call upper bound in the paired test. [Branch CI](https://github.com/Akshay111962/NeuroRoute/actions/workflows/nr020-planner.yml?query=branch%3Afeature%2FNR-020-adaptive-execution) runs planner and MCP tests, the full backend and PostgreSQL integration suite, and dependency checks.

## Limits

The runtime consumes policy recommendations within the existing workflow. It does not execute arbitrary graphs, estimate calibrated confidence or choose external tools. This milestone establishes model-selection behavior on synthetic inputs, with no measured savings or live-model performance claim. NR-020.4 is reserved for adaptive performance comparisons.
