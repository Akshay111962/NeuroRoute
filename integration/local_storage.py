"""Opt-in smoke test against a disposable Supabase CLI stack on loopback."""

import asyncio
import hashlib
import io
import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
from pypdf import PdfWriter
from starlette.datastructures import UploadFile

from neuroroute.database.storage import Storage


async def main():
    secret = os.environ["LOCAL_SUPABASE_SERVICE_ROLE_KEY"]
    url = "http://127.0.0.1:54321/storage/v1/"
    cfg = SimpleNamespace(supabase_storage_bucket="invoice-quarantine", max_document_size=10485760)
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    digest = hashlib.sha256(buf.getvalue()).digest()
    upload = UploadFile(buf, size=buf.tell())
    await upload.seek(0)
    key = uuid4()
    async with httpx.AsyncClient(
        base_url=url,
        trust_env=False,
        timeout=15,
        headers={"apikey": secret, "Authorization": "Bearer " + secret},
    ) as client:
        storage = Storage(client, cfg)
        await storage.put(key, upload)
        try:
            await upload.seek(0)
            try:
                await storage.put(key, upload)
            except httpx.HTTPStatusError as exc:
                assert exc.response.status_code in (400, 409)
            else:
                raise AssertionError("Overwrite accepted")
            await storage.verify(key, upload.size, digest)
            async with httpx.AsyncClient(base_url=url, trust_env=False) as anonymous:
                denied = await anonymous.get(storage.path(key).replace("object/", "object/public/"))
                assert denied.status_code in (400, 401, 403, 404) and b"%PDF-" not in denied.content
        finally:
            await storage.remove(key)
            await upload.close()
        missing = await client.get(storage.path(key))
        assert missing.status_code in (400, 404) and b"%PDF-" not in missing.content
    print("Local private Storage checks passed")


if __name__ == "__main__":
    asyncio.run(main())
