# NR-017 · API authentication

The default local app preserves all routes and STDIO grants. Never expose it publicly. Remote mode selects an explicit two-route app before loading any providers, workflow service or document store. The normal Python entry point still binds loopback. [Offline verification](NR-017-verification.md)

## Configuration

Copy the relevant settings from [.env.example](../../.env.example) to a private environment. Example values below are placeholders.

```dotenv
NEUROROUTE_AUTH_MODE=remote
NEUROROUTE_AUTH_ISSUER_URL=https://issuer.example/
NEUROROUTE_AUTH_JWKS_URL=https://issuer.example/.well-known/jwks.json
NEUROROUTE_AUTH_AUDIENCE=https://nr.example/mcp
NEUROROUTE_AUTH_ALLOWED_CLIENT_IDS=["registered-human-client"]
NEUROROUTE_AUTH_JWKS_CACHE_TTL_SECONDS=300
NEUROROUTE_AUTH_CLOCK_SKEW_SECONDS=30
NEUROROUTE_AUTH_HTTP_TIMEOUT_SECONDS=5
NEUROROUTE_AUTH_MAX_TOKEN_LIFETIME_SECONDS=3600
```

Use the exact issuer including trailing slash. JWKS must use the same HTTPS domain. Only standard HTTPS ports without explicit port notation are accepted. Clients are exact opaque IDs or HTTPS metadata URLs in a JSON array. Missing trust settings or invalid bounds prevent remote startup. Restart to apply changes. Start with `python -m neuroroute` in the project environment.

Public `GET /health` returns only liveness. Protected `GET /api/v1/health` requires one Authorization Bearer header and `service:read`. Business routes, docs, schema and MCP are absent even with workflows enabled. Missing or invalid tokens return 401. Disallowed clients or insufficient scopes return 403. Unusable trusted key service returns 503. Never send tokens in URLs or logs.

## Verification boundary

[PyJWT](https://pyjwt.readthedocs.io/en/stable/api.html) with crypto support supplies RS256 verification and standard claim checks. It was already installed at 2.15.1 and is now a pinned direct dependency. [Authlib](https://docs.authlib.org/en/latest/jose/jwt.html) offers broader OAuth functionality and [joserfc](https://jose.authlib.org/en/guide/jwt/) supports separate claims validation. Neither is needed for this verifier. MCP remains pinned at 2.3.0.

The [HTTPX async client](https://www.python-httpx.org/async/) uses TLS, no environment proxies or redirects and a total network deadline. The process-local cache accepts at most 128 KiB and 32 unique keys. Only RSA signing keys with compatible algorithm and verification purpose, 2048–8192 bits and exponent 65537 qualify. A lock serializes refreshes. A new key ID can trigger one refresh, with 30 seconds between forced refreshes and a 30-second failure backoff. A fresh known key remains usable during outages. Expired keys never qualify. Rotation during cooldown can temporarily deny requests. Same-ID replacements and removed keys may take up to the cache TTL to propagate.

Use the [Auth0 RFC 9068 profile](https://auth0.com/docs/secure/tokens/access-tokens/access-token-profiles). Require RS256, a key ID and access-token type `at+jwt` or `application/at+jwt`. Additional JOSE headers are refused. Verify exact issuer, resource audience, integer issuance and expiration, optional not-before, lifetime, subject, client ID, token ID and delegated scope. The only accepted additional audience is the issuer's own `/userinfo`. No fallback to `azp`, roles or permissions. Require provider-qualified user subjects. Reject machine subjects, non-user profiles, grant-type, actor and confirmation claims. Disable machine grants for allowed clients at the issuer. Subject shape alone cannot prove human presence.

The verifier creates a frozen principal with issuer, subject, client, configured audience, immutable scopes and timestamps. AuthorizationPolicy checks principal validity, exact client and all required scopes. FastAPI dependencies reuse this policy. Treat principals as trusted in-process objects only.

## Future live integration

Register the API identifier as the exact canonical MCP resource URI. Enable Auth0's Resource Parameter Compatibility Profile, RS256, RFC 9068 tokens, short expiry and delegated service:read. Test the signed client_id and audience before enabling any client. See [registration trade-offs](NR-016-technology-research.md#nr-017-registration-clarification). For NR-019 align protected resource metadata, signed audience, SDK resource_server_url and verified AccessToken.resource before enabling validate_token_resource=True. [SDK authorization](https://py.sdk.modelcontextprotocol.io/run/authorization/) · [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)

JWTs can remain valid until expiry plus skew after logout or refresh revocation. No immediate connection revocation, persistent identity mapping, tenant isolation, ownership checks or remote one-use approvals exist. Business routes must remain closed. No login, registration, deployment or live issuer verification occurred.
