import json
from pathlib import Path

import httpx
import pytest
from neuroroute.benchmarking import local
from neuroroute.benchmarking.annotations import Approval, import_private
from neuroroute.benchmarking.dataset import digest, encode, generate, pdf_bytes
from neuroroute.benchmarking.mock import Mock
from neuroroute.benchmarking.resources import Meter
from neuroroute.benchmarking.scoring import FIELDS
from neuroroute.providers.base import ProviderUnavailable


def bundle():
    t, pages, _ = generate(1)
    pdf = pdf_bytes(pages)
    t.line_items = []
    t.unannotated = ["line_items"]
    timestamp = "2026-12-04T08:00:00Z"

    def labels(person):
        fields = {}
        for k in FIELDS:
            v = str(getattr(t, k))
            fields[k] = dict(status="FOUND", original=v, evidence=dict(quote=v, page_number=1))
        return dict(
            annotator=person, timestamp=timestamp, blinded=True, document_id=t.document_id, labels=fields
        )

    return pdf, dict(
        a=labels("a"),
        b=labels("b"),
        authorized=True,
        permission_reference="fixture",
        minimized=True,
        pdf_sha256=digest(pdf),
        adjudicator="c",
        timestamp=timestamp,
        resolutions={},
        unresolved=[],
        truth=t,
    )


@pytest.mark.parametrize("fault", ["same", "permission", "blind", "quote", "conflict"])
def test_review(fault):
    _, b = bundle()
    if fault == "same":
        b["b"]["annotator"] = "a"
    if fault == "permission":
        b["authorized"] = False
    if fault == "blind":
        b["a"]["blinded"] = False
    if fault == "quote":
        b["a"]["labels"]["subtotal"]["original"] = "other"
    if fault == "conflict":
        b["a"]["labels"]["subtotal"]["evidence"]["page_number"] = 2
    with pytest.raises(ValueError):
        Approval(**b)
    if fault == "conflict":
        b["resolutions"]["subtotal"] = "Reviewed original page"
        Approval(**b)


@pytest.fixture
def anyio_backend():
    return "asyncio"


class MeterStub(Meter):
    def __init__(self):
        self.nv = None

    def hardware(self):
        return dict(free_ram_bytes=100, free_vram_bytes=None)

    def sample(self):
        return {"cpu_pct": 1}


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["none", "missing", "offline", "smoke", "remote", "revoked", "calls"])
async def test_preflight_and_local_runner(tmp_path, monkeypatch, fault):
    assert "/private-invoices/" in Path(".gitignore").read_text()
    monkeypatch.chdir(tmp_path)
    root = Path("private-invoices")
    root.mkdir()
    pdf, b = bundle()
    (root / "doc.pdf").write_bytes(pdf)
    (root / "labels.json").write_bytes(encode(b))
    import_private(root / "frozen", "1", [(root / "doc.pdf", root / "labels.json", "test")])
    if fault == "revoked":
        (root / "labels.json").unlink()
    calls = []

    def handler(req):
        assert req.url.host == "127.0.0.1"
        if fault == "offline":
            raise httpx.ConnectError("offline")
        models = [dict(name=k, digest=k, size=i) for i, k in enumerate(["small", "big"], 1)]
        values = {
            "version": {"version": "test"},
            "tags": {"models": [] if fault == "missing" else models},
            "show": {
                "remote_model": fault == "remote",
                "model_info": {"general.architecture": "a", "a.context_length": 16384},
            },
            "ps": {"models": models if calls else []},
        }
        return httpx.Response(200, json=values[req.url.path.split("/")[-1]])

    client = httpx.AsyncClient
    monkeypatch.setattr(
        local.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    monkeypatch.setattr(local, "Meter", MeterStub)

    async def execute(self, request):
        assert request.provider_id == "ollama"
        calls.append(request.model_id)
        if fault == "smoke":
            raise ProviderUnavailable()
        reply = await Mock().execute(request)
        if "INV-7" in request.messages[-1].content:
            reply.content = (
                '{"fields":[{"field":"invoice_number","value":"INV-7","line_id":1}],"line_items":[]}'
            )
        reply.provider_id = "ollama"
        reply.metadata = {"durations_ns": {"generation": 1000000000, "load": 42}}
        return reply

    monkeypatch.setattr(local.LocalOllama, "execute", execute)
    cfg = local.LocalConfig(models=["small", "big"], max_calls=2 if fault == "calls" else 14)
    result = await local.evaluate("live", cfg, root / "frozen", tmp_path / "out")
    if fault != "none":
        assert result["issues"] and len(calls) == (2 if fault == "smoke" else 0)
        return
    assert not result["issues"] and len(calls) == 11
    assert result["warmups"]["small"]["residency"] == "cold"
    assert result["warmups"]["big"]["generation_tps"] > 0
    run = tmp_path / "out" / "run"
    metrics = json.loads((run / "resource_metrics.json").read_bytes())["cascade"]
    assert metrics["trials"] == 3 and metrics["variable_documents"] == 0
    assert metrics["correct"] == 1 and metrics["gpu_energy_mj"] is None
    assert (
        json.loads((run / "experiment_config.json").read_bytes())["catalog"]["models"][0]["source"] == "small"
    )
