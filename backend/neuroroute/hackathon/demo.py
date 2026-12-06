from time import perf_counter
from typing import Literal

import httpx

from neuroroute.benchmarking.dataset import generate, pdf_bytes
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.core.config import Settings
from neuroroute.main import create_app
from neuroroute.providers.ollama import LocalOllama
from neuroroute.routing.contracts import Catalog, Model, RoutingPolicy
from neuroroute.workflows.schemas import Start

Scenario = Literal["low_cost_success", "escalation_success", "human_review"]
FIXTURES: dict[Scenario, int] = {
    "low_cost_success": 17,
    "escalation_success": 15,
    "human_review": 14,
}
SCENARIO_DESCRIPTIONS = {
    "low_cost_success": "The first model verifies the invoice.",
    "escalation_success": "A missing invoice number triggers a successful retry with the stronger model.",
    "human_review": "Neither model recovers the invoice number and the workflow pauses.",
}


async def run_fixture(scenario: Scenario, *, local_model: str | None = None) -> dict:
    started = perf_counter()
    # Construct only from internal defaults. Ignore production environment and .env.
    settings = Settings.model_construct(
        workflows_enabled=True, ocr_mode="disabled", provider_concurrency=1
    )
    if local_model is None:
        catalog = mock_catalog()
        adapters = {"groq": Mock()}
        policy = RoutingPolicy(
            mode="COST_FIRST",
            require_structured=True,
            allow_cloud=True,
            privacy="cloud_permitted",
            max_cost="1",
            allow_escalation=True,
            max_attempts=2,
            max_seconds=20,
        )
    else:
        adapter = LocalOllama(settings)
        if not adapter.supports_schema(local_model):
            raise ValueError("Select an installed, non-cloud Ollama model")
        catalog = Catalog(
            models=[
                Model(
                    provider_id="ollama",
                    model_id=local_model,
                    location="local",
                    tier=1,
                    source="explicit local selection",
                    context_window=16384,
                    maximum_output_tokens=4096,
                    workloads=["invoice"],
                    structured=True,
                )
            ]
        )
        adapters = {"ollama": adapter}
        policy = RoutingPolicy(
            mode="FIXED_MODEL",
            fixed_model=catalog.models[0].key,
            allow_unknown_cost=True,
        )
    app = create_app(settings, provider_adapters=adapters)
    # WorkflowService holds the same catalog instance the API owns.
    app.state.catalog.models.extend(catalog.models)
    _, pages, _ = generate(FIXTURES[scenario])
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://synthetic.invalid", trust_env=False
        ) as client,
    ):
        response = await client.post(
            "/api/v1/documents/parse",
            files={"file": ("fixture.pdf", pdf_bytes(pages), "application/pdf")},
        )
        response.raise_for_status()
        document = response.json()
        outcome = await app.state.workflows.start(
            Start(
                document_id=document["document_id"],
                policy=policy,
                local_only=local_model is not None,
            )
        )
        return report(
            scenario, document["page_count"], outcome, started, simulated=local_model is None
        )


def report(scenario, pages, outcome, started, *, simulated):
    execution = outcome.get("execution")
    if execution is None:
        raise RuntimeError("Demo workflow failed before producing an execution report")
    trace = execution["trace"]
    result = execution["result"]
    attempts = [
        {
            "model": attempt["model_id"],
            "routing_reason": attempt["routing_reason"],
            "provider_outcome": attempt["provider_outcome"],
            "validation": attempt["validation_outcome"],
            "input_tokens": attempt["input_tokens"],
            "output_tokens": attempt["output_tokens"],
            "cost": attempt["observed_cost"],
            "external_api_charge": attempt["external_api_charge"],
            "latency_ms": attempt["latency_ms"],
            "escalation_reason": attempt["escalation_reason"],
        }
        for attempt in trace["attempts"]
    ]
    return {
        "scenario": scenario,
        "fixture": f"syn-{FIXTURES[scenario]:03}",
        "mode": "DETERMINISTIC_SIMULATION" if simulated else "live_local",
        "pages": pages,
        "attempts": attempts,
        "attempt_count": trace["total_attempts"],
        "selected_models": [f"{a['provider_id']}:{a['model_id']}" for a in trace["attempts"]],
        "selected_model": attempts[-1]["model"] if attempts else None,
        "cost_basis": "synthetic tariff on simulated token estimates"
        if simulated
        else "compute cost unknown",
        "cost_currency": trace["currency"] if simulated else None,
        "total_cost": trace["total_observed_cost"],
        "provider_billing_performed": False,
        "demonstration_latency_ms": round((perf_counter() - started) * 1000, 2),
        "routing_latency_ms": trace["total_latency_ms"],
        "validation_verdict": trace["validation_status"],
        "routing_status": trace["final_status"],
        "invoice_fields": result["invoice"]["fields"] if result else None,
        "validation_checks": result["validation"]["checks"] if result else [],
        "workflow_status": outcome["workflow_status"],
        "requires_human_review": trace["requires_human_review"],
        "human_review": outcome["review"],
    }
