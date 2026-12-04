"""NR-009 entry point. Never constructs a cloud adapter."""

import argparse
import asyncio
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

import anyio
import httpx
from pydantic import Field

from neuroroute.benchmarking.annotations import check_private
from neuroroute.benchmarking.dataset import SEED, digest, encode, load
from neuroroute.benchmarking.report import report
from neuroroute.benchmarking.resources import Meter
from neuroroute.benchmarking.runner import Experiment, experiment
from neuroroute.benchmarking.scoring import score
from neuroroute.core.config import Settings
from neuroroute.core.contracts import Contract, CurrencyCode
from neuroroute.invoices.schemas import InvoiceProposals
from neuroroute.invoices.service import INSTRUCTIONS, SCHEMA
from neuroroute.providers.base import Inference, ProviderError
from neuroroute.providers.ollama import LocalOllama
from neuroroute.providers.registry import ExecutionService
from neuroroute.routing.contracts import Catalog, Model, Money, RoutingPolicy


class LocalConfig(Contract):
    models: list[str] = Field(min_length=2, max_length=2)
    cohort: Literal["private", "FATURA-8261508"] = "private"
    max_documents: int = Field(50, ge=1, le=500)
    max_calls: int = Field(282, ge=2, le=10000)
    max_seconds: int = Field(7200, ge=1, le=86400)
    max_bytes: int = Field(10485760, ge=1, le=52428800)
    repeat_subset: int = Field(10, ge=0, le=10)
    repetitions: int = Field(3, ge=1, le=3)
    gpu_tariff_per_kwh: Money | None = None
    currency: CurrencyCode = "USD"


async def fetch(client, path, **kwargs):
    response = await client.request("POST" if kwargs else "GET", "/api/" + path, **kwargs)
    response.raise_for_status()
    return response.json()


async def discover(client, tags, hardware):
    found = {"version": (await fetch(client, "version"))["version"], "models": {}, "issues": []}
    installed = {m["name"]: m for m in (await fetch(client, "tags"))["models"]}
    found["installed"] = sorted(installed)
    for tag in tags:
        entry = installed.get(tag)
        if not entry:
            found["issues"].append("MISSING_MODEL:" + tag)
            continue
        meta = await fetch(client, "show", json={"model": tag})
        info = meta.get("model_info", {})
        context = info.get(str(info.get("general.architecture")) + ".context_length", 0)
        if (
            entry.get("remote_host")
            or entry.get("remote_model")
            or meta.get("remote_model")
            or meta.get("remote_host")
            or not entry.get("digest")
            or context < 16384
            or tag.lower().endswith((":cloud", "-cloud"))
            or entry.get("size", 0) <= 0
        ):
            found["issues"].append("INCOMPATIBLE:" + tag)
            continue
        if entry["size"] > hardware["free_ram_bytes"] + (hardware["free_vram_bytes"] or 0):
            found["issues"].append("INSUFFICIENT_MEMORY:" + tag)
        found["models"][tag] = dict(
            digest=entry["digest"],
            size=entry["size"],
            context=context,
            quantization=meta.get("details", {}).get("quantization_level"),
        )
    models = list(found["models"].values())
    if (
        len(models) != 2
        or models[0]["digest"] == models[1]["digest"]
        or models[0]["size"] >= models[1]["size"]
    ):
        found["issues"].append("TWO_DISTINCT_MODELS_SMALLER_FIRST_REQUIRED")
    return found


class Measured(LocalOllama):
    evaluation_seed = SEED

    def __init__(self, settings, client, meter, models):
        super().__init__(settings)
        self.discovery, self.meter, self.models = client, meter, models
        self.readings = {}

    async def execute(self, request):
        tag = request.model_id
        if request.provider_id != "ollama" or tag not in self.models:
            raise ProviderError("NOT_ALLOWLISTED")
        expected = self.models[tag]["digest"]
        installed = (await fetch(self.discovery, "tags"))["models"]
        if not any(x["name"] == tag and x["digest"] == expected for x in installed):
            raise ProviderError("DIGEST_CHANGED")
        state = "unknown"
        try:
            loaded = (await fetch(self.discovery, "ps"))["models"]
            state = "resident" if any(x["digest"] == expected for x in loaded) else "cold"
        except (httpx.HTTPError, KeyError):
            pass
        reading = self.readings[str(request.request_id)] = {"residency": state}
        return await self.meter.record(reading, lambda: LocalOllama.execute(self, request))


def dataset(config, root, settings):
    manifest, samples = load(root, "test", config.max_documents)
    if manifest["origin"] != config.cohort:
        raise ValueError("Incorrect cohort")
    strata = defaultdict(list)
    conflicts = 0
    for path, t, item in samples:
        if path.stat().st_size > min(settings.pdf_max_bytes, config.max_bytes):
            raise ValueError("Size limit")
        if config.cohort == "private":
            conflicts += check_private(path, t, item)
        elif "line_items" not in t.unannotated or t.line_items or score(t, None)["grade"] == "unscorable":
            raise ValueError("Incomplete public annotations")
        strata[(t.currency, bool(t.line_items), item.get("template"))].append(t.document_id)
    ids = []
    while len(ids) < min(len(samples), config.repeat_subset):
        for group in strata.values():
            if group and len(ids) < config.repeat_subset:
                ids.append(group.pop())
    calls = 2 + 4 * (len(samples) + len(ids) * (config.repetitions - 1))
    if calls > config.max_calls:
        raise ValueError("Call limit")
    return dict(
        count=len(samples),
        disagreements=conflicts,
        manifest_hash=digest(encode(manifest)),
        repeats=dict.fromkeys(ids, config.repetitions),
        calls=calls,
    )


async def smoke(engine, tag):
    request = Inference(
        provider_id="ollama",
        model_id=tag,
        response_schema=SCHEMA,
        messages=[
            dict(role="system", content=INSTRUCTIONS),
            dict(role="user", content='[{"line_id":1,"page":1,"text":"Invoice No: INV-7"}]'),
        ],
    )
    reply = await engine.execute(request)
    proposals = InvoiceProposals.model_validate_json(reply.content)
    if (
        len(proposals.fields) != 1
        or proposals.line_items
        or proposals.fields[0].model_dump() != dict(field="invoice_number", line_id=1, value="INV-7")
    ):
        raise ValueError("Smoke mismatch")
    return engine.adapters["ollama"].readings.pop(str(request.request_id))


async def evaluate(action, config, root, out):
    if action not in ("dry-run", "preflight", "live"):
        raise ValueError("Explicit action required")
    out.mkdir(parents=True, exist_ok=False)
    settings = Settings()
    meter = Meter()
    hardware = meter.hardware()
    (out / "hardware_report.json").write_bytes(encode(hardware))
    status = dict(
        date=datetime.now(timezone.utc),
        config=config,
        issues=[],
        warmups={},
        action=action,
        seed=SEED,
        temperature=0,
        keep_alive="2m",
        think=False,
        gpu_tariff_per_kwh=config.gpu_tariff_per_kwh,
    )
    try:
        status.update(dataset(config, root, settings))
    except (OSError, ValueError, KeyError):
        status["issues"].append("DATASET_MISSING_INVALID_UNAUTHORIZED_OR_OVER_LIMIT")
    try:
        with anyio.fail_after(config.max_seconds):
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{settings.ollama_port}",
                trust_env=False,
                follow_redirects=False,
                timeout=5,
            ) as client:
                try:
                    registry = await discover(client, config.models, hardware)
                except (httpx.HTTPError, KeyError, ValueError):
                    registry = dict(version=None, models={}, issues=["OLLAMA_UNAVAILABLE_OR_INVALID"])
                (out / "model_registry_snapshot.json").write_bytes(encode(registry))
                status["issues"].extend(registry["issues"])
                if action == "dry-run" or registry["issues"] or (action == "live" and status["issues"]):
                    return status
                adapter = Measured(settings, client, meter, registry["models"])
                engine = ExecutionService(settings, {"ollama": adapter})
                try:
                    for tag in config.models:
                        try:
                            status["warmups"][tag] = await smoke(engine, tag)
                        except Exception:
                            status["issues"].append("SMOKE_FAILED:" + tag)
                    if action != "live" or status["issues"]:
                        return status
                    await trials(root, out, config, status, registry, hardware, engine, adapter)
                finally:
                    await engine.close()
    except BaseException:
        status["issues"].append("INTERRUPTED_OR_FAILED")
        raise
    finally:
        meter.close()
        (out / "preflight.json").write_bytes(encode(status))
    return status


async def trials(root, out, config, status, registry, hardware, engine, adapter):
    catalog = Catalog(
        models=[
            Model(
                provider_id="ollama",
                model_id=tag,
                location="local",
                structured=True,
                tier=1,
                source=registry["models"][tag]["digest"],
                context_window=16384,
                maximum_output_tokens=4096,
                workloads=["invoice"],
            )
            for tag in config.models
        ]
    )
    small, big = [m.key for m in catalog.models]
    common = dict(
        allow_unknown_cost=True,
        allowed_models=[small, big],
        allowed_providers=["ollama"],
        currency=config.currency,
        max_seconds=300,
    )
    policies = {
        s: RoutingPolicy(mode="FIXED_MODEL", fixed_model=k, **common)
        for s, k in [("baseline", small), ("larger", big)]
    }
    policies["cascade"] = RoutingPolicy(initial_model=small, allow_escalation=True, max_attempts=2, **common)
    local = SimpleNamespace(
        catalog=catalog,
        engine=engine,
        adapter=adapter,
        policies=policies,
        metadata=dict(**status, registry=registry, hardware=hardware),
        calls=status["calls"],
        manifest_hash=status["manifest_hash"],
    )
    cfg = Experiment(
        mode="live",
        split="test",
        baseline=small,
        max_documents=config.max_documents,
        currency=config.currency,
        max_calls=config.max_calls,
        timeout_seconds=config.max_seconds,
    )
    run = out / "run"
    await experiment(root, run, cfg, dry=False, local=local)
    report(root, run)
    for name, alias in [
        ("raw_results.json", "raw_predictions.json"),
        ("field_metrics.csv", "field_accuracy.csv"),
    ]:
        shutil.copyfile(run / name, run / alias)
    with (run / "final_report.md").open("a", encoding="utf8") as f:
        f.write(
            f"\nExploratory {config.cohort} cohort. Fixed baseline {small}, larger {big}. "
            f"Private samples require owner permission, two blinded annotations and adjudication. "
            f"Recorded disagreements {status['disagreements']}. FATURA uses published labels. "
            "See preflight and registry snapshots for hardware, model and warm-up measurements. "
            "Energy covers GPU 0 only when available. Whole-machine cost is UNKNOWN.\n"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["dry-run", "preflight", "live"])
    parser.add_argument("--config", type=Path, default=Path("configs/local.json"))
    parser.add_argument("--data", type=Path, default=Path("private-invoices/frozen"))
    args = parser.parse_args()
    out = Path("artifacts/nr009") / str(uuid4())
    try:
        status = asyncio.run(
            evaluate(args.action, LocalConfig.model_validate_json(args.config.read_bytes()), args.data, out)
        )
    except Exception:
        raise SystemExit("Local evaluation failed. Check local setup and preflight.") from None
    print(out)
    if status["issues"]:
        raise SystemExit("BLOCKED. See preflight.json.")


if __name__ == "__main__":
    main()
