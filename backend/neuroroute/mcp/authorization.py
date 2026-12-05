"""Exact operation bindings shared by the terminal issuer and the MCP consumer."""

import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import get_args
from uuid import UUID

from neuroroute.invoices.process import ProcessRequest
from neuroroute.invoices.schemas import HeaderField
from neuroroute.mcp.access import AdapterError, read_pdf
from neuroroute.mcp.approval_store import transaction

PARSE = "neuroroute_parse_invoice_pdf"
START = "neuroroute_start_invoice_workflow"
STATUS = "neuroroute_get_workflow_status"
DEFAULT_TTL = 120
MAX_TTL = 300
SECOND = 1_000_000_000


def fingerprint(value):
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def parse(config, path):
    # Lexical only. Do not resolve, stat or open an unapproved path.
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise AdapterError("PDF_PATH_DENIED")
    return dict(tool=PARSE, api=config.api_url, path=str(path))


def start(config, document_id):
    request = ProcessRequest(document_id=document_id, local_only=True)
    return dict(tool=START, api=config.api_url, request=request.model_dump(mode="json"))


def status(config, workflow_id, field):
    if field not in get_args(HeaderField):
        raise AdapterError("INVALID_FIELD")
    return dict(tool=STATUS, api=config.api_url, workflow_id=str(UUID(str(workflow_id))), field=field)


def inspect(config, operation, *, check_identity=None):
    if operation["tool"] != PARSE:
        return operation, None
    try:
        data, identity = read_pdf(config, operation["path"], check_identity=check_identity)
    except (OSError, ValueError, RuntimeError):
        raise AdapterError("PDF_UNAVAILABLE") from None
    return dict(operation, identity=identity, sha256=hashlib.sha256(data).hexdigest()), data


def issue(operation, inspected, seconds=DEFAULT_TTL):
    """Internal writer. Called only after interactive confirmation outside of tests."""
    if type(seconds) is not int or not 1 <= seconds <= MAX_TTL:
        raise AdapterError("INVALID_LIFETIME")
    with transaction(initialize=True) as db:
        now = time.time_ns()
        expires = now + seconds * SECOND
        db.execute("DELETE FROM grants WHERE expires <= ?", (now,))
        # Reissuing replaces the pending grant, so identical permissions never stack.
        db.execute(
            "INSERT OR REPLACE INTO grants VALUES (?, ?, ?, ?, ?, ?, 0, ?)",
            (fingerprint(operation), secrets.token_hex(32), operation["tool"],
             fingerprint(inspected), now, expires, fingerprint(inspected.get("identity"))),
        )
    return expires


def consume(config, operation):
    with transaction() as db:
        row = db.execute(
            "SELECT id, fingerprint, created, expires, identity_hash FROM grants "
            "WHERE selector=? AND tool=? AND consumed=0",
            (fingerprint(operation), operation["tool"]),
        ).fetchone()
        if row is None:
            raise AdapterError("GRANT_REQUIRED")
        key, expected, created, expires, identity_hash = row
        if not created <= time.time_ns() < expires <= created + MAX_TTL * SECOND:
            raise AdapterError("GRANT_EXPIRED")
        inspected, data = inspect(
            config, operation, check_identity=lambda current: fingerprint(current) == identity_hash
        )
        if not secrets.compare_digest(expected, fingerprint(inspected)):
            raise AdapterError("GRANT_MISMATCH")
        if not created <= time.time_ns() < expires:
            raise AdapterError("GRANT_EXPIRED")
        updated = db.execute(
            "UPDATE grants SET consumed=1, fingerprint='' WHERE id=? AND consumed=0", (key,)
        )
        if updated.rowcount != 1:
            raise AdapterError("GRANT_REQUIRED")
    # Commit precedes every HTTP request, even the workflow preflight.
    return data
