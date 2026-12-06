# NR-018 verification · partially complete

## GitHub Actions closeout

The local Docker attempt stopped after Windows reported about 1.2 GiB available and sustained paging. The closeout workflow uses a standard 16 GB Ubuntu 24.04 runner on the public repository. Standard hosted runners are free for public repositories. [GitHub runner and billing rules](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

The branch workflow checks the SHA-256 of Supabase CLI v3.5.0, starts a runner-local stack with health checks, runs `supabase migration up`, `supabase migration list` and `supabase test db`, then runs `supabase seed buckets` and `python integration/local_storage.py --from-cli`. It stops the isolated stack and runs `python -m pytest -q backend/tests integration` and `python -m pip check`. [Workflow](../../.github/workflows/nr018-supabase.yml) · [Supabase CI guide](https://supabase.com/docs/guides/deployment/ci/testing)

The pgTAP plan contains 66 assertions across all six tenant-owned tables, runtime role privileges, migration history, denied writes and transaction-local context. The Storage script checks the bucket, validates the local public key through the gateway, tests anonymous reads with that key, verifies read-back and overwrite rejection, and checks that cleanup removed the synthetic object. **Actual runner results are pending.** The previous PostgreSQL and offline results below remain the baseline.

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
- The earlier Windows runs could not verify Supabase CLI migrations, pgTAP or live bucket operations. The branch workflow now handles those checks inside an isolated runner. The smoke test parses the CLI's status privately and accepts local legacy or modern key formats. Without `--from-cli`, it accepts LOCAL_SUPABASE_URL, LOCAL_SUPABASE_SERVICE_ROLE_KEY and LOCAL_SUPABASE_PUBLISHABLE_KEY or LOCAL_SUPABASE_ANON_KEY. The URL must be a loopback origin.
- One regression run timed out in the existing paired benchmark. It passed unchanged on its own in 8.43 s and in the repeated suite. Earlier harness failures were fixed by moving socket configuration into the temporary server configuration and constructing the asynchronous saver inside an event loop.

See the [security review](NR-018-security-review.md) and [persistence design](NR-018-persistence-ownership.md). No deployment or remote MCP integration occurred.
