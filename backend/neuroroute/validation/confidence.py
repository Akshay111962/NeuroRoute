"""Ordinal assessment of existing invoice checks. Never inspect values or excerpts."""

from collections import Counter
from typing import Literal

from pydantic import ConfigDict

from neuroroute.core.contracts import Contract, Count
from neuroroute.validation.schemas import ValidationReport
from neuroroute.validation.service import REQUIRED

Reason = Literal[
    "NO_VALIDATION", "INSUFFICIENT_CHECKS", "CHECKS_PASSED", "REQUIRED_EVIDENCE_UNRESOLVED",
    "OPTIONAL_EVIDENCE_UNRESOLVED", "ROW_EVIDENCE_UNRESOLVED", "ROW_ALIGNMENT_UNCERTAIN",
    "ROW_COUNT_MISMATCH", "FINANCIAL_CONTRADICTION", "FINANCIAL_CHECK_UNRESOLVED",
    "CONSISTENCY_UNRESOLVED", "SOURCE_CONFLICT", "SOURCE_NOT_RECOVERABLE",
    "EXTRACTION_REPAIR_POSSIBLE", "NO_EXTRACTION_REPAIR",
]


class VerificationConfidence(Contract):
    model_config = ConfigDict(frozen=True)
    version: Literal["verification-v1"] = "verification-v1"
    level: Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"]
    required_fields_passed: Count = 0
    required_fields_total: Count = len(REQUIRED)
    evidence_checks_passed: Count = 0
    evidence_checks_total: Count = 0
    financial_checks_passed: Count = 0
    financial_checks_total: Count = 0
    alignment_checks_passed: Count = 0
    alignment_checks_total: Count = 0
    retry_recommended: bool = False
    reasons: tuple[Reason, ...]


def assess_verification(
    report: ValidationReport | None, *, recoverable_source: bool = False,
    repairable: bool = False, row_count_mismatch: bool = False,
) -> VerificationConfidence:
    """A retry recommendation is conditional on the router's independent limits."""
    if report is None:
        return VerificationConfidence(level="UNKNOWN", reasons=("NO_VALIDATION",))

    evidence = [c for c in report.checks if c.check_type == "evidence"]
    financial = [c for c in report.checks if c.check_type == "financial"]
    consistency = [c for c in report.checks if c.check_type == "consistency" and c.status != "PASS"]
    counts = Counter(c.field_path for c in evidence)
    required = {c.field_path for c in evidence if c.status == "PASS" and counts[c.field_path] == 1
                and c.field_path in REQUIRED}
    unresolved = {c.field_path for c in evidence if c.status != "PASS"}
    # The validator emits one quantity_times_price check per extracted row,
    # even if arithmetic is not checkable. Alignment findings are failure-only.
    rows = {c.field_path.rsplit(".", 1)[0] for c in financial
            if c.check_id.startswith("quantity_times_price:")}
    unaligned = {c.field_path for c in consistency if c.check_id.startswith("alignment:")}
    rows.update(unaligned)

    contradiction = any(c.status == "FAIL" for c in financial)
    row_issues = {path for path in unresolved
                  if path.startswith("line_items[") and not path.endswith(".tax_rate")}
    # These checks use verified operands. Re-extraction cannot change their meaning.
    currency_conflict = "currency" in required and any(
        c.check_id == "currency:currency" for c in consistency
    )
    source_conflict = currency_conflict or any(
        c.check_id.startswith(("date_order:", "sign:")) for c in consistency
    )
    reasons = []
    if contradiction:
        reasons.append("FINANCIAL_CONTRADICTION")
    if required != REQUIRED:
        reasons.append("REQUIRED_EVIDENCE_UNRESOLVED")
    if row_count_mismatch:
        reasons.append("ROW_COUNT_MISMATCH")
    if row_issues:
        reasons.append("ROW_EVIDENCE_UNRESOLVED")
    core_issue = bool(reasons) or currency_conflict
    if unresolved - REQUIRED - row_issues:
        reasons.append("OPTIONAL_EVIDENCE_UNRESOLVED")
    if unaligned:
        reasons.append("ROW_ALIGNMENT_UNCERTAIN")
    if any(c.status not in ("PASS", "FAIL") for c in financial):
        reasons.append("FINANCIAL_CHECK_UNRESOLVED")
    if consistency:
        reasons.append("CONSISTENCY_UNRESOLVED")
    if source_conflict:
        reasons.append("SOURCE_CONFLICT")

    if not contradiction and (not evidence or not financial):
        level = "UNKNOWN"
        reasons.append("INSUFFICIENT_CHECKS")
    elif core_issue:
        level = "LOW"
    elif reasons:
        level = "MEDIUM"
    else:
        level = "HIGH"
        reasons.append("CHECKS_PASSED")

    retry = (level in ("LOW", "MEDIUM") and report.outcome != "VERIFIED"
             and recoverable_source and repairable and not contradiction and not source_conflict)
    if retry:
        reasons.append("EXTRACTION_REPAIR_POSSIBLE")
    elif level in ("LOW", "MEDIUM"):
        reasons.append("NO_EXTRACTION_REPAIR" if recoverable_source else "SOURCE_NOT_RECOVERABLE")
    return VerificationConfidence(
        level=level, required_fields_passed=len(required),
        evidence_checks_passed=sum(c.status == "PASS" for c in evidence),
        evidence_checks_total=len(evidence),
        financial_checks_passed=sum(c.status == "PASS" for c in financial),
        financial_checks_total=len(financial),
        alignment_checks_passed=len(rows - unaligned), alignment_checks_total=len(rows),
        retry_recommended=retry, reasons=tuple(reasons),
    )
