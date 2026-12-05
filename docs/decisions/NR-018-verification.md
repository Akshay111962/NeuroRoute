# NR-018 verification · partially complete

From the project root with the existing virtual environment active, run `python -m pytest -q backend/tests/test_auth.py` and `python -m pytest -q backend/tests`.

| Local offline run | Result |
| --- | --- |
| NR-017 baseline | 318 passed in 54.31 s |
| Authentication with simulated issuer | 78 passed in 6.10 s |
| Authentication, configuration and API | 84 passed in 5.72 s |
| MCP and host probe | 38 passed in 25.23 s |
| Complete backend regression suite | 333 passed in 56.18 s |
| PostgreSQL integration suite | 20 passed in 51.73 s |
| Final combined run | 353 passed in 106.56 s |
| Dependency consistency | pip check found no broken requirements |

The 15 new negative cases check response status, challenge, cache controls and absence of endpoint execution. No tests were removed.

## Reproduce

Install the [project extras](NR-018-persistence-ownership.md#setup). Example PowerShell commands from the repository root with the environment active follow.

```powershell
$env:PG_BIN = 'C:\Program Files\PostgreSQL\17\bin'
python -m pytest -q backend/tests/test_auth.py backend/tests/test_configuration.py backend/tests/test_api.py
python -m pytest -q backend/tests/test_mcp.py backend/tests/test_mcp_demo.py backend/tests/test_mcp_security.py backend/tests/test_host_probe.py
python -m pytest -q integration
python -m pytest -q backend/tests integration
python -m pip check
```

## Evidence and limits

- Actual PostgreSQL 17 with generated TLS certificate, temporary cluster, separate logins, real migrations and forced policies. Tested owner and tenant isolation, ambiguous membership, missing context, pool reuse, append-only audit, concurrent claims, stale tokens, retries, expiry and cleanup. The existing PostgreSQL service was untouched.
- Actual LangGraph saver and review interrupt. A separate Python process read the saved state. Tests also terminated a database connection, interrupted execution after result commit, resumed review and checked the inference call count. Worker crash recovery was simulated by expiring a lease. Dispatch interruption was simulated by cancellation.
- Simulated issuer, storage HTTP transport and inference. The upload tests inject synthetic principals and exercise the real scope policy, database and PDF parser. The separate authentication tests verify signatures. Live Auth0, real inference and an end-to-end signed upload against Supabase were not tested.
- Docker's Linux engine was unreachable. Supabase CLI and the native pgTAP extension were unavailable. The Supabase CLI migrations, pgTAP assertions and live bucket operations remain **blocked**. On a disposable local stack run `supabase test db`, then supply the local legacy service-role JWT as LOCAL_SUPABASE_SERVICE_ROLE_KEY and run `python integration/local_storage.py`. This separate smoke test targets only the default loopback endpoint. Never use production credentials.
- One regression run timed out in the existing paired benchmark. It passed unchanged on its own in 8.43 s and in the repeated suite. Earlier harness failures were fixed by moving socket configuration into the temporary server configuration and constructing the asynchronous saver inside an event loop.

See the [security review](NR-018-security-review.md) and [persistence design](NR-018-persistence-ownership.md). No deployment or remote MCP integration occurred.
