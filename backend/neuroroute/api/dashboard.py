"""Opt-in local MVP dashboard, analytics, and agentic optimization API routes."""

import tempfile
from time import perf_counter
from typing import Literal
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic_core import to_jsonable_python

from neuroroute.benchmarking.dataset import generate, pdf_bytes
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.core.config import Settings
from neuroroute.dashboard.benchmarks import load_benchmark_snapshots
from neuroroute.dashboard.ui import render_dashboard_html
from neuroroute.documents.service import parse_upload
from neuroroute.optimization.schemas import OptimizationDecision, OptimizationStart
from neuroroute.optimization.service import OptimizationError, OptimizationService
from neuroroute.providers.registry import ExecutionService
from neuroroute.routing.contracts import RoutingPolicy
from neuroroute.workflows.schemas import Decision, Start
from neuroroute.workflows.service import WorkflowError, WorkflowService

DemoScenario = Literal["low_cost_success", "escalation_success", "human_review"]
DEMO_FIXTURES: dict[DemoScenario, int] = {
    "low_cost_success": 17,
    "escalation_success": 15,
    "human_review": 14,
}

router = APIRouter()
ui_router = APIRouter()


async def optimization_error(request: Request, exc: OptimizationError):
    from fastapi.responses import JSONResponse

    return JSONResponse({"code": str(exc)}, status_code=exc.status)


def register_dashboard(app) -> None:
    state = app.state
    state.optimization = OptimizationService(state.history)
    app.include_router(ui_router, include_in_schema=False)
    app.include_router(router, prefix="/api/v1", tags=["dashboard"])
    app.add_exception_handler(OptimizationError, optimization_error)


@ui_router.get("/")
async def dashboard_root() -> RedirectResponse:
    return RedirectResponse(url="/dashboard")


@ui_router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page() -> HTMLResponse:
    return HTMLResponse(render_dashboard_html())


@router.get("/analytics/summary")
async def analytics_summary(request: Request):
    return to_jsonable_python(request.app.state.history.summarize())


@router.get("/analytics/executions")
async def analytics_executions(request: Request, limit: int = 50):
    capped = max(1, min(limit, 200))
    return to_jsonable_python({"executions": request.app.state.history.list_records(limit=capped)})


@router.get("/dashboard/overview")
async def dashboard_overview(request: Request):
    state = request.app.state
    workflows = []
    for svc_name in ("workflows", "demo_workflows"):
        svc = getattr(state, svc_name, None)
        if svc is None:
            continue
        for wf_id in list(svc.records):
            try:
                workflows.append(svc.status(UUID(wf_id)))
            except WorkflowError:
                continue
    workflows.sort(key=lambda x: x.get("start_time") or "", reverse=True)
    summary = state.history.summarize()
    return to_jsonable_python(
        {
            "auth_mode": state.settings.auth_mode,
            "workflows_enabled": state.settings.workflows_enabled,
            "providers": state.engine.providers(),
            "analytics": summary,
            "executions": state.history.list_records(limit=50),
            "workflows": workflows,
            "optimization": state.optimization.list_runs(),
            "benchmarks": load_benchmark_snapshots(),
            "mcp": {
                "stdio_core_tools": [
                    "neuroroute_health",
                    "neuroroute_list_providers",
                    "neuroroute_parse_invoice_pdf",
                    "neuroroute_start_invoice_workflow",
                    "neuroroute_get_workflow_status",
                ],
                "analytics_tool": "neuroroute_get_analytics",
                "analytics_flag": "--analytics / NEUROROUTE_MCP_ANALYTICS_ENABLED=true",
                "analytics_mirror": summary,
                "demo_http_tools": [
                    "neuroroute_demo_list_scenarios",
                    "neuroroute_demo_run_scenario",
                ],
                "external_host_status": "BLOCKED (Codex suspended under NR-014/NR-015)",
            },
        }
    )


@router.post("/dashboard/demo/{scenario}")
async def run_dashboard_demo(request: Request, scenario: DemoScenario):
    """Run an isolated synthetic invoice scenario through real PDF parsing, routing, and workflow."""
    state = request.app.state
    started = perf_counter()
    _, pages, _ = generate(DEMO_FIXTURES[scenario])
    raw_pdf = pdf_bytes(pages)
    parse_settings = Settings.model_construct(ocr_mode="disabled")
    with tempfile.TemporaryFile() as spool:
        spool.write(raw_pdf)
        spool.seek(0)
        parsed = await anyio.to_thread.run_sync(parse_upload, spool, parse_settings)
    doc_id = parsed.document_id
    state.documents.add(parsed)

    mock_engine = ExecutionService(
        Settings.model_construct(provider_concurrency=1),
        {"groq": Mock()},
    )
    catalog = mock_catalog()
    policy = RoutingPolicy(
        mode="COST_FIRST",
        require_structured=True,
        allow_cloud=True,
        privacy="cloud_permitted",
        max_cost="1",
        allow_escalation=True,
        max_attempts=2,
        max_seconds=20,
    )

    try:
        if getattr(state, "workflows", None) is not None:
            # Reuse the live WorkflowService with a temporary synthetic service bound to mock_engine
            # if human review is paused, store in a dedicated demo workflow service attached to app.state
            demo_wf: WorkflowService | None = getattr(state, "demo_workflows", None)
            if demo_wf is None:
                demo_wf = WorkflowService(
                    state.documents,
                    catalog,
                    mock_engine,
                    state.settings.validation_tolerance_minor_units,
                    ttl=state.settings.workflow_ttl_seconds,
                    capacity=16,
                    history=state.history,
                    simulated_history=True,
                )
                state.demo_workflows = demo_wf
            else:
                demo_wf.engine = mock_engine
            outcome = await demo_wf.start(
                Start(
                    workflow_id=uuid4(),
                    document_id=doc_id,
                    local_only=False,
                    policy=policy,
                )
            )
            return to_jsonable_python(
                {
                    "scenario": scenario,
                    "mode": "DETERMINISTIC_SIMULATION",
                    "provider_billing_performed": False,
                    "demonstration_latency_ms": round((perf_counter() - started) * 1000, 2),
                    "workflow": outcome,
                }
            )
        from neuroroute.invoices.process import ProcessRequest, process

        outcome = await process(
            parsed,
            ProcessRequest(document_id=doc_id, local_only=False, policy=policy),
            catalog,
            mock_engine,
            state.settings.validation_tolerance_minor_units,
        )
        state.history.record_routed(outcome, source="synthetic_demo", simulated=True)
        return to_jsonable_python(
            {
                "scenario": scenario,
                "mode": "DETERMINISTIC_SIMULATION",
                "provider_billing_performed": False,
                "demonstration_latency_ms": round((perf_counter() - started) * 1000, 2),
                "execution": outcome,
            }
        )
    finally:
        await mock_engine.close()


@router.get("/dashboard/workflows")
async def dashboard_workflows(request: Request):
    state = request.app.state
    items = []
    for svc_name in ("workflows", "demo_workflows"):
        svc = getattr(state, svc_name, None)
        if svc is None:
            continue
        for wf_id in list(svc.records):
            try:
                record = svc.status(UUID(wf_id))
                record["workflow_origin"] = "demo" if svc_name == "demo_workflows" else "local"
                items.append(record)
            except WorkflowError:
                continue
    items.sort(key=lambda x: x.get("start_time") or "", reverse=True)
    return to_jsonable_python({"workflows": items})


@router.post("/dashboard/workflows/{workflow_id}/resume")
async def dashboard_resume_workflow(request: Request, workflow_id: UUID, body: Decision):
    state = request.app.state
    for svc_name in ("workflows", "demo_workflows"):
        svc = getattr(state, svc_name, None)
        if svc is not None and str(workflow_id) in svc.records:
            return await svc.resume(workflow_id, body)
    raise HTTPException(status_code=404, detail="WORKFLOW_NOT_FOUND")


@router.post("/optimization/start")
async def optimization_start(request: Request, body: OptimizationStart | None = None):
    return request.app.state.optimization.start(body or OptimizationStart())


@router.get("/optimization")
async def optimization_list(request: Request):
    return request.app.state.optimization.list_runs()


@router.get("/optimization/{run_id}")
async def optimization_get(request: Request, run_id: UUID):
    return request.app.state.optimization.get(run_id)


@router.post("/optimization/{run_id}/resume")
async def optimization_resume(request: Request, run_id: UUID, body: OptimizationDecision):
    return request.app.state.optimization.resume(run_id, body)
