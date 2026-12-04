# Development roadmap

NR-006 explicit execution and NR-007 bounded routing passed mocked integration tests. Live reference-set evaluation remains planned.

| Stage | Status | Deliverable |
| --- | --- | --- |
| NR-001 foundation | See [implementation status](implementation-status.md) | Module boundaries, contracts, local service, and isolated verification |
| NR-002 PDF intake | Verified | Bounded PDF upload, native text extraction, page status, and transient processing |
| NR-003 local OCR | Verified on CPU | Selective scanned-page recognition, evidence blocks, and explicit fallback states |
| NR-004 invoice extraction | Verified with mocks, live inference blocked | Local structured generation, source evidence, and usage metadata |
| NR-005 financial validation | Verified on synthetic invoices | Evidence checks, conditional arithmetic, and human review outcomes |
| Extraction baseline | Planned | Measure a single extraction path against the agreed examples before optimizing cost |
| Evaluation and measurement | Planned | Record verified outcomes, failed attempts, usage, cost, and elapsed time per task |
| Optimization | Planned | Compare provider choices against the baseline within quality, reliability, and latency constraints |
| Persistence and integrations | Planned | Introduce PostgreSQL, Redis, MCP, agent workflows, and the React/TypeScript interface as workloads require them |

Verify the local model against synthetic reference cases before measuring accuracy, latency, or cost. Later milestones need their own acceptance criteria.
