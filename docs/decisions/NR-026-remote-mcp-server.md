# NR-026 — Remote MCP Server Implementation (Streamable HTTP)

**Status:** Implemented Locally (Uncommitted, Offline Verified; Not Enabled or Deployed Publicly)  
**Branch:** `feature/NR-021-confidence-risk-coverage`  
**Baseline Commit:** `9e10a79b15236825bc937a7e75765a172062106f`  
**Architecture Reference:** [NR-025-remote-mcp-architecture.md](NR-025-remote-mcp-architecture.md)

---

## 1. Architecture Summary

NR-026 implements NeuroRoute's client-agnostic **Remote MCP Server** over **Streamable HTTP** (`mcp==2.3.0`), isolated behind an opt-in feature flag (`remote_mcp_enabled=False` by default) while preserving the existing local STDIO MCP server (`neuroroute/mcp_server.py`, `neuroroute/mcp/server.py`) untouched.

```
External MCP Client (Claude-first, Client-Agnostic HTTPS)
  │
  ├── GET /.well-known/oauth-protected-resource/mcp
  │     └── _MetadataGuardMiddleware (allowed_hosts -> 421, Cache-Control: no-store)
  │           └── MCP SDK create_protected_resource_routes (RFC 9728)
  │
  └── POST /mcp  (Streamable HTTP, stateless_http=True, json_response=True)
        └── _EdgeGuardMiddleware (Cache-Control: no-store, dup Auth -> 400, Host -> 421,
              Origin -> 403, POST Content-Type -> 400, RequestBodyLimit 16 KiB -> 413)
              └── AuthenticationMiddleware (RemoteBearerAuthBackend -> TokenVerifier
                    pinned strictly to remote_mcp_resource_uri audience)
                    └── AuthContextMiddleware (per-request ContextVar)
                          └── _RequireAssistantScopeMiddleware (service:read | workflow:read)
                                └── StreamableHTTPASGIApp -> StrictServer (per-tool policy.require)
```

No client-specific logic (`"claude"`, Anthropic headers, or client vendor branches) exists anywhere in application code. Protocol negotiation uses `mcp==2.3.0` (`mcp-types==2.3.0`), supporting all standard handshake revisions (`2024-11-05`, `2025-03-26`, `2025-06-18`, `2025-11-25`) plus modern stateless `2026-07-28` without an SDK upgrade.

---

## 2. Endpoint Behavior

### 2.1 `/mcp` (Streamable HTTP Transport)
- **Stateless JSON Mode:** Configured via `MCPServer.streamable_http_app(..., streamable_http_path="/mcp", stateless_http=True, json_response=True, max_request_body_size=16384)`. Legacy HTTP+SSE transport is not implemented.
- **Session Manager Lifecycle:** Started inside `remote_lifespan` (`backend/neuroroute/main.py`) via `AsyncExitStack` only when `auth_mode != "local"` and `remote_mcp_enabled=True`.
- **Supported HTTP Methods:** `POST /mcp` for JSON-RPC Streamable HTTP messages (`initialize`, `tools/list`, `tools/call`); unsupported methods (`PUT`, `DELETE` in stateless mode, `PATCH`) return HTTP `405 Method Not Allowed`.
- **No Session Coupling:** Requests do not rely on shared server memory or session cookies; arbitrary/forged `Mcp-Session-Id` headers grant zero cross-user access.
- **No Local Filesystem Exposure:** `neuroroute_parse_invoice_pdf` and local Windows/POSIX path helpers are excluded from the remote server.

### 2.2 `/.well-known/oauth-protected-resource/mcp` (RFC 9728 Discovery)
- Registered at the application origin root via `mcp.server.auth.routes.create_protected_resource_routes(...)`.
- Registered **only** when `auth_mode != "local"` and `remote_mcp_enabled=True`; returns `404` when disabled.
- Publishes:
  - `resource`: exact `Settings.remote_mcp_resource_uri`
  - `authorization_servers`: `[Settings.auth_issuer_url]`
  - `bearer_methods_supported`: `["header"]`
  - `scopes_supported`: `["service:read", "workflow:read"]` (never advertises future write/disclosure scopes or human-only scopes)
- Wrapped in `_MetadataGuardMiddleware` enforcing allowed `Host` checks (`421` on untrusted `Host`) and `Cache-Control: no-store`.

---

## 3. Authentication Flow & Audience Isolation

Implemented in `backend/neuroroute/mcp/remote.py` reusing `TokenVerifier` (`backend/neuroroute/security/tokens.py`), `KeyCache` (`backend/neuroroute/security/jwks.py`), and `AuthorizationPolicy` (`backend/neuroroute/security/policy.py`):

1. **Dedicated Verifier Instance (`create_mcp_verifier`):** Shares the outbound `httpx.AsyncClient` and `KeyCache` inside `remote_lifespan`, but binds `TokenVerifier` strictly to `Settings.remote_mcp_resource_uri` rather than `Settings.auth_audience`.
2. **Strict Portal vs. MCP Boundary:**
   - `Settings.validate_remote_mcp` forbids setting `remote_mcp_resource_uri == auth_audience`.
   - Tokens minted for the Portal audience (`auth_audience`) fail `/mcp` verification with HTTP `401 invalid_token`.
   - Tokens minted for `remote_mcp_resource_uri` fail Portal/API endpoints (`/api/v1/health`, `/api/v1/uploads*`) with HTTP `401 invalid_token`.
3. **Cryptographic & RFC 9068 Rules Preserved:** `RS256`, strict JOSE header set `{"alg", "kid", "typ"}`, `typ in ("at+jwt", "application/at+jwt")`, exact `iss`, exact `aud == remote_mcp_resource_uri` (plus optional `/userinfo`), non-expired `exp`/`iat`/`nbf`, `jti`, allowlisted `client_id`, `sub_profile="user"`, provider-qualified user `sub`, and rejection of machine `@clients`, `gty`, `act`, and `cnf` claims.
4. **Auth Failure Mapping:**
   - Missing/malformed/invalid/wrong-audience/wrong-issuer/expired Bearer token -> HTTP `401` with `WWW-Authenticate: Bearer error="invalid_token", ..., resource_metadata="..."`
   - Unallowlisted `client_id` (`AccessDenied`) -> HTTP `403` (`error="access_denied"`)
   - JWKS fetch/cooldown failure (`KeysUnavailable`) -> HTTP `503` (`error="temporarily_unavailable"`)
   - Duplicate `Authorization` headers -> HTTP `400` (`error="invalid_request"`)
5. **No Token Passthrough:** `RemoteBearerAuthBackend` stores `PrincipalAccessToken(token="", ..., principal=principal)`—discarding the raw JWT string immediately after verification so downstream tools and DB helpers cannot read or forward caller tokens.

---

## 4. Security Middleware Stack

Requests to `/mcp` pass through the following ordered layers:

1. **`_EdgeGuardMiddleware`:**
   - Adds `Cache-Control: no-store` on all HTTP responses.
   - Rejects duplicate `Authorization` headers (`HTTP 400`).
   - Validates `Host` against exact lowercase `remote_mcp_allowed_hosts` via `TransportSecurityMiddleware` (`HTTP 421` on untrusted/missing `Host`).
   - Validates `Origin` when present against `remote_mcp_allowed_origins` (defaulting strictly to `https://<host>` for configured allowed hosts; `HTTP 403` on untrusted `Origin`; absent `Origin` permitted for server-to-server MCP clients).
   - Rejects non-JSON `Content-Type` on `POST` (`HTTP 400`).
   - Enforces `RequestBodyLimitMiddleware(..., 16384)` (`HTTP 413` above `16 KiB`).
2. **`AuthenticationMiddleware` (`RemoteBearerAuthBackend`)**: Verifies single Bearer JWT against `app.state.mcp_verifier`.
3. **`AuthContextMiddleware`**: Stores authenticated user in request-local `auth_context_var` (`ContextVar`), always reset in `finally`.
4. **`_RequireAssistantScopeMiddleware`**: Requires at least one active assistant scope (`service:read` or `workflow:read`), rejecting human-only-scope or zero-overlap tokens at the HTTP edge with `HTTP 403 insufficient_scope` and `resource_metadata`.

---

## 5. Scope & Tool Matrix (NR-026)

| Tool | Required Scope | Handler & Data Boundary | Output Restrictions |
| --- | --- | --- | --- |
| `neuroroute_health` | `service:read` | `_require_tool_principal(policy, "service:read")` | Returns `{service, status, mode, contract_version}` only |
| `neuroroute_list_providers` | `service:read` | `_require_tool_principal(policy, "service:read")` + `views.providers` | Static configured capability flags only; zero credentials or live probes |
| `neuroroute_get_workflow_status` | `workflow:read` | `_require_tool_principal(policy, "workflow:read")` + `owned(connections, principal)` (`nr.resolve()` + forced RLS) + `views.workflow` | Sanitized workflow status, stage, verdict, `review_required`, trace counts, and rule finding codes only; omits all extracted invoice fields & raw text |

**Explicitly Excluded from Remote `/mcp` in NR-026:**
- Future assistant write/disclosure scopes (`workflow:start`, `invoice:disclose`) — deferred to NR-029.
- Human-only scopes (`document:upload`, `operation:approve`, `workflow:review`, `document:delete`) — rejected by `_RequireAssistantScopeMiddleware` and `_require_tool_principal` (`SCOPE_NOT_PERMITTED`).

---

## 6. Feature Flag & Startup Validation

`Settings.remote_mcp_enabled` defaults to `False` (`validation_alias=AliasChoices("remote_mcp_enabled", "NEUROROUTE_REMOTE_MCP_ENABLED", "NEUROUTE_REMOTE_MCP_ENABLED")`).

- **When `remote_mcp_enabled=False` (default):** Neither `/mcp` nor `/.well-known/oauth-protected-resource/mcp` is registered (`404`); local STDIO MCP (`neuroroute.mcp_server`) continues operating normally.
- **When `remote_mcp_enabled=True`:** Startup validation fails closed (`ValidationError`) unless:
  1. `auth_mode == "remote"` with valid `auth_issuer_url`, domain-matching `auth_jwks_url`, distinct `auth_audience`, and non-empty exact `auth_allowed_client_ids`.
  2. `remote_mcp_resource_uri` is a canonical HTTPS URL ending in `/mcp`, distinct from `auth_audience`, `auth_allowed_client_ids`, and `auth_issuer_url + "/userinfo"`.
  3. `remote_mcp_allowed_hosts` is non-empty, contains distinct lowercase hostnames (with optional numeric port, no wildcards), and includes the `remote_mcp_resource_uri` host.
  4. Any explicitly supplied `remote_mcp_allowed_origins` are canonical `https://<netloc>` origins without wildcards or paths.

---

## 7. Verification Results (Offline / Synthetic)

All unit and security tests blocked outbound network transports (`httpx` / `httpx2`) and live inference providers (`GroqCloud` / `LocalOllama`), using ephemeral RS256 keys, `MockTransport`, and mocked PostgreSQL ownership contexts:

- **Focused NR-026 Suite (`backend/tests/test_remote_mcp.py`):** **21 passed** (`4.63s`).
- **Combined NR-026 + Regression Run:** **153 passed** (`18.15s`) across:
  - `backend/tests/test_remote_mcp.py`
  - `backend/tests/test_auth.py`
  - `backend/tests/test_configuration.py`
  - `backend/tests/test_mcp.py` (including `test_stdio_clean`)
  - `backend/tests/test_mcp_security.py`
  - `backend/tests/test_nr019_demo.py`
  - `backend/tests/test_api.py`

---

## 8. Known Limitations & NR-027 Dependencies

### Known Limitations (By Design in NR-026)
- **Read-Only Scope Surface:** Only `service:read` and `workflow:read` are exposed; `workflow:start`, `invoice:disclose`, remote onboarding, and remote `nr.operation_approvals` remain deferred to NR-028/NR-029.
- **Offline Mock Verification Only:** Real Auth0 tokens, `azp`/RBAC claims, and hosted Supabase `neuroroute-prod` connection behavior for `/mcp` have not yet been exercised live.
- **Application-Level Revocation Cutoff (`min_token_iat`):** Deferred to NR-028 alongside `nr.connected_clients` management endpoints.

### Dependencies for NR-027 (Auth0 OAuth Integration & Token Alignment)
1. Configure an Auth0 API resource matching the staging `remote_mcp_resource_uri` (`https://<host>/mcp`) with `rfc9068_profile` (`typ=at+jwt`), separate from the Portal API identifier (`auth_audience`).
2. Enable Auth0 **Resource Parameter Compatibility Profile** (RFC 8707) and **Include Issuer in Authorization Responses** (RFC 9207).
3. Register the Claude connector Auth0 Application (`custom_connection` or verified manual CIMD) pinning `https://claude.ai/api/mcp/auth_callback` with PKCE `S256` and no `client_credentials` grant.
4. Verify live Auth0 RFC 9068 token claim shapes (`client_id`, `azp`, `scope`, optional `permissions`) against `TokenVerifier` before enabling staging deployment in later milestones.
