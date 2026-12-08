# Known Limitations, Unverified Integrations, and Blocked Work

This document records all verified gaps, hardware constraints, blocked evaluations, and remaining production requirements for NeuroRoute as of **2026-12-07**.

---

## 1. Blocked Independent Evaluation (`NR-021.3.2` — 0 of 8 Gates Passed)

The independent confidence-veto ablation study preregistered in [NR-021.3-confidence-ablation-preregistration.md](decisions/NR-021.3-confidence-ablation-preregistration.md) (SHA-256 `ffc3e170b7ee3a44f0edc394d199c3e9a340123436db76a815200a70e5b91b36`) is **BLOCKED** and `NR-021.3.3` remains on hold:

1. **Dataset Authorization:** Neither `artifacts/datasets/docile/` (`docile-preflight` -> `ACCESS_PENDING`) nor `private-invoices/` is present, and no written research/reannotation rights reference exists.
2. **Dataset Compatibility:** No approved exact-value/row-matching protocol bridges DocILE KILE/LIR labels (`document_id`, `amount_total_gross`/`amount_due`, unannotated header `discount`/`shipping_charges`) to NeuroRoute's financial exact-match contract.
3. **Ground Truth:** Zero blinded duplicate annotations, third-person adjudications, or frozen scorable `Truth` manifests exist.
4. **Installed Generative Models (`qwen3.5:2b`, `qwen3.5:4b`):** Listed as candidate tags in `configs/local.json` only. Neither model is installed or digest-verified locally.
5. **Local Inference Runtime:** No Ollama server executable/cache, TCP port `11434` listener, or `vLLM` runtime is installed on this host. (Cached `all-MiniLM-L6-v2` is an embedding encoder and cannot generate invoice JSON.)
6. **Hardware Memory Headroom:** Windows 11 host (i5-13420H, 16 GiB physical / 15.65 GiB OS-visible RAM, RTX 2050 4,096 MiB VRAM) recorded **3.46 GiB free physical RAM** at `2026-12-07 17:17 IST` (~17.03 GiB committed), below the 4–5 GiB headroom target for a short-context quantized 2B model alongside OS/OCR/Python overhead.
7. **Cost Basis:** `policy.max_cost` is not enforceable for local models (`unbounded_cost`), and no comparable local compute tariff or whole-machine energy boundary is frozen.
8. **Unresolved Confidence Causality:** On the 28-document NR-020.4/NR-021.2 scripted simulation, Adaptive and Static Cascade achieved identical quality (23/28) and simulated cost (`0.041458` USD), with 0 `MEDIUM` and 0 `UNKNOWN`-with-prediction observations.

---

## 2. Unverified Live Integrations

- **Live Ollama & Live Groq Inference:** Adapters (`LocalOllama`, `GroqCloud`) are verified with mocks and HTTPX MockTransport only. Live model structured-output adherence, extraction accuracy, latency, and real provider billing remain unmeasured.
- **GPU OCR (`gpu:0`):** Selective CPU OCR (`PP-OCRv6_small` + `pypdfium2`) passed real CPU smoke in NR-003 (14.732 s); `gpu:0` requires a separately provisioned GPU Paddle runtime and remains unverified.
- **External MCP Assistant Hosts (Codex / ChatGPT / Claude):**
  - Codex integration remains **suspended** (`NR-014` / `NR-015`): offline diagnostics on both `0.173.0-alpha.4.1` and stable `0.174.0` declared `functions.exec` and `collaboration.spawn_agent` despite disabled flags, leaving nested/delegated tool permissions and real human prompt/denial enforcement unverified.
  - Real ChatGPT / Claude remote MCP OAuth flows (`NR-019`–`NR-021` of the NR-016 roadmap) have not been executed.
- **Live Auth0 & Hosted Supabase:**
  - `NR-017` JWT verification passed offline against temporary signing keys and a simulated issuer; live Auth0 tenant/CIMD registration and `validate_token_resource=True` are untested.
  - `NR-018` persistence, forced RLS (66 pgTAP assertions), and private Storage passed on a disposable GitHub Actions Supabase stack (`45d210b`), not on a hosted production Supabase project. Local Docker/Supabase on this laptop previously exhausted RAM (~1.2 GiB free with heavy paging).

---

## 3. Architectural & Production Readiness Gaps

- **In-Process Local State:** `DocumentStore` (8 docs, 600s TTL), `WorkflowService` (8 workflows, 600s TTL), `ExecutionHistory` (200 entries), and `OptimizationService` (16 runs) are process-local in-memory structures in local mode and reset on restart.
- **Remote Portal & Remote MCP (`NR-016` Roadmap):** No browser upload/review UI for authenticated remote users, no remote workflow start/resume API routes, and no 4-tool authenticated remote `/mcp` resource server exist yet.
- **Operational Hardening (from `NR-018-security-review.md`):**
  - Database and Supabase Storage commits are not cross-system atomic; cleanup relies on immutable keys and bounded worker sweeps.
  - No immediate JWT revocation prior to token expiry + skew.
  - No tenant quotas, malware/AV scanning on PDFs, production backup/restore drills, or automated audit retention schedule.
  - No customer billing system, React/TypeScript SPA, dynamic LangGraph synthesis, conditional RAG, multimodal routing, or calibrated probabilities (`quality/` remains a placeholder package).
