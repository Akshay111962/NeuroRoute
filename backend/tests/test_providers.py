import asyncio
import json

import groq
import httpx
import pytest

from neuroroute.core.config import Settings
from neuroroute.main import create_app
from test_invoice_extraction import doc, mock_ollama, chat_reply


MODEL = "openai/gpt-oss-20b"
REQUEST = dict(provider_id="groq", model_id=MODEL, messages=[{"role": "user", "content": "Hello"}])
SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}},
          "required": ["name"], "additionalProperties": False}
URL = "/api/v1/inference"
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def api(monkeypatch):
    app = create_app(Settings(GROQ_API_KEY="dummy", GROQ_MODEL=MODEL,
                              INVOICE_EXTRACTION_PROVIDER="groq", INVOICE_EXTRACTION_MODEL=MODEL))
    state = dict(status=200, content='{"name":"A"}', calls=[], clients=[], active=0, peak=0)

    async def handler(req):
        state["calls"].append(json.loads(req.content))
        state["active"] += 1
        state["peak"] = max(state["active"], state["peak"])
        await asyncio.sleep(0.01)
        state["active"] -= 1
        assert req.url.path == "/openai/v1/chat/completions"
        if state["status"] == 504:
            raise httpx.ReadTimeout("private")
        if state["status"] != 200:
            return httpx.Response(state["status"], headers={"retry-after": "7"}, json={"error": "private"})
        return httpx.Response(200, headers={"x-request-id": "test-id"}, json={
            "model": MODEL, "usage": state.get("usage"),
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": state["content"]}}],
        })

    original = groq.AsyncGroq

    def factory(**kwargs):
        assert kwargs["max_retries"] == 0
        client = kwargs["http_client"]
        client._transport = httpx.MockTransport(handler)
        state["clients"].append(client)
        return original(**kwargs)

    monkeypatch.setattr(groq, "AsyncGroq", factory)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            yield client, state, app
    assert all(c.is_closed for c in state["clients"])


async def test_registry_and_concurrency(api):
    client, state, _ = api
    listing = await client.get("/api/v1/providers")
    assert "dummy" not in listing.text
    assert listing.json()[1]["structured_output"]
    results = await asyncio.gather(*(client.post(URL, json=REQUEST) for _ in range(5)))
    assert len(state["clients"]) == 1 and state["peak"] == 2
    for result in results:
        data = result.json()
        assert data["provider_request_id"] == "test-id" and data["latency_ms"] >= 0
        assert data["total_tokens"] is None and not data["structured_output_used"]


@pytest.mark.parametrize("provider", ["groq", "ollama"])
async def test_same_contract(api, monkeypatch, provider):
    client, state, _ = api
    state["usage"] = {"prompt_tokens": 27, "completion_tokens": 16, "total_tokens": 43}

    def handler(req):
        if req.url.path.endswith("show"):
            return httpx.Response(200, json={"model_info": {"architecture": "local"}})
        return chat_reply(state["content"])

    mock_ollama(monkeypatch, handler)
    body = dict(REQUEST, provider_id=provider, response_schema=SCHEMA)
    response = await client.post(URL, json=body)
    assert response.json()["total_tokens"] == 43 and response.json()["structured_output_used"]
    if provider == "groq":
        assert state["calls"][0]["response_format"]["json_schema"]["strict"]
    state["content"] = '{"name":2}'
    assert (await client.post(URL, json=body)).status_code == 502


@pytest.mark.parametrize("upstream,expected", [(401,502),(404,422),(408,504),(429,429),(503,503),(504,504)])
async def test_safe_errors_no_retry(api, upstream, expected):
    client, state, _ = api
    state["status"] = upstream
    response = await client.post(URL, json=REQUEST)
    assert response.status_code == expected and "private" not in response.text
    assert len(state["calls"]) == 1
    if upstream == 429:
        assert response.headers["retry-after"] == "7"


async def test_preflight(api):
    client, state, app = api
    for update, status in [
        (dict(provider_id="unknown"), 404),
        (dict(model_id="other", response_schema=SCHEMA), 422),
        (dict(response_schema={"type":"invalid"}), 422),
        (dict(messages=[dict(role="assistant", content="x")]), 422),
    ]:
        assert (await client.post(URL, json=dict(REQUEST, **update))).status_code == status
    from neuroroute.providers.groq import GroqCloud
    app.state.engine.adapters["groq"] = GroqCloud(Settings(GROQ_API_KEY=""))
    assert (await client.post(URL, json=REQUEST)).json()["code"] == "MISSING_CREDENTIALS"
    assert not state["calls"]


async def test_invoice_groq(api):
    client, state, app = api
    document = doc("Invoice No: INV-7")
    app.state.documents.add(document)
    state["content"] = '{"fields":[{"field":"invoice_number","value":"INV-7","line_id":1}],"line_items":[]}'
    response = await client.post("/api/v1/invoices/extract", json={"document_id": str(document.document_id)})
    assert response.json()["fields"]["invoice_number"]["value"] == "INV-7"
    assert response.json()["execution"]["provider_usage"][0]["provider"] == "groq"
