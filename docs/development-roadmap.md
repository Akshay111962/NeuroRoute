# Development roadmap

**NR-018 · partially complete.** Opt-in uploads, owner policies, a parsing worker and internal workflow recovery are implemented. Supabase closeout verification has moved to GitHub Actions and awaits a recorded run. [Setup and API](decisions/NR-018-persistence-ownership.md) [Verification](decisions/NR-018-verification.md)

## NR-016 · Proposed remote MCP sequence

[NR-017](decisions/NR-017-verification.md) implemented health-only authentication offline. NR-019 through NR-022 remain planned. Each phase depends on the preceding [acceptance gate](decisions/NR-016-public-mcp-architecture.md#implementation-gates).

| Phase | Planned deliverable |
| --- | --- |
| NR-017 | API authentication and centralized authorization |
| NR-018 | Persistent storage, user ownership and secure invoice upload |
| NR-019 | Remote MCP Streamable HTTP and OAuth integration |
| NR-020 | Public deployment and operational security |
| NR-021 | Separate ChatGPT and Claude connection verification |
| NR-022 | End-to-end invoice demonstration and cost/quality evaluation |

The [NR-015 decision](decisions/NR-015-stable-host-assessment.md) to suspend Codex integration remains in force. NR-009 live evaluation remains blocked.

## NR-013

Server authorization verified offline. Before any assistant connection, verify the runtime tool inventory and obtain permission for real prompt and denial checks. Host security remains BLOCKED. [Security matrix and manual procedure](decisions/NR-013-security-remediation.md)

## NR-012

PASS for the offline synthetic workflow. BLOCKED for real host approval and denial. Before an interactive trial, establish that the host cannot use alternate execution paths and obtain explicit operator authorization. NR-009 live evaluation is still blocked. [Evidence and demo runbook](decisions/NR-012-assistant-verification.md)

## NR-011

Verified locally on the NR-010 baseline `1dafa6b`. Five optional STDIO tools share the running API through loopback HTTPX. Workflows are local-only and human decisions stay in FastAPI. Assistant approval behavior is unverified and NR-009 live evaluation remains blocked. [Decision and usage](decisions/NR-011-mcp-integration.md)

## NR-010

Added an opt-in LangGraph invoice workflow on verified NR-009 commit 404ae34. Review resumption preserves the automated verdict and never redispatches inference. Live model evaluation remains blocked. [Decision and usage](decisions/NR-010-langgraph-workflow.md)

## NR-009

Added local discovery, paired Ollama trials, private annotation review and resource measurements to NR-008. Live evaluation is blocked by missing models and authorized invoices. [Decision and usage](decisions/NR-009-live-local-evaluation.md)

NR-006 explicit execution and NR-007 bounded routing passed mocked integration tests. Live reference-set evaluation remains planned.

| Stage | Status | Deliverable |
| --- | --- | --- |
| NR-001 foundation | See [implementation status](implementation-status.md) | Module boundaries, contracts, local service, and isolated verification |
| NR-002 PDF intake | Verified | Bounded PDF upload, native text extraction, page status, and transient processing |
| NR-003 local OCR | Verified on CPU | Selective scanned-page recognition, evidence blocks, and explicit fallback states |
| NR-004 invoice extraction | Verified with mocks, live inference blocked | Local structured generation, source evidence, and usage metadata |
| NR-005 financial validation | Verified on synthetic invoices | Evidence checks, conditional arithmetic, and human review outcomes |
| NR-006 and NR-007 | Verified with mocks | Explicit provider execution, bounded routing and escalation |
| NR-008 benchmark | Verified in simulation | Fixed and routed trials against frozen synthetic answers |
| Live evaluation | Planned | Reproduce paired comparisons with local models and independently annotated documents |
| Persistence and integrations | Partial | NR-018 adds PostgreSQL and a private storage adapter. Redis and a full dashboard remain outside this sequence |

Verify the local model against synthetic reference cases before measuring accuracy, latency, or cost. Later milestones need their own acceptance criteria.
