import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from neuroroute.benchmarking import runner
from neuroroute.benchmarking.dataset import encode, freeze, generate, pdf_bytes
from neuroroute.benchmarking.metrics import paired
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.benchmarking.report import report
from neuroroute.benchmarking.runner import Experiment, experiment, plan


@pytest.fixture
def anyio_backend():
    return "asyncio"


def preflight(config, size=28):
    return plan(config, mock_catalog(), SimpleNamespace(adapters={"groq": Mock()}),
                {"origin": "synthetic"}, range(size), False)


def test_frozen_test_configuration_and_bounds():
    path = Path(__file__).resolve().parents[2] / "configs/adaptive-benchmark.json"
    cfg = Experiment.model_validate_json(path.read_bytes())
    assert (cfg.mode, cfg.split, cfg.repetitions, cfg.max_documents) == ("mock", "test", 1, 28)
    policies, calls, bound = preflight(cfg)
    assert set(policies) == {"cost", "quality", "baseline", "cascade", "adaptive"}
    assert calls == cfg.max_calls == 196 and bound > 0
    assert policies["adaptive"] == policies["cascade"]
    assert policies["baseline"].fixed_model == cfg.baseline
    assert policies["quality"].mode == "QUALITY_FIRST" and policies["cost"].mode == "COST_FIRST"
    assert preflight(Experiment(include_adaptive=True, additional_fixed=["groq:fixture-small"]))[1] == 224
    with pytest.raises(ValueError, match="calls"):
        preflight(cfg.model_copy(update={"max_calls": 195}))
    with pytest.raises(ValueError, match="spending"):
        preflight(Experiment(include_adaptive=True, spending_cap="1"))


def test_document_bootstrap():
    # Repetitions contribute equally within each document, never as independent samples.
    diffs = {n: [n, n + 2] for n in range(12)}
    a = paired(diffs)
    assert a == paired({n: [n + 1] for n in reversed(diffs)})
    assert a["mean"] == 6.5 and a["ci95"][0] < 6.5 < a["ci95"][1]
    assert paired({n: [n] * 20 for n in range(9)})["ci95"] is None


@pytest.mark.anyio
async def test_adaptive_pairing_and_safe_rescoring(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Live provider or application was accessed")

    monkeypatch.setattr(runner, "create_app", forbidden)
    monkeypatch.setattr("neuroroute.providers.groq.GroqCloud.execute", forbidden)
    monkeypatch.setattr("neuroroute.providers.ollama.LocalOllama.execute", forbidden)
    monkeypatch.setenv("NEUROROUTE_OCR_MODE", "disabled")
    root, out = tmp_path / "samples", tmp_path / "scores"
    entries = []
    for n in (3, 4, 6):
        truth, pages, _ = generate(n)
        if n == 4:
            pages[0] = [s for s in pages[0] if not s.startswith("Invoice Number:")]
        if n == 6:
            pages[0] = ["Due Date: 2020-01-01" if s.startswith("Due Date:") else s for s in pages[0]]
        entries.append((truth, pdf_bytes(pages), "dev", {}))
    freeze(root, "smoke", entries, "synthetic")
    config = Experiment(include_adaptive=True, repetitions=2)
    with pytest.raises(ValueError, match="mock"):
        await experiment(root, out, config.model_copy(update={"mode": "live"}))
    with pytest.raises(ValueError, match="mock"):
        await experiment(root, out, config, cloud=True)
    records = await experiment(root, out, config, dry=False)
    assert len(records) == 30
    for r in records:
        t = r["trace"]
        adaptive = r["strategy"] == "adaptive"
        assert ("adaptive" in t) == adaptive
        assert all(("verification" in a) == adaptive for a in t["attempts"])
        if adaptive and r["document_id"] == "syn-004":
            assert t["adaptive"]["complexity_level"] == "HIGH"
            assert t["adaptive"]["effective_mode"] == "QUALITY_FIRST"
            assert t["attempts"][0]["model_id"] == "fixture-large"
    metrics, comparisons = report(root, out)
    assert report(root, out) == (metrics, comparisons)
    assert comparisons["adaptive"]["paired_difference"]["correct"]["n"] == 3
    assert comparisons["adaptive"]["bootstrap"]["resamples"] == 0
    assert metrics["adaptive"]["cost"]["observed"] is not None
    b = json.loads((out / "adaptive_metrics.json").read_bytes())
    assert b["successful_repairs"] == b["matched_confidence_stops"] == b["static_still_needed_review"] == 2
    assert b["by_complexity"]["HIGH"]["tasks"] == 2
    assert b["confidence_by_attempt"]["HIGH"] == 2
    for filename in ("final_report.md", "adaptive_metrics.json", "per_document_results.csv"):
        assert "Example Buyer" not in (out / filename).read_text(encoding="utf8")

    raw = out / "raw_results.json"
    def rescore(changed):
        raw.write_bytes(encode(changed))
        return report(root, out)

    with pytest.raises(ValueError, match="Incomplete"):
        rescore(records[:-1])
    for change in ({"input_tokens": None}, {"billing_uncertain": True}, {"observed_cost": "123"},
                   {"cost_basis": "unknown"}):
        altered = deepcopy(records)
        next(r for r in altered if r["strategy"] == "adaptive")["trace"]["attempts"][0].update(change)
        m, c = rescore(altered)
        assert m["adaptive"]["cost"]["observed"] is None
        assert c["adaptive"]["savings_pct"] is None and "observed_cost" not in c["adaptive"]["paired_difference"]
    altered = deepcopy(records)
    next(r for r in altered if r["strategy"] == "adaptive")["trace"]["attempts"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        rescore(altered)

    snapshot = out / "experiment_config.json"
    config = json.loads(snapshot.read_bytes())
    models = config["catalog"]["models"]
    models.extend([{**m, "provider_id": "other"} for m in models])
    snapshot.write_bytes(encode(config))
    altered = deepcopy(records)
    first = next(r for r in altered if r["strategy"] == "adaptive")["trace"]["attempts"][0]
    first["provider_id"] = "other"
    m, c = rescore(altered)
    assert len(m["adaptive"]["cost"]["provider_breakdown"]) == 2
    assert m["adaptive"]["cost"]["escalation_cost"] is None and c["adaptive"]["savings_pct"] is None
    first["pricing_version"] = "wrong"
    with pytest.raises(ValueError, match="Pricing"):
        rescore(altered)
    (root / "0.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        rescore(records)
