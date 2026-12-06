# NR-020.1 — Advisory invoice planning

This milestone adds an estimator and a declarative plan generator. Nothing dispatches a plan. The existing invoice API, routing engine, LangGraph workflow and two NR-019 MCP tools keep their previous behavior.

## Decision

- Fixed rules are cheap and auditable. Combining several observable features lets a single warning outweigh many ordinary pages. Version `invoice-v1` uses this approach without training, model calls or new dependencies.
- [BEST-Route, ICML 2025](https://proceedings.mlr.press/v267/ding25d.html) studies how difficulty and quality targets affect model choice and sample count. NeuroRoute adopts the question of when more computation is justified. Its single optional retry depends on a concrete validation failure.
- A learned classifier could estimate the risk of failure for each candidate. Eight synthetic development invoices cannot support reliable fitting and evaluation. [Probability calibration](https://scikit-learn.org/stable/modules/calibration.html) would require a representative independent calibration set and evaluation of predicted against observed frequencies. The score here is neither a probability nor a confidence estimate.
- [LangGraph Graph API](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/graph-api.mdx) separates nodes from conditional transitions. Data-only templates can later inform that workflow without generating Python or accepting tools from a document. A two-day build and CPU-only hardware favor this approach. Cost and quality constraints remain with the existing router.

## Features and scoring

`estimate_complexity(document)` accepts a bounded parser result. It uses page text, statuses, extraction methods, confidence and warning counts. The existing `Source` index supplies table boundaries, rows, recognized labels, tax basis and distinct currency marks. Coverage uses the validator’s `REQUIRED` set. A detected currency mark counts toward coverage. Coverage measures presence only. It cannot verify values.

Add each triggered weight once. Character count and mean characters per page are descriptive only. The report includes the feature values, score, level, ordered contributions and version. It contains no raw excerpts, warning strings, metadata, annotations or model outputs.

| Weight | Trigger |
|---:|---|
| 5 each | Incomplete source, any missing required header |
| 3 each | Repeated header, more than one currency marker, OCR confidence missing on any recognized page or minimum page confidence below 0.90 |
| 2 each | Multiple pages, multiple invoice rows, ambiguous table, unrecognized layout, any OCR text |
| 1 | No explicit tax-exclusive indicator |

A source is incomplete if pages are missing, blank, out of order, partially extracted, inconsistent with counters, or accompanied by warnings or OCR failures. A table is ambiguous unless exactly one headed table has rows and a recognized subtotal boundary. A page confidence is the parser’s OCR summary. Currency symbols and codes can refer to the same currency and unfamiliar layouts can score too highly.

## Thresholds and policy ceilings

| Score | Level | Advisory ranking | Maximum path |
|---|---|---|---|
| 0–1 | LOW | Lowest eligible estimate | One attempt |
| 2–4 | MEDIUM | Lowest eligible estimate | Two attempts only if the existing policy permits escalation and two attempts |
| 5+ | HIGH | Highest eligible tier, then cost | One attempt, or immediate review for incomplete input |

The development split contains eight generated PDFs. Cases 0 and 4 scored 0. Case 1 scored 4 for two pages and two rows. Cases 2, 3, 5 and 6 scored 2 for multiple rows. Scan 7, parsed without recognition, went directly to review. A controlled missing invoice number scored 5, as did a one-row OCR invoice with unknown confidence. These checks support the proposed thresholds as structural examples only. No held-out results or profitability claims drove the thresholds.

## Execution plan

```python
from neuroroute.adaptive import plan_invoice
from neuroroute.routing.contracts import RoutingPolicy

# document is an existing ParsedDocument. Use the caller's actual policy.
plan = plan_invoice(document, RoutingPolicy())
print(plan.complexity.reasons, plan.recommendation)
```

The default policy is local-only and permits one attempt. Calling without a policy cannot grant a retry. A fixed model remains fixed. The recommendation copies the cost ceiling, currency and deadline without increasing them. An absent price ceiling stays absent. It grants no cloud access.

Nodes use an allowlist of nine components. PDF and OCR nodes record history. OCR can be completed, failed or skipped, never planned. One failed page dominates the document-level OCR state. Edges reference zero-based node offsets.

1. PDF, OCR and complexity assessment lead to an eligibility check. An incomplete source has only a review path.
2. Eligible execution leads through extraction, source evidence and financial validation. Verification terminates the plan.
3. A recoverable result on a recoverable source may escalate once if another model qualifies within the remaining limits. The retry repeats both checks. A financial contradiction does not justify another call.
4. Blocked or otherwise unresolved paths hand off to human review. Termination after handoff ends automated work without accepting the invoice.

The retry is unrolled. Validation compares the plan with the complete template for its assessment and recommendation, rejecting cycles, dangling references, bypasses and missing termination edges. The plan ID derives deterministically from the document UUID, assessment and policy. It is a correlation ID, never an approval or integrity proof.

## Security and NR-020.2 boundary

Plans contain no executable callbacks. They cannot select a provider, change an allowlist, read another document or grant access. The original task and policy remain authoritative. Future integration must regenerate the plan internally against the current document version and policy. Never reconstruct a policy from the recommendation or trust a client-supplied plan.

NR-020.2 would apply only the ranking preference and tighter retry limits after checking explicit model pins, local-only flags, privacy, provider/model allowlists, capabilities, structured output, price reservations and remaining time. Reuse the invoice processor’s source-recoverability and contradiction checks. Test real execution against fixed baselines before claiming a quality, cost or latency benefit. Conditional retrieval, multimodal routing and calibrated confidence remain outside this milestone.

## Verification

The branch workflow runs both adaptive suites and the unchanged NR-019 demo suite, then all backend and PostgreSQL integration tests and `pip check` on a standard Ubuntu runner. [GitHub Actions results](https://github.com/Akshay111962/NeuroRoute/actions/workflows/nr020-planner.yml?query=branch%3Afeature%2FNR-020-adaptive-inference-planner)
