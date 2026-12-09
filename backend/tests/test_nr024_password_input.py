import os
import socket

import pytest

from neuroroute.database.password_input import PASSWORD_VARIABLE, input_categories, main, take_validated_password


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Password validation must never use the network")

    monkeypatch.setattr(socket, "socket", fail)
    monkeypatch.setattr(socket, "getaddrinfo", fail)


@pytest.mark.parametrize(
    ("password", "categories"),
    [
        ("", ("EMPTY_INPUT",)),
        (" synthetic", ("EDGE_WHITESPACE",)),
        ("synthetic\t", ("EDGE_WHITESPACE",)),
        (" ", ("EDGE_WHITESPACE",)),
        ("synthetic\nexample", ("LINE_BREAK",)),
        ("synthetic\rexample", ("LINE_BREAK",)),
        ("synthetic\u2028example", ("LINE_BREAK",)),
        ("synthetic\r\n", ("EDGE_WHITESPACE", "LINE_BREAK")),
        ("synthetic:%@?#&+\\\"' example", ()),
    ],
)
def test_password_categories(password, categories):
    assert input_categories(password) == categories


def test_env_input_preserves_password_and_removes_it(monkeypatch):
    dummy = "synthetic:@%& example"
    monkeypatch.setenv(PASSWORD_VARIABLE, dummy)
    assert take_validated_password() == dummy
    assert PASSWORD_VARIABLE not in os.environ


@pytest.mark.parametrize(
    ("dummy", "code", "output"),
    [
        (None, 2, "EMPTY_INPUT\n"),
        (" synthetic-marker\n", 2, "EDGE_WHITESPACE\nLINE_BREAK\n"),
        ("synthetic-marker:@!", 0, "VALID_INPUT\n"),
    ],
)
def test_cli_reports_only_categories(dummy, code, output, monkeypatch, capsys):
    if dummy is None:
        monkeypatch.delenv(PASSWORD_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(PASSWORD_VARIABLE, dummy)

    assert main() == code
    captured = capsys.readouterr()
    assert captured.out == output
    assert captured.err == ""
    assert PASSWORD_VARIABLE not in os.environ
