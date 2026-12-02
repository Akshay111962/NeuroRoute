# Testing strategy

Run the following commands from the repository root in PowerShell with Python 3.11 or later. The application uses defaults when no environment file is present.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m neuroroute
```

To customize settings locally, copy `.env.example` to `.env` in the repository root. Environment variables take precedence over the file. `NEUROROUTE_PORT` defaults to 8000 and accepts 1–65535. `NEUROROUTE_LOG_LEVEL` defaults to INFO and accepts DEBUG, INFO, WARNING, ERROR, or CRITICAL. The server binds to loopback. In another terminal run `Invoke-RestMethod http://127.0.0.1:8000/health`. Stop the server with Ctrl+C.

## Coverage

- `test_api.py` exercises FastAPI lifespan events, both health URLs, OpenAPI versioning, and centralized errors. HTTPX's ASGI transport sends requests in process. Error-only routes exist inside the test application.
- `test_contracts.py` checks document identifiers, complete and partial invoice payloads, field evidence, decimal precision, status, usage, and invalid data. Fixtures use synthetic values.
- `test_configuration.py` checks defaults, dotenv precedence, setting validation, startup options, and log redaction. Temporary settings and synthetic markers keep the tests independent of developer credentials.

Use `python -m pytest --lf -q` to retest failures, then `python -m pytest -q` for the full suite. The suite runs without a network service, API key, database, or worker. Passing these checks establishes contract and service behavior. Extraction quality and cost per successful task will require separate reference documents and measured outcomes.
