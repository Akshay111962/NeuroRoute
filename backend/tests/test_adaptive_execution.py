"""Routing integration with the real eligibility, dispatch and validation boundaries."""

import json

import pytest
from pydantic import ValidationError

from neuroroute.benchmarking.dataset import generate
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.core.config import Settings
from neuroroute.invoices.process import ProcessRequest, process
from neuroroute.providers.registry import ExecutionService
from neuroroute.routing.contracts import RoutingPolicy
from test_invoice_extraction import doc

pytestmark = pytest.mark.anyio
SMALL, LARGE = "fixture-small", "fixture-large"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def invoice(index=4, high=False):
    d = doc(*["\n".join(lines) for lines in generate(index)[1]])
    d.metadata["private"] = "do-not-disclose"
    if high:
        page = d.pages[0]
        page.extraction_method, page.ocr_status, page.ocr_confidence = "ocr", "succeeded", 0.85
    return d


async def execute(d, *, adaptive=True, local_only=False, **overrides):
    calls = []

    class Counting(Mock):
        async def execute(self, request):
            calls.append(request.model_id)
            return await super().execute(request)

    engine = ExecutionService(Settings.model_construct(), {"groq": Counting()})
    options = dict(allow_cloud=True, privacy="cloud_permitted", max_cost="1",
                   max_seconds=7, max_attempts=2, allow_escalation=True)
    policy = RoutingPolicy(**(options | overrides))
    original = policy.model_dump()
    body = ProcessRequest(document_id=d.document_id, local_only=local_only, policy=policy)
    result = await process(d, body, mock_catalog(), engine, 1, adaptive=adaptive)
    trace = result["trace"]
    assert policy.model_dump() == original
    applied = trace["routing_policy"].model_dump()
    for field in original.keys() - {"mode", "max_attempts", "allow_escalation"}:
        assert applied[field] == original[field], field
    assert applied["max_attempts"] <= policy.max_attempts
    assert not applied["allow_escalation"] or policy.allow_escalation
    return trace, calls


@pytest.mark.parametrize("index,high,options,level,mode,model", [
    (4, False, {}, "LOW", "COST_FIRST", SMALL),
    (2, False, {}, "MEDIUM", "COST_FIRST", SMALL),
    (4, True, {}, "HIGH", "QUALITY_FIRST", LARGE),
    (4, False, {"mode": "QUALITY_FIRST"}, "LOW", "QUALITY_FIRST", LARGE),
    (4, True, {"mode": "FIXED_MODEL", "fixed_model": "groq:fixture-small"},
     "HIGH", "FIXED_MODEL", SMALL),
    (4, True, {"initial_model": "groq:fixture-small"}, "HIGH", "QUALITY_FIRST", SMALL),
    (4, True, {"allowed_models": ["groq:fixture-small"], "allowed_providers": ["groq"],
               "preferred_fallbacks": ["groq:fixture-large"]}, "HIGH", "QUALITY_FIRST", SMALL),
])
async def test_selection(index, high, options, level, mode, model):
    trace, calls = await execute(invoice(index, high), **options)
    a = trace["adaptive"]
    assert calls == [model] and trace["selected_model"] == "groq:" + model
    assert trace["validation_status"] == "VERIFIED" and trace["final_status"] == "ACCEPTED"
    assert a["complexity_level"] == level and a["effective_mode"] == mode
    assert a["requested_mode"] == options.get("mode", "COST_FIRST")
    assert a["enabled"] and a["status"] == "applied" and a["estimator_version"] == "invoice-v1"
    assert a["plan_id"] and a["routing_reasons"]
    for private in ["Example Buyer", "REF-", "Invoice Number:", "do-not-disclose"]:
        assert private not in json.dumps(a)
    if high:
        assert a["complexity_score"] == 5 and "+3 uncertain OCR" in a["complexity_reasons"]


@pytest.mark.parametrize("options", [
    {"local_only": True}, {"allow_cloud": False}, {"privacy": "local_only"},
    {"allowed_providers": []}, {"allowed_models": []}, {"required_capabilities": ["vision"]},
    {"minimum_tier": 3}, {"max_cost": "0"}, {"currency": "INR"}, {"initial_model": "missing"},
])
async def test_no_eligibility_bypass(options):
    trace, calls = await execute(invoice(high=True), **options)
    assert calls == [] and trace["total_attempts"] == 0
    assert trace["final_status"] in ("NO_ELIGIBLE_MODEL", "BUDGET_EXHAUSTED")


@pytest.mark.parametrize("high,options,expected", [
    (False, {}, [SMALL, LARGE]), (True, {}, [LARGE, SMALL]),
    (False, {"max_attempts": 1}, [SMALL]), (True, {"allow_escalation": False}, [LARGE]),
    (True, {"mode": "FIXED_MODEL", "fixed_model": "groq:fixture-small"}, [SMALL]),
])
async def test_recovery_limits(high, options, expected):
    trace, calls = await execute(invoice(0, high), **options)
    assert calls == expected and trace["final_status"] == "REVIEW_REQUIRED"
    assert trace["requires_human_review"] and trace["adaptive"]["recoverable_source"]
    if len(calls) > 1:
        assert trace["attempts"][0]["escalation_reason"] == "REVIEW_REQUIRED"


async def test_missing_source_header_prevents_retry():
    lines = generate(4)[1][0]
    d = doc("\n".join(line for line in lines if not line.startswith("Invoice Number")))
    trace, calls = await execute(d)
    assert calls == [LARGE] and not trace["adaptive"]["recoverable_source"]
    confidence = trace["attempts"][0]["verification"]
    assert confidence["level"] == "LOW" and not confidence["retry_recommended"]
    assert "SOURCE_NOT_RECOVERABLE" in confidence["reasons"]
    assert trace["final_status"] == "REVIEW_REQUIRED"


@pytest.mark.parametrize("case", ["warning", "partial", "counter", "oversize", "empty", "failure"])
async def test_blocked_before_dispatch(case, monkeypatch):
    d = invoice()
    if case == "warning":
        d.pages[0].warnings.append("do-not-disclose")
    elif case == "partial":
        d.pages[0].status = "PARTIALLY_EXTRACTED"
    elif case == "counter":
        d.page_count += 1
    elif case == "oversize":
        d = doc("x" * 12000)
    elif case == "empty":
        d = doc("")
    if case != "counter":
        def blocked(*args, **kwargs):
            if case != "failure":
                pytest.fail("Preflight should block planning")
            raise ValueError("do-not-disclose")
        monkeypatch.setattr("neuroroute.invoices.process.plan_invoice", blocked)

    trace, calls = await execute(d)
    assert not calls and not trace["attempts"] and not trace["decisions"]
    assert trace["final_status"] == "REVIEW_REQUIRED" and trace["requires_human_review"]
    assert trace["adaptive"]["status"] == "blocked"
    assert trace["verification"]["level"] == "UNKNOWN"
    assert not trace["adaptive"].get("recoverable_source")
    assert "invoice_extract" not in trace["adaptive"].get("components", ())
    assert "do-not-disclose" not in str(trace)
    if case == "failure":
        assert trace["source_issue"] == "ADAPTIVE_PLANNING_FAILED"


async def test_static_is_internal_and_skips_planner(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Static route invoked planner")

    d = invoice(high=True)
    with pytest.raises(ValidationError):
        ProcessRequest(document_id=d.document_id, adaptive=False)
    monkeypatch.setattr("neuroroute.invoices.process.plan_invoice", unexpected)
    trace, calls = await execute(d, adaptive=False)
    assert calls == [SMALL] and trace["routing_policy"].mode == "COST_FIRST"
    assert "adaptive" not in trace
