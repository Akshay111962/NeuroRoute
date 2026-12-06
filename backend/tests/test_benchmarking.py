import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from neuroroute.benchmarking.dataset import encode, freeze, generate, import_docile, load, pdf_bytes
from neuroroute.benchmarking.metrics import money, paired, summary
from neuroroute.benchmarking.mock import mock_catalog, Mock
from neuroroute.benchmarking.report import report
from neuroroute.benchmarking.runner import Experiment, experiment, plan
from neuroroute.benchmarking.scoring import FIELDS, score


def prediction(truth):
    t = truth.model_dump(mode="json")
    p = {name: dict(value=t[key]) for key, name in FIELDS.items() if t[key] is not None}
    p["line_items"] = [{k: dict(value=v) for k, v in row.items() if v is not None} for row in t["line_items"]]
    return p


def test_pilot_generation():
    for n in range(36):
        truth, pages, _ = generate(n)
        assert generate(n)[0] == truth
        assert pdf_bytes(pages) == pdf_bytes(pages)
        assert truth.subtotal == sum(r.amount for r in truth.line_items)
        assert (
            truth.total_amount
            == truth.subtotal + truth.tax_amount - truth.discount_amount + truth.shipping_charges
        )
        assert score(truth, prediction(truth))["grade"] == "correct"


def test_raster_fixture():
    pytest.importorskip("PIL")
    pages = generate(24)[1]
    assert pdf_bytes(pages, True) == pdf_bytes(pages, True)
    assert b"/Image" in pdf_bytes(pages, True)


def test_independent_field_and_row_checks():
    t = generate(5)[0]
    p = prediction(t)
    p["vendor_name"]["value"] = t.vendor_name.upper().replace(" ", "    ")
    p["line_items"].reverse()
    assert score(t, p)["grade"] == "correct"
    p["line_items"][1] = p["line_items"][0]
    p["invoice_number"]["value"] = t.invoice_number.replace("-", "")
    del p["invoice_date"]
    p["due_date"] = {"value": "2026-12-23"}
    p["total_amount"]["value"] = str(t.total_amount + 1)
    r = score(t, p)
    assert r["arithmetic"] is False and r["grade"] == "partial"
    assert r["fields"]["due_date"] == "false_positive"
    assert r["fields"]["invoice_date"] == "missing"
    assert r["fields"]["invoice_number"] == "incorrect"
    assert r["missing_rows"] == r["incorrect_rows"] == 1
    assert score(t, None)["grade"] == "incorrect"


def test_currency_precision_and_ambiguous_truth():
    t = generate(2)[0]
    t.subtotal += Decimal("0.001")
    assert score(t, prediction(t))["grade"] == "unscorable"
    t.currency = "KWD"
    t.total_amount += Decimal("0.001")
    t.line_items[0].amount += Decimal("0.001")
    assert score(t, prediction(t))["fields"]["subtotal"] == "correct"
    t.currency = "ZZZ"
    assert score(t, prediction(t))["grade"] == "unscorable"
    t.currency = "KWD"
    t.ambiguous = True
    assert score(t, prediction(t))["grade"] == "unscorable"


def test_statistics():
    assert money(["0.01", "0.02"]) == Decimal(".03")
    assert money(["0.02", None]) is None
    x = summary(range(1, 21))
    assert x["p50"] == 10.5 and x["p95"] == 19
    d = {i: [0, 1] for i in range(10)}
    assert paired(d)["ci95"] == [0.5, 0.5]
    assert paired({1: [0] * 100})["ci95"] is None
    d[9] = [1, 1]
    assert paired(d) == paired(d)


@pytest.mark.anyio
async def test_unpriced_local_provider(tmp_path, monkeypatch):
    from neuroroute.benchmarking import runner
    from neuroroute.routing.contracts import Catalog

    class SimulatedLocal(Mock):
        async def execute(self, request):
            reply = await super().execute(request)
            reply.provider_id = "ollama"
            return reply

    def local_app(settings):
        m = mock_catalog().models[1].model_dump()
        m.update(provider_id="ollama", location="local", pricing=None)
        state = SimpleNamespace(
            catalog=Catalog(models=[m]),
            engine=runner.ExecutionService(settings, {"ollama": SimulatedLocal()}),
        )
        return SimpleNamespace(state=state)

    monkeypatch.setattr(runner, "create_app", local_app)
    root, out = tmp_path / "local", tmp_path / "run"
    truth, pages, _ = generate(1)
    freeze(root, "test", [(truth, pdf_bytes(pages), "dev", {})], "synthetic")
    await experiment(root, out, Experiment(mode="live", baseline="ollama:fixture-large"), dry=False)
    metrics, comparison = report(root, out)
    assert metrics["cost"]["quality"]["document_match_pct"] == 100
    assert metrics["cost"]["cost"]["external_api_charge"] == 0
    assert metrics["cost"]["cost"]["observed"] is None
    assert comparison["cost"]["savings_pct"] is None


def test_authorized_import_and_integrity(tmp_path):
    t, pages, _ = generate(1)
    path = tmp_path / (t.document_id + ".pdf")
    path.write_bytes(pdf_bytes(pages))
    root = tmp_path / "local"
    args = (root, "fixture", [(path, t, "dev")])
    with pytest.raises(ValueError):
        import_docile(*args)
    import_docile(*args, authorized=True)
    assert load(root, "dev", 1)[1][0][1] == t
    (root / "0.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        load(root, "dev", 1)


@pytest.mark.parametrize(
    "config,cloud,origin",
    [
        (dict(mode="live", spending_cap="1"), False, "synthetic"),
        (dict(mode="live"), True, "synthetic"),
        (dict(mode="live", spending_cap="100"), True, "docile"),
        (dict(spending_cap="0.01"), False, "synthetic"),
        (dict(max_calls=4), False, "synthetic"),
    ],
)
def test_preflight(config, cloud, origin):
    with pytest.raises(ValueError):
        plan(
            Experiment(**config),
            mock_catalog(),
            SimpleNamespace(adapters={"groq": Mock()}),
            {"origin": origin},
            [None],
            cloud,
        )


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_paired_scenarios_and_offline_rescore(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A static benchmark invoked adaptive planning or verification confidence")

    monkeypatch.setattr("neuroroute.invoices.process.plan_invoice", unexpected)
    monkeypatch.setattr("neuroroute.invoices.process.assess_verification", unexpected)
    entries = []
    root, out = tmp_path / "data", tmp_path / "run"
    for i in (1, 3, 7, 8):
        t, pages, _ = generate(i)
        if i == 8:
            # Simulate a transcription error: even verified extracted text can be wrong.
            t.vendor_name = "Independent reference"
        entries.append((t, pdf_bytes(pages), "dev", {}))
    freeze(root, "fixture", entries, "synthetic")
    config = Experiment(repetitions=2)
    assert (await experiment(root, out, config))["maximum_calls"] == 40 and not out.exists()
    records = await experiment(root, out, config, dry=False)
    metrics, comparison = report(root, out)
    assert metrics["baseline"]["quality"]["grades"]["correct"] == 4
    q = metrics["cascade"]["quality"]
    assert q["repairs"] == 2 and q["escalations"] == 4 and q["false_acceptances"] == 2
    assert q["variable_documents"] == 0
    assert comparison["cost"]["quality_regression"] and comparison["cost"]["savings_pct"] > 0
    assert metrics["cascade"]["cost"]["escalation_cost"] > 0
    assert report(root, out) == (metrics, comparison)
    assert (out / "final_report.md").read_text(encoding="utf8").startswith("# NeuroRoute")
    first = next(r for r in records if r["strategy"] == "cascade" and len(r["trace"]["attempts"]) > 1)
    first["trace"]["attempts"][0].update(provider_outcome="invalid_output", observed_cost=None)
    (out / "raw_results.json").write_bytes(encode(records))
    m, c = report(root, out)
    assert m["cascade"]["cost"]["per_correct"] is None and c["cascade"]["savings_pct"] is None
    assert m["cascade"]["quality"]["provider_failure_rate"] > 0
    config_path = out / "experiment_config.json"
    snapshot = json.loads(config_path.read_bytes())
    snapshot["catalog"]["models"][0]["pricing"] = None
    config_path.write_bytes(encode(snapshot))
    assert report(root, out)[1]["cost"]["savings_pct"] is None
    (out / "raw_results.json").write_bytes(encode(records[:-1]))
    with pytest.raises(ValueError, match="Incomplete"):
        report(root, out)
