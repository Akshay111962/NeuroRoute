# NR-029 · Live MCP workflow verification

Render is serving the corrected NR-029A revision. The configured database pool passed startup, and the public health and OAuth checks passed. NR-029 is closed. The hosted seed, direct MCP ownership checks, and Claude Remote MCP checks passed. The fixture cleanup committed, all three synthetic Auth0 accounts were deleted, and the regular Google identity and Claude connection were verified after cleanup. [Public health](https://neuroroute-mcp.onrender.com/health) · [Protected resource metadata](https://neuroroute-mcp.onrender.com/.well-known/oauth-protected-resource/mcp)

## Evidence

| Check | Result |
| --- | --- |
| Reviewed NR-028 commit | `686e58854bebfdf87469a156977024c96aa0567f` pushed to `feature/NR-021-confidence-risk-coverage`. The commit has the documented `[skip render]` marker. |
| Focused MCP, Auth0, TLS and readiness regression | 127 passed in 7.70 s. |
| NR-028 ownership integration against disposable TLS-enabled PostgreSQL | 1 passed in 34.79 s, covering authorized reads, same-tenant and cross-tenant denials, unknown IDs and the redacted status projection. |
| NR-028 full regression on the reviewed changes | 565 passed in the preceding milestone. [NR-028 verification](NR-028-workflow-ownership-tenant-isolation.md) |
| NR-029 fixture lifecycle on disposable TLS-enabled PostgreSQL | Verified dry-run rollback, two tenants, three distinct identity mappings, duplicate-seed rollback, and cleanup back to zero fixture rows. |
| Dependencies and review | `pip check`, whitespace checks and the targeted secret scan passed. |
| Public `GET /health` | Returned `ok`. |
| Public OAuth discovery | Returned the exact MCP resource `https://neuroroute-mcp.onrender.com/mcp` with `service:read` and `workflow:read`. |
| Unauthenticated `POST /mcp` | HTTP 401 for `tools/list`. |
| Public upload and inference routes | HTTP 404 for empty unauthenticated POSTs to both routes. |
| Deployed revision | Render marked commit `1804232411605f3ed2cd6268103bc33876df2548` Live on 16 December 2026. [Render deployment](https://dashboard.render.com/web/srv-dcglkdt9fdbs73c0c3d0/deploys/dep-dch2teflot8c739otulg) |
| Render database pool startup | The deployment logged `application_started` at 06:26:07 UTC and Render marked it live at 06:26:10 UTC. The environment showed the database URL key, CA path key, and CA file. With a configured database, the deployed lifespan waits for validated connections before startup finishes. No pool error appeared in this deploy's startup log. [Pool startup](../../backend/neuroroute/main.py) |
| Synthetic Auth0 identities A, B and C | Verified in the Auth0 tenant advertised by live OAuth discovery. Three distinct database-connection subjects matched the approved synthetic account labels. |
| Synthetic Auth0 permissions | RBAC is enabled on the NeuroRoute Remote MCP API. Verified a direct `workflow:read` grant for each synthetic account, with no `service:read` grant. The existing database connection and its signup setting were left untouched. |
| Authenticated workflow authorization and invoice redaction | Direct MCP passed four checks at 13:35:01 UTC on 16 December 2026. A retrieved its own workflow as COMPLETED and VERIFIED. Reads of B in the same tenant, C in another tenant, and the reserved unknown ID each returned NOT_FOUND_OR_DENIED. No tested response disclosed invoice fields or the synthetic canary. B and C owner controls were not run. |
| Claude workflow retrieval | Verified in Claude’s remote tool results. Synthetic A’s workflow returned COMPLETED and VERIFIED. The exact seeded B and C UUIDs both returned NOT_FOUND_OR_DENIED. Auth0 recorded a successful authorization-code exchange for synthetic A on the NeuroRoute Claude MCP application at 17:21:34 UTC on 16 December 2026. |
| Hosted fixture seed | `psql` returned exit 0 at 07:10:45 UTC on 16 December 2026. The verified Session pooler connection used the pinned CA. The transaction precheck found the reserved unknown UUID absent, and the log shows A and B in tenant 1, C in tenant 2, and `COMMIT`. |
| Hosted fixture and temporary account cleanup | The pinned-CA cleanup launcher returned exit 0 at 17:30:25 UTC on 16 December 2026. The guarded transaction deleted three rows each from workflows, documents, upload intents, connected clients, memberships, user identities and app users, plus both synthetic tenants. The log shows COMMIT. After explicit approval, the three temporary Auth0 accounts were permanently deleted. Reloading Auth0 confirmed all three were absent and the existing Google identity was present. Claude still showed Connected for the original remote endpoint. |
| Regular Claude connector restoration | The temporary Claude OAuth connection was disconnected. The cached synthetic consent was declined, and the test tenant browser session was cleared. A new Google sign-in showed the regular account on the existing read-only consent screen. After consent, Claude showed Connected for the original NeuroRoute remote endpoint. |
| Local remote MCP regression recheck | 21 passed in 10.27 s. The suite demonstrates that `workflow:read` alone can initialize MCP and access the workflow-status tool, while service tools require `service:read`. This recheck uses local test tokens and does not establish hosted OAuth success. |

The GitHub feature branch holds the reviewed code. The Render service's Events page is the source of evidence for the revision currently serving traffic. [GitHub commit](https://github.com/Akshay111962/NeuroRoute/commit/686e58854bebfdf87469a156977024c96aa0567f) · [Render deployment controls](https://render.com/docs/deploys)

## OAuth reconnect investigation

- The Auth0 event at 07:08:40 UTC on 16 December 2026 records **Success Login** for the regular Google identity, requesting `openid service:read workflow:read` for `NeuroRoute Claude MCP`. The inspected events contained no authorization-code exchange or failed exchange attributable to the approved synthetic users. The visible earlier successful exchanges predate the synthetic account creation. This does not establish the cause of the failed reconnect. [Auth0 exchange troubleshooting](https://support.auth0.com/center/s/article/troubleshooting-auth0-log-type-feacft-after-the-success-login-log)

- Claude requests the advertised scopes, and the login event confirms that it requested both read scopes. The deployed workflow-status tool and local regression require only `workflow:read`. The subsequent direct session verified that `workflow:read` alone is sufficient for the server. Whether Claude itself insists on `service:read` remains unverified. [Claude connector documentation](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

- A direct Streamable HTTP `initialize` request without credentials returned HTTP 401 with a Bearer challenge and protected-resource metadata. The existing Auth0 application is a confidential web client with Authorization Code enabled and only `https://claude.ai/api/mcp/auth_callback` allowlisted. The machine-to-machine test application cannot represent the synthetic user. The repository’s direct PKCE helper listens on `http://127.0.0.1:8765/callback`, which was explicitly approved for one direct run. The direct client obtained and validated an Auth0 access token for synthetic A with workflow:read as its only NeuroRoute scope, then initialized MCP and verified the four fixture reads. After the test, automated review initially blocked the browser action that would remove the callback. On resumption it was removed, and a page reload confirmed that only the original Claude callback remained. The original callback allowlist was restored before Claude verification. The later fixture and account cleanup is recorded above. [PKCE for confidential Auth0 clients](https://support.auth0.com/center/s/article/combining-pkce-and-a-client-secret-for-auth0-applications)

## Configure the existing Render Free service after approval

1. In the Render dashboard, record the current live SHA, health and Free plan. Compare its settings with the [NR-027A runbook](NR-027A-render-readiness.md). Use the approved NR-028 SHA if the running artifact lacks the ownership hardening. Start a manual deployment only after approval for any required settings and revision.
2. Use the existing restricted `nr_web` role for `DATABASE_URL`. Set `DATABASE_SSL_MODE=verify-full` and supply the exact official Supabase project CA as `supabase-ca.crt`, with `PGSSLROOTCERT=/etc/secrets/supabase-ca.crt`. Set `DATABASE_POOL_MIN_SIZE=1` and `DATABASE_POOL_MAX_SIZE=2`. Keep `NEUROROUTE_REMOTE_UPLOADS_ENABLED=false` and use the existing remote MCP route set. OAuth client secrets, provider keys, Storage and checkpoint credentials are unnecessary for this configuration. [Render secret files](https://render.com/docs/configure-environment-variables)
3. Use the verified direct endpoint on port 5432 if reachable. For an IPv4-only path, choose Supavisor Session pooler on port 5432 with `nr_web.<project-ref>` as the login. The resulting PostgreSQL `current_user` must be `nr_web`. Use the exact connection hostname from Supabase Connect, percent-encode passwords only when forming Render's URI, and keep the URI in the Render secret field. [Supabase database connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres)
4. Verify the database route before signing off. The app validates client TLS, the pinned CA, safe role flags, RLS and the session read-only default when it opens the MCP pool. When using Supavisor, check `pg_stat_ssl.ssl` on the pooler-to-database leg separately through an approved read-only connection to that same endpoint. NR-024 recorded `false` on that leg. Treat that observation as historical. Enabling SSL enforcement is a separate hosted change and can interrupt existing connections. [NR-024 hosted record](NR-024-hosted-supabase.md) · [Supavisor TLS guidance](https://supabase.com/kb/troubleshooting/pg_stat_ssl-shows-ssl-false-when-connecting-via-the-connection-pooler-59edc3)

The existing `nr_web` role retains scoped write grants for other app paths. MCP uses explicit read-only transactions and forced RLS. Use the administrator account only for approved fixture provisioning and cleanup. Keep this run inside the existing free plans and check the available build allowance before a manual deploy. [Render Free limits](https://render.com/docs/free)

After the approved read-only login as `nr_web`, use the following queries on the verified database route. Expect the role flags to be false, `transaction_read_only` to be `on` and 11 RLS-protected tables. Record the database-leg TLS result separately from the client certificate validation. The manual session establishes route and role evidence. An authorized workflow read through the deployed service is the runtime acceptance check.

```sql
begin read only;
select current_user, rolsuper, rolbypassrls
from pg_roles where rolname = current_user;
show transaction_read_only;
select count(*) as tables, bool_and(relrowsecurity and relforcerowsecurity) as forced_rls
from pg_class where relnamespace = 'nr'::regnamespace and relkind = 'r';
select ssl as database_leg_tls from pg_stat_ssl where pid = pg_backend_pid();
rollback;
```

## Synthetic fixtures

Use three dedicated synthetic Auth0 identities with the issuer and client ID from the approved OAuth sessions. The fixture loader inserts unique issuer and subject mappings and fails on collisions. It uses two synthetic tenants and seeds only metadata rows with a synthetic invoice-number canary. The rows create no PDF, Storage object, runnable parse job or executed inference. [Fixture SQL](../../tools/nr029_synthetic_fixtures.sql)

| Identity | Tenant | Workflow UUID |
| --- | --- | --- |
| A | NR-029 synthetic tenant 1 | `02900000-5f6e-4b98-8006-000000000001` |
| B | NR-029 synthetic tenant 1 | `02900000-5f6e-4b98-8006-000000000002` |
| C | NR-029 synthetic tenant 2 | `02900000-5f6e-4b98-8006-000000000003` |

Use `02900000-5f6e-4b98-8006-000000000999` as the unknown ID after confirming that the approved database has no such row. The UUIDs identify fixtures. Authorization depends on the approved OAuth identity and database ownership.

After hosted write approval, open a trusted PowerShell terminal. Use `psql` with the approved database host, administrator login, official CA and masked password prompt. Enter synthetic issuer, client and subjects at the script prompts. The default is rollback. Use `nr029_apply=true` only for the approved seed and cleanup operations.

```powershell
$env:PGSSLROOTCERT = '<trusted location of the verified Supabase CA>'
$env:PGSSLMODE = 'verify-full'
$nr029Endpoint = '<verified Supabase host>'
$nr029Admin = '<approved fixture administration login>'
psql -X -W -h $nr029Endpoint -p 5432 -U $nr029Admin -d postgres -f tools/nr029_synthetic_fixtures.sql -v nr029_apply=true
# After the approved verification and evidence capture
psql -X -W -h $nr029Endpoint -p 5432 -U $nr029Admin -d postgres -f tools/nr029_synthetic_fixtures.sql -v nr029_cleanup=true -v nr029_apply=true
```

The cleanup checks the reserved tenant labels, fixture workflow IDs, canaries and expected dependencies before committing. It fails closed if the fixture footprint changes. After cleanup, confirm the workflow IDs no longer resolve through the authorized client.

## Authenticated MCP and Claude checks

Use the current connector and approved OAuth client with `workflow:read`. Confirm each browser or client session belongs to the intended synthetic identity before testing. Use a separate session for each test identity and keep credentials and access tokens out of prompts, screenshots, commands and the evidence record.

| Session | Read | Expected |
| --- | --- | --- |
| A | A's workflow | `COMPLETED`, `VERIFIED`, no invoice fields or canary. |
| B | B's workflow | Owner control succeeds, proving the same-tenant negative target exists. |
| C | C's workflow | Owner control succeeds, proving the cross-tenant negative target exists. |
| A | B's workflow | `NOT_FOUND_OR_DENIED`. |
| A | C's workflow | `NOT_FOUND_OR_DENIED`. |
| A | Unknown workflow | The same `NOT_FOUND_OR_DENIED` response as both ownership denials. |

For Claude, use this prompt while signed into A's approved connector session. Confirm the tool call and its result in Claude's tool activity. The status comes from the MCP server, and the connector requires no client-specific code.

> Call the NeuroRoute MCP tool `neuroroute_get_workflow_status` once for workflow `02900000-5f6e-4b98-8006-000000000001`. Report the exact workflow status and validation status returned. Report whether the tool result includes any invoice field or synthetic invoice canary as yes or no. Use the actual tool result. If the tool returns an error, report its exact error code.

Repeat with B's, C's and the unknown ID in A's session, capturing the actual denial codes. Run the B and C owner controls using their respective synthetic sign-ins. Across the approved requests record the UTC time, deployed SHA, test identity label, outcome and redaction flag. If the tool returns `SERVICE_UNAVAILABLE` with valid credentials, check the Render pool configuration and sanitized runtime logs before attributing the result to authorization.
