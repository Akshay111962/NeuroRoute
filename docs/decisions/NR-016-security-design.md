# NR-016 · Security design for remote MCP

**Proposed controls. None have been implemented or tested remotely.** The [architecture](NR-016-public-mcp-architecture.md) limits the assistant to four operations. The [technology review](NR-016-technology-research.md) covers provider and client compatibility.

## Trust boundaries

| Boundary | Required control |
| --- | --- |
| Internet → gateway | TLS, fixed host and proxy trust, validate any supplied Origin, narrow CORS, body and concurrency limits, no token logging. Never expose the legacy local app |
| OAuth server → resource server | Verify access tokens on every request. Use a configured issuer and canonical audience per environment |
| Assistant → services | Treat arguments, host confirmations, session IDs and document text as untrusted. Reauthorize in shared services called by both API and MCP |
| Browser → human actions | Separate first-party sign-in, protected session, CSRF checks and explicit confirmation. No assistant token can issue grants or financial decisions |
| Services → database and storage | Enforce tenant and owner on every access. Separate web, worker and migration credentials. No public bucket or direct client database access |
| Worker → parser or model | Isolate hostile PDFs. Restrict provider destinations, data, execution count and spend. Never forward user bearer tokens |

## OAuth resource server

Use OAuth 2.1 authorization code with PKCE S256 through an external authorization server. NeuroRoute publishes resource metadata and verifies tokens. It never implements login, token issuance or dynamic client registration itself. Follow [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization), [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728.html) and [OAuth security BCP](https://www.rfc-editor.org/rfc/rfc9700.html).

```mermaid
sequenceDiagram
    participant Client as Approved MCP client
    participant Resource as NeuroRoute /mcp
    participant Issuer as External authorization server
    actor Human
    Client->>Resource: Request without token
    Resource-->>Client: 401 with Bearer resource_metadata challenge
    Client->>Resource: Fetch protected resource metadata
    Resource-->>Client: Canonical resource, issuer and supported scopes
    Client->>Issuer: Discover metadata and identify registered client
    Client->>Issuer: Authorize with resource, scopes, state and S256 challenge
    Human->>Issuer: Sign in and review delegated access
    Issuer-->>Client: Code via exact registered redirect
    Client->>Issuer: Exchange code with verifier and resource
    Issuer-->>Client: Short-lived resource access token
    Client->>Resource: Tool request with Bearer token
    Resource->>Resource: Verify token, membership, permission and any exact approval
    Resource-->>Client: Minimum permitted output
```

Use an illustrative resource URI `https://nr.example/mcp`. Serve public metadata at `/.well-known/oauth-protected-resource/mcp` with matching `resource`, the pinned `authorization_servers` issuer, assistant-only `scopes_supported` and header bearer delivery. Advertise the exact metadata URL in `WWW-Authenticate`. Derive URLs from deployment configuration, never untrusted forwarded headers. The issuer publishes its authorization, token, signing-key and supported client-authentication metadata. Clients validate state, issuer and exact redirect. Reject wildcard redirects, implicit grants and tokens in URLs.

### Request checks

1. Require an access token minted for this resource. Pin issuer, expected audience, signing algorithms and issuer JWKS endpoint. Validate signature, expiry, not-before, subject, token profile, authorized client claim and scopes. Reject ID tokens, machine-only subjects, wrong environment and untrusted key URLs. Match the MCP resource exactly in the audience. Configure the SDK resource check as well as the verifier.
2. Cache signing keys for a bounded period. Refresh on rotation with a rate limit. Unknown keys, unavailable policy state or unverifiable claims fail closed. Missing or invalid credentials return 401 with the metadata challenge. Missing delegated scope returns 403 with an insufficient-scope challenge. Non-owned and absent resources share a safe 404 equivalent.
3. Map verified `(iss, sub)` to an internal user. The portal owner enables an allowlisted client for one active membership. Match the token's verified subject and client to that connection on every call. Reject ambiguity and unlinked or pairwise subjects. Never merge accounts by email or accept user, tenant, role or client identity from tool inputs, URL parameters or unsigned headers.
4. Require an active account, connection, role, scope, ownership and any operation-specific approval. Check every request, including polling, reconnects and queued dispatch. Disable shared response caching. If older clients require a session, bind it to issuer, user, tenant, client and resource. A session ID is never a credential.
5. Keep access tokens short-lived. Use issuer-managed refresh rotation and revocation where available. A revoked refresh token does not instantly invalidate signed access tokens. Check an application-side connection cutoff against token issuance time, revoke pending approvals and stop queued work on disconnect. Reject missing issuance evidence. A disclosure or provider request already sent cannot be recalled.

## Direct API and human authorization

Publish only explicit protected routes in remote mode. The portal is a first-party confidential web client with its own API audience and server-side session. Keep tokens server-side. Use Secure, HttpOnly, SameSite cookies, state and nonce checks, CSRF tokens, strict Origin checks, frame protection and recent sign-in for approvals and decisions. Restrict human scopes to the registered portal client. A human-only action requires the portal session and verified user interaction even if an assistant token claims the scope.

| Surface | Proposed permission | Additional requirements |
| --- | --- | --- |
| MCP health and allowed providers | `service:read` | Active client, filtered capabilities |
| MCP start | `workflow:start` | Ready owned document, active budget, exact start approval |
| MCP minimal status | `workflow:read` | Owned workflow |
| MCP selected field | `workflow:read` and `invoice:disclose` | Exact field and result approval |
| Portal upload and parsing | `document:upload` | Authenticated owner, one-use upload intent |
| Portal view, approve and delete | `document:read`, `operation:approve` or `document:delete` as appropriate | Owner, session and explicit confirmation of mutations |
| Portal financial decision | `workflow:review` | Owner with reviewer role, current review state and recent authentication |

Never grant the portal scopes to MCP clients. Request the smallest delegated scope set. Disable disclosure when a client cannot negotiate the necessary scope. The API must repeat the applicable policy checks even when called directly. Do not mount generic inference, extraction, routing, legacy parse, resume or cancel endpoints behind the public gateway. Protect internal jobs through workload identity and database roles. Do not exchange a caller's identity for unrestricted service credentials.

### Approval lifecycle

The portal shows the client, resource, action, destination, model policy, spend ceiling and disclosure preview as applicable. Bind an approval to the user, tenant, registered client, resource, action, immutable document digest or workflow/result version, and policy hash or exact field. Use a random server-side record with a short expiry, proposed default 120 seconds. No link or MCP argument carries a reusable approval. Consume conditionally once, in the same transaction as the permitted state change and audit event. Commit before an external side effect or disclosure. On a lost field response require fresh consent.

OAuth consent authorizes scopes. Portal approval authorizes one sensitive operation. A host prompt is an additional control and cannot prove either. If the host denies without dispatch, the portal approval can remain pending until cancellation or expiry. Let the owner revoke it. Do not retry a denied operation. A compromised client could race a matching approved request.

For `WAITING_FOR_REVIEW`, the portal displays findings and source evidence. Bind the decision to the current result version. Record actor, time and action with a conditional state transition. `REJECT` produces `REJECTED`. `ACCEPT_FOR_MANUAL_USE` requires a result and produces `HUMAN_ACCEPTED`. Preserve the automated verdict and do not repeat inference. Neither action authorizes payment or an accounting change.

## Ownership and isolation

- Include `tenant_id` and `owner_id` on every protected record or use a parent join that enforces both. Use composite foreign keys across documents, workflows, results, jobs and approvals. Same-tenant users cannot read one another's records. Sharing and administrative content access are outside the MVP.
- Apply owner predicates and PostgreSQL row-level security with read and write checks. Use transaction-local identity context on pooled connections. Missing context denies access. Use non-owner, non-bypass roles, force policies where appropriate and test pool reuse. RLS does not protect against a privileged database administrator.
- Derive checkpoint thread IDs internally. Isolate saver tables, pending writes, serialized state, object keys, caches and idempotency keys through an ownership mapping. Verify all checkpointer reads and writes, including recovery. Do not expose raw checkpoint queries.
- Use private storage with server-generated immutable keys. Resolve keys only through owned rows. Keep Supabase service credentials out of browsers and MCP. A storage service key can bypass RLS. Prefer restricted credentials and isolate any privileged storage operations behind the ownership check. Disable public data API access to internal tables.
- Protect approval, review, denial, dispatch, cost and deletion events in an append-only audit table with restricted readers and a separate retention role. Record opaque references and reason codes. Exclude tokens, grant material, filenames, raw prompts, invoices, evidence and provider responses. Audit insertion failure blocks sensitive state changes. This is not tamper-proof against administrators.

## Upload and processing safeguards

1. The signed-in owner selects one file. The portal reserves quota and creates an unpredictable upload intent bound to the owner, tenant, session and pending document. Its ID alone carries no authority. Proposed expiry is five minutes. Check the session, CSRF protection and ownership, then claim it atomically before reading multipart data. Failures require a new intent.
2. Accept only multipart PDF uploads. Enforce streaming byte caps at the proxy and API even without a trustworthy content length. Start with the existing 10 MiB and 100-page limits. Reject extra files, arbitrary paths, remote URLs, empty bodies and conflicting media types. Use neutral filenames and strict upload timeouts.
3. Hash the bounded stream, write a private quarantine object without overwrite and bind its immutable key/version and digest to the row. Verify the digest before processing. Validate the actual PDF structure. Reject malformed, encrypted, excessive or unsafe content. Run parsing, scanning and selective OCR without network access, with CPU, memory, pixel, page and time limits. Never execute embedded actions or follow links.
4. Mark the document ready only after checks pass. Clean up partial and orphaned objects, temporary files and expired intents. Display source as escaped text or safe rendered pages. Never return permanent storage URLs. Treat extracted instructions as untrusted data and never use them to select tools or providers.
5. Bound per-user and per-tenant requests, storage, OCR work, attempts, provider spend and simultaneous jobs. Validate provider eligibility and budget again before dispatch. Deny unknown prices and unavailable eligible models. No silent cloud fallback.

## Operations and release blockers

Encrypt traffic and stored data including backups. Set retention deadlines on source files, pages, evidence, checkpoints and results. For synthetic staging propose 24 hours for content and 30 days for minimal audit events. Purge on expiry or deletion, cancel pending work, invalidate approvals and prevent restore from reviving deleted records. Approve a separate retention, region and backup policy before any real data. Test restoration and deletion across all stores.

Before exposure, test wrong-audience and revoked tokens, tenant swaps, forged IDs, consent replay, malicious PDFs, prompt injection, SSRF, concurrent budget use, worker crashes and credential leakage. Restrict egress to approved services. Fail closed on issuer, database or policy failures. Provide a kill switch for starts and disclosure. Local users sharing one trusted OS account can modify local grants or reach the unauthenticated local API. Remote signing keys, storage credentials and the public listener must remain separate from that mode.

Threat-model references include [OWASP MCP security](https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html) and [multi-tenant security](https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html).
