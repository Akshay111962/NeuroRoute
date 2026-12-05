# NR-018 persistence and ownership · proposed

The supplied specification begins partway through testing. Confirm the earlier security and API requirements before granting database privileges or exposing upload routes.

- Map verified issuer and subject to a user. Resolve an approved client and active membership server-side. Never merge by email.
- Use separate migration, web and worker roles. Enforce owner and tenant predicates on reads and writes with transaction-local context. [PostgreSQL RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) cannot restrict a superuser or a role with BYPASSRLS.
- Consume a short-lived upload grant atomically. Stream a bounded PDF to a private server-selected object, verify integrity and reconcile interrupted uploads. [Supabase service credentials](https://supabase.com/docs/guides/storage/security/access-control) can bypass storage policies, so check ownership before accessing objects.
- Claim PostgreSQL jobs in short transactions. Fence completion by lease generation. Keep OCR and inference outside locks.
- Protect [LangGraph checkpoints](https://docs.langchain.com/oss/python/langgraph/persistence) and execution records with ownership checks. Persist dispatch intent before inference. Never retry an uncertain external call automatically.

No migrations, persistent services, retention jobs or new remote endpoints are active in this partial revision. Local setup remains unchanged.
