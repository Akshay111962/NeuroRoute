# NR-020.3 — Verification confidence and selective stopping

## Decision

Before inference, the planner estimates document complexity to rank eligible models. After an extraction, `verification-v1` summarizes the invoice validator's checks to decide whether another extraction could help. A HIGH complexity invoice can still yield HIGH verification confidence. The two signals answer different questions.

The confidence level is ordinal. It has no percentage or calibrated probability. OCR confidence describes the recognition engine's output and cannot establish extraction correctness. The assessment consumes neither OCR scores nor model self-confidence. It adds no classifier, dependency or LLM call.

[Scikit-learn's calibration guide](https://scikit-learn.org/stable/modules/calibration.html) and [calibration curve example](https://scikit-learn.org/stable/auto_examples/calibration/plot_calibration_curve.html) compare predicted probabilities with observed outcome frequencies. NeuroRoute lacks representative, independently labeled outcomes for such calibration. [Microsoft Research on selective refinement](https://www.microsoft.com/en-us/research/publication/rethinking-llm-verification-evidence-structure-uncertainty-and-selective-refinement/) studies abstention as a reason to refine an answer. Its evaluation concerns medical reasoning. Here, an unresolved finding motivates a retry only when a new extraction could repair it. No performance result transfers to invoices.

## Verification rules

The invoice validator still checks source lines, page references, labels, row alignment, currency, dates and arithmetic. The assessment reads check categories, field paths, rule IDs and statuses. It also uses the processor's existing source recovery, extraction repair and row-count signals. It does not rerun validation.

| Level | Findings | Automated action |
|---|---|---|
| HIGH | Each required field has one passing evidence check. All reported evidence, arithmetic, alignment and consistency checks pass, with no row-count mismatch. | Stop. Accept only a VERIFIED report. Honor review even if the summary is HIGH. |
| MEDIUM | Core evidence passes, but optional evidence, alignment, consistency or checkability remains unresolved. | Consider repair only if the processor identifies an extraction problem. |
| LOW | Required evidence is missing, unsupported or ambiguous, a core item field is unresolved, the row count differs, verified currency conflicts with the source, or arithmetic fails. | Consider repair only for a recoverable extraction. Financial contradictions always stop. |
| UNKNOWN | No validation, or insufficient evidence or financial checks to assess. | No confidence-based retry. A known arithmetic contradiction still takes precedence. |

Required fields come from the validator's `REQUIRED` set. Optional fields absent from both the source and extraction do not count against confidence. Row tax rates are optional. The validator emits a quantity-times-price finding for each extracted row and a separate alignment warning only for unaligned or reused source rows. The assessment counts rows without that warning as aligned. An aligned row may still lack evidence for an operand. A missing row triggers a separate mismatch reason.

Financial totals count all emitted arithmetic checks, including NOT_CHECKABLE. The checks cover quantity times price, the subtotal, net total and unpaid balance. NOT_CHECKABLE is not an arithmetic contradiction. A financial FAIL on verified operands, conflicting printed currencies, reversed verified dates or a sign warning prevents another extraction even if another field was omitted.

## Retry and acceptance boundary

A HIGH or UNKNOWN signal cannot request extraction repair. MEDIUM or LOW can recommend it only for an unresolved, repairable extraction with a recoverable source. Recommendations are independent of dispatch permission. A fixed model or an exhausted attempt limit can therefore stop execution even when `retry_recommended` is true.

The router still checks the caller's escalation permission, attempt limit, source recoverability, model pins, eligibility, privacy, remaining cost and deadline. Only a VERIFIED validation outcome can authorize acceptance. An unresolved validation result goes to review. Budget or deadline failures retain their original statuses. Provider-level recovery from rate limits, unavailability and invalid outputs remains separate. LangGraph review resumes from the saved result without repeating inference.

## Trace and privacy

The generic `Verdict.verification` is optional. The router copies it to the completed attempt without interpreting invoice fields. Adaptive invoice processing annotates unvalidated attempts with UNKNOWN after routing. If no attempt exists, the UNKNOWN summary appears directly under `trace.verification`. The provider outcome, escalation reason, final status and human-review flag remain authoritative.

The immutable summary contains only a version, level, four passed/total pairs, a retry flag and fixed reason codes. It never copies explanations, paths, excerpts, financial values, customer details or document metadata. The two NR-019 demo tools keep their original response contracts. Static benchmarks bypass confidence assessment and keep their former recovery rules.

## Observed synthetic example

| Attempt | Required | Evidence | Financial | Alignment | Level | Repair recommended |
|---|---:|---:|---:|---:|---|---|
| fixture-small | 5/6 | 28/29 | 7/7 | 4/4 | LOW | Yes |
| fixture-large | 6/6 | 29/29 | 7/7 | 4/4 | HIGH | No |

The second extraction recovered the missing required field. The validator returned VERIFIED and the router stopped after two calls. In a separate test, reversed printed dates prevented a second call despite a missing field. The result required review. All four static strategies reproduced their prior cost and quality rows on the three-invoice replay.

## Limits and verification

Source agreement cannot detect an error already in the source or prove that a transaction is legitimate. Calibration with independent labels, real-model evaluation and measured cost comparisons remain future work. Cost savings remain unproven.

Run `python -m pytest -q backend/tests/test_adaptive_confidence.py` for the synthetic confidence tests. [Branch CI](https://github.com/Akshay111962/NeuroRoute/actions/workflows/nr020-planner.yml?query=branch%3Afeature%2FNR-020-adaptive-confidence) also runs the existing planner, routing, workflow, MCP, static benchmark and PostgreSQL suites and checks dependencies.
