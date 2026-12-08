from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from neuroroute.workflows.schemas import Decision, Start
from neuroroute.workflows.service import WorkflowError, WorkflowService


router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


def register(app):
    state = app.state
    state.workflows = WorkflowService(
        state.documents,
        state.catalog,
        state.engine,
        state.settings.validation_tolerance_minor_units,
        ttl=state.settings.workflow_ttl_seconds,
        history=getattr(state, "history", None),
    )
    app.include_router(router)
    app.add_exception_handler(WorkflowError, workflow_error)


async def workflow_error(request: Request, exc: WorkflowError):
    return JSONResponse({"code": str(exc)}, status_code=exc.status)


@router.post("/invoices/start")
async def start(request: Request, body: Start):
    return await request.app.state.workflows.start(body)


@router.get("/{workflow_id}")
async def status(request: Request, workflow_id: UUID):
    return request.app.state.workflows.status(workflow_id)


@router.post("/{workflow_id}/resume")
async def resume(request: Request, workflow_id: UUID, body: Decision):
    return await request.app.state.workflows.resume(workflow_id, body)


@router.post("/{workflow_id}/cancel")
async def cancel(request: Request, workflow_id: UUID):
    return request.app.state.workflows.cancel(workflow_id)
