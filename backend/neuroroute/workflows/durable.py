"""Internal only. No remote workflow endpoints or approval grants."""

import asyncio
from decimal import Decimal
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from langgraph.types import Command
from psycopg.types.json import Jsonb

from neuroroute.database.checkpoints import saver
from neuroroute.database.pool import one, owned
from neuroroute.documents.schemas import ParsedDocument
from neuroroute.invoices.process import process
from neuroroute.security.policy import AccessDenied
from neuroroute.validation.schemas import ValidationReport
from neuroroute.workflows.graph import build, now
from neuroroute.workflows.schemas import Decision


class DurableWorkflows:
    def __init__(self, services, policy):
        _, self.db, _, self.checkpoints = services
        self.policy = policy

    async def start(self, principal, request, catalog, engine, tolerance):
        self.policy.require(principal, "workflow:start")
        if request.policy.max_attempts != 1:
            raise ValueError("Persistent execution requires a single attempt")
        async with owned(self.db, principal) as db:
            doc = await one(
                db,
                "select * from nr.documents where id=%s and status='READY'",
                (request.document_id,),
            )
            if doc is None:
                raise AccessDenied
            document = ParsedDocument.model_validate(doc["parsed"])
            key = uuid4()
            owner = doc["tenant_id"], doc["owner_id"]
            row = await one(
                db,
                """insert into nr.workflows(id,tenant_id,owner_id,document_id,version,status,stage)
                values(%s,%s,%s,%s,%s,'UNCERTAIN','dispatch') on conflict do nothing returning id""",
                (key, *owner, doc["id"], doc["version"]),
            )
            if not row:
                return await one(
                    db, "select id,status from nr.workflows where version=%s", (doc["version"],)
                )
            await db.execute(
                """insert into nr.workflow_attempts(tenant_id,owner_id,workflow_id,state)
                values(%s,%s,%s,'dispatch_started')""",
                (*owner, key),
            )
        # The pessimistic marker survives cancellation, process death and an ambiguous commit.
        began = monotonic()
        try:
            result = jsonable_encoder(
                await process(document, request, catalog, engine, tolerance),
                custom_encoder={Decimal: str},
            )
        except Exception:
            return {"id": key, "status": "UNCERTAIN"}
        trace = result["trace"]
        attempts = trace.get("attempts", [])
        last = attempts[-1] if attempts else {}
        uncertain = any(a.get("billing_uncertain") for a in attempts)
        async with owned(self.db, principal) as db:
            row = await one(
                db,
                """update nr.workflows set execution=%s,status=%s,
                stage='evaluate',updated_at=now() where id=%s and execution is null returning id""",
                (Jsonb(result), "UNCERTAIN" if uncertain else "RUNNING", key),
            )
            if not row:
                raise AccessDenied
            await db.execute(
                """update nr.workflow_attempts set state=%s,completed_at=now(),
                provider=%s,model=%s,usage=%s,cost=%s,latency_ms=%s where workflow_id=%s""",
                (
                    "uncertain" if uncertain else "completed",
                    last.get("provider_id"),
                    last.get("model_id"),
                    Jsonb(attempts),
                    trace.get("total_observed_cost"),
                    int((monotonic() - began) * 1000),
                    key,
                ),
            )
        return await self.restore(principal, key)

    async def restore(self, principal, key, decision: Decision | None = None):
        self.policy.require(principal, "workflow:resume" if decision else "workflow:start")
        if decision:
            decision = Decision.model_validate(decision.model_dump())
            async with owned(self.db, principal) as db:
                row = await one(
                    db,
                    """update nr.workflows set decision=%s,updated_at=now()
                    where id=%s and status='WAITING_FOR_REVIEW' and decision is null
                    and (%s='REJECT' or execution->>'result' is not null) returning id""",
                    (Jsonb(decision.model_dump()), key, decision.action),
                )
                if not row:
                    raise AccessDenied
        # Serialize graph writers only. This graph cannot call a provider.
        async with asyncio.timeout(30), owned(self.db, principal) as db:
            flow = await one(db, "select * from nr.workflows where id=%s for update", (key,))
            if not flow:
                raise AccessDenied
            if flow["status"] not in ("RUNNING", "WAITING_FOR_REVIEW"):
                return {"id": flow["id"], "status": flow["status"]}
            async with self.checkpoints.connection() as conn:
                state = await self._restore_graph(conn, flow)
            return await one(
                db,
                """update nr.workflows set status=%s,stage=%s,updated_at=now()
                where id=%s returning id,status""",
                (state["workflow_status"], state["current_stage"], key),
            )

    async def _restore_graph(self, conn, flow):
        key = str(flow["id"])
        execution = flow["execution"]
        if execution["result"]:
            result = execution["result"]
            result["validation"] = ValidationReport.model_validate(result["validation"])
        service = SimpleNamespace(
            saver=saver(conn), records={key: SimpleNamespace(execution=execution)}
        )
        graph = build(service, persisted=True)
        cfg = {"configurable": {"thread_id": key}}
        snapshot = await graph.aget_state(cfg)
        if not snapshot.values:
            await graph.ainvoke(
                dict(
                    workflow_id=key,
                    document_id=str(flow["document_id"]),
                    workload_type="invoice",
                    workflow_status="RUNNING",
                    routing_policy_reference=key,
                    review_required=False,
                    error_code=None,
                    start_time=now(),
                ),
                cfg,
                durability="sync",
            )
        elif snapshot.next and not snapshot.interrupts:
            await graph.ainvoke(None, cfg, durability="sync")
        snapshot = await graph.aget_state(cfg)
        if snapshot.interrupts and flow["decision"]:
            await graph.ainvoke(Command(resume=flow["decision"]), cfg, durability="sync")
            snapshot = await graph.aget_state(cfg)
        return snapshot.values
