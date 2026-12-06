import asyncio
import hashlib
import secrets
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from neuroroute.api.documents import PdfFormParser
from neuroroute.core.contracts import Contract
from neuroroute.database.pool import one, owned
from neuroroute.documents.errors import DocumentRejected
from neuroroute.security.dependencies import require_scopes

router = APIRouter()
uploader = require_scopes("document:upload")


class Reservation(Contract):
    filename: str | None = Field(None, max_length=255, pattern=r"^[^/\\:\x00-\x1f]+$")
    content_length: int | None = Field(None, gt=0, strict=True)
    content_type: Literal["application/pdf"] = "application/pdf"
    idempotency_key: UUID | None = None


def fingerprint(value):
    return hashlib.sha256(value.encode()).digest()


@router.post("/uploads", status_code=201)
async def reserve(request: Request, body: Reservation, principal=Depends(uploader)):
    cfg, connections, _, _ = request.app.state.services
    limit = min(cfg.max_document_size, request.app.state.settings.pdf_max_bytes)
    if body.content_length and body.content_length > limit:
        raise HTTPException(413)
    token = secrets.token_urlsafe(32)
    async with owned(connections, principal) as db:
        row = await one(
            db,
            """insert into nr.upload_intents
            (tenant_id,owner_id,id,issuer,subject,client_id,token_hash,expires_at,
             object_key,declared_size,idempotency_key)
            select tenant_id,owner_id,%s,%s,%s,%s,%s,now()+%s*interval '1 second',%s,%s,%s
            from nr.context() on conflict do nothing returning id as upload_id,expires_at""",
            (
                uuid4(),
                principal.issuer,
                principal.subject,
                principal.client_id,
                fingerprint(token),
                cfg.upload_token_ttl_seconds,
                uuid4(),
                body.content_length,
                body.idempotency_key,
            ),
        )
        if row is None:
            raise HTTPException(409)
    return dict(row, upload_token=token, max_bytes=limit)


async def verify_intent(connections, principal, upload_id, key):
    async with owned(connections, principal) as db:
        if not await one(
            db,
            """select id from nr.upload_intents
            where id=%s and object_key=%s and state='consumed'""",
            (upload_id, key),
        ):
            raise HTTPException(404)


async def transfer(request, principal, upload_id, intent):
    cfg, connections, storage, _ = request.app.state.services
    key = intent["object_key"]
    limit = min(cfg.max_document_size, request.app.state.settings.pdf_max_bytes)
    if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
        raise HTTPException(415)
    try:
        form = await PdfFormParser(request, limit).parse()
    except (MultiPartException, ValueError, DocumentRejected):
        raise HTTPException(400) from None
    try:
        file = form.get("file")
        if len(form.multi_items()) != 1 or not isinstance(file, UploadFile) or not file.size:
            raise HTTPException(400)
        if file.size > limit:
            raise HTTPException(413)
        if file.content_type != "application/pdf" or await file.read(5) != b"%PDF-":
            raise HTTPException(422)
        if intent["declared_size"] not in (None, file.size):
            raise HTTPException(422)
        await file.seek(0)
        digest = hashlib.sha256()
        while chunk := await file.read(65536):
            digest.update(chunk)
        await file.seek(0)
        async with owned(connections, principal) as db:
            if not await one(
                db,
                """update nr.upload_intents set writing=true where id=%s
                and object_key=%s and state='consumed' and not writing returning id""",
                (upload_id, key),
            ):
                raise HTTPException(404)
        try:
            await storage.put(key, file)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 409):
                async with owned(connections, principal) as db:
                    await db.execute(
                        "update nr.upload_intents set writing=false where id=%s", (upload_id,)
                    )
            raise
        await verify_intent(connections, principal, upload_id, key)
        await storage.verify(key, file.size, digest.digest())
        return file.size, digest.digest()
    finally:
        await form.close()


@router.post("/uploads/{upload_id:uuid}/content", status_code=202)
async def content(request: Request, upload_id: UUID, principal=Depends(uploader)):
    cfg, connections, _, _ = request.app.state.services
    tokens = request.headers.getlist("x-neuroroute-upload-token")
    if len(tokens) != 1 or len(tokens[0]) != 43:
        raise HTTPException(404)
    async with owned(connections, principal) as db:
        intent = await one(
            db,
            """update nr.upload_intents set state='consumed',consumed_at=clock_timestamp()
            where id=%s and token_hash=%s and state='pending' and expires_at>clock_timestamp()
            returning object_key,declared_size""",
            (upload_id, fingerprint(tokens[0])),
        )
        if not intent:
            raise HTTPException(404)
    document_id = uuid4()
    try:
        async with asyncio.timeout(120), request.app.state.pdf_slots:
            size, digest = await transfer(request, principal, upload_id, intent)
        async with owned(connections, principal) as db:
            row = await one(
                db,
                """update nr.upload_intents set state='completed'
                where id=%s and state='consumed' returning tenant_id,owner_id""",
                (upload_id,),
            )
            if not row:
                raise HTTPException(404)
            owner = row["tenant_id"], row["owner_id"]
            await db.execute(
                """insert into nr.documents
                (tenant_id,owner_id,id,upload_id,version,size,digest,retain_until)
                values(%s,%s,%s,%s,%s,%s,%s,now()+%s*interval '1 day')""",
                (
                    *owner,
                    document_id,
                    upload_id,
                    intent["object_key"],
                    size,
                    digest,
                    cfg.document_retention_days,
                ),
            )
            await db.execute(
                """insert into nr.jobs(tenant_id,owner_id,resource_id,max_attempts)
                values(%s,%s,%s,%s)""",
                (*owner, document_id, cfg.worker_max_attempts),
            )
            await db.execute(
                """insert into nr.audit_events(tenant_id,owner_id,client_id,action,resource_type,resource_id)
                values(%s,%s,%s,'uploaded','document',%s)""",
                (*owner, principal.client_id, document_id),
            )
    except Exception as exc:
        # Never delete on ambiguous commit. The worker reconciles against durable state.
        async with owned(connections, principal) as db:
            await db.execute(
                """update nr.upload_intents set state='failed'
                where id=%s and state='consumed'""",
                (upload_id,),
            )
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(503) from None
    return dict(
        document_id=document_id, status="QUEUED", message="Document accepted for processing"
    )


@router.get("/documents/{document_id:uuid}")
async def status(
    request: Request, document_id: UUID, principal=Depends(require_scopes("document:read"))
):
    async with owned(request.app.state.services[1], principal) as db:
        row = await one(
            db,
            """select id as document_id,status,page_count,error_code,created_at
            from nr.documents where id=%s""",
            (document_id,),
        )
        if not row:
            raise HTTPException(404)
        return row
