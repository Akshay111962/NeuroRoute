# NR-020.4 — Paired invoice benchmark

**SIMULATION — NO LIVE PROVIDER INFERENCE.**

## Finding

Adaptive and static cascade both matched the same 23 of 28 invoices as fixed large at 12.28% lower simulated usage cost. Adaptive made 10 high-tier calls versus 26 for fixed large, but took 7.78 ms longer per invoice on average inside the pipeline. The cost interval includes zero. These data show no incremental cost or quality advantage over static cascade, and no evidence of actual monetary savings.

## Reproduce

From the repository root, install the existing benchmark extra with `python -m pip install -e ".[benchmark]"`. If the pilot data are absent, run `python -m neuroroute.benchmarking generate` once. Use a fresh output folder for each run.

```powershell
$env:NEUROROUTE_OCR_MODE = "disabled"
python -m neuroroute.benchmarking dry-run --config configs/adaptive-benchmark.json
python -m neuroroute.benchmarking mock --config configs/adaptive-benchmark.json --out artifacts/benchmarks/nr0204
python -m neuroroute.benchmarking score --out artifacts/benchmarks/nr0204
```

The final command rescores saved predictions without executing models. The raw records and journal contain synthetic predictions and remain local. The Markdown, CSV and JSON summaries omit invoice values. The run directory also contains the manifest, experiment and scoring snapshots, raw result digest, paired comparisons and latency, quality, cost and adaptive metrics.

## Experimental controls

The verified `invoice-v1-seed-8007` manifest contains 36 synthetic PDFs. Eight form the development split. All 28 test PDFs, including two image-only scans, entered one repetition per strategy. The runner checked PDF and annotation hashes and the scorer checked identical document/repetition pairs and source hashes. Demo fixtures 14, 15 and 17 were already public. The split is held out from planner tuning but cannot be called wholly unseen. The annotated fields and rows come from the synthetic generator.

- Manifest SHA-256 `52b4e163f1ffefc25964dc075e10b7b8e3c1a80e98b3f32b1c0f1a8ad0fc9e40`
- Recorded raw SHA-256 `4f370bf088b2cf4d3e1b4ef71a8190b32bec3cc7d8d9a967d1c0dc14674a9faf`. Timings and execution IDs change on replay.
- Seed 8007 shuffles strategy order for each document. Each arm shares one parsed source, prompt, response schema and validator. OCR was disabled to avoid model dependencies. Both unreadable scans went to review before inference in every arm.
- The original four arms remain the default. Only `include_adaptive=true` enables the fifth. It rejects cloud, live, private and local-provider execution. The catalog label `groq` points exclusively to the mock adapter. No planner, validator, MCP contract or mock behavior changed.
- The call bound is documents × repetitions × sum of policy attempt ceilings. This run allowed 196 calls, reserved at most 16.05632 synthetic USD and made 150 calls over 140 trials. Additional fixed arms contribute their own ceilings. Existing authorization, spending limits, timeouts and journaling remain in force.

## Results

Amounts are simulated USD based on observed mock usage, including unsuccessful calls. Match requires agreement with all scored annotations. Per correct includes the cost of failures. The last column gives local pipeline p50 / p95 in milliseconds.

| Strategy | Ranking and attempts | Exact matches | Field match | Reviews | Total cost | Per invoice | Per correct | Pipeline |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | Fixed large, one | 23 | 92.14% | 5 | 0.047260 | 0.001688 | 0.002055 | 17.95 / 24.37 |
| Cost first | Cheapest eligible, one | 16 | 89.64% | 12 | 0.023398 | 0.000836 | 0.001462 | 18.06 / 30.15 |
| Static cascade | Cost first, up to two | 23 | 92.14% | 5 | 0.041458 | 0.001481 | 0.001803 | 21.27 / 39.37 |
| Quality first | Highest eligible tier, one | 23 | 92.14% | 5 | 0.047260 | 0.001688 | 0.002055 | 16.36 / 27.26 |
| Adaptive NeuroRoute | Planner ranking and confidence checks, up to two | 23 | 92.14% | 5 | 0.041458 | 0.001481 | 0.001803 | 21.19 / 51.89 |

All arms had row precision 100%, recall 92.86% and F1 0.9630. Arithmetic passed on 26 documents and was unknown on two. No false acceptances or unscorable verifications occurred. No reviewed extraction was fully correct. Cost first required seven more reviews than the other arms.

Adaptive processed six LOW and twenty MEDIUM invoices, all with fixture-small first. No assessed invoice was HIGH. Two invoices lacked usable text. Two LOW and eight MEDIUM invoices escalated. Seven second calls repaired the extraction, three failed. Successful second calls cost 0.013110 in total. All ten cost 0.018060, or 0.002580 per successful repair including failed retries.

Final confidence was HIGH on 23, LOW on three and UNKNOWN on two. No matched confidence stop occurred. Attribution requires identical first models and predictions, a source-conflict veto and an observed static retry. Separate development tests exercise this veto and the HIGH-tier switch. Neither explains the cost difference here.

## Pairing and accounting

[Google ML evaluation guidance](https://docs.cloud.google.com/architecture/guidelines-for-developing-high-quality-ml-solutions) and [dataset splitting guidance](https://developers.google.com/machine-learning/crash-course/overfitting/dividing-datasets) motivate preserving the split and disclosing prior exposure. [SciPy bootstrap documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html) describes resampling aligned observations together. NeuroRoute retains its dependency-free percentile method, averaging paired trial differences within documents before drawing 2,000 document resamples with seed 8007. Intervals are withheld below ten documents.

| Adaptive minus fixed large | Mean | 95% interval |
|---|---:|---:|
| Usage per invoice, synthetic USD | −0.0002072 | [−0.0005295, +0.0001014] |
| Document match, percentage points | 0 | [0, 0] |
| Review, percentage points | 0 | [0, 0] |
| Pipeline latency, ms | +7.78 | [+3.88, +12.16] |

Identical matches yield a degenerate interval on this sample. This does not prove general equivalence. The cost direction is uncertain beyond the sample. Adaptive end-to-end p50 / p95 was 1070.07 / 1302.36 ms including shared preprocessing, compared with 1067.77 / 1301.86 ms for fixed large. Mock provider duration is truncated to whole milliseconds and frequently reads zero.

Usage estimates reconcile token counts with frozen tariffs. Forecast cost, provider bills and external API charges have separate fields. Missing measurements, uncertain billing or incompatible providers, methods, versions, locations, currencies or cost bases suppress combined usage comparisons. Provider breakdowns retain compatible subtotals. Missing trials, truncated attempts or inconsistent snapshots invalidate rescoring. A zero external charge does not price local hardware or human review.

[Precision, recall and F1](https://scikit-learn.org/stable/modules/model_evaluation.html) use exact row matches, incorrect predictions and missing rows. Review counts distinguish correct from incorrect extractions sent to a human. These counts do not measure human decisions or labor.

## Limits and future evaluation

NR-021.1 adds a native DocILE reader for independent evaluation preparation. Its fixture tests establish reader behavior. Real-data verification remains **ACCESS_PENDING**. [Dataset contract and mapping assessment](NR-021.1-docile-dataset-adapter.md)

One scripted run on 28 invoices cannot establish production accuracy, latency, confidence calibration or savings. A future evaluation needs independently annotated, authorized unseen documents with difficult layouts, OCR and conflicting evidence, consent for live providers, measured usage, current tariffs and review effort. [DocILE](https://docile.rossum.ai/) is a potential source of field and row annotations subject to access and suitability checks. No external data or models were downloaded.
