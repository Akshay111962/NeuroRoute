# NR-009 · Local evaluation readiness

## Live result · BLOCKED

The Windows 11 machine has an Intel i5-13420H, 15.65 GiB RAM (4.12 GiB available at preflight), NVIDIA RTX 2050 with 4 GiB VRAM, driver 610.91 and Intel UHD graphics. Approximately 32.3 GiB were free on the home drive and 65.8 GiB on the project drive. NVML exposed a cumulative device energy counter and an idle power reading of 6.482 W. Neither measures an inference.

No local Ollama installation, responding server, model cache or private invoice directory was found. Zero models and zero independently annotated invoices were evaluated. Disagreements, accuracy, latency, energy per invoice and monetary savings remain unmeasured. No weights were downloaded. NR-008 remains simulation evidence only.

## Operator setup

[Ollama tags](https://ollama.com/library/qwen3.5/tags) list 2B and 4B weights around 2.7–3.1 GB and 3.3–4.0 GB. Select these candidates before considering 9B. Weights alone understate memory requirements. Context buffers and CPU offload can exhaust available memory. Close other applications. Compatibility requires a successful smoke run.

Install [Ollama for Windows](https://ollama.com/download/windows). Set OLLAMA_NO_CLOUD=1 and OLLAMA_MAX_LOADED_MODELS=1 for the server and restart it. Use only a trusted loopback server. Download manually if approved.

```powershell
ollama pull qwen3.5:2b
ollama pull qwen3.5:4b
python -m pip install -e ".[test,benchmark,local-eval]"
python -m neuroroute.benchmarking.local dry-run
python -m neuroroute.benchmarking.local preflight
```

[Config](../../configs/local.json) lists exactly two tags, smaller first. Dry-run checks metadata and data without generation. Preflight adds one synthetic invoice warm-up per model when both are eligible. Only the explicit `python -m neuroroute.benchmarking.local live` action can run the selected cohort. It repeats preflight. Use --config and --data for alternate local paths. Reports are under artifacts/nr009 in unique run folders. Missing inputs never trigger dataset substitution.

## Private records

Obtain written permission for local evaluation. Minimize and redact unnecessary identifiers before hashing the PDF. Keep originals, authorizations, labels and final truth in access-controlled private-invoices storage. Git exclusions are no substitute for filesystem permissions. Target at least 20 samples and preferably 30–50.

Give two independent annotators separate folders and only the minimized source. Do not show predictions, routes or the other annotation. Freeze both submissions before comparison. Each Annotation records a pseudonymous annotator, document ID, timezone-aware timestamp, blinded attestation and labels by Truth field name. Each FOUND label requires its original literal, quote and one-based page. Include real boxes where available. Use NOT_FOUND or AMBIGUOUS explicitly. Label rows using paths such as line_items[0].amount. Mark unannotated rows explicitly.

Use disagreements(a, b) to list differences. A human adjudicator reviews the PDF and records a rationale per conflict in resolutions or marks unresolved paths and ambiguous truth. Approval binds both annotations, adjudication, permission reference, minimized PDF SHA-256 and normalized Truth. The program cannot authenticate people, verify legal rights or enforce blindness. The adjudicator is responsible for correct normalization and completeness. Unresolved cases cannot enter the scored private cohort.

```python
from pathlib import Path
from neuroroute.benchmarking.annotations import Approval, import_private
print(Approval.model_json_schema())
root = Path("private-invoices")
samples = [(root/"authorized"/"001.pdf", root/"annotations"/"adjudicated"/"001.json", "test")]
import_private(root/"frozen", "private-v1", samples)
```

Permissions and checksums are rechecked per document. Keep raw results private. Removing an approval blocks subsequent preflights. Revocation cannot recall work already dispatched.

## Other cohorts

[FATURA](https://zenodo.org/records/8261508) supplies synthetic images from 50 templates under CC BY 4.0. Attribute the dataset and disclose image conversion. import_fatura accepts images, manually mapped official Truth, template IDs and split labels. Use the official template-disjoint split. Select samples with documented core fields and currency. Mark unsupported headers and rows unannotated. Set cohort to FATURA-8261508 for a separate experiment. No dataset was downloaded. DocILE remains restricted.

## Method

The [Ollama API](https://docs.ollama.com/api), [Python client](https://github.com/ollama/ollama-python) and [structured outputs](https://docs.ollama.com/capabilities/structured-outputs) support discovery, model preflight and typed chat. Discovery checks version, tags, digest, size, context, quantization and remote markers. Weight fit is a rough lower bound. The adapter checks the digest before dispatch. Only Ollama is registered.

Reuse NR-008 preprocessing and scoring. Compare fixed smaller, fixed larger and NR-007 cascade with an explicit smaller initial candidate. All use identical prompts and validation, temperature zero, seed 8007, thinking disabled and two-minute keep-alive. Model residency before dispatch is a proxy. Load time is recorded separately. Warm-ups are excluded. Trials rotate strategy order. Up to ten documents sampled round-robin by currency, row availability and template receive up to three total trials. The primary report uses each document once. Supplemental variability uses all trials. Bootstrap intervals use documents. Treat small cohorts as exploratory.

Raw attempts retain available token counts, nanosecond durations, tokens per second and sampled utilization and memory peaks. [NVML](https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html) device 0 energy deltas cover all GPU processes during the adapter call. Polling every 250 ms can miss peaks. Host RAM is system-wide. GPU electricity estimates require an explicit gpu_tariff_per_kwh and use Decimal millijoules divided by 3,600,000,000. CPU energy and total infrastructure cost are unknown. No standalone monetary COST_FIRST comparison is warranted.

[Verification](../implementation-status.md) · [NR-009 branch history](https://github.com/Akshay111962/NeuroRoute/commits/feature/NR-009-live-local-evaluation)
