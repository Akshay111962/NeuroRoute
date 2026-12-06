# NR-019 hackathon MCP verification

This records the first NR-019 implementation. For the two-tool standalone server and fixtures 17, 15 and 14, see the [repository-specific revision](NR-019-hackathon-mcp-mvp.md).

Run `python -m neuroroute.hackathon demo all` with the `mcp,workflow` extras installed. This uses [MCP Python SDK 2.3.0 authorization and HTTP support](https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/docs/run/authorization.md). NR-019 reuses the existing PDF parser, scripted NR-008 adapter and fixtures, invoice processor, cost router, validator and LangGraph review flow.

## Observed demo output

The following was recorded from a single local in-process HTTP run. Elapsed time measures execution including PDF parsing. Tokens and tariffs are simulated.

| Scenario | Models | Attempts | Validation | Workflow | Simulated USD | Elapsed ms |
| --- | --- | ---: | --- | --- | ---: | ---: |
| low_cost_success | fixture-small | 1 | VERIFIED | COMPLETED | 0.000862 | 832.37 |
| escalation | fixture-small → fixture-large | 2 | VERIFIED | COMPLETED | 0.003313 | 1265.94 |
| human_review | fixture-small → fixture-large | 2 | REVIEW_REQUIRED | WAITING_FOR_REVIEW | 0.003261 | 938.11 |

The NR-008 comparison command, `python -m neuroroute.hackathon benchmark`, ran three synthetic text PDFs. Fixed stronger and cascade strategies each matched two of three reference documents. The cascade repaired one of two escalated tasks. Its average simulated cost per task was 0.002479 USD, compared with 0.002043 for fixed stronger and 0.001011 for cost-first without escalation. Cost-first matched one of three reference documents. These fixtures show the trade-off between retries and quality on this sample.

## Boundaries

The SDK app exposes a single fixture-only tool. The optional protected app checks the NR-017 JWT signature, issuer, audience and client allowlist, and the SDK requires `demo:run` and an exact canonical resource match. Tests use a generated signing key and mocked JWKS. There is no live issuer or external MCP host verification. Local STDIO and the production HTTP application are separate. The demo neither exposes nor connects to private data or workflow endpoints. The only optional live adapter is the separate, explicitly selected CLI mode for an installed Ollama model. No live inference was used in verification.

The focused suite passed 100 tests in 16.86 seconds. It covers SDK discovery, all three fixtures, arithmetic and evidence checks, cost totals, origin and body limits, protected resource discovery, rejected credentials and fixture inputs, and absence of live provider calls. A separate loopback TCP smoke test initialized the CLI listener, checked that the providers endpoint returned 404, and completed the escalation case at 0.003313 simulated USD.

GitHub Actions tested `0ce1212b505ac1fd8d9785e8f85f5f9190b80592` on the standard Ubuntu runner. The full backend and disposable PostgreSQL suite passed **360 tests in 22.32 seconds**. The dependency check passed and the CLI rehearsal reproduced all three statuses and simulated costs. The CI job used the runner's PostgreSQL binaries for regression tests. [Passing CI run](https://github.com/Akshay111962/NeuroRoute/actions/runs/47619126459)

```sh
python -m pytest -q backend/tests/test_hackathon_mcp.py backend/tests/test_routing.py backend/tests/test_mcp.py backend/tests/test_validation.py
```
