import logging

import httpx
import pytest
from fastapi import HTTPException

from neuroroute.documents.schemas import DocumentProcessingRequest
from neuroroute.main import create_app


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_startup_health_and_shutdown(caplog):
    app = create_app()
    caplog.set_level(logging.INFO, logger="neuroroute")
    async with app.router.lifespan_context(app):
        assert [record.event for record in caplog.records] == ["application_started"]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for path in ("/health", "/api/v1/health"):
                response = await client.get(path)
                assert response.status_code == 200
                assert response.json() == {"status": "ok"}
            schema = (await client.get("/openapi.json")).json()
            assert set(schema["paths"]) == {"/api/v1/health", "/api/v1/documents/parse",
                                            "/api/v1/invoices/extract", "/api/v1/invoices/validate",
                                            "/api/v1/inference", "/api/v1/providers", "/api/v1/invoices/process"}
            assert "post" in schema["paths"]["/api/v1/invoices/validate"]
            assert "post" in schema["paths"]["/api/v1/invoices/extract"]
            intake = schema["paths"]["/api/v1/documents/parse"]["post"]["requestBody"]
            file_schema = intake["content"]["multipart/form-data"]["schema"]
            assert intake["required"] and file_schema["required"] == ["file"]
            assert file_schema["properties"]["file"]["format"] == "binary"
    assert caplog.records[-1].event == "application_stopped"


async def test_error_responses_hide_input_and_keep_method_information(caplog):
    app = create_app()
    marker = "confidential-test-marker"

    @app.post("/validate")
    async def validate(body: DocumentProcessingRequest):
        return body

    @app.get("/forbidden")
    async def forbidden():
        raise HTTPException(403, detail=marker, headers={"X-Private-Debug": marker})

    @app.get("/failure")
    async def fail():
        raise RuntimeError(marker)

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        invalid = await client.post("/validate", json={"document_id": marker})
        forbidden_response = await client.get("/forbidden")
        failure = await client.get("/failure")
        missing = await client.get("/unknown")
        wrong_method = await client.post("/health")
        trailing_slash = await client.get("/health/", params={"token": marker})

    assert invalid.status_code == 422
    assert invalid.json() == {"detail": "Invalid request"}
    assert forbidden_response.status_code == 403
    assert forbidden_response.json() == {"detail": "Forbidden"}
    assert marker not in str(forbidden_response.headers)
    assert failure.status_code == 500
    assert failure.json() == {"detail": "Internal server error"}
    assert missing.status_code == 404
    assert wrong_method.status_code == 405
    assert "GET" in wrong_method.headers["Allow"]
    assert trailing_slash.status_code == 404
    assert "location" not in trailing_slash.headers
    assert marker not in trailing_slash.text
    assert "unhandled_error" in [getattr(record, "event", None) for record in caplog.records]
    assert marker not in caplog.text
