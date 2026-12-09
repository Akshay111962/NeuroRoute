# Development roadmap

**NR-024 Hosted Supabase · VERIFIED — HOSTED SUPABASE INTEGRATION COMPLETE · 2026-12-10.** Hosted PostgreSQL migrations, restricted runtime roles, private `invoice-quarantine` Storage, LangGraph `nr_checkpoints` persistence, 3-identity RLS isolation, worker lease recovery, and workflow reconnect recovery passed on `neuroroute-prod` (`anoqbluohuqqfstyaurs`, `ap-northeast-1`) using synthetic principals and mocked inference, alongside **530 passed local backend + PostgreSQL integration tests in 106.23s**. Live Auth0 OIDC and public deployment remain pending. [NR-024 hosted record](decisions/NR-024-hosted-supabase.md)

**MVP Release Candidate (Local Mode) · 2026-12-07.** Core platform, local STDIO MCP (plus opt-in analytics), NR-019 synthetic demo, adaptive planner/confidence, LangGraph agentic optimization, and lightweight local `/dashboard` UI are complete and verified locally with mocks/simulation. [Release readiness](RELEASE_READINESS.md) · [Known limitations](KNOWN_LIMITATIONS.md)

**NR-018 · closeout passed.** GitHub Actions verified the migrations, owner policies and private Storage on a disposable Supabase stack. [Setup and API](decisions/NR-018-persistence-ownership.md) · [Verification](decisions/NR-018-verification.md#github-actions-closeout)

## NR-016 · Proposed remote MCP sequence

[NR-017](decisions/NR-017-verification.md) implemented health-only authentication offline. The [NR-019 hackathon demo](decisions/NR-019-hackathon-mcp-mvp.md) uses synthetic fixtures. Production remote MCP and later phases remain subject to the [acceptance gates](decisions/NR-016-public-mcp-architecture.md#implementation-gates).

| Phase | Planned deliverable |
| --- | --- |
| NR-017 | API authentication and centralized authorization |
| NR-018 | Persistent storage, user ownership and secure invoice upload |
| NR-019 | Synthetic Streamable HTTP demo. Production OAuth integration and private remote tools remain planned |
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
| Persistence and integrations | Verified on hosted Supabase (synthetic harness) | NR-018 CI disposable stack and NR-024 hosted verification on `neuroroute-prod` (migrations, `nr_web`/`nr_worker`/`nr_checkpoint`, private `invoice-quarantine` Storage, `nr_checkpoints`, RLS isolation, worker lease & review restore). Live Auth0 and public deployment remain pending |

Verify the local model against synthetic reference cases before measuring accuracy, latency, or cost. Later milestones need their own acceptance criteria.
