import json
import logging
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from neuroroute.__main__ import main
from neuroroute.core.config import Settings
from neuroroute.core.logging import JsonFormatter


def test_environment_overrides_dotenv_and_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NEUROROUTE_PORT", raising=False)
    monkeypatch.delenv("NEUROROUTE_LOG_LEVEL", raising=False)
    assert Settings().port == 8000
    (tmp_path / ".env").write_text("NEUROROUTE_PORT=9123\nNEUROROUTE_LOG_LEVEL=DEBUG\n")
    assert Settings().port == 9123
    monkeypatch.setenv("NEUROROUTE_PORT", "8456")
    with patch("neuroroute.__main__.uvicorn.run") as run:
        main()
    options = run.call_args.kwargs
    assert options["port"] == 8456 and options["host"] == "127.0.0.1"
    assert options["access_log"] is False
    assert options["log_config"]["loggers"]["uvicorn"]["level"] == "DEBUG"


@pytest.mark.parametrize("key,value", [("LOG_LEVEL", "private-test-value"), ("PORT", "65536")])
def test_invalid_configuration_hides_input(monkeypatch, key, value):
    monkeypatch.setenv(f"NEUROROUTE_{key}", value)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert value not in str(error.value)


def test_json_logs_exclude_arbitrary_messages_arguments_and_exception_text():
    marker = "private-test-value"
    error = ValueError(marker)
    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, __file__, 1, "query=%s", (marker,),
        (ValueError, error, None),
    )
    record.event = marker
    formatter = JsonFormatter()
    output = formatter.format(record)
    assert marker not in output
    payload = json.loads(output)
    assert set(payload) == {"timestamp", "level", "event"}
    assert payload["event"] == "server_log" and payload["level"] == "ERROR"
    record.event = "unhandled_error"
    assert json.loads(formatter.format(record))["event"] == "unhandled_error"
