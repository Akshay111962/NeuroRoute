import pytest


@pytest.fixture(autouse=True)
def isolate_provider_settings(monkeypatch):
    monkeypatch.setenv("NEUROROUTE_WORKFLOWS_ENABLED", "false")
    for key, value in {
        "GROQ_API_KEY": "", "GROQ_MODEL": "", "INVOICE_EXTRACTION_PROVIDER": "ollama",
        "INVOICE_EXTRACTION_MODEL": "", "NEUROROUTE_PROVIDER_CONCURRENCY": "2",
    }.items():
        monkeypatch.setenv(key, value)
