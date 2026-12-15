# NR-027 — Auth0 Configuration & Claude OAuth Integration

**Status:** Offline Implementation & Verification Complete — Live Auth0 PKCE & Live Claude Verification Blocked Pending Render Service Provisioning  
**Branch:** `feature/NR-021-confidence-risk-coverage`  
**Baseline Commit:** `9e10a79b15236825bc937a7e75765a172062106f` (with uncommitted local NR-026 + NR-027 changes preserved)  
**Target Public Hosting Selected:** Render Free (service not yet created; no guessed hostname configured)

See [NR-027A Render readiness](NR-027A-render-readiness.md) for the local startup verification, first deployment commands and approvals.

---

## 1. Current Scope & Honesty Boundary

- **[Verified Offline]**: Auth0 OIDC discovery + JWKS validation helpers ([auth0.py](../../backend/neuroroute/security/auth0.py)), sanitized CLI verification runner ([nr027_auth0_verify.py](../../tools/nr027_auth0_verify.py)), `.env.example` separated MCP/Portal configuration placeholders, and automated negative/positive compatibility tests ([test_nr027_auth0_oauth.py](../../backend/tests/test_nr027_auth0_oauth.py)) executed cleanly against `MockTransport` and mocked `nr.resolve()` fixtures (`158 passed in 28.46s`).
- **[Blocked — External Dependencies Pending]**:
  1. **Live Auth0 PKCE Verification:** Stopped per operator direction because the Render Free web service has not been provisioned yet and the final canonical `NEUROROUTE_REMOTE_MCP_RESOURCE_URI` (`https://<render-service>.onrender.com/mcp`) is unavailable. Existing Auth0 issuer and Claude Client ID setup in the owner's Auth0 tenant are preserved untouched, with zero guessed or placeholder production URLs entered.
  2. **Live Claude Custom Connector End-to-End Test:** Blocked because no public HTTPS staging endpoint exists yet (no deployment and no temporary public tunnel were created).

---

## 2. Auth0 API Configuration

Target Auth0 Resource Server configuration paired with NR-026's `/mcp` verifier:

| Setting | Required Value | Rationale |
| --- | --- | --- |
| **API Name** | `NeuroRoute Remote MCP` | Dedicated resource server for remote MCP access |
| **Identifier (Audience)** | Exact final `NEUROROUTE_REMOTE_MCP_RESOURCE_URI` (`https://<render-service>.onrender.com/mcp`) | Must match RFC 8707 `resource` parameter and stay strictly distinct from the Portal API audience (`NEUROROUTE_AUTH_AUDIENCE`) |
| **Signing Algorithm** | `RS256` | Required by `TokenVerifier` and `KeyCache` |
| **Access Token Profile** | `RFC 9068` (`rfc9068_profile`) | Emits `typ: "at+jwt"`, `client_id`, and `jti` instead of legacy `JWT`/`azp`-only/`gty` tokens |
| **Access Token Lifetime** | Target `900` seconds (max `3600`s server-enforced ceiling) | Limits exposure of minted JWTs prior to NR-028 `min_token_iat` revocation |
| **Permissions (Scopes)** | `service:read`, `workflow:read` | Matches the active NR-026 read-only remote MCP tool surface; excludes `workflow:start`, `invoice:disclose`, and human-only portal scopes |

The existing Portal API configuration remains completely separate (`NEUROROUTE_AUTH_AUDIENCE != NEUROROUTE_REMOTE_MCP_RESOURCE_URI`).

---

## 3. Auth0 Application & Tenant Configuration

### 3.1 Auth0 Tenant Settings (`Settings > Advanced`)
1. **Resource Parameter Compatibility Profile:** Enable so Auth0 accepts RFC 8707 `resource=<MCP_RESOURCE_URI>` on `/authorize` requests and maps it onto the MCP API audience.
2. **Include Issuer in Authorization Responses:** Enable to emit `iss` (RFC 9207) against mix-up attacks. *Live verification of `authorization_response_iss_parameter_supported` in OIDC metadata remains pending until `nr027_auth0_verify.py discover` runs against the live tenant.*
3. **Open Client Registration (DCR) & CIMD:** Keep unauthenticated open DCR disabled (`false`). Controlled pre-registered client allowlisting (`NEUROROUTE_AUTH_ALLOWED_CLIENT_IDS`) is the primary NR-027 posture; manual CIMD remains an optional controlled follow-up once Auth0 plan entitlements are verified live.

### 3.2 Dedicated Application (`NeuroRoute Claude MCP`)
- **Application Type:** `Regular Web Application` (with PKCE `S256` + Client Secret stored solely in Claude's `"Your own OAuth client"` connector UI—never in Git, env files, logs, or chat).
- **Allowed Callback URL:** `https://claude.ai/api/mcp/auth_callback` (exact match; no wildcards). Any temporary loopback callback (`http://127.0.0.1:8765/callback`) used for local CLI `verify-pkce` validation must be kept in a separate dev client or removed immediately after testing.
- **Enabled Grants:** `Authorization Code` (plus `Refresh Token` only if `offline_access` is required by Claude, with rotation + reuse detection enabled).
- **Disabled Grants:** `Implicit`, `Password`, and `Client Credentials` (M2M machine grants rejected).

---

## 4. OAuth Flow & Claude Callback Integration

1. Claude discovers `GET /.well-known/oauth-protected-resource/mcp` (RFC 9728), receiving `resource` (`NEUROROUTE_REMOTE_MCP_RESOURCE_URI`), `authorization_servers` (`NEUROROUTE_AUTH_ISSUER_URL`), `bearer_methods_supported: ["header"]`, and `scopes_supported: ["service:read", "workflow:read"]`.
2. Claude initiates OAuth 2.1 Authorization Code + PKCE (`code_challenge_method=S256`) at Auth0 with `resource=<MCP_RESOURCE_URI>` and redirects back to `https://claude.ai/api/mcp/auth_callback`.
3. NeuroRoute preserves zero client-vendor branches in `backend/`; Claude connects solely via standard OAuth 2.1 + MCP Streamable HTTP headers.

---

## 5. RFC 9068 Token Profile & Claims Validation

`TokenVerifier` (`backend/neuroroute/security/tokens.py`) and `create_mcp_verifier()` (`backend/neuroroute/mcp/remote.py`) are preserved without weakening any rule:

| Check | Requirement in NeuroRoute | Compatibility Note with Auth0 |
| --- | --- | --- |
| **Signature & Key** | `RS256` with valid `kid` in issuer JWKS (`KeyCache`) | Matches Auth0 RSA tenant keys |
| **JOSE Header** | `typ in ("at+jwt", "application/at+jwt")`, keys subset of `{"alg", "kid", "typ"}` | Requires Auth0 API Token Profile = **RFC 9068** (`rfc9068_profile`); legacy `typ="JWT"` fails fail-closed |
| **Required Claims** | `iss`, `aud`, `exp`, `iat`, `sub`, `client_id`, `scope`, `jti` | `rfc9068_profile` emits `client_id` & `jti`; optional `azp`/`permissions` tolerated only when `client_id` + `scope` are also valid |
| **Audience Isolation** | `aud` subset of `{NEUROROUTE_REMOTE_MCP_RESOURCE_URI, issuer + "/userinfo"}` | Rejects Portal tokens on `/mcp` (`401`) and MCP tokens on `/api/v1/*` (`401`) |
| **Forbidden Claims** | Rejects `@clients` subjects, `sub_profile != "user"`, `gty`, `act`, `cnf` | Blocks Auth0 `client_credentials` M2M simulation |
| **Sanitized Reporting** | `neuroroute.security.auth0.sanitize_token_report()` + `tools/nr027_auth0_verify.py` | Reports only boolean/structural compatibility; never prints tokens, secrets, or `sub` PII |

---

## 6. JWKS Verification & Caching

- `NEUROROUTE_AUTH_JWKS_URL` must be read from Auth0's official `/.well-known/openid-configuration` `jwks_uri`—never guessed.
- `KeyCache` (`backend/neuroroute/security/jwks.py`) enforces HTTPS domain equality (`trusted_origin(auth_issuer_url) == trusted_origin(auth_jwks_url)`), redirect blocking (`follow_redirects=False`), `128 KiB` payload limit, max `32` RSA `2048`–`8192` `AQAB` verification keys, `300s` default TTL, and `30s` cooldown against `kid` cache-busting DoS.

---

## 7. Identity & Tenant Mapping

- Reuses NR-024 hosted PostgreSQL schema (`nr.app_users`, `nr.user_identities(issuer, subject, user_id)`, `nr.tenants`, `nr.memberships`, `nr.connected_clients(tenant_id, user_id, client_id, active)`) and `nr.resolve(issuer, subject, client_id)` via `owned()` (`backend/neuroroute/database/pool.py`).
- Offline contract tests verify that Auth0 `(issuer, auth0|<id>, client_id)` resolves to a single active tenant/owner, while unprovisioned users, unlinked `client_id`, inactive memberships, or ambiguous identities fail closed with `AccessDenied` without automatic provisioning.
- Live PostgreSQL execution against hosted Supabase was intentionally skipped in NR-027 (`No hosted database changes`).

---

## 8. Environment Configuration & Refresh Policy

- **[.env.example](../../.env.example)** updated strictly with non-secret RFC 2606 example placeholders (`https://nr.example/api`, `https://nr.example/mcp`, `NEUROROUTE_REMOTE_MCP_ENABLED=false`).
- Real `.env` does not exist in `D:\NeuroRoute` and was not created or altered.
- **Refresh-Token Policy:** Use short-lived access tokens (`900s`), enable Auth0 refresh token rotation with reuse detection only if Claude requires `offline_access`, and pair with application-side `min_token_iat` disconnect cutoffs in **NR-028**.

---

## 9. Testing Results

- **Focused NR-027 Offline Suite (`backend/tests/test_nr027_auth0_oauth.py`):** **5 passed**, `0` failures (`httpx`/`httpx2` real network transports blocked):
  1. `test_auth0_discovery_metadata_and_jwks_cache`
  2. `test_claude_pkce_authorize_url_uses_s256_and_rfc8707_resource`
  3. `test_auth0_rfc9068_compatibility_and_sanitized_report` (`at+jwt`, `application/at+jwt`, optional `azp`/`permissions`, legacy `typ="JWT"` rejection, zero PII/token leaks)
  4. `test_auth0_tokens_against_remote_mcp_and_expiry_refresh` (MCP vs Portal audience split, expired vs rotated token over cached JWKS, M2M `@clients`, wrong issuer/signature/client/scope rejections)
  5. `test_auth0_identity_and_tenant_mapping_contract` (`owned()`/`nr.resolve()` fail-closed mapping)
- **Combined NR-027 + NR-026 + Auth + MCP + API Regression Run (`pytest ... -v`):** **158 passed in 28.46s** across `test_nr027_auth0_oauth.py`, `test_remote_mcp.py`, `test_auth.py`, `test_configuration.py`, `test_mcp.py`, `test_mcp_security.py`, `test_nr019_demo.py`, and `test_api.py`.
- **Dependency Check (`pip check`):** `No broken requirements found.`
- **Live Auth0 Discovery / PKCE & Live Claude Tests:** **Not executed (Blocked)** — awaiting Render Free URL provisioning and explicit authorization.

---

## 10. Known Limitations, Render Free Considerations & NR-028 Dependencies

1. **Blocked Pending Render Free URL (`https://<service>.onrender.com/mcp`):** Final Auth0 API Identifier creation, live `tools/nr027_auth0_verify.py discover` + `verify-pkce`, `.env` configuration, and live Claude connector tests remain blocked until the Render service exists and Git commits/deployment are approved.
2. **Render Free Runtime Behavior (`[Assumption / Unverified]`):** Render Free web services spin down after idle periods (`~30s+` cold starts) and enforce `512 MB` RAM caps. Initial cold-start latency can cause Claude connector request timeouts on first wakeup unless accounted for during NR-030/NR-031 verification.
3. **Auth0 Live Quirks Unverified:** `authorization_response_iss_parameter_supported`, exact Auth0 `rfc9068_profile` claim output (`client_id`, `scope`, `jti`, `azp`), and Claude `"Your own OAuth client"` behavior with Confidential `Regular Web Application` + PKCE `S256` require live verification once the Render URL is fixed.
4. **Dependencies for Next Steps / NR-028:**
   - Provision Render Free HTTPS service (after approved Git commit/push & deployment) -> obtain exact `https://<service>.onrender.com/mcp`.
   - Set final Identifier in Auth0 API `NeuroRoute Remote MCP` and run `tools/nr027_auth0_verify.py discover` + `verify-pkce --with-client-secret`.
   - Implement Portal onboarding (`nr.app_users` / `nr.connected_clients` management) and `min_token_iat` instant client disconnect revocation in **NR-028**.
