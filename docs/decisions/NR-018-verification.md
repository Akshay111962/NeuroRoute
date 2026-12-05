# NR-018 verification · partially complete

From the project root with the existing virtual environment active, run `python -m pytest -q backend/tests/test_auth.py` and `python -m pytest -q backend/tests`.

| Local offline run | Result |
| --- | --- |
| NR-017 baseline | 318 passed in 54.31 s |
| Authentication with simulated issuer | 78 passed in 6.10 s |
| Complete backend regression suite | 333 passed in 55.13 s |

The 15 new negative cases check response status, challenge, cache controls and absence of endpoint execution. No tests were removed.

PostgreSQL 17 was running but no database was accessed. Docker's Linux engine was unreachable and the Supabase CLI was absent from PATH. Local Supabase integration is blocked. Migrations, RLS, storage, worker concurrency and workflow recovery remain unimplemented and untested. No live Auth0 test or deployment occurred.

See the [security review](NR-018-security-review.md) and [proposed persistence design](NR-018-persistence-ownership.md).
