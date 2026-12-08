import json
from uuid import uuid4

import httpx
import pytest

from neuroroute.core.config import Settings
from neuroroute.execution.history import ExecutionHistory
from neuroroute.main import create_app
from neuroroute.providers.base import Completion
from test_auth import SETTINGS as REMOTE_SETTINGS

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_default_and_remote_modes_exclude_dashboard_routes():
    local_default = create_app()
    async with local_default.router.lifespan_context(local_default):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(local_default), base_url="http://test"
        ) as client:
            assert (await client.get("/dashboard")).status_code == 404
            assert (await client.get("/api/v1/analytics/summary")).status_code == 404

    remote_app = create_app(Settings(**REMOTE_SETTINGS, dashboard_enabled=True))
    async with remote_app.router.lifespan_context(remote_app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(remote_app), base_url="http://test"
        ) as client:
            assert (await client.get("/dashboard")).status_code == 404
            assert (await client.get("/api/v1/dashboard/overview")).status_code == 404
            assert (await client.get("/api/v1/optimization")).status_code == 404


def test_execution_history_separates_cost_bases():
    history = ExecutionHistory()
    history.record_inference(
        Completion(
            request_id=uuid4(),
            provider_id="ollama",
            model_id="qwen3.5:2b",
            content='{"ok": true}',
            input_tokens=120,
            output_tokens=30,
            latency_ms=42,
            structured_output_used=False,
        )
    )
    summary = history.summarize()
    assert summary.total_executions == 1
    assert summary.unknown_cost_executions == 1
    assert summary.simulated_total_cost == 0
    assert summary.estimated_live_total_cost == 0
    assert summary.provider_billing_performed is False
    assert summary.models[0].model_key == "ollama:qwen3.5:2b"


async def test_dashboard_demo_review_and_agentic_optimization_end_to_end():
    app = create_app(Settings(workflows_enabled=True, dashboard_enabled=True))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            root_redir = await client.get("/", follow_redirects=False)
            assert root_redir.status_code == 307
            assert root_redir.headers["location"] == "/dashboard"

            page = await client.get("/dashboard")
            assert page.status_code == 200
            assert "NeuroRoute MVP Control Plane" in page.text

            # Empty history optimization pauses for human approval and never auto-mutates policy.
            opt_empty = await client.post("/api/v1/optimization/start", json={})
            assert opt_empty.status_code == 200
            empty_run = opt_empty.json()
            assert empty_run["status"] == "WAITING_FOR_APPROVAL"
            assert empty_run["findings"][0]["category"] == "INSUFFICIENT_HISTORY"
            rejected = await client.post(
                f"/api/v1/optimization/{empty_run['run_id']}/resume",
                json={"action": "REJECT", "reviewer_note": "Wait for demo telemetry"},
            )
            assert rejected.status_code == 200
            assert rejected.json()["status"] == "REJECTED"
            assert rejected.json()["applied_to_production"] is False

            # Run all three synthetic dashboard demo scenarios.
            low = (await client.post("/api/v1/dashboard/demo/low_cost_success")).json()
            esc = (await client.post("/api/v1/dashboard/demo/escalation_success")).json()
            rev = (await client.post("/api/v1/dashboard/demo/human_review")).json()

            assert low["mode"] == "DETERMINISTIC_SIMULATION"
            assert low["provider_billing_performed"] is False
            assert low["workflow"]["workflow_status"] == "COMPLETED"
            assert esc["workflow"]["workflow_status"] == "COMPLETED"
            assert esc["workflow"]["execution"]["trace"]["total_attempts"] == 2
            assert rev["workflow"]["workflow_status"] == "WAITING_FOR_REVIEW"

            # Approve paused human_review workflow from dashboard route without re-running inference.
            wf_id = rev["workflow"]["workflow_id"]
            resumed = await client.post(
                f"/api/v1/dashboard/workflows/{wf_id}/resume",
                json={"action": "ACCEPT_FOR_MANUAL_USE"},
            )
            assert resumed.status_code == 200
            assert resumed.json()["workflow_status"] == "HUMAN_ACCEPTED"
            assert resumed.json()["execution"]["trace"]["total_attempts"] == 2

            # Verify analytics & overview reflect real recorded telemetry.
            overview = (await client.get("/api/v1/dashboard/overview")).json()
            analytics = overview["analytics"]
            assert analytics["total_executions"] == 3
            assert analytics["escalation_count"] == 2
            assert analytics["repair_count"] == 1
            assert analytics["provider_billing_performed"] is False
            assert analytics["human_decision_counts"]["ACCEPT_FOR_MANUAL_USE"] == 1
            assert overview["benchmarks"]["nr0213_independent_status"]["status"] == "BLOCKED"
            assert overview["mcp"]["analytics_tool"] == "neuroroute_get_analytics"
            assert overview["mcp"]["analytics_mirror"]["total_executions"] == 3

            # Run Agentic Optimization on populated execution telemetry -> detects unproductive retry.
            opt_pop = await client.post(
                "/api/v1/optimization/start", json={"include_benchmark_reference": True}
            )
            assert opt_pop.status_code == 200
            run = opt_pop.json()
            assert run["status"] == "WAITING_FOR_APPROVAL"
            assert run["analyzed_executions"] == 3
            categories = {f["category"] for f in run["findings"]}
            assert "UNPRODUCTIVE_RETRIES" in categories
            assert run["simulation"]["simulation_mode"] == "COUNTERFACTUAL_SIMULATION"
            assert run["simulation"]["evaluated_executions"] == 3

            approved = await client.post(
                f"/api/v1/optimization/{run['run_id']}/resume",
                json={"action": "APPROVE_ADVISORY", "reviewer_note": "Keep advisory record"},
            )
            assert approved.status_code == 200
            assert approved.json()["status"] == "APPROVED_ADVISORY"
            assert approved.json()["applied_to_production"] is False

            # Conflict checks on already-resolved run.
            conflict = await client.post(
                f"/api/v1/optimization/{run['run_id']}/resume",
                json={"action": "REJECT"},
            )
            assert conflict.status_code == 409


async def test_opt_in_mcp_analytics_tool(tmp_path):
    mcp = pytest.importorskip("mcp")
    from neuroroute.mcp.access import Config
    from neuroroute.mcp.server import create_server

    app = create_app(Settings(workflows_enabled=True, dashboard_enabled=True))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test"
        ) as client:
            await client.post("/api/v1/dashboard/demo/low_cost_success")

        # Default server still exposes exactly 5 tools.
        default_server = create_server(Config(allowed_dirs=str(tmp_path)), httpx.ASGITransport(app))
        async with mcp.Client(default_server) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert len(names) == 5
            assert "neuroroute_get_analytics" not in names

        # Opt-in analytics server exposes neuroroute_get_analytics (read-only).
        analytics_server = create_server(
            Config(allowed_dirs=str(tmp_path), analytics_enabled=True),
            httpx.ASGITransport(app),
        )
        async with mcp.Client(analytics_server) as client:
            tools = (await client.list_tools()).tools
            assert len(tools) == 6
            tool = next(t for t in tools if t.name == "neuroroute_get_analytics")
            assert tool.annotations.read_only_hint is True
            reply = await client.call_tool("neuroroute_get_analytics", {})
            assert not reply.is_error
            data = reply.structured_content
            assert data["total_executions"] == 1
            assert data["provider_billing_performed"] is False
            assert json.dumps(data)
