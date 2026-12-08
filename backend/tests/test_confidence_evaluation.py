import json
from decimal import Decimal

import pytest

from neuroroute.benchmarking.confidence_evaluation import Observation, evaluate, observe, retry_metrics, risk_coverage
from neuroroute.benchmarking.confidence_report import chart, markdown
from neuroroute.benchmarking.dataset import digest, freeze, generate, pdf_bytes


def obs(level, grade, accepted=False):
    return Observation(level, grade, "ACCEPTED" if accepted else "REVIEW_REQUIRED", not accepted)


def test_ties_forced_deferrals_and_recorded_acceptances():
    documents = [obs("HIGH", "correct"), obs("HIGH", "partial", True), obs("MEDIUM", "incorrect"),
                 obs("LOW", "correct", True), obs("UNKNOWN", "correct"),
                 obs("MEDIUM", "unscorable", True), obs(None, None)]
    m = risk_coverage(documents)
    assert [r["selected"] for r in m["thresholds"]] == [2, 3, 4, 4]
    assert m["thresholds"][0] == dict(threshold="HIGH", selected=2, correct=1, incorrect=1,
                                      coverage_scored=2/5, coverage_cohort=2/7, selective_risk=.5,
                                      generalized_risk=1/7, deferred=5)
    assert m["thresholds"][1]["selective_risk"] == 2/3
    assert m["thresholds"][-1]["generalized_risk"] == 2/7
    assert m["levels"][-1]["documents"] == m["unknown_scored"] == 1
    assert m["missing_predictions"] == m["unscorable_predictions"] == 1
    assert m["actually_accepted"] == 3 and m["false_acceptances"] == 1 and m["accepted_unscorable"] == 1
    assert m["levels"][0]["reviews"] == 1 and m["human_reviews"] == 4
    assert risk_coverage(documents[::-1]) == m
    assert [o.accepted for o in documents] == [False, True, False, True, False, True, False]
    assert "probability" not in str(m).lower()


@pytest.mark.parametrize("grade,error_rate", [("correct", 0), ("incorrect", 1), ("partial", 1)])
def test_extreme_risk_and_zero_selection(grade, error_rate):
    m = risk_coverage([obs("MEDIUM", grade)] * 3)
    assert m["thresholds"][0]["selective_risk"] is None and m["thresholds"][0]["generalized_risk"] == 0
    assert m["thresholds"][1]["selective_risk"] == m["thresholds"][-1]["generalized_risk"] == error_rate
    assert risk_coverage([obs(None, None)])["thresholds"][0]["coverage_scored"] is None


def record(flags):
    return {"trace": {"attempts": [
        {"attempt_id": str(i), "verification": {"level": "LOW", "retry_recommended": retry}}
        for i, retry in enumerate(flags)]}}


def test_retry_counts_unit_is_document_and_unknown_cost():
    def trial(grades, flags, final):
        return record(flags), obs("LOW", final), grades

    trials = [trial(["partial", "correct"], [True, False], "correct"),
              trial(["incorrect", "partial"], [True, True], "partial"),
              trial(["unscorable", "correct"], [True, False], "correct"), trial([], [], None)]
    m = retry_metrics(trials, Decimal(".006"))
    assert (m["recommendations"], m["documents_with_recommendation"], m["first_recommendations"]) == (4, 3, 3)
    assert (m["escalations"], m["successful_repairs"], m["unsuccessful_repairs"], m["retries_ungradable"]) == (3, 1, 1, 1)
    assert m["paired"] == {"documents": 2, "first_exact": 0, "final_exact": 1}
    assert m["cost_per_successful_repair"] == Decimal(".006") and m["reviews_after_unsuccessful_retry"] == 1
    assert m["first_grades"]["missing"] == 1
    assert retry_metrics(trials, None)["cost_per_successful_repair"] is None
    assert retry_metrics([], Decimal(0))["cost_per_successful_repair"] is None


def test_use_returned_attempt_and_reject_unpaired_data():
    truth, _, _ = generate(2)
    r = record([False, False])
    r["trace"]["attempts"][0]["verification"]["level"] = "MEDIUM"
    r["trace"].update(result_attempt_id="0", final_status="REVIEW_REQUIRED", requires_human_review=True)
    r.update(prediction={}, attempt_predictions={"0": {}, "1": {}})
    observation, grades = observe(r, truth)
    assert observation.grade == grades[0] and observation.level == "MEDIUM"
    r["trace"]["result_attempt_id"] = "absent"
    with pytest.raises(ValueError, match="does not match"):
        observe(r, truth)
    r["trace"].update(result_attempt_id="0", final_status="ACCEPTED", validation_status="REVIEW_REQUIRED")
    with pytest.raises(ValueError, match="acceptance"):
        observe(r, truth)


def test_render_empty_selection(tmp_path):
    m = risk_coverage([obs("UNKNOWN", "unscorable")])
    m.update(retry=retry_metrics([], Decimal("0")), strategies=[])
    assert "UNKNOWN" in markdown(m)
    path = tmp_path / "risk.png"
    chart(m, path)
    assert path.read_bytes().startswith(b"\x89PNG")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_frozen_mock_run_is_read_only_and_tampering_halts(tmp_path, monkeypatch):
    from neuroroute.benchmarking.report import report
    from neuroroute.benchmarking.runner import Experiment, experiment

    monkeypatch.setenv("NEUROROUTE_OCR_MODE", "disabled")
    data, source = tmp_path / "data", tmp_path / "run"
    truth, pages, _ = generate(3)
    freeze(data, "test-fixture", [(truth, pdf_bytes(pages), "dev", {})], "synthetic")
    await experiment(data, source, Experiment(include_adaptive=True, repetitions=1), dry=False)
    report(data, source)
    before = {p.name: digest(p.read_bytes()) for p in source.iterdir()}
    result = evaluate(data, source)
    assert result["documents"] == 1 and len(result["strategies"]) == 5
    assert {p.name: digest(p.read_bytes()) for p in source.iterdir()} == before
    assert truth.invoice_number not in json.dumps(result, default=str)
    (source / "raw_results.json").write_text("[]")
    with pytest.raises(ValueError, match="checksum"):
        evaluate(data, source)
