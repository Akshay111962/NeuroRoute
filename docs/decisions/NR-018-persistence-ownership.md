# NR-018 persistence and ownership

This opt-in backend is for synthetic evaluation. [Verification](NR-018-verification.md) · [Security review](NR-018-security-review.md)

NR-018's migrations, pgTAP and private Storage checks passed on an isolated GitHub Actions runner. The validation used local services and synthetic data. [Runner workflow](../../.github/workflows/nr018-supabase.yml) · [Verification record](NR-018-verification.md#github-actions-closeout)

## Setup

1. Install the extras in the project virtual environment with `python -m pip install -e ".[persistence,test,mcp,benchmark]"`. Keep the default local mode for existing local APIs and STDIO. No database is opened at import.
2. For an isolated PostgreSQL test, set `PG_BIN` to the PostgreSQL 17 binary directory and run `python -m pytest -q integration`. The harness creates and removes its own password-protected loopback cluster. Run as a normal OS user. It needs no Supabase account.
3. For a new disposable Supabase project, review both SQL migrations in order. The CI workflow runs `supabase start`, `supabase migration up`, `supabase migration list` and `supabase test db`, followed by `supabase seed buckets`. These commands target the runner's local services. Never reset a shared database. The migration owner must be able to create roles and bypass forced policies for narrowly scoped definer functions. Keep both private schemas out of the Data API. Provision the private bucket in config.toml, with PDF-only MIME and a 10 MiB ceiling. Deny all client storage access.
4. On a TLS-enabled test database, set MIGRATION_DATABASE_URL for the administrator process only. Run `python -m neuroroute.database.checkpoints`, then unset it. This runs the pinned saver's versioned setup and grants DML only on its three operational tables. Assign distinct passwords to the three login roles using a secure administrator session. Install the CA via PGSSLROOTCERT. The application requires verify-full TLS and HTTPS. The plain HTTP Docker stack is not a runtime configuration.
5. As administrator create an app_users UUID, its exact user_identities issuer and provider-qualified subject, a named tenant, a member row and a connected_clients row. See `provision` in the integration fixture for synthetic inserts. There is no automatic enrollment. Exactly one active match is required.
6. Supply [NR-017 settings](NR-017-api-authentication.md#configuration), NEUROROUTE_AUTH_MODE=remote and NEUROROUTE_REMOTE_UPLOADS_ENABLED=true. Supply the unprefixed variables in [.env.example](../../.env.example) through process-specific environments. DATABASE_URL uses nr_web for `python -m neuroroute` and nr_worker for `python -m neuroroute.worker`. CHECKPOINT_DATABASE_URL uses nr_checkpoint. Use direct postgresql:// URLs without query parameters. Set SUPABASE_URL, SUPABASE_SECRET_KEY and DOCUMENT_RETENTION_DAYS. One day is an example only for synthetic data. Run the worker separately. Startup checks roles, forced RLS, checkpoint availability and bucket restrictions. Shutdown drains current work and closes clients and pools.

## Remote API

Health-only mode remains available without persistence. With uploads enabled, these are the only additional routes. All require a bearer token.

| Method and path | Scope | Contract |
| --- | --- | --- |
| POST /api/v1/uploads | document:upload | JSON object with optional filename (discarded), content_length, content_type and UUID idempotency_key. 201 returns upload_id, upload_token, expires_at and max_bytes. Duplicate key returns 409 while the intent exists. |
| POST /api/v1/uploads/{upload_id}/content | document:upload | X-NeuroRoute-Upload-Token header and one multipart file named file. 202 returns document_id, QUEUED status and message. |
| GET /api/v1/documents/{document_id} | document:read | ID, status, page_count, error_code and created_at only. Invisible documents return 404. |

## Transactions and recovery

The first migration creates eleven tables in nr. Identity, membership and client tables are administrator-managed. The web role resolves the signed identity and client, sets five transaction-local values and queries through forced owner policies. Intent access additionally binds the exact issuer, subject and client. A random UUID doubles as immutable version and object basename. Composite foreign keys bind documents, jobs and workflows to their owners.

A conditional update consumes the hashed capability before reading the multipart spool. Signature, length and MIME checks precede streaming. Read-back verifies SHA-256. The document, intent completion, audit event and job commit together. Full PDF parsing, page limits and configured OCR run asynchronously. QUEUED does not mean the PDF passed parsing.

The second migration grants the worker only four definer functions. SKIP LOCKED claims one eligible job. Heartbeats and final writes require a live lease, random token, worker, exact version and active membership. Retryable transport errors back off within the attempt limit. Crashes release work by expiry. No database lock spans parsing or inference.

DurableWorkflows is internal only. One version has one workflow and one dispatch marker. An unresolved dispatch is conservatively UNCERTAIN even while the call is in flight. An administrator must reconcile it against provider records. There is no automatic redispatch. Execution, usage and review decisions persist separately from the graph. The workflow UUID is the private checkpoint thread ID. Restore rebuilds the evaluation and interrupt graph from the saved execution. It has no inference node capable of dispatch. Local workflows remain in memory.

## Retention and rollback

Expired documents disappear from web queries immediately. Worker cleanup reconciles expired pending intents, failed or abandoned transfers and expired documents. A ten-minute grace period allows in-flight operations to drain. A durable purging marker survives failure. Checkpoints and private objects are removed before deleting metadata and cascading jobs and workflows. Only tracked keys are eligible. Audit events remain append-only until an administrator applies an approved retention policy. No real-document retention policy is implied.

Disable uploads and stop the worker for rollback. Preserve backups of both schemas and the bucket together. Restore a consistent snapshot or roll forward with a reviewed migration. Never roll back dispatch records independently. For a disposable test project, remove objects through Storage before discarding the project. There is no destructive down migration.
