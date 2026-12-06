from io import BytesIO

import pytest
from pydantic import ValidationError

from neuroroute.adaptive import plan_invoice
from neuroroute.adaptive.schemas import ExecutionPlan, PlanEdge, PlanNode
from neuroroute.benchmarking.dataset import generate, pdf_bytes
from neuroroute.documents.parser import extract_document
from neuroroute.routing.contracts import RoutingPolicy


def invoice(index=2):
    _, pages, _ = generate(index)
    return extract_document(BytesIO(pdf_bytes(pages)), max_pages=5)


def permitted():
    return RoutingPolicy(
        allow_escalation=True, max_attempts=2, max_cost="0.005", max_seconds=7,
        allowed_providers=["ollama"], allowed_models=["ollama:local"],
        initial_model="ollama:local", required_capabilities=["text"], minimum_tier=2,
    )


def test_plan_reproducible_bounded_and_data_only(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Planning invoked an inference, OCR or annotation dependency")

    document, policy = invoice(), permitted()
    for name in ("providers.ollama.LocalOllama.execute", "providers.groq.GroqCloud.execute",
                 "benchmarking.mock.Mock.execute",
                 "documents.ocr.service.apply_ocr", "benchmarking.dataset.generate",
                 "routing.service.run"):
        monkeypatch.setattr("neuroroute." + name, unexpected)
    original = policy.model_dump_json()
    p = plan_invoice(document, policy)
    assert p == plan_invoice(document, policy)
    assert ExecutionPlan.model_validate_json(p.model_dump_json()) == p
    assert policy.model_dump_json() == original
    assert not policy.allow_cloud and policy.privacy == "local_only"
    r = p.recommendation
    assert (r.mode, r.allow_escalation, r.max_attempts) == ("COST_FIRST", True, 2)
    assert (r.max_cost, r.currency, r.max_seconds) == (policy.max_cost, "USD", 7)
    assert p.nodes[1].component == "ocr" and p.nodes[1].state == "skipped"
    assert "ocr" not in p.components and "model_escalation" in p.components
    assert [n.component for n in p.nodes].count("invoice_extract") == 2
    assert p.nodes[-1].component == "terminate"
    assert {e.source for e in p.edges} == set(range(len(p.nodes) - 1))
    assert {e.target for e in p.edges} == set(range(1, len(p.nodes)))
    assert all(0 <= e.source < e.target < len(p.nodes) for e in p.edges)
    assert sum(e.condition == "recoverable_and_eligible" for e in p.edges) == 1
    assert sum(e.condition == "verified" for e in p.edges) == 2


def test_low_and_high_preserve_permitted_retry():
    d = invoice(0)
    low = plan_invoice(d, permitted())
    assert low.recommendation.mode == "COST_FIRST"
    d.pages[0].extraction_method = "ocr"
    high = plan_invoice(d, permitted())
    assert high.recommendation.mode == "QUALITY_FIRST"
    for p in (low, high):
        assert p.recommendation.allow_escalation and p.recommendation.max_attempts == 2
        assert "model_escalation" in p.components
        assert "human_review" in p.components and "financial_validation" in p.components


@pytest.mark.parametrize("policy", [
    None, RoutingPolicy(max_attempts=2), RoutingPolicy(allow_escalation=True),
    RoutingPolicy(mode="FIXED_MODEL", fixed_model="ollama:pinned",
                  max_attempts=2, allow_escalation=True),
])
def test_no_expansion_of_caller_permissions(policy):
    p = plan_invoice(invoice(), policy)
    assert "model_escalation" not in p.components
    assert sum(n.component == "invoice_extract" for n in p.nodes) == 1
    if policy and policy.fixed_model:
        assert p.recommendation.mode == "FIXED_MODEL"
        assert p.recommendation.max_attempts == 1 and not p.recommendation.allow_escalation
    else:
        assert p.recommendation.max_attempts == (policy or RoutingPolicy()).max_attempts
        assert p.recommendation.allow_escalation == (policy or RoutingPolicy()).allow_escalation


def test_reject_unknown_nodes_actions_and_conditions():
    for data in ({"component": "external_tool"}, {"component": "ocr", "callback": print}):
        with pytest.raises(ValidationError):
            PlanNode(**data)
    for target, condition in ((0, "always"), (1, "eval()")):
        with pytest.raises(ValidationError):
            PlanEdge(source=0, target=target, condition=condition)


@pytest.mark.parametrize("mutation", [
    lambda d: d["edges"][0].update(target=99),
    lambda d: d["edges"][0].update(target=4),
    lambda d: d["edges"].pop(),
    lambda d: d["nodes"].pop(),
    lambda d: d["nodes"][1].update(state="planned"),
    lambda d: d["recommendation"].update(max_attempts=3),
    lambda d: d["recommendation"].update(allow_cloud=True),
    lambda d: d["complexity"].update(score=0),
    lambda d: d["complexity"]["features"].update(ocr_failed_pages=1),
    lambda d: d["stop_conditions"].append("always"),
])
def test_reject_invalid_plan(mutation):
    data = plan_invoice(invoice(), permitted()).model_dump(mode="json")
    mutation(data)
    with pytest.raises(ValidationError):
        ExecutionPlan.model_validate(data)
