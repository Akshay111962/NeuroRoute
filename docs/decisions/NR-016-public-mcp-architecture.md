# NR-016 · Public remote MCP architecture

**Proposed · awaiting approval.** No public service, OAuth client, upload page or persistent invoice store exists in this milestone. Start implementation only after approval. [Technology choices and costs](NR-016-technology-research.md) · [Security controls](NR-016-security-design.md)

## Decision

Keep a modular Python monolith. Put a thin Streamable HTTP adapter and a small server-rendered upload and review page behind HTTPS. Use Auth0 for sign-in and delegated access, Supabase PostgreSQL for ownership and durable work, and a private Supabase Storage bucket for PDFs. Run a web process and a bounded worker from the same codebase on paid Render compute. Public means reachable over HTTPS. Begin with invited accounts and synthetic documents only.

The assistant can request work on a document the user uploaded and inspect permitted results. The user chooses the file, authorizes sensitive operations and makes financial decisions in the portal. No assistant supplies a tenant, server path, provider credential, routing policy or review decision.

## Starting point

Verified base [NR-015](NR-015-stable-host-assessment.md) at `12b00a2fb2c2ff72c8d900a05b263d7ad3d5ee47`. The [STDIO server](../../backend/neuroroute/mcp/server.py) calls one unauthenticated loopback FastAPI process. Its [file reader](../../backend/neuroroute/mcp/access.py) and [terminal grants](NR-013-security-remediation.md) assume a trusted local user. The [document cache](../../backend/neuroroute/documents/store.py) and [workflow service](../../backend/neuroroute/workflows/service.py) default to eight records each and 600-second lifetimes. An in-memory LangGraph saver and process-local execution records disappear on restart. A UUID confers no ownership.

Keep this mode intact for isolated development. Never tunnel the existing app, relax its loopback guard, expose its unrestricted routes or reuse local grants remotely. Codex integration stays suspended. No remote client compatibility or live invoice performance has been verified.

## Proposed service boundaries

```mermaid
flowchart TB
    C["ChatGPT, Claude or another approved MCP client"] -->|HTTPS bearer token| Edge
    B["Human browser"] -->|HTTPS session| Edge
    C <-->|Delegated sign-in| IdP["External OAuth server"]
    B <-->|Portal sign-in| IdP
    subgraph Web["Web process"]
        Edge["Gateway and route allowlist"] --> MCP["Streamable HTTP at /mcp"]
        Edge --> Portal["Upload and review page + protected API"]
        MCP --> Auth["Shared authorization and application services"]
        Portal --> Auth
    end
    Auth --> DB[("PostgreSQL, jobs, audit and checkpoints")]
    Auth --> Files[("Private object storage")]
    subgraph Worker["Private worker"]
        Jobs["Claim authorized job"] --> Parse["PDF intake and selective OCR"]
        Jobs --> WF["LangGraph invoice workflow"]
        WF --> Extract["Structured invoice extraction"]
        Extract --> Route["Routing, execution, provider registry and cost records"]
        Route --> Validate["Evidence and financial validation"]
        Validate --> WF
    end
    DB <--> Jobs
    Files --> Parse
    Parse --> DB
    Route -->|Approved execution boundary only| Provider["Synthetic provider or eligible private model"]
```

The gateway is the hosting proxy plus FastAPI middleware and explicit routes. A separate gateway product is unnecessary. Mount the SDK app once at `/mcp` and manage its lifespan. Both transports call protected application services in process. The remote adapter never proxies an assistant token to the local API. Use stateless HTTP and short JSON replies where negotiated. Test streaming, disconnects and supported protocol versions independently. No persistent MCP session is needed to resume work.

## Four remote tools

All names below retain the `neuroroute_` prefix. Validate closed schemas with Pydantic. The names are familiar, but the remote contract is separately versioned. All four require authenticated access. The portal supplies the upload capability.

| Existing local tool | Proposed remote inputs | Output and change |
| --- | --- | --- |
| `health` | None | Minimal service status and remote contract version. No infrastructure details |
| `list_providers` | None | Only policy-permitted provider classes, structured-output capability and availability if known. No probing, keys, endpoints or hidden catalog |
| `parse_invoice_pdf` | **Omitted** | The human uses the fixed portal address. An authenticated multipart upload replaces the local path and automatically queues parsing |
| `start_invoice_workflow` | `document_id` UUID | Requires a ready, owned document and a one-use start approval. Returns `workflow_id` and current status, initially `CREATED`. Work runs asynchronously |
| `get_workflow_status` | `workflow_id` UUID, optional `field` from the existing header enum | Minimal status, stage, verdict, review flag, bounded finding codes and human decision. With separate permission and one-use approval, include only the named field, its status, page and bounded supporting excerpt |

No file bytes, storage URLs, full traces, raw prompts or line-item dumps enter MCP. Missing values remain unknown. A requested field can be withheld when evidence cannot be safely isolated. The portal displays the full authorized review. There is no tool for uploading by URL, issuing approvals, resuming a review or making payments.

Return safe codes such as `NOT_READY`, `APPROVAL_REQUIRED`, `NOT_FOUND`, `QUOTA_EXCEEDED` and `EXECUTION_UNCERTAIN`. The portal shows parse progress and the document UUID only when ready. An owner can recover a workflow ID there after a lost response. Use bounded polling and backoff. Never automatically repeat inference or disclose a field on retry.

## Upload and invoice flow

Proposed portal-only routes under `/api/v1` are `POST /uploads` to reserve an intent, `POST /uploads/{id}/content` to submit one multipart `file`, and `GET /documents/{id}` for readiness. Return 202 on accepted upload. A separate protected portal action confirms an operation or submits a financial decision. A browser upload alone never starts model inference. The user shares only the ready document ID with the selected assistant.

```mermaid
sequenceDiagram
    actor Human
    participant Portal as Authenticated portal
    participant DB as PostgreSQL
    participant Files as Private storage
    participant Worker
    participant MCP as Remote MCP
    Human->>Portal: Select PDF and confirm upload and parsing
    Portal->>DB: Reserve and claim one short-lived upload intent
    Portal->>Files: Stream bounded bytes into quarantine
    Portal->>DB: Bind immutable object and queue validation
    Worker->>Files: Read exact version and verify digest
    Worker->>DB: Save validated pages or a safe rejection
    Human->>Portal: Approve one client and policy for this ready document
    Portal->>DB: Save single-use start approval
    Human->>MCP: Via assistant, request start by document ID
    MCP->>DB: Check ownership, consume approval, reserve budget and enqueue
    MCP-->>Human: Workflow ID via assistant
    Worker->>DB: Claim job, process and checkpoint outcome
    MCP->>DB: Read minimal authorized status
    opt A field is requested
        Human->>Portal: Approve exact field and evidence for one client
        MCP->>DB: Consume disclosure approval and project selected field
    end
    opt Waiting for review
        Human->>Portal: Review source and submit explicit decision
        Portal->>DB: Record decision separately and resume without inference
    end
```

## Durable state and execution

| Records | Responsibility |
| --- | --- |
| Identities, memberships and connected clients | Unique issuer and subject, internal user ID, active tenant, role, allowed client and revocation state |
| Upload intents, documents and parsed pages | Owner, random object key, immutable digest/version, state, limits, retention deadline and protected page evidence |
| Workflows and checkpoints | Owner, document version, server-generated graph thread, stage, result reference, automated verdict and separate human decision |
| Tasks, attempts and cost ledger | Generic workload reference, policy snapshot, reservation, provider, usage, currency, tariff version, measured cost or unknown and latency |
| Jobs, approvals and audit events | Work lease, attempt identity, exact permission binding, expiration, consumption and redacted decision history |

Keep invoice fields, source excerpts and arithmetic rules in the invoice domain. Generic task, routing and cost contracts see the workload reference and validation outcome. Reuse the existing implementation through repository interfaces. Extend persistence to workflow records and results as well as the LangGraph saver. A checkpoint alone cannot recover the current service.

Use a PostgreSQL job table and one worker initially. Claim work with row locks and a time-limited lease. A unique tenant, owner and immutable document version allow one initial start. Commit approval consumption, workflow creation, budget reservation, job and audit event together. A duplicate authorized request may retrieve the existing workflow reference after an ownership check. It must never enqueue again. Use an explicit attempt ID, a fenced lease and durable dispatch marker before external inference. A crash after dispatch leaves an uncertain attempt for reconciliation. No claim of exactly-once external execution. Human review resumes the saved review step only.

## Implementation gates

Every phase is **planned** and depends on the previous gate. Security failures stop progression.

| Phase | Deliverable | Minimum evidence before progression |
| --- | --- | --- |
| NR-017 | API authentication and centralized authorization | External issuer and audience verified. Direct routes reject expired, forged, wrong-client and wrong-scope tokens. Remote startup refuses insecure settings. Legacy routes absent. Use synthetic principals until storage exists |
| NR-018 | Persistent storage, ownership and secure invoice upload | Cross-user and cross-tenant denial through API, jobs, storage and checkpoints. Upload replay, bad PDFs, cleanup, crash recovery and budget concurrency tested. Review survives restart |
| NR-019 | Remote MCP Streamable HTTP and OAuth | Metadata and challenges resolve correctly. Four tools only. No cross-session state or token forwarding. One-use approvals and retries tested offline against the same services |
| NR-020 | Public deployment and operational security | Staging first. TLS, secret rotation, redaction, rollback, restore, quotas, timeouts and deletion rehearsed. Invite-only synthetic demo under a spend cap |
| NR-021 | ChatGPT and Claude verification | Independent client reports on discovery, registration, scopes, denial, replay, revocation and dispatch counts. Disable each unverified client |
| NR-022 | End-to-end invoice demo and cost/quality evaluation | Demonstrate ingestion through human review. Measure completion, quality, latency and total cost on authorized, independently annotated data. Separate synthetic and live results |

NR-009 live evaluation remains blocked. No savings, accuracy or public reliability claim follows from the offline tests. No phase after NR-016 has started.
