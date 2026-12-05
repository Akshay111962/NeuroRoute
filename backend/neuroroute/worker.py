import asyncio
import signal
import tempfile

import httpx
from psycopg.types.json import Jsonb

from neuroroute.core.config import Settings
from neuroroute.database.pool import one
from neuroroute.database.storage import IntegrityError, resources
from neuroroute.documents.errors import DocumentRejected
from neuroroute.documents.service import parse_upload


async def claim(db, cfg):
    async with db.connection() as conn:
        return await one(
            conn, "select * from nr.claim(%s,%s)", (cfg.worker_id, cfg.worker_lease_seconds)
        )


async def advance(db, cfg, job, outcome, payload=None):
    async with db.connection() as conn:
        result = await one(
            conn,
            "select nr.advance(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ok",
            (
                job["job"],
                job["token"],
                cfg.worker_id,
                cfg.worker_lease_seconds,
                outcome,
                Jsonb(payload),
                job["document"],
                job["version"],
                job["size"],
                job["digest"],
            ),
        )
        return result["ok"]


async def process(services, settings, job):
    cfg, db, storage, _ = services
    if job["exhausted"]:
        return await advance(db, cfg, job, "EXHAUSTED")
    if not await advance(db, cfg, job, "heartbeat"):
        return False

    async def heartbeat():
        while True:
            await asyncio.sleep(cfg.worker_lease_seconds / 3)
            if not await advance(db, cfg, job, "heartbeat"):
                return

    pulse = asyncio.create_task(heartbeat())
    payload = None
    try:
        with tempfile.TemporaryFile() as target:
            async with asyncio.timeout(90):
                await storage.verify(job["version"], job["size"], job["digest"], target)
            if job["size"] > min(settings.pdf_max_bytes, cfg.max_document_size):
                raise IntegrityError
            parsed = await asyncio.to_thread(parse_upload, target, settings)
            payload = parsed.model_dump(mode="json")
            payload["document_id"] = str(job["document"])
            outcome = "READY"
    except IntegrityError:
        outcome = "INTEGRITY"
    except DocumentRejected:
        outcome = "INVALID_PDF"
    except (TimeoutError, httpx.TransportError):
        outcome = "RETRY"
    except httpx.HTTPStatusError as exc:
        outcome = (
            "RETRY"
            if exc.response.status_code >= 500 or exc.response.status_code == 429
            else "PROCESSING_FAILED"
        )
    except Exception:
        outcome = "PROCESSING_FAILED"
    finally:
        pulse.cancel()
        await asyncio.gather(pulse, return_exceptions=True)
    return await advance(db, cfg, job, outcome, payload)


async def cleanup(services):
    from neuroroute.database.checkpoints import saver

    _, db, storage, checkpoints = services
    async with db.connection() as conn:
        item = await one(conn, "select * from nr.purge_candidate()")
    if not item:
        return False
    if item["workflow"]:
        async with checkpoints.connection() as conn:
            await saver(conn).adelete_thread(str(item["workflow"]))
    if item["has_object"]:
        async with asyncio.timeout(30):
            await storage.remove(item["key"])
    async with db.connection() as conn:
        await conn.execute("select nr.purged(%s,%s)", (item["intent"], item["key"]))
    return True


async def main():
    settings = Settings()
    if not settings.remote_uploads_enabled:
        raise RuntimeError("Worker requires persistent remote mode")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    async with resources("nr_worker") as services:
        cfg, db, _, _ = services

        async def poll(index):
            while not stop.is_set():
                if index == 0:
                    await cleanup(services)
                job = await claim(db, cfg)
                if job:
                    await process(services, settings, job)
                else:
                    try:
                        await asyncio.wait_for(stop.wait(), cfg.worker_poll_interval)
                    except TimeoutError:
                        pass

        async with asyncio.TaskGroup() as tasks:
            for index in range(cfg.worker_concurrency):
                tasks.create_task(poll(index))


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
