# NR-010 · Controlled invoice review

## Scope and dependencies

NR-010 starts from the separately published [NR-009 commit](https://github.com/Akshay111962/NeuroRoute/commit/404ae3457f2e6b14c98f9eb9cdb94358a3ea9da8). Its preflight and annotation controls passed offline. Live inference and real-invoice evaluation remain blocked. No models were pulled or paid calls made.

The optional [LangGraph](https://pypi.org/project/langgraph/) 1.2.25 workflow extra passed compatibility checks with Python 3.13.5, FastAPI 0.139.0 and Pydantic 2.13.4. Installed transitive dependencies included langgraph-checkpoint 4.3.2, langchain-core 1.9.0 and langsmith 0.16.8. Graph invocation explicitly disables LangSmith tracing. No agent, hosted tracing, queue or database is required.

## Graph and boundaries

```mermaid
flowchart TD
    A[Validate request and reserve workflow] --> B[Resolve document and call NR-007 once]
    B --> C[Evaluate stored outcome]
    C -->|Accepted and verified| D[Complete]
    C -->|Execution failure or policy limit| E[Fail]
    C -->|Review required| F[Interrupt]
    F -->|Validated decision| G[Record manual acceptance or rejection]
    F -->|Cancel or expire| H[Discard checkpoint]
    G --> I[Finalize]
    D --> I
    E --> I
```

The [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) provides typed state and conditional edges. The service compiles one graph per app. Start validates the payload, reserves the ID and synchronously awaits execution or interruption. NR-007 alone owns provider selection, spending limits, deadlines, validation and the maximum of two attempts. Existing inference endpoints do not invoke this graph.

[Interrupt semantics](https://docs.langchain.com/oss/python/langgraph/interrupts) restart the interrupted node. That node accepts only a decision. All provider effects have already finished upstream. The execution node also guards against duplicate dispatch. [Fault-tolerance guidance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance) informs the choice to avoid automatic graph retries. An interrupted dispatch may have incurred charges.

## API

[Enable the optional routes](../../README.md#review-an-invoice-workflow). Submit a recent document ID to POST /api/v1/workflows/invoices/start. Supply a new workflow UUID when you need to recover status after losing the HTTP response.

```json
{
  "workflow_id":"fda641a9-0dbf-4933-8cd1-ad476e0ba4f8",
  "document_id":"d8f1f530-3102-4e10-8daa-5925ff27d692",
  "local_only":true,
  "policy":{"mode":"COST_FIRST","allow_unknown_cost":true,"max_attempts":1}
}
```

Illustrative paused response excerpt.

```json
{
  "workflow_status":"WAITING_FOR_REVIEW",
  "validation_status":"REVIEW_REQUIRED",
  "review_required":true,
  "review":{"allowed_actions":["REJECT","ACCEPT_FOR_MANUAL_USE"]}
}
```

GET /api/v1/workflows/{workflow_id} returns the current status, result, findings and trace. POST /api/v1/workflows/{workflow_id}/resume accepts only a validated action. For example, `{"action":"ACCEPT_FOR_MANUAL_USE"}` produces HUMAN_ACCEPTED while leaving the validation and trace unchanged. REJECT produces REJECTED. Without a result only rejection or cancellation is available. No action authorizes payment.

POST /api/v1/workflows/{workflow_id}/cancel cancels only a paused review. Cancellation cannot undo a provider call. Execution and budget failures yield FAILED with the routing status. An uncertain dispatch must be investigated before starting another workflow.

Unknown IDs return 404. Duplicate starts, concurrent resumes and invalid transitions return 409. Expired mutations return 410. Invalid payloads return 422 and capacity overflow returns 429. Status returns EXPIRED for recently expired IDs.

## Storage and safety

Use one event loop in a trusted local server process. There is no authentication, reviewer identity or durable audit trail. Anyone with access and a workflow ID can inspect the result or submit a decision. Start, status, resume and cancel are Python service methods independent of FastAPI.

[Persistence](https://docs.langchain.com/oss/python/langgraph/persistence) and [durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) depend on the checkpoint store. InMemorySaver writes synchronously and uses the workflow UUID as its thread ID. Checkpoints contain IDs, policy and execution references, status, reasons, timestamps and the human action. Prompts, invoices, credentials and detailed findings stay out of checkpoints. Results and policies reside in a separate bounded memory store.

At most eight active or completed workflows are retained. Duplicate document IDs and workflow IDs are blocked during retention. A busy flag is set before yielding to the event loop. Terminal transitions delete the checkpoint. A timer clears the result and checkpoint after NEUROROUTE_WORKFLOW_TTL_SECONDS (1–3600, default 600) from the first return. Source expiry or eviction makes the workflow inaccessible on lookup. Up to eight expired IDs are remembered. Restart, expiry and process boundaries limit duplicate protection. Exactly-once execution across crashes is not guaranteed.

## Verification

The focused suite passed 13 in 6.21 s and the full suite passed 217 in 32.59 s. Dependency checks passed. Two mocked completions recorded 18.66 and 6.12 ms orchestration overhead. Two resumes added 4.56 and 3.74 ms with no further provider calls. Overhead subtracts the routed call from graph invocation wall time and excludes human wait. These individual observations are not latency benchmarks. Live workflow execution requires an installed local model.

[Feature history](https://github.com/Akshay111962/NeuroRoute/commits/feature/NR-010-langgraph-workflow)
