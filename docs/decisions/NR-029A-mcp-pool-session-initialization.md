# NR-029A · Read-only MCP pool session initialization

The operator's Supabase Session pooler check succeeded for `nr_web` authentication, TLS 1.3 with `verify-full`, and `search_path`. The startup option for `default_transaction_read_only` left the value `off`, while applying it with `SET SESSION` succeeded. The existing pool rejected those connections during its read-only check, preventing startup.

## Change

Psycopg's `configure` callback runs for every newly opened connection before it becomes available. The dedicated MCP pool uses that callback to verify TLS and the pinned CA, set the session default to read-only on an autocommit connection, and verify both the default and the effective transaction mode on the next statement. The existing runtime role and forced RLS checks still run before the callback returns. If any check fails, the pool discards the connection. If it cannot establish its minimum number of valid connections, startup fails within the existing readiness timeout. [Psycopg pool lifecycle](https://www.psycopg.org/psycopg3/docs/advanced/pool.html#connections-life-cycle) · [PostgreSQL SET SESSION](https://www.postgresql.org/docs/17/sql-set.html) · [PostgreSQL transaction defaults](https://www.postgresql.org/docs/17/runtime-config-client.html)

The fix retains `verify-full`, the CA pin, connection limits, the configured search path, and `SET TRANSACTION READ ONLY` on each workflow status request. `SET SESSION` applies to the current SQL connection. Database roles, grants, RLS policies, and the other application pools retain their existing behavior. [Pool implementation](../../backend/neuroroute/database/pool.py) · [Original Render configuration](NR-027A-render-readiness.md)

## Startup diagnostics

The Render JSON formatter exposes the following fixed event names. A specific connection initialization failure can appear before a final `mcp_database_pool_not_ready` event as the pool retries. The events omit the DSN, credentials, certificate path, SQL error detail and raw exception text.

| Event | Meaning |
| --- | --- |
| `mcp_database_invalid_config` | The MCP database configuration is invalid or the explicitly opened pool has no configured database. |
| `mcp_database_ca_failed` | The configured certificate file could not be read or did not match the expected CA pin. |
| `mcp_database_tls_failed` | A connected session failed the TLS or CA verification checks. |
| `mcp_database_read_only_failed` | The session command failed, the read-only default remained off, or the effective transaction mode was not read-only. |
| `mcp_database_role_failed` | The role check failed or rejected the connected role. |
| `mcp_database_rls_failed` | The catalog check failed or did not confirm the expected forced RLS controls. |
| `mcp_database_pool_not_ready` | The pool did not establish its minimum number of validated connections before the startup deadline. This category also covers failures before a connection reaches the setup callback. |

## Local verification

- **135 focused tests passed** in 6.54 s. The pool tests started with read-write sessions and exercised initialization on multiple fresh connections, TLS and CA rejection, a failed or ineffective session setting, an unsafe role, missing RLS, and readiness timeout. They also checked that failure events contain no driver details or credentials.
- **The ownership integration test passed** in 29.55 s against disposable TLS-enabled PostgreSQL. It verified both read-only settings on a pooled connection and exercised the existing MCP authorization and ownership behavior.
- **569 tests passed** in 104.51 s across the full backend and persistence suites, with zero failures.
- **Dependency, whitespace, and targeted credential checks passed.**

## Hosted verification after approval

Deploy the reviewed revision to the existing Render service. Confirm startup and public health, then verify an owned synthetic workflow through MCP with uploads disabled. Check the sanitized logs if startup fails. Record the deployed SHA and the authorized MCP result in the NR-029 verification report. [NR-029 live verification plan](NR-029-live-workflow-verification.md)
