import json

import pytest
from pydantic import ValidationError

from neuroroute.benchmarking.mock import Mock
from neuroroute.routing.service import Verdict
from neuroroute.validation.confidence import assess_verification
from neuroroute.validation.service import REQUIRED, validate_invoice
from test_adaptive_execution import LARGE, SMALL, execute, invoice
from test_invoice_extraction import doc
from test_validation import fixture


@pytest.fixture
def anyio_backend():
    return "asyncio"


def assess(report, **flags):
    return assess_verification(report, recoverable_source=True, repairable=True, **flags)


def test_high_counts_immutable_and_private():
    report = validate_invoice(*fixture())
    a = assess(report)
    assert a.version == "verification-v1" and a.level == "HIGH"
    assert a.required_fields_passed == a.required_fields_total == len(REQUIRED)
    assert a.evidence_checks_passed == a.evidence_checks_total == 17
    assert a.financial_checks_passed == a.financial_checks_total == 4
    assert a.alignment_checks_passed == a.alignment_checks_total == 1
    assert not a.retry_recommended
    assert all(v not in a.model_dump_json() for v in ("INV-7", "Buyer", "24.00", "Café", "Widget"))
    with pytest.raises(ValidationError):
        a.level = "LOW"


def test_missing_and_duplicate_required_check_cannot_count_as_pass():
    report = validate_invoice(*fixture())
    check = next(c for c in report.checks if c.check_id == "source:invoice_number")
    report.checks.remove(check)
    assert assess(report).level == "LOW"
    report.checks.extend([check, check])
    assert assess(report).required_fields_passed == len(REQUIRED) - 1


def test_duplicate_row_and_missing_row():
    result, source = fixture()
    result.fields.line_items.append(result.fields.line_items[0])
    a = assess(validate_invoice(result, source), row_count_mismatch=True)
    assert a.level == "LOW" and a.retry_recommended
    assert a.alignment_checks_passed == 1 and a.alignment_checks_total == 2
    assert "ROW_ALIGNMENT_UNCERTAIN" in a.reasons
    result.fields.line_items.clear()
    a = assess(validate_invoice(result, source), row_count_mismatch=True)
    assert a.level == "LOW" and a.alignment_checks_total == 0


def test_unknown_and_generic_compatibility():
    assert Verdict("ok", True, False, None).verification is None
    report = validate_invoice(*fixture())
    report.checks.clear()
    for r in (None, report):
        a = assess(r)
        assert a.level == "UNKNOWN" and not a.retry_recommended
        assert not a.required_fields_passed and not a.financial_checks_total


def test_contradiction_dominates_an_otherwise_repairable_error():
    parsed, d = fixture(tax="9.00")
    parsed.fields.invoice_number.evidence.clear()
    a = assess(validate_invoice(parsed, d))
    assert a.level == "LOW" and not a.retry_recommended
    assert {"REQUIRED_EVIDENCE_UNRESOLVED", "FINANCIAL_CONTRADICTION"} <= set(a.reasons)


def test_low_on_unsupported_row_evidence():
    parsed, d = fixture()
    parsed.fields.line_items[0].quantity.evidence.clear()
    a = assess(validate_invoice(parsed, d))
    assert a.level == "LOW" and "ROW_EVIDENCE_UNRESOLVED" in a.reasons


def test_ambiguous_currency_is_a_core_issue_even_with_a_verified_header():
    report = validate_invoice(*fixture(extra="Shipping Charges: EUR 2.00"))
    a = assess(report)
    assert a.required_fields_passed == len(REQUIRED)
    assert a.level == "LOW" and not a.retry_recommended
    assert "SOURCE_CONFLICT" in a.reasons


@pytest.mark.anyio
async def test_optional_evidence_repair(monkeypatch):
    original = Mock.execute

    async def omit_due_date(self, request):
        reply = await original(self, request)
        if request.model_id == SMALL:
            content = json.loads(reply.content)
            content["fields"] = [f for f in content["fields"] if f["field"] != "due_date"]
            reply.content = json.dumps(content)
        return reply

    monkeypatch.setattr(Mock, "execute", omit_due_date)
    t, calls = await execute(invoice())
    assert calls == [SMALL, LARGE] and t["final_status"] == "ACCEPTED"
    a, b = [attempt["verification"] for attempt in t["attempts"]]
    assert a["level"] == "MEDIUM" and a["retry_recommended"]
    assert a["required_fields_passed"] == len(REQUIRED)
    assert "OPTIONAL_EVIDENCE_UNRESOLVED" in a["reasons"]
    assert b["level"] == "HIGH" and not b["retry_recommended"]


@pytest.mark.anyio
@pytest.mark.parametrize("options,calls,status", [
    ({}, [SMALL, LARGE], "ACCEPTED"),
    ({"allow_escalation": False}, [SMALL], "REVIEW_REQUIRED"),
    ({"max_attempts": 1}, [SMALL], "REVIEW_REQUIRED"),
    ({"mode": "FIXED_MODEL", "fixed_model": "groq:fixture-small"}, [SMALL], "REVIEW_REQUIRED"),
    ({"max_cost": "0.05"}, [SMALL], "BUDGET_EXHAUSTED"),
])
async def test_low_repair_recommendation_is_not_authorization(options, calls, status):
    t, actual = await execute(invoice(3), **options)
    assert actual == calls and t["final_status"] == status
    a = t["attempts"][0]["verification"]
    assert a["level"] == "LOW" and a["retry_recommended"]
    assert a["required_fields_passed"] == len(REQUIRED) - 1
    assert "REF-" not in json.dumps(a) and "do-not-disclose" not in json.dumps(a)


@pytest.mark.anyio
async def test_source_conflict_stops_even_with_repairable_omission():
    # Both dates are present and verified, but the due date precedes the invoice.
    lines = invoice(3).pages[0].text.splitlines()
    d = doc("\n".join("Due Date: 2020-01-01" if s.startswith("Due Date:") else s for s in lines))
    t, calls = await execute(d)
    a = t["attempts"][0]["verification"]
    assert t["adaptive"]["recoverable_source"] and calls == [SMALL]
    assert "SOURCE_CONFLICT" in a["reasons"] and not a["retry_recommended"]
    assert t["final_status"] == "REVIEW_REQUIRED"
    static, calls = await execute(d, adaptive=False)
    assert calls == [SMALL, LARGE] and static["final_status"] == "REVIEW_REQUIRED"
    assert all("verification" not in attempt for attempt in static["attempts"])


@pytest.mark.anyio
async def test_review_outcome_remains_authoritative_even_with_high_signal(monkeypatch):
    def review(*args):
        report = validate_invoice(*args)
        return report.model_copy(update={"outcome": "REVIEW_REQUIRED", "requires_human_review": True})

    monkeypatch.setattr("neuroroute.invoices.process.validate_invoice", review)
    t, calls = await execute(invoice())
    assert calls == [SMALL] and t["attempts"][0]["verification"]["level"] == "HIGH"
    assert t["final_status"] == "REVIEW_REQUIRED" and t["requires_human_review"]


@pytest.mark.anyio
async def test_unknown_blocks_confidence_based_retry(monkeypatch):
    def empty(*args):
        report = validate_invoice(*args)
        return report.model_copy(update={"checks": [], "outcome": "REVIEW_REQUIRED"})

    monkeypatch.setattr("neuroroute.invoices.process.validate_invoice", empty)
    t, calls = await execute(invoice(3))
    assert calls == [SMALL] and t["attempts"][0]["verification"]["level"] == "UNKNOWN"
    assert t["requires_human_review"]
