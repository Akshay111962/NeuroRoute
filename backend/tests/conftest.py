import pytest


@pytest.fixture
def grant(monkeypatch, tmp_path):
    """Issue fixture records only in pytest storage, never the operator's store."""
    from neuroroute.mcp import approval_store, authorization

    monkeypatch.setattr(approval_store, "directory", lambda: tmp_path / "grants")

    def issue(config, operation):
        details, _ = authorization.inspect(config, operation)
        return authorization.issue(operation, details)

    return issue


@pytest.fixture(autouse=True)
def isolate_provider_settings(monkeypatch):
    monkeypatch.setenv("NEUROROUTE_WORKFLOWS_ENABLED", "false")
    for key, value in {
        "GROQ_API_KEY": "", "GROQ_MODEL": "", "INVOICE_EXTRACTION_PROVIDER": "ollama",
        "INVOICE_EXTRACTION_MODEL": "", "NEUROROUTE_PROVIDER_CONCURRENCY": "2",
    }.items():
        monkeypatch.setenv(key, value)
