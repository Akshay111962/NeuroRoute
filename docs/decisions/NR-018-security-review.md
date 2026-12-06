# NR-018 security review

The verifier accepts JWT identifiers of 1–256 visible ASCII characters. This is a local input limit. An identifier is neither an authorization grant nor replay prevention.

Following [RFC 6750 §3](https://www.rfc-editor.org/rfc/rfc6750.html#section-3), a rejected bearer token receives HTTP 401 with `invalid_token`. An approved client missing a required scope receives HTTP 403 with `insufficient_scope`. An unapproved client gets a generic 403. Missing or ambiguous credentials retain the NR-017 bare challenge. Error responses never interpolate claims.

Remote mode defaults to two health routes. Only the explicit upload switch enables the three additional handlers. Keep it disabled outside isolated synthetic tests.

The closeout verified that a valid public key could reach the gateway but could not read the synthetic PDF at any of the three tested Storage routes. The original object survived the overwrite attempt and the cleanup check confirmed its absence. pgTAP passed as the restricted runtime role with a transaction-local role grant to the test administrator. The review found no credential patterns in either run log. [Closeout evidence](NR-018-verification.md#github-actions-closeout)

## Decisions and trust boundaries

- [JWT ID](https://www.rfc-editor.org/rfc/rfc7519#section-4.1.7) is distinct from the one-use grant. Grant hashes bind a 256-bit random capability to the exact verified identity and client. No raw capability is stored.
- [Direct connections](https://supabase.com/docs/guides/database/connecting-to-postgres) suit long-lived bounded pools. Transaction poolers and [third-party Auth0 JWT forwarding](https://supabase.com/docs/guides/auth/third-party/auth0) are unnecessary here. The backend verifies tokens and is trusted to set transaction-local claims. Stolen web credentials can impersonate identities. [Forced RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) does not constrain the migration administrator.
- The worker has no direct table grants. Definer functions pin their search path. [SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html) is appropriate for competing consumers. Lease tokens fence writes. Revoked memberships prevent new claims and completion. Checks cannot cancel already transmitted bytes or external calls.
- Package discovery reported supabase 2.34.1. HTTPX was already installed and supports streamed reads and writes, so no extra SDK was added. [Standard uploads](https://supabase.com/docs/guides/storage/uploads/standard-uploads) above 6 MB may be less reliable. No resumable upload is offered. [Privileged Storage credentials](https://supabase.com/docs/guides/storage/security/access-control) bypass policies. Use an exclusive private bucket with no direct client grants. Bucket checks cannot prevent a concurrent administrator changing its visibility.
- [AsyncPostgresSaver](https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres) uses autocommit and dict rows. The serializer disallows arbitrary MessagePack modules and pickle. Checkpoints use a separate trusted role with cross-thread access. Only authorized internal operations may supply thread IDs. The local graph is unchanged in behavior.

## Outstanding risks

Storage and database commits are not atomic. Cleanup assumes an exclusive namespace, immutable keys and bounded write completion. It cannot discover arbitrary untracked objects or guarantee removal after an exceptionally late write. A failed cleanup can stop the worker and requires restart. Monitor abandoned intents, suspended memberships, purges and uncertain dispatches. Audit retention needs an operator-approved schedule. No immediate JWT revocation, quotas, malware isolation, production backup validation or remote workflow approvals are provided. Never expose local mode publicly.
