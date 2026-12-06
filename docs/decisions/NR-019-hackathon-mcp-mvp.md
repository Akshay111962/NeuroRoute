# NR-019 repository-specific hackathon demo

Invoice automation needs evidence and arithmetic checks before a result is accepted. This demo shows when a low-cost attempt passes, when a second model repairs an extraction, and when the invoice needs human review.

## Run the demo

```sh
python -m pip install -e ".[mcp,workflow]"
python tools/nr019_demo_mcp.py --transport stdio
python tools/nr019_demo_mcp.py --transport streamable-http --host 127.0.0.1 --port 8001
python -m neuroroute.hackathon demo all
```

Use the STDIO command or connect an MCP client to `http://127.0.0.1:8001/mcp`. The final command runs a one-shot SDK client through the same Streamable HTTP app and prints all three reports. Non-loopback HTTP binds require an explicit hostname supplied with `--allow-host HOSTNAME`. Repeat it for each allowed hostname. The SDK verifies Host and Origin and caps HTTP request bodies at 8 KiB. Responses use stateless JSON. [MCP Python SDK 2.3.0 transport guide](https://github.com/modelcontextprotocol/python-sdk/blob/v2.3.0/docs/run/index.md)

## Tool contracts

| Tool | Input | Output |
| --- | --- | --- |
| `neuroroute_demo_list_scenarios` | Empty object | Scenario names, fixture indices and descriptions |
| `neuroroute_demo_run_scenario` | Exactly one enum field named `scenario` | Invoice fields with evidence, final validation findings, model sequence, attempts, routing and escalation reasons, token estimates, cumulative simulated cost, elapsed time and review status |

The standalone synthetic server runs independently of NeuroRoute's production API and authorized local STDIO server. It accepts no arbitrary files, prompts, URLs, model selections, document IDs or private records. Each tool call creates a short-lived `create_app` instance with the mock provider injected at construction. It renders a known synthetic PDF and calls the existing parsing endpoint over HTTPX ASGI. The app never listens on a socket. The existing workflow service then runs the cost-first router, evidence and financial checks, and LangGraph review. It uses only the existing two-model mock catalog, structured responses, a simulated USD 1.00 budget and at most two attempts. It disposes of the internal application after returning the report.

## Observed outputs

| Scenario | Fixture | Models | Validation and workflow | Simulated USD |
| --- | --- | --- | --- | ---: |
| `low_cost_success` | 17 | fixture-small | VERIFIED, COMPLETED | 0.000862 |
| `escalation_success` | 15 | fixture-small → fixture-large | First response omits invoice number. Second response passes, COMPLETED | 0.003185 |
| `human_review` | 14 | fixture-small → fixture-large | Both responses omit invoice number, WAITING_FOR_REVIEW | 0.002844 |

Reports carry the `DETERMINISTIC_SIMULATION` mode. NR-008 estimates mock tokens by dividing the serialized user input and response character counts by four and truncating. The router prices those counts at the fixture tariffs per million tokens and sums all attempts using decimal arithmetic. Demonstration latency measures elapsed processing time, including PDF parsing, on the machine running the demo. No costs reflect real billing.

The optional `python -m neuroroute.hackathon benchmark` replay on the same three fixtures measured 0.002297 simulated USD per task for the cascade and 0.001922 for the fixed stronger model. Both matched two of three invoices. The cascade repaired one of two escalations. The cost-first strategy without escalation was cheaper at 0.000950 but matched one of three. These fixtures do not establish real-world savings or accuracy.

## Verification and limitations

The demonstration reports a review pause and discards the temporary workflow after emitting its report. A durable review portal, private remote MCP, and production OAuth and deployment remain proposed. The standalone script uses only the mock provider and does not require Docker, Supabase, model weights or an external MCP host. The optional, separate CLI local model mode remains unverified against a live model.

The local focused run passed 38 tests in 29.27 seconds using `python -m pytest -q backend/tests/test_nr019_demo.py backend/tests/test_mcp_demo.py backend/tests/test_routing.py`. The standalone HTTP script passed a real loopback TCP check. It discovered two tools, returned 404 for the internal PDF endpoint and verified the escalation case at 0.003185 simulated USD.

GitHub Actions verified implementation commit `a06c00a134d1d044b6b06a803e6228021f9585e1`. The focused job step passed **13 tests in 3.59 seconds**. The full `python -m pytest -q backend/tests integration` suite passed **366 tests in 30.81 seconds**. The dependency check passed and the CLI rehearsal reproduced the three costs and outcomes above. No common credential patterns appeared in the run log. [Passing GitHub Actions run](https://github.com/Akshay111962/NeuroRoute/actions/runs/47620907359)
