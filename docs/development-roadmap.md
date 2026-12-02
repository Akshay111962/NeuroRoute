# Development roadmap

| Stage | Status | Deliverable |
| --- | --- | --- |
| NR-001 foundation | See [implementation status](implementation-status.md) | Module boundaries, contracts, local service, and isolated verification |
| NR-002 PDF intake | Verified | Bounded PDF upload, native text extraction, page status, and transient processing |
| NR-003 local OCR | Verified on CPU | Selective scanned-page recognition, evidence blocks, and explicit fallback states |
| Candidate next task | Planned | Agree on invoice field and source-evidence acceptance criteria using parsed synthetic documents |
| Extraction baseline | Planned | Measure a single extraction path against the agreed examples before optimizing cost |
| Evaluation and measurement | Planned | Record verified outcomes, failed attempts, usage, cost, and elapsed time per task |
| Optimization | Planned | Compare provider choices against the baseline within quality, reliability, and latency constraints |
| Persistence and integrations | Planned | Introduce PostgreSQL, Redis, MCP, agent workflows, and the React/TypeScript interface as workloads require them |

NR-001 through NR-003 are complete. Later milestones need their own scope and acceptance criteria.
