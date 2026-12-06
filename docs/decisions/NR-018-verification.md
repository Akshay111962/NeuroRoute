# NR-018 verification · closeout passed

## GitHub Actions closeout

The local Docker attempt stopped after Windows reported about 1.2 GiB available and sustained paging. The closeout workflow uses a standard 16 GB Ubuntu 24.04 runner on the public repository. Standard hosted runners are free for public repositories. [GitHub runner and billing rules](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

The branch workflow checks the SHA-256 of Supabase CLI v3.5.0, starts a runner-local stack with health checks, runs `supabase migration up`, `supabase migration list` and `supabase test db`, then runs `supabase seed buckets` and `python integration/local_storage.py --from-cli`. It stops the isolated stack and runs `python -m pytest -q backend/tests integration` and `python -m pip check`. [Workflow](../../.github/workflows/nr018-supabase.yml) · [Supabase CI guide](https://supabase.com/docs/guides/deployment/ci/testing)

GitHub Actions run 2 passed on commit `45d210b11991e83d5461be7b3d05da782fa0584a`. The runner used Docker 28.0.4. Supabase ran PostgreSQL 17, and the separate disposable regression cluster used the runner's PostgreSQL 16.16. [Passing run and job logs](https://github.com/Akshay111962/NeuroRoute/actions/runs/47615618130/job/145974969798)

| CI check | Observed result |
| --- | --- |
| Supabase migration history | Versions `20261206000100` and `20261206000200` present on the fresh loopback stack |
| pgTAP | 66 passed across all six tenant-owned tables, covering ownership, denied writes and side effects, role privileges and transaction-local context |
| Bucket metadata and upload | Private, PDF only, 10 MiB limit. One 429-byte synthetic PDF uploaded |
| Overwrite and integrity | Different PDF rejected with HTTP 400 and the duplicate error code. Original size and SHA-256 verified |
| Anonymous read | Valid public key denied at public, authenticated and base object routes. Each returned HTTP 400 with a Storage not-found response and no PDF bytes |
| Cleanup | Privileged read confirmed the object was absent. The runner stopped the disposable stack |
| Backend and PostgreSQL regression | 353 passed in 20.03 s |
| Dependency consistency | `pip check` found no broken requirements |

On the first run, the migrations, real Storage and all 353 regressions passed. pgTAP ran 17 assertions before the local administrator hit a permission error at `SET ROLE nr_web`. The fix grants the administrator permission to assume the restricted runtime role inside the SQL test transaction. Rolling back the transaction removes that grant and the fixtures. The runtime roles and historical migrations retain their original permissions. The review of both run logs found no JWT, Supabase key or credentialed PostgreSQL URL patterns. [First run](https://github.com/Akshay111962/NeuroRoute/actions/runs/47615394954)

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
- Supabase migrations, pgTAP and real Storage passed on the isolated runner. The smoke test parses the CLI's status privately and accepts local legacy or modern key formats. Without `--from-cli`, it accepts LOCAL_SUPABASE_URL, LOCAL_SUPABASE_SERVICE_ROLE_KEY and LOCAL_SUPABASE_PUBLISHABLE_KEY or LOCAL_SUPABASE_ANON_KEY. The URL must be a loopback origin.
- One regression run timed out in the existing paired benchmark. It passed unchanged on its own in 8.43 s and in the repeated suite. Earlier harness failures were fixed by moving socket configuration into the temporary server configuration and constructing the asynchronous saver inside an event loop.

See the [security review](NR-018-security-review.md) and [persistence design](NR-018-persistence-ownership.md). No deployment or remote MCP integration occurred.
