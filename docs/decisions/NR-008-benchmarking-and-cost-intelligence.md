# NR-008 · Benchmarking and cost intelligence

## Finding

The cascade matched the fixed baseline on the same 24 of 28 held-out synthetic invoices. It corrected eight invoice numbers missed by cost-first routing. Four remained missing under both simulated models. The apparent cost difference is uncertain. Use this pilot to exercise the measurement workflow. It establishes no savings, accuracy or latency for live models.

## Held-out pilot · 2026-12-04

Four strategies × 28 documents × two repetitions yielded 224 tasks and 248 simulated attempts. The repeated predictions were identical. PDF processing, local CPU OCR, routing, validation and timing were real. All model behavior, token counts and USD-denominated prices were scripted. Quality-first picked the same configured tier as the fixed baseline.

| Strategy | Correct trials | Field match | Review | Fixture cost | Fixture cost per correct | Pipeline p50 / p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Fixed large | 48/56 | 98.57% | 14.29% | 0.101612 | 0.002117 | 22.93 / 30.11 |
| Cost-first | 32/56 | 95.71% | 42.86% | 0.050274 | 0.001571 | 23.64 / 32.09 |
| Cascade | 48/56 | 98.57% | 14.29% | 0.093486 | 0.001948 | 26.48 / 53.78 |
| Quality-first | 48/56 | 98.57% | 14.29% | 0.101612 | 0.002117 | 22.73 / 29.97 |

All strategies matched 140 item rows over 56 trials and passed the independent arithmetic check. No false verifications were observed. The cascade repaired 16 of 24 escalated trials. Its second attempts cost 0.043212 fixture units in total. Cost-first reduced simulated cost by 50.52% but lost 28.57 percentage points of document match. Its paired 95% interval for that difference was −46.43 to −14.29 points.

Cascade cost averaged 8.00% below fixed. The 95% interval for cascade minus fixed mean cost per trial was −0.000473 to +0.000178 fixture units. It includes zero. Matched outcomes were identical document by document, giving a degenerate [0, 0] sample interval. This does not prove equivalence on unseen documents. Cost-first and cascade were Pareto-efficient on mean cost and exact match. Review and latency matter separately.

Two held-out pages used OCR successfully. Thirty used native text. Shared parsing and OCR dominated end-to-end p95, about 44.5 seconds. Cascade median routing overhead was 570.5 µs and median validation time was 2.96 ms. Inference timing here measures an in-process mock.

## Research and scope

- [DocILE](https://docile.rossum.ai/) and its [paper](https://arxiv.org/abs/2302.05658) separate field extraction and line-item recognition. This pilot scores values and complete rows. It does not reproduce official localization scores.
- [Invoice extraction evaluation](https://arxiv.org/abs/2510.15727) motivates comparison with annotated values. NR-005 verification remains separate from reference correctness.
- [MLPerf Inference](https://mlcommons.org/benchmarks/inference-datacenter/) motivates explicit scenarios and timing boundaries. These serial trials are not MLPerf results or throughput tests.
- [Reproducible LLM evaluation](https://www.turing.ac.uk/sites/default/files/2025-11/towards_reproducible_llm_evaluation.pdf) motivates uncertainty reporting. We chose fixed seeds and paired document resampling to avoid treating repeated trials as independent documents.
- [OpenTelemetry GenAI metrics](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-metrics.md) informs separation of call duration and token usage. No telemetry collector or external judge receives the data.

## Dataset and access

[Reproduction commands](../../README.md#reproduce-the-pilot) use the optional Pillow 13.0.0 extra for raster pages and existing pypdf for deterministic PDF construction. Version invoice-v1-seed-8007 has 36 PDFs, including three scans, with 8 development and 28 test documents. Varying parties, dates, currency, rates, charges, row order and page breaks exercise supported layouts. The answer key precedes rendering and is never supplied to inference. Some dimensions correlate by construction. These simple layouts cannot represent deployment traffic.

The manifest binds each ID to SHA-256 hashes of the PDF and annotation. The pilot manifest digest was `52b4e163f1ffefc25964dc075e10b7b8e3c1a80e98b3f32b1c0f1a8ad0fc9e40`. Loading checks selected files, duplicates and split membership. New datasets and runs require new folders. Preserve a trusted manifest separately for stronger provenance.

DocILE publicly requires a research access request. The linked form's complete agreement was inaccessible during review. No authorization, commercial license or redistribution rights are assumed. No external dataset was downloaded. Authorized researchers can use `benchmarking.dataset.import_docile(root, version, samples, authorized=True)` with local PDF paths named by DocILE ID, independently reviewed `Truth` objects and dev/test assignments. Preserve official splits. This adapter requires manual mapping and adjudication of annotations. Use only suitable invoice samples. Cloud execution is blocked for external data. SROIE was not used.

## Experiments and safeguards

The [pilot configuration](../../configs/pilot.json) designates the baseline before evaluation. `additional_fixed` accepts other catalog keys. All strategies use the same preprocessing result, prompts, schema, temperature, output cap and NR-005 tolerance. Strategy order is shuffled reproducibly per trial. QUALITY_FIRST uses configured tiers only. The mock translates source labels and deliberately omits invoice numbers on multiples of seven for both models and multiples of three for the cheaper one. The fixture provider uses the Groq registry key but constructs no Groq client.

Use `dry-run` before execution. `mock` and `live` must match the configuration mode. Live mode requires an operator catalog and explicit baseline. Local execution checks installed models via the existing Ollama adapter. Live cloud additionally requires `--allow-cloud`, a Groq credential, a decimal-string `spending_cap`, and current bounded tariffs. PDF bytes must match regenerated original synthetic samples. A bounded run cannot use unbounded local infrastructure estimates. Worst-case calls include both cascade attempts. Reservation uses the largest candidate bound times the worst-case call count. The run stops on uncertain cloud accounting. Provider and tariff assumptions from NR-007 still apply.

Ctrl+C or the configured timeout stops further work. A dispatched call may still incur charges. A local journal keeps trial starts and completed records. Interrupted runs cannot produce complete paired comparisons. Never publish journals or raw predictions containing private text. Store external data under the ignored dataset root and outputs under the ignored artifacts root.

## Scoring and statistics

- Document exact match requires ten headers including shipping and every item row. Dates are typed ISO calendar dates. Vendor and item descriptions ignore case and repeated whitespace. Invoice numbers preserve case and punctuation. Decimal amounts must match exactly in the correct currency. Ground-truth monetary totals must fit the currency quantum. Unit prices retain sub-minor precision.
- Header counts distinguish correct absence, omission, incorrect prediction, false positive and unscorable truth. A null annotation requires explicit optional status. Unknown currency or ambiguous annotations prevent a document pass. Exact-match denominators include all trials. Missing output cannot earn document credit.
- Rows use order-independent multiset matching with duplicate multiplicity. An incorrect row counts as one unmatched prediction and one unmatched reference. Precision, recall and F1 pool matched rows. Reordered rows can pass. There is no partial row credit.
- Independent arithmetic checks cover supported exclusive summaries, simple row products with half-up rounding and complete sums. Uncertain comparisons remain null. A correct total cannot compensate for an incorrect identifier.
- False acceptance counts incorrect or partial results among scorable NR-005 verified trials. Unscorable verifications are tracked separately. Escalation success requires a second-attempt reference match after a first-attempt miss. Status, provider failures, exclusion counts, reviews, output variability and attempts are recorded.
- Cost sums all attempts, including failures. One unknown component makes its corresponding total unknown. Savings require compatible usage-based estimates in one currency and a positive baseline. Billed, expected and observed costs remain separate. Local external charges can be zero while compute cost is unknown. Preprocessing and review costs are excluded.
- Timing summaries include mean, sample standard deviation, range, median and nearest-rank p95. End-to-end adds the shared preprocessing duration to each pipeline trial. OCR duration covers measured pages. First versus subsequent model calls are proxies for warm state. Ollama load, prefill and decode times are recorded when supplied. Host CPU and OCR device are captured. Record model hardware and memory in `hardware_notes` if independently available.
- Paired differences average repetitions per document before 2,000 bootstrap resamples with seed 8007. Percentile 95% intervals require ten distinct documents. These intervals describe this sample. No population or significance claim follows.

## Outputs and verification

Experiment snapshots record code, input, prompt and schema hashes, provider tariffs, policies, runtime versions and settings. Scoring snapshots identify scoring code and raw predictions separately. Offline rescoring checks completeness and source consistency. CSV and JSON metrics support the Markdown comparison. Full artifacts remain local.

The final focused test run passed 13 cases in 12.73 s. The complete backend passed 192 in 35.08 s. Dependency checks passed. The pilot was rescored offline after adding cost intervals and independent row arithmetic without repeating inference or OCR. [Branch history](https://github.com/Akshay111962/NeuroRoute/commits/feature/NR-008-benchmarking-cost-intelligence)
