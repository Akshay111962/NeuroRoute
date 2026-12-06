import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from neuroroute.main import create_app
from neuroroute.providers.base import Completion, ProviderError
from neuroroute.routing.contracts import Catalog, Model, RoutingPolicy, Task
from neuroroute.routing.policy import cost, decide
from test_validation import fixture


def model(name, rate=1, **changes):
    data = dict(provider_id="groq", model_id=name, location="cloud", workloads=["invoice"],
                context_window=20000, maximum_output_tokens=4096, source="synthetic",
                tier=rate, structured=True, pricing=dict(source="fixture", currency="USD",
                effective="2020-01-01", verified="2020-01-01", valid_through="2099-01-01",
                method="tokens", version="v1", bounded_tariff=True,
                input_per_million=rate, output_per_million=rate))
    data.update(changes)
    return Model(**data)


POLICY = dict(allow_cloud=True, privacy="cloud_permitted", max_cost="1",
              allow_escalation=True, max_attempts=2)
TASK = Task(workload="invoice", messages=[dict(role="user", content="x")], local_only=False,
            response_schema={"type":"object"})


class Adapter:
    enabled = True
    timeout = 5

    def supports_schema(self, model):
        return True


def route(models, task=TASK, **options):
    return decide(task, RoutingPolicy(**(POLICY | options)), Catalog(models=models),
                  SimpleNamespace(adapters={"groq": Adapter(), "ollama": Adapter()}))


@pytest.mark.parametrize("changes,reason", [
    (dict(enabled=False),"unavailable"), (dict(available=False),"unavailable"),
    (dict(capabilities=[]),"capabilities"), (dict(structured=False),"structured_output"),
    (dict(context_window=4000),"token_limit"), (dict(pricing=None),"unknown_price"),
    (dict(workloads=[]),"workload"), (dict(maximum_output_tokens=10),"token_limit"),
])
def test_filter(changes, reason):
    chosen, decision = route([model("a", **changes)])
    assert not chosen and reason in decision["candidates"][0]["excluded"]


def test_modes_and_hard_constraints():
    models = [model("b"), model("c", 2), model("a")]
    assert route(models)[0].model_id == "a"
    assert route(models, mode="QUALITY_FIRST")[0].model_id == "c"
    assert route(models, mode="FIXED_MODEL", fixed_model="groq:b")[0].model_id == "b"
    for option in [dict(max_cost="0.01"), dict(allow_cloud=False), dict(currency="INR"),
                   dict(task=TASK.model_copy(update={"local_only":True})), dict(allowed_providers=[])]:
        assert route(models, **option)[0] is None
    with pytest.raises(ValueError):
        RoutingPolicy(max_attempts=3)


def test_cost_methods():
    m = model("a")
    m.pricing.cached_per_million = Decimal("0.5")
    assert cost(m, 100, 50, cached=20) == Decimal("0.000140")
    local = model("l", provider_id="ollama", location="local", pricing=None)
    assert cost(local, ms=100) is None
    local.pricing = m.pricing.model_copy(update=dict(method="runtime", per_second=Decimal("0.02")))
    assert cost(local, ms=250) == Decimal("0.005")
    assert not route([local], allow_unknown_cost=True)[0]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("scenario,status,count", [
    ("ok","ACCEPTED",1), ("repair","ACCEPTED",2), ("both","REVIEW_REQUIRED",2),
    ("missing","REVIEW_REQUIRED",1), ("timeout","EXECUTION_FAILED",1),
    ("invalid","ACCEPTED",2), ("budget","BUDGET_EXHAUSTED",1),
    ("one","REVIEW_REQUIRED",1), ("deadline","DEADLINE_EXCEEDED",1),
    ("auth","EXECUTION_FAILED",1), ("rate","ACCEPTED",2), ("privacy","NO_ELIGIBLE_MODEL",0),
    ("arithmetic","REVIEW_REQUIRED",1),
])
async def test_process(scenario, status, count):
    args = {"tax":None} if scenario == "missing" else {"tax":"9.00"} if scenario == "arithmetic" else {}
    invoice, document = fixture(**args)
    lines = document.pages[0].text.splitlines()

    def proposals(fields):
        return [dict(field=k, value=v["value"], line_id=lines.index(v["evidence"][0]["quote"])+1)
                for k,v in fields.items() if k!="line_items" and v]

    fields = invoice.fields.model_dump(mode="json")
    good = json.dumps(dict(fields=proposals(fields), line_items=[proposals(fields["line_items"][0])]))
    bad = json.dumps(dict(fields=proposals(fields)[:1], line_items=[]))
    calls = []

    class Mock(Adapter):
        async def execute(self, request):
            calls.append(request.model_id)
            content = good
            if scenario == "both" or (len(calls)==1 and scenario in ("repair","budget","one")):
                content = bad
            if scenario == "invalid" and len(calls)==1:
                content = "invalid"
            if scenario == "timeout":
                raise TimeoutError()
            if scenario == "deadline":
                await asyncio.sleep(1)
            if scenario == "auth":
                raise ProviderError("PROVIDER_AUTH_FAILED")
            if scenario == "rate" and len(calls)==1:
                raise ProviderError("RATE_LIMITED")
            return Completion(request_id=request.request_id, provider_id="groq", model_id=request.model_id,
                              input_tokens=100, output_tokens=50, content=content, structured_output_used=True)

    app = create_app()
    app.state.catalog = Catalog(models=[model("b",2), model("a")])
    app.state.engine.adapters["groq"] = Mock()
    app.state.documents.add(document)
    policy = POLICY | {"budget":dict(max_cost="0.05"), "one":dict(max_attempts=1),
                       "deadline":dict(max_seconds=0.25)}.get(scenario,{})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        response = await client.post("/api/v1/invoices/process", json=dict(
            document_id=str(document.document_id), local_only=scenario=="privacy", policy=policy))
    trace = response.json()["trace"]
    assert trace["final_status"] == status
    assert trace["total_attempts"] == count and calls == ["a","b"][:count]
    assert trace["requires_human_review"] == (status != "ACCEPTED")
    if scenario in ("rate", "invalid", "deadline"):
        confidence = trace["attempts"][0]["verification"]
        assert confidence["level"] == "UNKNOWN" and not confidence["retry_recommended"]
    if scenario == "arithmetic":
        confidence = trace["attempts"][0]["verification"]
        assert confidence["level"] == "LOW" and not confidence["retry_recommended"]
        assert "FINANCIAL_CONTRADICTION" in confidence["reasons"]
    if scenario in ("repair","both","invalid"):
        assert Decimal(trace["total_observed_cost"]) == Decimal("0.00045")
    if scenario in ("timeout","rate","deadline"):
        assert trace["total_observed_cost"] is None
    if scenario == "timeout":
        assert trace["attempts"][0]["billing_uncertain"]
