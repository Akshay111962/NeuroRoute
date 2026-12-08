# NeuroRoute Final Verification Evidence

**Verification Date:** 8 December 2026 (`2026-12-08`)  
**Branch:** `feature/NR-021-confidence-risk-coverage` (base commit `0c5123551ea295c6a70fee817b08179aa5c30934`)  
**Environment:** Windows 11 (`D:\NeuroRoute\.venv`), Python 3.13.5, pytest 9.1.0

---

## 1. Post-Final-Code-Edit Verification Runs

Executed after all MVP implementation edits (`execution/history.py`, `optimization/`, `dashboard/`, `api/dashboard.py`, `mvp.py`, opt-in MCP analytics, and `test_mvp_dashboard_optimization.py`):

| Check | Command | Observed Result | Scope & Boundary |
|---|---|---|---|
| **Full Backend Regression Suite** | `.\.venv\Scripts\python.exe -m pytest -q backend/tests` | **477 passed in 70.94s (0:01:10)**, exit `0`, 0 failed, 0 skipped | Covers all 473 baseline tests + 4 new MVP/dashboard/optimization/MCP-analytics tests using synthetic fixtures, mocked providers (`Mock` / HTTPX MockTransport), temporary SQLite grant stores, and simulated Auth0 issuer. |
| **Dependency Consistency** | `.\.venv\Scripts\python.exe -m pip check` | **No broken requirements found**, exit `0` | Confirms all installed `.venv` packages satisfy `pyproject.toml` pins without introducing new dependencies. |
| **NR-019 Streamable HTTP MCP Demo** | `.\.venv\Scripts\python.exe -m neuroroute.hackathon demo all` | Exit `0`, `transport: streamable-http`, 2 tools (`neuroroute_demo_list_scenarios`, `neuroroute_demo_run_scenario`) | Reproduced `low_cost_success` (`COMPLETED`, `VERIFIED`, 1 attempt, `0.000862` sim USD), `escalation_success` (`COMPLETED`, `VERIFIED`, 2 attempts, `0.003185` sim USD), `human_review` (`WAITING_FOR_REVIEW`, `REVIEW_REQUIRED`, 2 attempts, `0.002844` sim USD); `provider_billing_performed=False`. |
| **Live Loopback Dashboard 3-Scenario + Optimization Check** | Temporary `uvicorn` server on `127.0.0.1:8765` | HTTP `200` on `/dashboard`, `/api/v1/dashboard/overview`, `/api/v1/analytics/summary`, all 3 demo endpoints, workflow resume, and optimization start/resume | Verified Scenario 1 (`0.000862` USD, 1 attempt), Scenario 2 (`0.003185` USD, 2 attempts), Scenario 3 (`0.002844` USD -> `HUMAN_ACCEPTED` without re-inference), and `APPROVED_ADVISORY` (`applied_to_production=False`). |

---

## 2. Read-Only System & Pre-Edit Integration Checks (2026-12-07)

| Check | Command | Observed Result | Notes |
|---|---|---|---|
| **PostgreSQL Integration Collection** | `.\.venv\Scripts\python.exe -m pytest --collect-only -q integration` | **20 tests collected in 5.02s** | Not executed locally on Windows because no local PostgreSQL/Docker cluster was started per RAM constraints; verified in CI on Ubuntu 24.04 (`493` total in NR-021.2 CI run `47759217005`). |
| **DocILE Preflight** | `.\.venv\Scripts\python.exe -m neuroroute.benchmarking docile-preflight --root artifacts/datasets/docile --split val --limit 3` | Exit `1`, `{"status": "ACCESS_PENDING", "errors": {"ACCESS_PENDING": 1}, "inspected": 0}` | Confirms independent DocILE cohort is absent/unauthorized. |
| **NR-021.3 Preregistration Integrity** | `Get-FileHash -Algorithm SHA256 docs/decisions/NR-021.3-confidence-ablation-preregistration.md` | `ffc3e170b7ee3a44f0edc394d199c3e9a340123436db76a815200a70e5b91b36` | Exact match preserved without modification. |

---

## 3. Historical & CI Evidence (Pre-MVP Additions)

- **NR-021.2 CI (`0c51235`, run `47759217005`):** 493 passed (`backend/tests` + `integration`) in 21.78s on Ubuntu 24.04 / PostgreSQL 16.16.
- **NR-020.4 Pilot (`artifacts/benchmarks/nr0204/` + `nr0212/`):** 28 synthetic test invoices (`invoice-v1-seed-8007`); `Fixed large`, `Quality first`, `Static cascade`, and `Adaptive` all achieved 23/28 exact matches (92.14% field match, 0 false acceptances); `Static cascade` and `Adaptive` spent `0.041458` simulated USD vs `0.047260` for `Fixed large`.
- **NR-018 Supabase CI Closeout (`45d210b`, run `47615618130`):** 66 pgTAP assertions across 6 tenant-owned tables, real private Supabase Storage PDF upload/overwrite-denial/anonymous-denial/cleanup, and 353 regression tests passed.
- **NR-003 Real CPU OCR Smoke:** `PP-OCRv6_small_det`/`rec` recognized 3 synthetic lines (`Total USD 42.50`) in 14.732s end-to-end on CPU.

---

## 4. Untested / Blocked Scope

- Live Ollama and Groq extraction/routing (no local Ollama daemon, no `qwen3.5:2b`/`4b` tags, no `GROQ_API_KEY`).
- Independent DocILE or private-cohort NR-021.3.3 ablation (0/8 gates passed).
- Live external MCP assistant hosts (Codex suspended under NR-014/NR-015).
- Live Auth0 tenant / hosted Supabase production project / GPU OCR (`gpu:0`).
