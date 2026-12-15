# NR-027A · Render readiness for read-only remote MCP

This runbook prepares a first public HTTPS staging endpoint for the existing OAuth-protected Streamable HTTP MCP server. Provision Render, change Auth0 settings, or access hosted PostgreSQL only after the corresponding approval. Keep the staging test data synthetic and the approved client list narrow.

## Render service configuration

| Setting | Value |
| --- | --- |
| Service type | Free Web Service, Python runtime |
| Repository | `Akshay111962/NeuroRoute`, repository root as the service root |
| Branch and revision | Use the feature branch and explicitly approved commit. Set auto-deploy to Off for the first staging pass. |
| Python | `PYTHON_VERSION=3.13.18`. The local run uses Python 3.13.5 and the existing Linux workflow pins 3.13.16. Confirm the selected patch in the first authorized Render build. |
| Build command | `python -m pip install '.[mcp,persistence]'` |
| Start command | `python -m neuroroute` |
| Health check path | `/health` |
| Process model | One web process. The CLI uses Render's `PORT` in remote mode and binds to the configured `NEUROROUTE_HOST`. No separate worker is required for this scope. |

Use the Render dashboard for a single stage so the real service URL can be reviewed before OAuth configuration and deployment. Keep the working checkout's local `.env` out of the hosted configuration. `/health` is process liveness. The live MCP smoke must separately verify Auth0 and the database path. Render Free can spin down after 15 minutes of idle traffic, so allow for the first wakeup when verifying the connector. [Render web services](https://render.com/docs/web-services) · [Python versions](https://render.com/docs/python-version) · [Python 3.13.18](https://www.python.org/downloads/release/python-31318/) · [Health checks](https://render.com/docs/health-checks) · [Free instance limits](https://render.com/docs/free)

## Environment configuration

| Name | Value or source |
| --- | --- |
| `PYTHON_VERSION` | `3.13.18` |
| `PORT` | Supplied by Render. `NEUROROUTE_PORT` remains the fallback when remote mode runs outside Render. Local mode uses `NEUROROUTE_PORT`, defaulting to `8000`. |
| `NEUROROUTE_HOST` | `0.0.0.0`, accepted only in authenticated remote mode |
| `NEUROROUTE_AUTH_MODE` | `remote` |
| `NEUROROUTE_REMOTE_MCP_ENABLED` | `true` |
| `NEUROROUTE_REMOTE_UPLOADS_ENABLED` | `false` |
| `NEUROROUTE_AUTH_ISSUER_URL` | Exact issuer from the approved Auth0 tenant, including its trailing slash when present in the issuer claim |
| `NEUROROUTE_AUTH_JWKS_URL` | `jwks_uri` from that issuer's OIDC discovery |
| `NEUROROUTE_AUTH_AUDIENCE` | Separate protected API audience |
| `NEUROROUTE_AUTH_ALLOWED_CLIENT_IDS` | JSON array of exact approved Auth0 client IDs |
| `NEUROROUTE_REMOTE_MCP_RESOURCE_URI` | `https://<assigned-host>/mcp`, using the actual Render hostname, lowercase and with no trailing slash |
| `NEUROROUTE_REMOTE_MCP_ALLOWED_HOSTS` | JSON array containing the assigned hostname, without a scheme or path |
| `NEUROROUTE_REMOTE_MCP_ALLOWED_ORIGINS` | Optional JSON array of exact approved HTTPS origins for clients that send `Origin`. Server-to-server clients may omit the header. |
| `DATABASE_URL` | Render secret environment variable containing the approved PostgreSQL URI, with percent-encoded credentials and no query parameters or fragment. Use login `nr_web` for the direct endpoint or `nr_web.<project-ref>` for the NR-024 session pooler on port 5432. PostgreSQL `current_user` must resolve to `nr_web` in either case. |
| `PGSSLROOTCERT` | `/etc/secrets/supabase-ca.crt`. Supply the verified official Supabase database CA as the Render secret file `supabase-ca.crt`, preserving its bytes for the existing NR-024 SHA-256 pin. |
| `DATABASE_SSL_MODE` | `verify-full`, enforced by code |
| `DATABASE_POOL_MIN_SIZE`, `DATABASE_POOL_MAX_SIZE` | `1`, `2` |

Keep `NEUROROUTE_DASHBOARD_ENABLED` and `NEUROROUTE_WORKFLOWS_ENABLED` at their disabled defaults. This service needs no Storage credentials, checkpoint credentials, OAuth client secret, or model-provider key. An authorized health and metadata smoke can run with `DATABASE_URL` omitted. Workflow status then returns `SERVICE_UNAVAILABLE` until the verified database configuration is present. [Render environment and secret files](https://render.com/docs/configure-environment-variables) · [NR-024 reference](NR-024-hosted-supabase.md) · [Supabase database connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres)

## Security and exposure

| Surface | Access |
| --- | --- |
| `GET /health` | Public liveness |
| `GET /api/v1/health` | Separate API audience with `service:read` |
| `GET /.well-known/oauth-protected-resource/mcp` | Public OAuth resource discovery |
| `/mcp` | Streamable HTTP. Exact MCP audience and approved client required. Health and provider metadata require `service:read`. Workflow status requires `workflow:read` plus successful owner resolution. |

The remote application mode excludes API docs, the dashboard, generic inference and local provider routes, legacy PDF intake, uploads when the flag is false, admin routes and workflow mutations. Provider metadata is static. Status accepts a workflow UUID and returns a sanitized projection. It sets `SET TRANSACTION READ ONLY` before resolving the principal through `nr.resolve`, installs the owner context for the transaction, and queries through existing forced RLS. Unowned or unlinked records receive the same denial. Pool exhaustion or database failure returns a generic error. The pool validates the pinned CA, client TLS, read-only session default, expected login and ownership controls before use. [MCP implementation](../../backend/neuroroute/mcp/remote.py) · [PostgreSQL pool](../../backend/neuroroute/database/pool.py) · [PostgreSQL read-only transactions](https://www.postgresql.org/docs/17/sql-set-transaction.html)

The pool uses the already-provisioned, RLS-constrained `nr_web` login. That login also has scoped write grants for other NeuroRoute paths. The remote status transaction enforces read-only access at execution time. A database identity that itself has read-only grants would require a separately approved role design. No grants, policies, roles or migrations change in NR-027A. `verify-full` authenticates the client-to-database endpoint or client-to-pooler leg. The NR-024 record showed the pooler-to-PostgreSQL leg separately lacked TLS at that time. Confirm its current status during authorized staging verification and resolve it before handling real document data. [Existing grants](../../supabase/migrations/20261206000100_foundation.sql) · [PostgreSQL TLS](https://www.postgresql.org/docs/current/libpq-ssl.html) · [Supabase pooler TLS](https://supabase.com/kb/troubleshooting/pg_stat_ssl-shows-ssl-false-when-connecting-via-the-connection-pooler-59edc3)

## Local verification

| Check | Actual result |
| --- | --- |
| Auth0, Render readiness, remote MCP, auth, API/configuration and TLS focused tests | **133 passed in 6.87 s.** JWKS, identities and database connections were mocked. |
| Full backend suite | **541 passed, 3 failed in 128.27 s** in the managed Windows sandbox. The three existing MCP tests stopped while creating symbolic or hard links. |
| Targeted retest | All **3 passed in 7.68 s** when rerun with filesystem permissions sufficient to create the same synthetic links. No tests were changed or skipped to resolve this. |
| Local Uvicorn loopback smoke | `/health` returned 200, unauthenticated `/api/v1/health` returned 401, dashboard/inference/upload paths returned 404, and application shutdown completed. The smoke used synthetic auth settings and no database connection. |
| Packaging and dependencies | Built a wheel offline and confirmed the entry point and `mcp` and `persistence` metadata. `pip check` found no broken requirements in the local environment. |
| Diff and credentials | `git diff --check` passed. The targeted scan of NR-027A additions found no credential-pattern matches after excluding a clearly synthetic PostgreSQL test URI. |

The exact Render build, hosted PostgreSQL TLS and ownership, live Auth0 and an external client session remain staging acceptance checks. No new hosted configuration was applied in this step.

## First authorized deployment

1. Review and approve the NR-027A changes separately from the existing provider, routing and evaluation work. Review the exact commit and release branch before pushing.
2. With Render provisioning approved, prepare the Free Web Service in its dashboard, select the approved revision, and record its exact assigned HTTPS hostname. If provisioning requires a first deploy to allocate a URL, use remote health-only mode with MCP and uploads disabled and no database credentials. Keep auto-deploy off so enabling MCP is a deliberate follow-up.
3. With Auth0 changes approved, use the final HTTPS MCP URL as the Auth0 API identifier and as the client `resource` value. Keep the API/portal audience separate. Use RS256, the RFC 9068 access-token profile, and `service:read` and `workflow:read` only. Use Authorization Code + PKCE S256 and the exact callback prescribed by the approved client. Verify the issuer/JWKS via discovery and keep client registration restricted. [NR-027 OAuth settings and callback](NR-027-auth0-claude-oauth.md) · [Auth0 token profiles](https://auth0.com/docs/get-started/apis/configure-access-token-profile)
4. After approval to enable MCP, set the final resource and allowed-host configuration. Supply the database URI and pinned CA only after hosted read-only access is approved. Start the reviewed revision and check `GET /health` and the protected-resource metadata. Verify the missing-token challenge, wrong audience, wrong scope and that the disabled routes return 404.
5. From an approved OAuth MCP client, initialize, list the three tools, and read a synthetic owned workflow. Confirm that another owner's workflow, an unlinked client and a missing workflow return safe denials. Verify the actual hosted TLS legs and that the status query runs read-only. Record sanitized evidence, the deployed commit, and cold-start observations before claiming live readiness.
