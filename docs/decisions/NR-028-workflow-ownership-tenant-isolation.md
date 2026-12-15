# NR-028 · Workflow ownership and tenant isolation

NR-028 covers the read-only `neuroroute_get_workflow_status` tool. The local baseline is `716772e39e14a08a716844d63707e5f0ba7b0d2e` with the NR-028 changes applied. The operator reports that Render, Auth0 OAuth and Claude Remote MCP are live. The verification in this milestone uses synthetic identities and workflow rows in a disposable PostgreSQL cluster, with the MCP SDK and real database authorization code.

## Existing architecture and authorization flow

1. The Streamable HTTP endpoint authenticates bearer requests before tool dispatch. The [token verifier](../../backend/neuroroute/security/tokens.py) validates the RFC 9068 token profile, RS256 signature, issuer, dedicated MCP audience, lifetime, user subject and client ID. The [authorization policy](../../backend/neuroroute/security/policy.py) enforces the client allowlist and the tool checks `workflow:read`.
2. [`owned()`](../../backend/neuroroute/database/pool.py) starts a read-only transaction for the status request. It sends the verified issuer, subject and client to `nr.resolve()` as bound parameters. The resolver requires exactly one authorized context with active user, tenant, membership and connected client. An absent or ambiguous context causes denial.
3. `owned()` records the identity and resolved tenant and owner in transaction-local PostgreSQL settings. In the [foundation migration](../../supabase/migrations/20261206000100_foundation.sql), `nr.context()` revalidates that tuple before the forced RLS policy permits workflow reads. Transaction end clears the request context before pool reuse.
4. The [MCP lookup](../../backend/neuroroute/mcp/remote.py) accepts a UUID and binds it as a SQL parameter. NR-028 adds an explicit tenant-and-owner predicate using the same trusted `nr.context()` alongside forced RLS. The prior query depended on the RLS policy alone to enforce row ownership. This is defense in depth against policy drift. The catalog check for forced RLS stays in place.
5. The [response projection](../../backend/neuroroute/mcp/views.py) emits approved workflow status, validation and review metadata. It omits invoice fields, arbitrary validation messages and raw database errors. Missing workflows, ownership denials, and unresolved identities produce the same `NOT_FOUND_OR_DENIED` result.

The dedicated pool uses the existing restricted `nr_web` role, `verify-full`, the pinned Supabase CA and a read-only session default. NR-028 retains the current database grants, schema, token validation and MCP surface. [NR-027A pool and deployment design](NR-027A-render-readiness.md)

## Threat model

| Severity | Threat scenario | Mitigation and verification |
| --- | --- | --- |
| High | A member substitutes the UUID of another member's workflow within the same tenant. | The query and RLS both require the resolved owner and tenant. The isolated test proves the other member's workflow exists and can be read by its owner. |
| High | An allowed user supplies a workflow UUID from a different tenant, including a row owned by the same internal user under a separate client assignment. | Resolve one tenant for the verified subject and client on every request. Match both tenant and owner, and use the same denial for foreign and missing rows. |
| High | A token carries an unprovisioned subject, unlinked client, or an ambiguous tenant assignment. | `nr.resolve()` requires an active user, tenant, membership and client link and exactly one resolved tuple. Missing or ambiguous context fails closed. |
| High | A request uses an incorrect issuer, wrong audience, forged signature, unauthorized client, expired token, missing token or insufficient scope. | RFC 9068 token and client verification runs before dispatch. The specific tool requires `workflow:read`, even on an otherwise authorized MCP session. |
| High | An untrusted connection attempts to read tenant records or reuse a pooled session's identity. | Runtime checks require the expected restricted login and forced RLS. No request context means no workflow rows. Use transaction-local settings and explicit read-only transactions. A compromised database credential remains a separate trust-boundary risk. |
| High | A workflow identifier is supplied in a form that could be interpreted as SQL, or arguments supply a forged owner. | Strict MCP arguments, UUID parsing and bound query parameters. Application ownership comes only from the resolved principal. |
| Medium | Error details, response differences or raw invoice fields reveal protected state. | Use uniform ownership/missing-row errors, generic dependency failures and an allowlisted projection. The tests compare denial payloads and check that a synthetic invoice value stays private. |

No cross-user or cross-tenant disclosure was found in the exercised paths. The prior query's reliance on RLS alone was the hardening opportunity. The database credential still has scoped grants for other web operations. Limit and protect it independently, and verify the deployed role and policies before relying on production isolation. [OWASP object-level authorization](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/) · [PostgreSQL RLS](https://www.postgresql.org/docs/17/ddl-rowsecurity.html) · [PostgreSQL read-only transactions](https://www.postgresql.org/docs/17/sql-set-transaction.html) · [Psycopg parameter binding](https://www.psycopg.org/psycopg3/docs/basic/params.html) · [RFC 9068](https://www.rfc-editor.org/rfc/rfc9068)

## Reproducible isolated verification

The [NR-028 integration test](../../integration/test_persistence.py) uses the existing PostgreSQL fixture. The fixture creates a scratch cluster on an ephemeral loopback port, applies the existing migrations, generates a temporary TLS certificate, and removes the cluster after the run. The test substitutes only the certificate pin to accept the synthetic CA. It uses the real MCP SDK, FastAPI lifespan, token verifier, pool, role checks, `nr.resolve()`, `nr.context()` and RLS. Auth0 JWKS is supplied in-process, and all test users and workflow rows are synthetic. Uploads and inference stay disabled in the MCP test app.

```powershell
$env:PG_BIN = 'C:\Program Files\PostgreSQL\17\bin'
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider integration/test_persistence.py::test_nr028_remote_mcp_workflow_ownership
```

Use `pg_config --bindir` for `PG_BIN` on Linux. The [existing integration job](../../.github/workflows/nr020-planner.yml) already runs the `integration` directory.

| Scenario | Expected result |
| --- | --- |
| A accesses A's workflow. B and C access their own control workflows. | Authorized, with workflow status and no invoice content. |
| A accesses B's workflow within the same tenant. | Same denial as an unknown workflow. |
| A accesses a workflow in another tenant, including one with A as owner outside the selected tenant. | Same denial as an unknown workflow. |
| Unprovisioned subject, unlinked client, ambiguous tenant, unknown workflow. | `NOT_FOUND_OR_DENIED`. |
| Missing token, bad signature, wrong issuer or audience, expired token. | HTTP 401. |
| Unapproved client or missing `workflow:read`. | HTTP 403 at the client gate or `INSUFFICIENT_SCOPE` at the tool gate. |
| Invalid UUID, unauthorized routes, pooled connection with no identity. | Sanitized tool error, HTTP 404 for upload/inference routes, and no unscoped workflow rows. |
| Direct SQL through `nr_web` without the tool predicate. | RLS alone filters workflow rows to the authorized tenant and owner. |

## Test results

| Check | Actual result |
| --- | --- |
| Disposable PostgreSQL schema preflight | 1 passed in 32.33 s. |
| NR-028 MCP workflow ownership test | 1 passed in 28.33 s, with real local PostgreSQL and a synthetic JWKS. |
| Focused Auth0, MCP, Render readiness and TLS regressions | 127 passed in 7.51 s. These tests use isolated fixtures. |
| Full backend and persistence suite | **565 passed in 101.61 s**, zero failures. The run included the existing MCP filesystem-link tests and all disposable PostgreSQL integration tests. |
| Dependencies, whitespace and targeted secret scan | `pip check` and `git diff --check` passed. The scan found no credential patterns in the NR-028 changes. |

## Production verification requirements

Hosted verification remains pending. It needs separate approval for test identities and synthetic rows, or already provisioned fixtures with known ownership and consent. Obtain the deployed revision and verify the real Supabase runtime role, TLS path and policy state. From two authorized synthetic tenants, test each user's own read, a different user within the same tenant, a different tenant and an unknown ID. Compare the public denials without retaining tokens, workflow IDs or sensitive response content in shared logs. Clean up any approved synthetic fixtures through the agreed process. Measure response timing separately if enumeration resistance beyond identical response content is required.
