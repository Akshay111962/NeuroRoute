# NR-016 · Technology choices and compatibility

Research snapshot **5 December 2026**. Recommendations support the [proposed architecture](NR-016-public-mcp-architecture.md) and [security design](NR-016-security-design.md). Prices are published USD examples. Confirm plan entitlements, region, taxes and limits before committing funds. No vendor account, integration or deployment was created.

## MCP and Python

The [PyPI release feed](https://pypi.org/pypi/mcp/json) reported [2.3.0](https://pypi.org/project/mcp/2.3.0/) as stable. Both the [project extra](../../pyproject.toml) and installed package match. The SDK requires Python 3.10 or later and the project requires 3.11 or later. Keep the pin. FastAPI, Pydantic and the existing LangGraph workflow stay in place.

- **Established building blocks.** The [Python SDK](https://py.sdk.modelcontextprotocol.io/) supports [Streamable HTTP](https://py.sdk.modelcontextprotocol.io/run/) and a [resource-server token verifier](https://py.sdk.modelcontextprotocol.io/run/authorization/). Use a separate remote server instance and tool registry. Test the mounted path, session-manager lifespan, metadata route and allowed hosts through the actual proxy.
- **Version-specific requirement.** The installed [2.3.0 authorization settings](https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/src/mcp/server/auth/settings.py) do not enforce resource matching merely because a resource URL is set. Set `validate_token_resource=True` and return the verified resource from the verifier. Independently validate the signed audience and permissions.
- **Newer protocol and compatibility.** Target the [2026-07-28 specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports) with stateless requests. Record each client's negotiated revision. Exercise older initialization and reconnect behavior only if needed. Prefer JSON for short responses, support negotiated event streams where required, and avoid depending on long-lived streams or experimental task extensions.
- **Unsuitable for the public service.** STDIO, the legacy standalone SSE transport, unauthenticated tunnels and development token verifiers. Keep STDIO only for local development. [MCP server guide](https://modelcontextprotocol.io/docs/develop/build-server)

## External authorization server

### NR-017 registration clarification

[Auth0 manual CIMD](https://auth0.com/blog/registering-mcp-clients-with-cimd-in-auth0/) permits reviewed metadata URL imports without open dynamic registration. Refresh imported metadata and keys manually. Confirm the exact signed RFC 9068 client_id, potentially the metadata URL, before allowlisting. Dynamic CIMD is early access. Auth0 documents Enterprise requirements for confidential private_key_jwt and restrictions with active Rules. Verify entitlements before use.

For [ChatGPT](https://developers.openai.com/plugins/build/auth) and [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp), independently verify predefined, CIMD or DCR support and copy the exact callback URI shown by each client. Never wildcard redirects. Keep dynamic registration off. [NR-017 resource and token settings](NR-017-api-authentication.md#future-live-integration)

Require authorization code with S256 PKCE, issuer discovery, exact redirects, asymmetric access tokens verifiable against issuer signing keys, exact resource audience and delegated permissions. NeuroRoute serves protected resource metadata regardless of provider. OAuth 2.1 here describes a security profile to verify end to end. A vendor's OAuth label is insufficient.

| Provider | Registration and resource support | User and token lifecycle | Cost, complexity and suitability |
| --- | --- | --- | --- |
| **Auth0** | Predefined third-party clients, PKCE, API permissions, JWT/JWKS and resource compatibility profile. DCR available subject to configuration. Dynamic CIMD is early access | Hosted sign-in and registration. Gate access by invitation. Configure token expiry, refresh rotation and revocation | Managed free tier. Verify third-party client, API audience, MFA and refresh entitlements on the actual plan. Moderate setup, preferred production candidate |
| **Supabase Auth** | OAuth 2.1, PKCE and optional DCR. CIMD unconfirmed. Configure asymmetric signing and an audience hook. Current OAuth flow lacks custom scopes | User registration, a developer-supplied consent screen, expiring JWTs and revocable refresh sessions | Free project available. Convenient alongside storage, but current delegated scopes do not match this MVP's per-action requirements |
| **Keycloak** | OIDC discovery, S256, JWT/JWKS, client scopes and DCR. Its MCP guide labels resource indicators and CIMD experimental. Audience mapping requires configuration | Configurable registration, token lifetimes, session management and revocation endpoint | Open-source, self-hosted. Infrastructure, patching, backups and availability are operator costs. Better suited to a team operating an identity platform |

Sources for [Auth0 pricing](https://auth0.com/pricing), [registration maturity](https://auth0.com/blog/registering-mcp-clients-with-cimd-in-auth0/), [resource mapping](https://support.auth0.com/center/s/article/mcp-audience-error-with-auth0) and [rotation](https://auth0.com/docs/secure/tokens/refresh-tokens/refresh-token-rotation). Supabase documents [MCP registration](https://supabase.com/docs/guides/auth/oauth-server/mcp-authentication), [scope limits](https://supabase.com/docs/guides/auth/oauth-server/oauth-flows), [audience customization](https://supabase.com/docs/guides/auth/oauth-server/token-security) and [sessions](https://supabase.com/docs/guides/auth/sessions). Keycloak documents [MCP compatibility](https://www.keycloak.org/securing-apps/mcp-authz-server) and [OIDC endpoints](https://www.keycloak.org/securing-apps/oidc-layers).

**Recommendation.** Trial Auth0 with distinct pre-registered clients for the portal, ChatGPT and Claude. Enable the Resource Parameter Compatibility Profile and register the exact MCP resource as an API identifier. Verify the issued audience, authorized client and delegated scopes using a test tenant before relying on it. A broad permissions claim cannot substitute for user-consented scope. External Auth0 identities need an explicit mapping to database users. Do not assume Supabase's built-in user context is populated.

### Client verification is independent

A Client ID Metadata Document (CIMD) identifies a client through a hosted metadata URL. Dynamic Client Registration (DCR) creates a registration at the authorization server. The [current MCP authorization specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) retains DCR as a deprecated compatibility option. Keep both off initially. A required fallback needs a separate review of consent, callback pinning, registration abuse and metadata-fetch SSRF. A registration alone never authorizes invoice access.

| Client | Documented options | Separate NR-021 gate |
| --- | --- | --- |
| [ChatGPT](https://developers.openai.com/plugins/build/auth) | Predefined OAuth client, CIMD or DCR. CIMD is preferred when advertised. Redirect selection depends on issuer identification | Confirm the actual plan and builder permit the chosen mode. Copy its exact callback. Test issuer response, S256 discovery, resource, token endpoint auth method, incremental scopes, host denial, refresh and disconnect |
| [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp) | Own client, CIMD or DCR. Connection originates from Anthropic infrastructure. Organization permissions may apply | Verify the exact callback and own-client configuration. Test cloud reachability, PKCE, resource and scopes, reconnect, account switching, host denial and field approval separately |
| [OpenAI Responses API](https://developers.openai.com/api/docs/guides/tools-connectors-mcp) | An application can supply authorization and configure tool approvals | Separate integration outside the initial client trial. Its behavior cannot certify ChatGPT |

For each client record build, account type, protocol, safe scope/claim checks and dispatch deltas. Test two users in one tenant and a second tenant. Require denial before dispatch, no sensitive side effects without a portal approval, one permitted operation and no replay. Missing evidence blocks that client. Never relax audience checks or grant broad permissions for compatibility.

## Getting the invoice off the user's machine

| Option | Security and limits | Usability, compatibility and cost |
| --- | --- | --- |
| Base64 MCP argument | File can enter transcripts and tool logs. Encoding needs `4 × ceil(bytes / 3)` characters before JSON overhead | Assistant file access varies. Large payloads hit client limits and increase memory, bandwidth and potential context cost. Reject |
| Signed upload URL | A leaked URL conveys temporary access. Expiry alone cannot enforce one use. Require a private quarantine key, conditional write, checksum and atomic finalization | Efficient for large files, but needs a capable uploader, storage integration and replay controls. Defer. [S3 behavior](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html) |
| **Authenticated browser page** | One-use intent, direct owner binding, 10 MiB cap and server-side checks. No storage URL or PDF in MCP | Extra browser step and server bandwidth. Works independently of assistant attachment support. Best fit for a small MVP |

## Persistence

| Choice | Assessment |
| --- | --- |
| Managed or self-operated PostgreSQL | Durable transactions for approvals, ownership, reservations and work. [Row policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) add defense in depth. Self-operation adds patching and recovery work |
| **Supabase PostgreSQL and private Storage** | One managed project per environment, standard SQL, private object keys and [storage access controls](https://supabase.com/docs/guides/storage/security/access-control). Design separate object backup and deletion procedures. Database backups alone cannot recover PDF bytes |
| Local SQLite | Suitable for existing terminal grants and lightweight fixtures. Unsuitable for this shared deployment's RLS, row locks and independent workers. Test remote migrations and isolation on PostgreSQL |
| Private S3-compatible bucket | Portable alternative with object lifecycle and restricted credentials. Check conditional writes, version deletion, encryption, region and egress costs. Never use the web process filesystem for durable content |

Use a [PostgreSQL LangGraph saver](https://docs.langchain.com/oss/python/langgraph/add-memory) only after testing package compatibility, isolation and recovery. Its package and database driver are future dependencies. Redis, a standalone message broker and a second execution engine are unnecessary for the MVP.

## Hosting and cost

| Host | HTTPS, streaming and availability | Persistence, deployment and monthly cost |
| --- | --- | --- |
| **Render** | Managed TLS, Python web services and separate workers. Free web instances sleep after 15 idle minutes. Test streaming and proxy buffering. Keep processing outside requests | GitHub deploys, service secrets, ephemeral root, paid disks or managed Postgres. Published compute examples $7 for 512 MB and $25 for 2 GB per instance. [Pricing](https://render.com/pricing) · [Free limits](https://render.com/docs/free) · [Web](https://render.com/docs/web-services) · [Workers](https://render.com/docs/background-workers) |
| **Railway** | HTTPS, idle sleep on Free. HTTP limit 15 minutes with continued transfer, 5 minutes without transfer and 5 minutes to upload | GitHub deploys, variables, volumes and PostgreSQL services. Hobby $5 minimum including $5 usage, then metered. Bound memory and spend. [Pricing](https://railway.com/pricing) · [Proxy limits](https://docs.railway.com/networking/public-networking/specs-and-limits) |
| **Fly.io** | HTTPS, configurable idle timeout and machine autostop. Cold starts depend on machine settings | GitHub Actions, app secrets, regional volumes and managed Postgres. Metered machines, storage and traffic. Example shared CPU with 1 GB around $6.70/month before extras, region dependent. More infrastructure work. [Pricing](https://fly.io/docs/about/pricing/) · [Proxy configuration](https://fly.io/docs/reference/configuration/) · [GitHub](https://fly.io/docs/launch/continuous-deployment-with-github-actions/) |

**Illustrative paid demo budget.** One $7 web instance, one $25 worker and a [Supabase Pro plan starting at $25](https://supabase.com/pricing) give a $57/month planning subtotal. This excludes identity upgrades, additional environments, storage overages, backups, bandwidth, observability, taxes and model execution. It is not a capacity estimate. Measure memory before enabling OCR. A 2 GB worker is not assumed sufficient for PaddleOCR or an LLM. [Free Supabase projects can pause](https://supabase.com/docs/guides/platform/free-project-pausing).

## Environment progression

1. **Local.** Preserve loopback STDIO. Test the remote app separately on loopback using disposable PostgreSQL, synthetic data and test issuer keys. Never accept test keys outside tests.
2. **Staging.** Isolated Auth0 registrations, database and bucket. Deploy a reviewed commit from GitHub. Validate migrations, TLS, secret injection, concurrent sessions, proxy limits and rollback. Never expose secrets to untrusted previews.
3. **Public demo.** Paid Render web and private worker in a region near storage. Invites, verified synthetic fixture digests, a clearly labeled scripted provider, quotas and a stop switch. No private invoices or paid provider keys.
4. **Production.** Require reviewed retention and data residency, backup/restore tests, alerting, least-privilege credentials, measured capacity, spending caps and independent security and client verification. A private Ollama worker requires separate sizing and isolation. Hosted inference is outside the user's machine. Groq or another external provider requires explicit policy, consent, price verification and budget approval before use.

Measure cost per **successfully verified** task, including failed attempts, escalations and allocated infrastructure. Report manual review separately and leave unknown costs unknown. Compare quality and latency on independent annotations before claiming optimization.
