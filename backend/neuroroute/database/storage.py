"""Bounded Supabase Storage REST operations. Call only after database authorization."""

import asyncio
import hashlib
from contextlib import asynccontextmanager
from uuid import UUID

import httpx

from .pool import Persistence, pool


class IntegrityError(Exception):
    pass


class Storage:
    def __init__(self, client, config):
        self.client = client
        self.config = config
        self.bucket = config.supabase_storage_bucket

    async def check(self):
        response = await self.client.get("bucket/" + self.bucket)
        response.raise_for_status()
        info = response.json()
        if (
            info.get("public") is not False
            or info.get("id") != self.bucket
            or info.get("allowed_mime_types") != ["application/pdf"]
            or not self.config.max_document_size <= (info.get("file_size_limit") or 0) <= 10485760
        ):
            raise IntegrityError

    def path(self, key):
        return f"object/{self.bucket}/{UUID(str(key))}.pdf"

    async def put(self, key, upload):
        await self.check()

        async def chunks():
            while chunk := await upload.read(65536):
                yield chunk

        response = await self.client.post(
            self.path(key),
            content=chunks(),
            headers={
                "Content-Type": "application/pdf",
                "Content-Length": str(upload.size),
                "x-upsert": "false",
            },
        )
        response.raise_for_status()

    async def verify(self, key, size, digest, target=None):
        await self.check()
        actual = hashlib.sha256()
        remaining = size
        async with self.client.stream(
            "GET", self.path(key), headers={"Accept-Encoding": "identity"}
        ) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(65536):
                remaining -= len(chunk)
                if remaining < 0:
                    raise IntegrityError
                actual.update(chunk)
                if target is not None:
                    target.write(chunk)
        if remaining or actual.digest() != digest:
            raise IntegrityError

    async def remove(self, key):
        response = await self.client.request(
            "DELETE", "object/" + self.bucket, json={"prefixes": [f"{UUID(str(key))}.pdf"]}
        )
        response.raise_for_status()


@asynccontextmanager
async def resources(role):
    cfg = Persistence()
    secret = cfg.supabase_secret_key.get_secret_value()
    headers = {"apikey": secret}
    if not secret.startswith("sb_secret_"):
        headers["Authorization"] = "Bearer " + secret
    async with (
        pool(cfg, role) as db,
        pool(cfg, "nr_checkpoint") as checkpoints,
        httpx.AsyncClient(
            base_url=cfg.supabase_url.rstrip("/") + "/storage/v1/",
            headers=headers,
            trust_env=False,
            follow_redirects=False,
            timeout=15,
        ) as client,
    ):
        storage = Storage(client, cfg)
        async with asyncio.timeout(20):
            await storage.check()
        async with checkpoints.connection() as conn:
            await conn.execute("select thread_id from nr_checkpoints.checkpoints limit 0")
        yield cfg, db, storage, checkpoints
