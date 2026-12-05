# NR-017 offline verification

Run from the repository root with the project virtual environment active. The focused groups are included in the full suite.

| Reproduction command | Observed result |
| --- | --- |
| `python -m pytest -q backend/tests/test_auth.py` | 63 passed in 5.28 s |
| `python -m pytest -q backend/tests/test_api.py backend/tests/test_configuration.py` | 6 passed in 4.24 s |
| `python -m pytest -q backend/tests/test_mcp.py backend/tests/test_mcp_demo.py backend/tests/test_mcp_security.py backend/tests/test_host_probe.py` | 38 passed in 21.11 s |
| `python -m pytest -q backend/tests` | 318 passed in 49.63 s |
| `python -m pip check` | No broken requirements |

The authentication tests use temporary signing keys and simulated issuer responses. Live Auth0 compatibility remains unverified. Remote MCP, tenant isolation and deployment are outside this milestone. See the [security decisions and limitations](NR-017-api-authentication.md).
