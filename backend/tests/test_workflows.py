import asyncio
from uuid import uuid4

import httpx
import pytest

pytest.importorskip("langgraph.graph")

from neuroroute.benchmarking.dataset import generate
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.core.config import Settings
from neuroroute.main import create_app
from test_invoice_extraction import doc

ROOT = "/api/v1/workflows"
START = ROOT + "/invoices/start"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Counting(Mock):
    def __init__(self):
        self.calls = 0
        self.fail = False

    async def execute(self, request):
        self.calls += 1
        if self.fail:
            raise TimeoutError("synthetic-private-error")
        return await super().execute(request)


@pytest.fixture
async def session():
    app = create_app(Settings(workflows_enabled=True, routing_catalog=None))
    model = Counting()
    svc = app.state.workflows
    svc.catalog = mock_catalog()
    svc.engine.adapters = {"groq": model}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            yield client, svc, model
    assert not svc.records


def body(svc, n=7):
    pages = generate(n)[1]
    source = doc(*["\n".join(p) for p in pages])
    svc.documents.add(source)
    return dict(
        document_id=str(source.document_id),
        workflow_id=str(uuid4()),
        local_only=False,
        policy=dict(
            allow_cloud=True, privacy="cloud_permitted", max_cost="1", allow_escalation=True, max_attempts=2
        ),
    )


@pytest.mark.parametrize("n,count", [(1, 1), (3, 2)])
async def test_completion(session, n, count):
    c, s, m = session
    p = body(s, n)
    r = (await c.post(START, json=p)).json()
    assert r["workflow_status"] == "COMPLETED" and r["validation_status"] == "VERIFIED"
    assert r["execution"]["trace"]["total_attempts"] == m.calls == count
    assert r["execution"]["trace"]["adaptive"]["status"] == "applied"
    assert r["execution"]["trace"]["attempts"][-1]["verification"]["level"] == "HIGH"
    assert r["completion_time"] and r["orchestration_ms"] >= 0
    print("overhead_ms", r["orchestration_ms"], "attempts", count)
    assert (await c.post(START, json=p)).status_code == 409
    p["workflow_id"] = str(uuid4())
    assert (await c.post(START, json=p)).status_code == 409


@pytest.mark.parametrize(
    "action,expected", [("ACCEPT_FOR_MANUAL_USE", "HUMAN_ACCEPTED"), ("REJECT", "REJECTED")]
)
async def test_pause_and_atomic_resume(session, action, expected):
    c, s, m = session
    p = body(s)
    key = p["workflow_id"]
    url = f"{ROOT}/{key}"
    paused = (await c.post(START, json=p)).json()
    assert paused["workflow_status"] == "WAITING_FOR_REVIEW" and paused["review"]["findings"]
    assert paused["execution"]["trace"]["adaptive"]["plan_id"]
    assert paused["execution"]["trace"]["attempts"][-1]["verification"]["level"] == "LOW"
    assert m.calls == 2
    checkpoint = repr((s.saver.storage, s.saver.blobs, s.saver.writes))
    assert key in checkpoint and "Example Buyer" not in checkpoint and "Invoice Number:" not in checkpoint
    assert (await c.post(url + "/resume", json={"action": action, "policy": {}})).status_code == 422
    assert (await c.post(url + "/resume", json={"action": "PAY"})).status_code == 422
    responses = await asyncio.gather(*(c.post(url + "/resume", json={"action": action}) for _ in range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    result = (await c.get(url)).json()
    assert result["workflow_status"] == expected and result["human_decision"] == action
    assert result["execution"] == paused["execution"] and result["validation_status"] != "VERIFIED"
    assert key not in s.saver.storage and m.calls == 2
    print("resume_ms", result["orchestration_ms"] - paused["orchestration_ms"])
    assert (await c.post(url + "/resume", json={"action": action})).status_code == 409


@pytest.mark.parametrize(
    "case,error,count",
    [
        ("privacy", "NO_ELIGIBLE_MODEL", 0),
        ("budget", "BUDGET_EXHAUSTED", 0),
        ("timeout", "EXECUTION_FAILED", 1),
    ],
)
async def test_failures(session, case, error, count):
    c, s, m = session
    p = body(s)
    if case == "privacy":
        p["local_only"] = True
    if case == "budget":
        p["policy"]["max_cost"] = "0"
    if case == "timeout":
        m.fail = True
    response = await c.post(START, json=p)
    data = response.json()
    assert data["workflow_status"] == "FAILED" and data["error_code"] == error
    assert m.calls == count and "synthetic-private-error" not in response.text


async def test_cancel_capacity_and_isolation(session):
    c, s, m = session
    s.capacity = 2
    a, b = body(s), body(s)
    responses = await asyncio.gather(*(c.post(START, json=p) for p in (a, b, a)))
    assert sorted(r.status_code for r in responses) == [200, 200, 409]
    assert (await c.post(START, json=body(s))).status_code == 429
    url = ROOT + "/" + a["workflow_id"]
    assert (await c.post(url + "/cancel")).json()["workflow_status"] == "CANCELLED"
    assert (await c.post(url + "/resume", json={"action": "REJECT"})).status_code == 409
    assert (await c.get(ROOT + "/" + b["workflow_id"])).json()["workflow_status"] == "WAITING_FOR_REVIEW"
    assert m.calls == 4


@pytest.mark.parametrize("case", ["ttl", "document", "result"])
async def test_expiry(session, case):
    c, s, m = session
    p = body(s)
    key = p["workflow_id"]
    if case == "ttl":
        s.ttl = 0.03
    await c.post(START, json=p)
    if case == "ttl":
        await asyncio.sleep(0.05)
    if case == "document":
        s.documents.clear()
    if case == "result":
        s.records[key].execution = None
        assert (await c.get(ROOT + "/" + key)).json()["workflow_status"] == "EXPIRED"
    assert (await c.post(ROOT + "/" + key + "/resume", json={"action": "REJECT"})).status_code == 410
    assert (await c.get(ROOT + "/" + key)).json()["workflow_status"] == "EXPIRED"
    assert key not in s.saver.storage


async def test_missing_and_unreadable(session):
    c, s, m = session
    assert (await c.get(ROOT + "/" + str(uuid4()))).status_code == 404
    assert (await c.post(START, json={"document_id": str(uuid4())})).status_code == 404
    document = doc("")
    s.documents.add(document)
    result = (await c.post(START, json={"document_id": str(document.document_id)})).json()
    assert result["review"]["allowed_actions"] == ["REJECT"]
    url = ROOT + "/" + result["workflow_id"] + "/resume"
    assert (await c.post(url, json={"action": "ACCEPT_FOR_MANUAL_USE"})).status_code == 409
    assert (await c.post(url, json={"action": "REJECT"})).json()["workflow_status"] == "REJECTED"
    assert m.calls == 0


async def test_interrupted_dispatch_is_never_retried(session, monkeypatch):
    c, s, m = session
    started = asyncio.Event()

    async def wait(request):
        m.calls += 1
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(m, "execute", wait)
    p = body(s)
    url = ROOT + "/" + p["workflow_id"]
    pending = asyncio.create_task(c.post(START, json=p))
    await asyncio.wait_for(started.wait(), timeout=5)
    assert (await c.post(url + "/cancel")).status_code == 409
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert (await c.get(url)).json()["error_code"] == "WORKFLOW_UNCERTAIN"
    assert (await c.post(START, json=p)).status_code == 409
    assert m.calls == 1
