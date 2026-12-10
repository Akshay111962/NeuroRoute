# NR-024 Hosted Supabase readiness

**Status on 10 December 2026 — VERIFIED — HOSTED SUPABASE INTEGRATION COMPLETE.**

All NR-024 hosted phases (A–G) executed and passed against `neuroroute-prod` (`anoqbluohuqqfstyaurs`, Tokyo `ap-northeast-1`, Free plan, PostgreSQL `17.12`). Existing tracked changes, NR-018, NR-021, and unrelated untracked artifacts were preserved. Live Auth0 remains deferred (`NEUROROUTE_AUTH_MODE=local`, `NEUROROUTE_REMOTE_UPLOADS_ENABLED=false` for default startup); hosted integration verification used synthetic principals inside an isolated in-process harness with mocked workflow inference and zero real user documents or live LLM calls.

## Migration and component inventory

| Source | What the repository implements |
| --- | --- |
| [20261206000100_foundation.sql](../../supabase/migrations/20261206000100_foundation.sql) | Creates `nr`, `nr_checkpoints`, and the three restricted login roles `nr_web`, `nr_worker` and `nr_checkpoint`. Creates 11 tables in `nr` with enabled and forced RLS. Six tenant-owned tables get explicit policies. Identity and membership are privately resolved from issuer, subject and client ID. |
| [20261206000200_worker.sql](../../supabase/migrations/20261206000200_worker.sql) | Adds four worker-only operations for atomic claims, fenced updates and two-phase cleanup. The worker has no direct table grants. |
| [supabase/config.toml](../../supabase/config.toml) | Defines the `invoice-quarantine` private bucket, restricted to PDF and 10 MiB. Bucket provisioning is separate from SQL migration application. |
| [Checkpoint bootstrap](../../backend/neuroroute/database/checkpoints.py) | Applies the pinned LangGraph saver setup with migration credentials. Creates the saver tables inside `nr_checkpoints` and grants the checkpoint role DML on three operational tables. The migration-tracking table stays under the setup owner. |
| [Persistence pool](../../backend/neuroroute/database/pool.py) and [Storage client](../../backend/neuroroute/database/storage.py) | Enforce TLS, bounded pools, role checks, forced RLS at startup, per-transaction identity context, private bucket metadata, no overwrite, and read-back size and SHA-256. |
| [Upload handlers](../../backend/neuroroute/api/uploads.py), [worker](../../backend/neuroroute/worker.py) and [durable workflows](../../backend/neuroroute/workflows/durable.py) | Implement single-use hashed upload grants, asynchronous parsing and lease recovery, workflow execution and attempt records, and checkpointed review. Durable workflows are internal and accept one bounded model attempt. The local dashboard history is in memory. Durable execution history for this milestone means the stored workflow and attempt rows. |

The 11 tables are `app_users`, `user_identities`, `tenants`, `memberships`, `connected_clients`, `upload_intents`, `documents`, `jobs`, `workflows`, `workflow_attempts` and `audit_events`. Runtime logins must own no relations, have no role memberships, and hold no superuser, bypass-RLS, role creation, database creation or replication privileges. The migration owner needs role and schema creation rights. The five security-definer functions need an owner that can read through forced RLS and the fixed `pg_catalog,pg_temp` search path. Verify the actual owner and flags on the target. [Supabase custom roles](https://supabase.com/docs/guides/database/postgres/roles) · [RLS and bypass privileges](https://supabase.com/docs/guides/database/postgres/row-level-security)

NR-018 CI recorded **353 regression tests**, **66 pgTAP assertions**, and actual private Storage upload, SHA-256 read-back, overwrite rejection, client denial and cleanup on a disposable runner-local Supabase stack. The separate PostgreSQL harness exercised real migrations and roles with simulated Storage, identity and inference. Its fixture drops existing fixture data using `TRUNCATE` inside its own temporary cluster. [NR-018 verification](NR-018-verification.md) · [CI workflow](../../.github/workflows/nr018-supabase.yml)

## Hosted connection requirements

Select an existing, dedicated Free project containing no live records. Project creation, changes to the linked project, and all billable add-ons require approval. Confirm the actual organization plan and available free slot in the dashboard. Use the project’s Connect panel, the project-managed CA, the PostgreSQL server version, and the settings for both database and Storage from that same project. PostgreSQL 17 is the current baseline in `supabase/config.toml`. Run hosted compatibility checks if the project reports another major version. Keep `nr` and `nr_checkpoints` outside the exposed Data API schemas. [Supabase deployment](https://supabase.com/docs/guides/deployment) · [Free plan limits](https://supabase.com/docs/guides/platform/billing-on-supabase)

| Connection | Decision for NR-024 |
| --- | --- |
| Direct PostgreSQL, port 5432 | Preferred when IPv6 is reachable. Preserves Psycopg sessions and supports the existing session startup options, prepared statements and checkpoint access. Use the exact hostname from Connect and the role name `nr_web`, `nr_worker` or `nr_checkpoint`. |
| Shared Supavisor session mode, port 5432 | Free IPv4 alternative. Use the Connect hostname and the login format `nr_web.<project-ref>`, `nr_worker.<project-ref>` or `nr_checkpoint.<project-ref>`. Confirm PostgreSQL `current_user` equals the unsuffixed role. Before accepting it, verify `search_path`, statement/lock timeouts, transaction-local context cleanup, repeated parameterized queries beyond Psycopg's default prepare threshold, and the actual LangGraph write/read/restore path. Stop on any mismatch. |
| Shared Supavisor transaction mode, port 6543 | Outside this rollout. Transaction-local tenant context is set inside one transaction, while connection startup options, prepared statements and checkpoint sessions have additional requirements. The current application enables Psycopg's normal preparation behavior. |

Direct and session modes both require `verify-full` and a CA trusted for the exact endpoint. Start with `DATABASE_POOL_MIN_SIZE=1` and `DATABASE_POOL_MAX_SIZE=2` per pool. Web and worker each open a regular pool and a checkpoint pool, so that configuration allows up to eight application connections across one web process and one worker, before staging tooling. Reassess against the actual plan and pooler limits before increasing concurrency. Existing pins are Psycopg 3.3.9, psycopg-pool 3.3.3, LangGraph 1.2.25 and LangGraph PostgreSQL saver 3.2.1. [Supabase connections](https://supabase.com/docs/guides/database/connecting-to-postgres) · [TLS verification](https://supabase.com/docs/guides/platform/ssl-enforcement) · [Psycopg preparation](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html)

## Environment variables

| Scope | Variables |
| --- | --- |
| CLI inspection | `SUPABASE_ACCESS_TOKEN` if the CLI has no existing login, plus `SUPABASE_DB_PASSWORD` explicitly set for this session. Supplying the password avoids the CLI automatically creating a temporary hosted login role. |
| Admin verification and post-approval bootstrap | `PGSSLROOTCERT` points to the downloaded certificate. Set `PGSSLMODE=verify-full` for PostgreSQL tools. `MIGRATION_DATABASE_URL` is used only for the checkpoint bootstrap after approval and uses the approved migration login. |
| Persistence runtime or isolated harness | `DATABASE_URL` uses `nr_web` or `nr_worker` per process. `CHECKPOINT_DATABASE_URL` uses `nr_checkpoint`. These are separate `postgresql://` URLs with percent-encoded credentials and without query parameters or fragments. `PGSSLROOTCERT` points to the trusted CA. `DATABASE_SSL_MODE=verify-full`. |
| Storage | `SUPABASE_URL=https://<project-ref>.supabase.co` or the exact HTTPS origin shown in Connect. `SUPABASE_SECRET_KEY` is the server-only `sb_secret_…` key. `SUPABASE_STORAGE_BUCKET=invoice-quarantine`. Use a distinct publishable key solely to verify client access is denied. |
| Limits | `CHECKPOINT_SCHEMA=nr_checkpoints`, `DATABASE_POOL_MIN_SIZE=1`, `DATABASE_POOL_MAX_SIZE=2`, `DOCUMENT_RETENTION_DAYS=1` for synthetic records, `MAX_DOCUMENT_SIZE=10485760` and `UPLOAD_TOKEN_TTL_SECONDS=120`. Worker defaults are `WORKER_ID=worker`, `WORKER_CONCURRENCY=1`, `WORKER_POLL_INTERVAL=2`, `WORKER_LEASE_SECONDS=120` and `WORKER_MAX_ATTEMPTS=3`. Give each test worker process a distinct ID. |
| Isolated identity test | Keep `NEUROROUTE_AUTH_MODE=local` and `NEUROROUTE_REMOTE_UPLOADS_ENABLED=false` for normal use. Construct the test settings directly with synthetic issuer/JWKS origin, audience and client IDs as in `integration/test_persistence.py`. Use native-text fixtures with OCR disabled in the harness. No hosted issuer settings are needed for NR-024. |

Use separate process environments and secret storage for the admin and each runtime login. The Storage secret bypasses Storage RLS. The existing upload handlers and worker must establish ownership or lease authority before invoking privileged Storage operations. A publishable project API key represents the unauthenticated client in the Storage checks. It does not enroll a user. Keep `NEUROROUTE_REMOTE_UPLOADS_ENABLED=false` in any served process while Auth0 is deferred. The isolated harness can instantiate remote settings and scope policy in-process and inject the existing test principals without exposing an HTTP listener. [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys) · [Storage access control](https://supabase.com/docs/guides/storage/security/access-control) · [Avoiding CLI-created login roles](https://supabase.com/kb/troubleshooting/permission-denied-when-deleting-the-cli_login_postgres-role-808bae)

## Link and migration dry run

These commands are prepared for the owner to run after identifying the approved dedicated project. Use Supabase CLI 3.5.0, the version pinned in NR-018 CI. Confirm the executable and supported flags with `supabase --version`, `supabase db push --help` and `supabase migration list --help`. Use a fresh PowerShell session with an existing CLI login or a process-scoped access token from the account dashboard. The temporary CLI work directory keeps link metadata and results out of the existing checkout. [Supabase CLI 3.5.0](https://github.com/supabase/cli/releases/tag/v3.5.0) · [Hosted dry-run documentation](https://supabase.com/docs/guides/local-development/local-and-hosted-projects)

```powershell
Set-Location D:\NeuroRoute
$nrRef = Read-Host 'Approved Free project reference'
$nrCliRoot = Join-Path ([System.IO.Path]::GetTempPath()) "neuroroute-nr024-$([guid]::NewGuid())"
$nrSupabaseDir = Join-Path $nrCliRoot 'supabase'
[System.IO.Directory]::CreateDirectory($nrSupabaseDir) | Out-Null
Copy-Item -LiteralPath '.\supabase\config.toml', '.\supabase\migrations' -Destination $nrSupabaseDir -Recurse
$nrDbSecret = Read-Host 'Supabase database password' -AsSecureString
try {
    $env:SUPABASE_DB_PASSWORD = [System.Net.NetworkCredential]::new('', $nrDbSecret).Password
    if (-not $env:SUPABASE_DB_PASSWORD) { throw 'An explicit database password is required' }
    supabase link --project-ref "$nrRef" --workdir "$nrCliRoot"
    if ($LASTEXITCODE -ne 0) { throw 'Supabase link failed' }
    supabase migration list --remote --workdir "$nrCliRoot"
    if ($LASTEXITCODE -ne 0) { throw 'Migration history inspection failed' }
    supabase db push --dry-run --remote --workdir "$nrCliRoot"
    if ($LASTEXITCODE -ne 0) { throw 'Migration dry run failed' }
} finally {
    Remove-Item Env:SUPABASE_DB_PASSWORD -ErrorAction SilentlyContinue
    $nrDbSecret.Dispose()
}
```

A fresh target should show `20261206000100` and `20261206000200` pending in that order and no conflicting `nr` objects or runtime roles. An already-initialized target should show both versions applied with no pending changes, and matching catalog and schema. Review any partial history, unexpected migration, name collision, target mismatch or drift before proceeding. A dry run identifies pending files. It does not execute their SQL or prove permissions on the target. Keep `db pull`, migration repair and hosted reset outside this procedure. [Supabase migrations](https://supabase.com/docs/guides/deployment/database-migrations)

Use an existing Postgres client to establish a read-only verified-TLS session and collect the [catalog inventory](../../integration/nr024_catalog.sql). Substitute the exact Connect host, port and administrator username. The code below uses the local PostgreSQL 17 client location already present on this laptop. The password prompt stays interactive.

```powershell
$env:PGSSLROOTCERT = 'C:\secure\supabase-project-ca.crt'
$env:PGSSLMODE = 'verify-full'
$nrPg = 'C:\Program Files\PostgreSQL\17\bin'
$nrDbHost = Read-Host 'Database hostname from Connect'
$nrDbPort = 5432
$nrAdminRole = Read-Host 'Administrator login from Connect'
& "$nrPg\psql.exe" -X -W -h $nrDbHost -p $nrDbPort -U $nrAdminRole -d postgres `
    -v ON_ERROR_STOP=1 -c 'begin read only' -f integration/nr024_catalog.sql -c 'rollback'
```

Check migration owner capabilities, TLS, existing schemas, table RLS flags, privileges, the fixed definer search paths and existing Storage policies. Confirm exposed schemas from project settings. If `nr` and `nr_checkpoints` already exist, export schema-only metadata with `pg_dump` and compare it against the existing migrations and checkpoint bootstrap. Use TLS and a `pg_dump` version at least as new as the target. Store the output outside the checkout.

```powershell
& "$nrPg\pg_dump.exe" -W -h $nrDbHost -p $nrDbPort -U $nrAdminRole -d postgres `
    --schema-only --schema=nr --schema=nr_checkpoints `
    --file (Join-Path $nrCliRoot 'hosted-schema.sql')
```

Read the bucket metadata independently with the existing `Storage.check()` after credentials are available, or run the following in a read-only transaction as the administrator on Supabase. On a fresh project the row is expected to be absent. After provisioning it must be private, PDF-only and 10 MiB. Review all `storage.buckets` and `storage.objects` policies for rules that could cover the bucket. [Private bucket semantics](https://supabase.com/docs/guides/storage/buckets/fundamentals)

```sql
begin read only;
select id, public, file_size_limit, allowed_mime_types
from storage.buckets
where id = 'invoice-quarantine';
rollback;
```

## Hosted verification after approval

1. Apply the two existing migrations with `supabase db push --remote --workdir "$nrCliRoot"` only after review. Re-run the history and catalog checks. Provision the private bucket separately using the config from the verified workspace, with `supabase seed buckets --remote --workdir "$nrCliRoot"` or its equivalent in the dashboard. If a bucket already exists, inspect its settings before approving any modification. [Supabase CLI bucket seeding](https://supabase.com/docs/reference/cli/supabase-seed-buckets)
2. Assign distinct passwords to the three existing login roles through an approved administrator connection using the interactive `psql` command `\password <role>`. Run `python -m neuroroute.database.checkpoints` using the administrator-only `MIGRATION_DATABASE_URL` and `PGSSLROOTCERT`, then remove that URL from the setup shell. Verify the DB role checks, checkpoint schema search path, bounded timeouts and actual engine startup for the selected connection mode. [Secure role credentials](https://supabase.com/kb/troubleshooting/provisioning-credentials-without-log-exposure) · [LangGraph saver setup](https://reference.langchain.com/python/langgraph.checkpoint.postgres)
3. Reuse the scoped operations and assertions below in an isolated harness with hosted service connections. The existing integration entry point initializes and truncates its own local database, and the existing Storage script accepts loopback origins. Keep those boundaries intact. Use the same synthetic identity and authorization helpers and mocked model or extraction results for this persistence milestone.

| Required evidence | Verification and pass condition |
| --- | --- |
| 1–4. Connectivity, migrations, roles and RLS | Authenticate as each restricted role over verified TLS. Start the existing pools. Check exact owners, history, role grants, 11 forced-RLS tables, 24 application policies, five restricted definer functions, and four checkpoint tables after setup. Verify an actual owner sees their own document and that a fresh checkout has no leftover tenant context. |
| 5. Cross-tenant denial | Enroll synthetic A and B in one tenant and C in a second tenant using the existing provisioning approach with a fresh UUID for each record. Assert owner access, same-tenant non-owner denial and cross-tenant denial for document, job and workflow records. Reject wrong client, replay, inactive or ambiguous membership and absent identity context. Assert no mutation or object creation on denied operations. |
| 6–10. Storage and integrity | Use a generated PDF tied to a single-use grant. Upload under the expected UUID object key, download with authorized server credentials, and compare byte length and SHA-256. Attempt a different payload with the same key and `x-upsert: false`, then verify the original digest. Use the distinct publishable key on the public, authenticated and normal object routes to assert denial and absence of PDF bytes. Confirm deletion only for the run’s exact object keys through Storage, then verify absence. |
| 11–13. Workflow, checkpoint and worker recovery | Allow a job to be claimed concurrently by two workers. Confirm one claim, expiry recovery with a fresh token, stale worker denial, and one final document result. Store a synthetic workflow result, close and reopen the pools, and restore the private checkpoint thread in a separate process. Confirm a paused review and no repeat inference after restore or a marked uncertain dispatch. |
| 14–15. Execution history and review | Confirm the authorized owner can retrieve the stored execution and attempt record, including synthetic usage, cost and latency, after reopening connections. Persist a review decision, restore again and assert the same decision and one dispatch. Other synthetic users must see none of these records. |

Reserve a dedicated test run ID and an explicit list of created record and object UUIDs before writes. Use existing retention and worker cleanup for tracked files after the grace window, or an approved targeted cleanup in the disposable project. Remove checkpoint threads through the saver and files through the Storage API, then verify absence. Any administrator-only cleanup of audit and identity rows must be reviewed and scoped to the run's exact IDs, with owned dependencies removed first. Never run the integration fixture's `TRUNCATE` against the hosted target.

## Hosted execution evidence and current state

All hosted phases completed on `neuroroute-prod` (`anoqbluohuqqfstyaurs`, `ap-northeast-1`) with zero blockers and clean synthetic resource cleanup:

| Phase | Scope & Verification | Result |
| --- | --- | --- |
| Preflight & TLS fix | [preflight.py](../../backend/neuroroute/database/preflight.py) and [nr024_preflight.ps1](../../tools/nr024_preflight.ps1) verify client-side TLS (`db.pgconn.ssl_in_use`), `sslmode="verify-full"`, and pinned official Supabase CA SHA-256 independently of `pg_stat_ssl.ssl` (`pooler_backend_tls`). Direct IPv6 was unreachable from the Windows runner; Supavisor session mode (`aws-1-ap-northeast-1.pooler.supabase.com:5432`) passed (`client_tls=true`, `pooler_backend_tls=false`, `read_only=true`, PostgreSQL `17.12`). | **PASSED** (`exit 0`) |
| Migrations | Applied only `20261206000100_foundation.sql` (`cd88b23ed96dc6fc8b70db89092cbce074eb17085127a0bbbfde659334cf6b75`) and `20261206000200_worker.sql` (`d13af10ac16739c88b20dda170239eddba7fb27e2f67ec68be5e73786e6d17ac`) once via `supabase db push --remote --skip-vault --yes`. Verified both versions in `supabase_migrations.schema_migrations`, schemas `nr` and `nr_checkpoints`, `11` forced-RLS tables, `24` policies, `5` pinned `SECURITY DEFINER` functions + invoker `nr.context()`, `default_grants: []`, and `data_api_overrides: []`. | **PASSED** (`exit 0`) |
| Runtime role credentials | Assigned three distinct masked passwords via interactive `psql` `\password` (`nr_web`, `nr_worker`, `nr_checkpoint`). Confirmed `LOGIN`, `NOINHERIT`, `NOBYPASSRLS`, zero superuser/createdb/createrole/replication, zero memberships, and zero relation ownership. *(Owner advisory: rotate the administrator DB password if exposed outside a masked terminal.)* | **PASSED** |
| Private Storage | Provisioned `invoice-quarantine` (`public: false`, `application/pdf` only, `10485760` bytes / `10 MiB`) via `supabase seed buckets --remote --yes`. Verified `Storage.check()`, `text/plain` MIME rejection, `>10 MiB` (`10,485,769`-byte) rejection, synthetic PDF upload (`429` bytes), `x-upsert: false` overwrite rejection, SHA-256 read-back & mismatch rejection, publishable-key denial across `object/public/`, `object/authenticated/`, `object/`, bucket inspect, and upload (`HTTP 400` wrapping `403` RLS denial, zero `%PDF-` bytes), and test object deletion. | **PASSED** (`exit 0`) |
| Checkpoint persistence | Confirmed Supavisor session mode applies `-c search_path=nr_checkpoints,pg_temp`. Executed [checkpoints.py](../../backend/neuroroute/database/checkpoints.py) (`AsyncPostgresSaver.setup()` with strict `JsonPlusSerializer(allowed_msgpack_modules=None)`). Verified `4` tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) and `3` `thread_id` indexes inside `nr_checkpoints` (`0` in `public`), `nr_checkpoint` DML grants on the 3 runtime tables only, `nr_web`/`nr_worker`/`anon`/`authenticated`/`service_role` denied (`nr_web` live `InsufficientPrivilege`), and pause/reconnect/resume (`WAITING_FOR_REVIEW` -> `REJECTED`) + `adelete_thread()` cleanup. | **PASSED** (`exit 0`) |
| Hosted integration & security | Isolated harness executed all 4 live suites on `neuroroute-prod`: **(G1)** 3-identity isolation (`A` owner, `B` same-tenant, `C` cross-tenant), missing context, invalid/unlinked client, inactive membership (`403` + worker skips), and ambiguous membership (`403`); **(G2)** authorized `POST /uploads` + concurrent one-time token replay (`[202, 404]`), `nr.documents` metadata, `Storage.verify()` SHA-256, overwrite denial, and public route denial; **(G3)** concurrent atomic `worker.claim()`, lease expiration & fresh token recovery, stale/wrong worker fencing, and `READY` document parse (`ocr_mode="disabled"`); **(G4)** mocked `DurableWorkflows` human review (`WAITING_FOR_REVIEW` -> disconnect/reconnect -> `ACCEPT_FOR_MANUAL_USE` -> `HUMAN_ACCEPTED` -> second reconnect) with `inference_dispatch_count=1` and persisted synthetic cost/provider/model; **(G5)** **one sequential cleanup worker** pass + UUID-scoped cleanup leaving `0` test rows in `nr` / `nr_checkpoints` and `0` test objects in `invoice-quarantine`. | **PASSED** (`exit 0`) |
| Combined local regression & integration | Executed `$env:PG_BIN='C:\Program Files\PostgreSQL\17\bin'; python -m pytest -q backend/tests integration; python -m pip check` against local backend + disposable TLS-enabled PostgreSQL `17.5`. | **530 passed in 106.23s**, `pip check` clean |

### Deployment requirements, known limitations, and recovery instructions

- **Deployment requirements:** Enforce `sslmode="verify-full"` with pinned CA via `PGSSLROOTCERT`, keep `DATABASE_POOL_MIN_SIZE=1` and `DATABASE_POOL_MAX_SIZE=2` per pool, keep `nr` and `nr_checkpoints` unexposed in PostgREST (`public, graphql_public` only), and configure live Auth0 OIDC (`NEUROROUTE_AUTH_MODE=remote`, `NEUROROUTE_AUTH_ISSUER_URL`, `NEUROROUTE_AUTH_JWKS_URL`, `NEUROROUTE_AUTH_AUDIENCE`, `NEUROROUTE_AUTH_ALLOWED_CLIENT_IDS`) before enabling `NEUROROUTE_REMOTE_UPLOADS_ENABLED=true` on any served endpoint.
- **Known limitations:** Direct PostgreSQL IPv6 (`db.<ref>.supabase.co:5432`) is unreachable from IPv4-only Windows hosts, requiring Supavisor session mode on port `5432` (transaction mode `6543` remains unsupported). Supabase project-level SSL Enforcement is currently off (`pooler_backend_tls=false` while `client_tls=true`). The existing `worker.cleanup()` routine has a repeated-purging concern under concurrency; run **at most one cleanup worker** sequentially (`index == 0`). Auth0 JWT issuance and live LLM calls were not exercised in Phase G (synthetic principals + mocked `DurableWorkflows` inference were used).
- **Recovery instructions:**
  - Re-verify database schema, grants, and TLS without mutating state using [nr024_preflight.ps1](../../tools/nr024_preflight.ps1) and [nr024_catalog.sql](../../integration/nr024_catalog.sql) (`begin read only ... rollback`).
  - Recover stalled parse jobs via expired `lease_until` re-claim (`nr.claim()`); resume paused workflows without re-running inference via `DurableWorkflows.restore()`; purge expired documents/uploads sequentially through one cleanup worker (`worker.cleanup()`) which calls `adelete_thread()` and `Storage.remove()` before `nr.purged()`.
  - Rotate runtime passwords interactively in `psql` (`\password nr_web`, `\password nr_worker`, `\password nr_checkpoint`) and never run `integration/test_persistence.py` (`TRUNCATE`) against a hosted Supabase project.
