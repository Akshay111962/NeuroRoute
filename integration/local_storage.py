"""Verify a disposable Supabase stack on loopback with synthetic data."""

import argparse
import asyncio
import hashlib
import io
import os
import re
import subprocess
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from neuroroute.database.storage import IntegrityError, Storage
from pypdf import PdfWriter
from starlette.datastructures import UploadFile


def cli_values():
    """Read the shell-style status fields as data, without evaluating or logging them."""
    status = subprocess.run(
        ["supabase", "status", "-o", "env"], check=False, capture_output=True, text=True, timeout=30
    )
    if status.returncode:
        raise SystemExit(f"Could not read the runner stack status (exit {status.returncode})")
    values = {}
    for line in status.stdout.splitlines():
        match = re.fullmatch(r'([A-Z_]+)=(?:"([^"]*)"|([a-zA-Z0-9_.:/-]+))', line.strip())
        if match:
            name, quoted, literal = match.groups()
            values[name] = quoted if quoted is not None else literal
    return (
        values.get("API_URL"),
        values.get("SECRET_KEY") or values.get("SERVICE_ROLE_KEY"),
        values.get("PUBLISHABLE_KEY") or values.get("ANON_KEY"),
    )


def loopback(value):
    parts = urlsplit(value or "")
    if (
        parts.scheme not in ("http", "https")
        or parts.hostname not in ("127.0.0.1", "::1")
        or parts.port is None
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise SystemExit("LOCAL_SUPABASE_URL must be an explicit loopback origin")
    return value.rstrip("/")


def error_fields(response):
    try:
        body = response.json()
    except ValueError:
        return ()
    if not isinstance(body, dict):
        return ()
    return tuple(
        str(body.get(field, "")).lower() for field in ("code", "error", "statusCode", "message")
    )


def duplicate(response):
    fields = error_fields(response)
    return response.status_code == 409 or (
        response.status_code == 400
        and any(
            value in {"409", "duplicate", "resourcealreadyexists", "keyalreadyexists"}
            or "already exists" in value
            for value in fields
        )
    )


def absent(response):
    return response.status_code == 404 or (
        response.status_code == 400
        and any(
            value in {"404", "not_found", "not found", "nosuchkey", "nosuchbucket"}
            or "not found" in value
            for value in error_fields(response)
        )
    )


def assert_denied(response, payload):
    fields = error_fields(response)
    assert response.status_code in (400, 401, 403, 404), f"Unexpected HTTP {response.status_code}"
    assert payload not in response.content and b"%PDF-" not in response.content
    assert not any("api key" in value or "apikey" in value for value in fields)
    assert response.status_code != 400 or absent(response), "Expected a Storage denial"


async def verify(origin, secret, public_key):
    if not secret or not public_key or secret == public_key:
        raise SystemExit("Both distinct local service and public API keys are required")
    base = loopback(origin)
    headers = {"apikey": secret}
    if not secret.startswith("sb_secret_"):
        headers["Authorization"] = "Bearer " + secret
    config = SimpleNamespace(
        supabase_storage_bucket="invoice-quarantine", max_document_size=10485760
    )

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    stream = io.BytesIO()
    writer.write(stream)
    payload = stream.getvalue()
    digest = hashlib.sha256(payload).digest()
    upload = UploadFile(stream, size=len(payload))
    await upload.seek(0)
    key = uuid4()

    async with (
        httpx.AsyncClient(
            base_url=base + "/storage/v1/", trust_env=False, timeout=15, headers=headers
        ) as privileged,
        httpx.AsyncClient(
            base_url=base + "/", trust_env=False, timeout=15, headers={"apikey": public_key}
        ) as anonymous,
    ):
        storage = Storage(privileged, config)
        path = storage.path(key)
        write_started = False
        try:
            await storage.check()
            print("Bucket metadata verified: private, PDF only, 10 MiB")
            # The Auth settings route requires a valid public API key at the local gateway.
            key_check = await anonymous.get("auth/v1/settings")
            assert key_check.status_code == 200, (
                f"Public key check returned HTTP {key_check.status_code}"
            )

            write_started = True
            await storage.put(key, upload)
            print("Synthetic PDF uploaded")
            replacement = PdfWriter()
            replacement.add_blank_page(width=144, height=72)
            alternate = io.BytesIO()
            replacement.write(alternate)
            other_upload = UploadFile(alternate, size=alternate.tell())
            try:
                await other_upload.seek(0)
                await storage.put(key, other_upload)
            except httpx.HTTPStatusError as exc:
                assert duplicate(exc.response), (
                    f"Unexpected overwrite response HTTP {exc.response.status_code}"
                )
                print(f"Overwrite rejected (HTTP {exc.response.status_code})")
            else:
                raise AssertionError("Overwrite was accepted")
            finally:
                await other_upload.close()

            await storage.verify(key, upload.size, digest)
            print(f"Read-back size ({upload.size} bytes) and SHA-256 verified")

            for route in ("object/public/", "object/authenticated/", "object/"):
                denied = await anonymous.get("storage/v1/" + path.replace("object/", route, 1))
                assert_denied(denied, payload)
                print(f"Valid public key denied at {route} (HTTP {denied.status_code})")
        finally:
            # A failed write response can still leave an object. Always reconcile this random test key.
            await upload.close()
            if write_started:
                await storage.remove(key)
                missing = await privileged.get(path)
                assert absent(missing) and b"%PDF-" not in missing.content
                print(f"Object deleted and absence verified (HTTP {missing.status_code})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from-cli", action="store_true", help="Read the disposable CLI stack's status"
    )
    args = parser.parse_args()
    settings = (
        cli_values()
        if args.from_cli
        else (
            os.environ.get("LOCAL_SUPABASE_URL"),
            os.environ.get("LOCAL_SUPABASE_SERVICE_ROLE_KEY"),
            os.environ.get("LOCAL_SUPABASE_PUBLISHABLE_KEY")
            or os.environ.get("LOCAL_SUPABASE_ANON_KEY"),
        )
    )
    try:
        asyncio.run(verify(*settings))
    except (httpx.HTTPError, IntegrityError, OSError) as exc:
        # Avoid exposing upstream response bodies, request headers or credential source data.
        status = (
            f" (HTTP {exc.response.status_code})" if isinstance(exc, httpx.HTTPStatusError) else ""
        )
        raise SystemExit(f"Storage verification failed: {type(exc).__name__}{status}") from None


if __name__ == "__main__":
    main()
