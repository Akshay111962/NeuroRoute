import json
import platform
import random
import tempfile
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Literal

import anyio
from pydantic import Field

from neuroroute.benchmarking.dataset import (
    SEED,
    digest,
    encode,
    generate,
    load,
    pdf_bytes,
)
from neuroroute.benchmarking.mock import Mock, mock_catalog
from neuroroute.core.config import Settings
from neuroroute.core.contracts import Contract, CurrencyCode
from neuroroute.documents.errors import DocumentRejected
from neuroroute.documents.service import parse_upload
from neuroroute.invoices.process import ProcessRequest, process
from neuroroute.invoices.service import INSTRUCTIONS, SCHEMA
from neuroroute.main import create_app
from neuroroute.providers.registry import ExecutionService
from neuroroute.routing.contracts import Money, RoutingPolicy
from neuroroute.routing.policy import cost


class Experiment(Contract):
    mode: Literal["mock", "live"] = "mock"
    split: Literal["dev", "test"] = "dev"
    baseline: str = "groq:fixture-large"
    additional_fixed: list[str] = []
    include_adaptive: bool = False
    max_documents: int = Field(36, ge=1, le=500)
    repetitions: int = Field(1, ge=1, le=10)
    max_calls: int = Field(360, ge=0, le=10000)
    timeout_seconds: int = Field(600, gt=0, le=86400)
    max_tokens: int = Field(4096, gt=0, le=8192)
    spending_cap: Money | None = None
    currency: CurrencyCode = "USD"
    hardware_notes: str | None = None


def plan(config, catalog, engine, manifest, samples, cloud):
    simulated = config.mode == "mock"
    if config.include_adaptive and (not simulated or manifest["origin"] != "synthetic"):
        raise ValueError("Adaptive comparison requires synthetic mock execution")
    if cloud and (simulated or manifest["origin"] != "synthetic"):
        raise ValueError("Live cloud execution requires original synthetic samples")
    if cloud and (config.spending_cap is None or not engine.adapters["groq"].enabled):
        raise ValueError("Cloud execution requires credentials and a run spending cap")
    authorized = simulated or cloud
    models = {
        m.key: m
        for m in catalog.models
        if m.enabled and m.available is not False and (authorized or m.location == "local")
    }
    fixed = [config.baseline, *config.additional_fixed]
    if len(set(fixed)) != len(fixed) or not set(fixed) <= models.keys():
        raise ValueError("Select distinct enabled and authorized fixed models")
    strategies = {
        "baseline": ("FIXED_MODEL", config.baseline),
        "cost": ("COST_FIRST", None),
        "cascade": ("COST_FIRST", None),
        "quality": ("QUALITY_FIRST", None),
    }
    strategies.update({f"fixed_{i}": ("FIXED_MODEL", key) for i, key in enumerate(fixed[1:])})
    if config.include_adaptive:
        strategies["adaptive"] = ("COST_FIRST", None)
    cap = config.spending_cap
    if simulated and cap is None:
        cap = Decimal(1000)
    policies = {
        key: RoutingPolicy(
            mode=mode,
            fixed_model=model,
            currency=config.currency,
            allow_cloud=authorized,
            privacy="cloud_permitted" if authorized else "local_only",
            allow_unknown_cost=cap is None,
            max_cost=cap,
            allow_escalation=key in ("cascade", "adaptive"),
            max_attempts=2 if key in ("cascade", "adaptive") else 1,
        )
        for key, (mode, model) in strategies.items()
    }
    calls = len(samples) * config.repetitions * sum(p.max_attempts for p in policies.values())
    if calls > config.max_calls:
        raise ValueError("Worst-case provider calls exceed run limit")
    reservation = None
    if cap is not None:
        bounds = []
        for m in models.values():
            p = m.pricing
            bound = cost(m, m.context_window, config.max_tokens, upper=True)
            if not p or p.currency != config.currency or not p.bounded_tariff or bound is None:
                raise ValueError("Run cap requires a current bounded tariff for every candidate")
            bounds.append(bound)
        reservation = max(bounds) * calls
        if reservation > cap:
            raise ValueError("Worst-case spending exceeds run cap")
    return policies, calls, reservation


def preprocess(path, item, settings, cloud):
    data = path.read_bytes()
    if digest(data) != item["pdf_sha256"] or len(data) > settings.pdf_max_bytes:
        raise ValueError("Invalid benchmark input")
    if cloud:
        i = int(item["document_id"].removeprefix("syn-"))
        if i not in range(36) or pdf_bytes(generate(i)[1], i in (7, 24, 35)) != data:
            raise ValueError("Cloud is restricted to original synthetic PDFs")
    start = perf_counter()
    try:
        with tempfile.TemporaryFile() as file:
            file.write(data)
            doc = parse_upload(file, settings)
    except DocumentRejected:
        doc = None
    elapsed = (perf_counter() - start) * 1000
    pages = doc.pages if doc else []
    times = [p.processing_time_ms for p in pages if p.ocr_status != "not_needed"]
    return doc, dict(
        preprocess_ms=elapsed,
        ocr_ms=sum(times) if times and None not in times else None,
        ocr_status=[p.ocr_status for p in pages],
        source_hash=digest(encode([(p.text, p.text_blocks, p.status) for p in pages])),
    )


def snapshot(config, catalog, policies, calls, reservation, settings, manifest, cloud):
    package = Path(__file__).resolve().parents[1]
    code = {p.relative_to(package).as_posix(): digest(p.read_bytes()) for p in package.rglob("*.py")}
    return dict(
        experiment=config,
        catalog=catalog,
        policies=policies,
        maximum_calls=calls,
        maximum_reservation=reservation,
        cloud_authorized=cloud,
        seed=SEED,
        manifest_sha256=digest(encode(manifest)),
        code_sha256=digest(encode(code)),
        prompt_sha256=digest(INSTRUCTIONS.encode()),
        schema_sha256=digest(encode(SCHEMA)),
        platform=platform.platform(),
        cpu=platform.processor(),
        python=platform.python_version(),
        versions={p: version(p) for p in ("pydantic", "pypdf", "ollama", "groq", "Babel", "jsonschema")},
        settings={
            k: getattr(settings, k)
            for k in Settings.model_fields
            if k.startswith(("pdf_", "ocr_", "validation_")) and k != "ocr_model_root"
        },
    )


async def experiment(root, out, config, *, dry=True, cloud=False, local=None):
    if config.include_adaptive and (config.mode != "mock" or cloud or local is not None):
        raise ValueError("Adaptive comparison requires synthetic mock execution")
    manifest, samples = load(root, config.split, config.max_documents)
    if manifest["origin"] == "private" and local is None:
        raise ValueError("Private cohorts require local preflight")
    settings = Settings()
    if local is not None:
        if cloud or config.mode != "live" or digest(encode(manifest)) != local.manifest_hash:
            raise ValueError("Local preflight mismatch")
        catalog, engine = local.catalog, local.engine
    elif config.mode == "mock":
        catalog, engine = mock_catalog(), ExecutionService(settings, {"groq": Mock()})
    else:
        state = create_app(settings).state
        catalog, engine = state.catalog, state.engine
    if local:
        policies, calls, bound = local.policies, local.calls, None
    else:
        policies, calls, bound = plan(config, catalog, engine, manifest, samples, cloud)
    info = snapshot(config, catalog, policies, calls, bound, settings, manifest, cloud)
    if local:
        info["local"] = local.metadata
    if dry:
        return info
    out.mkdir(parents=True, exist_ok=False)
    (out / "dataset_manifest.json").write_bytes(encode(manifest))
    (out / "experiment_config.json").write_bytes(encode(info))
    results = []
    seen_models = set()
    rng = random.Random(SEED)
    try:
        with anyio.fail_after(config.timeout_seconds), (out / "journal.jsonl").open("wb") as journal:
            for index, (path, truth, item) in enumerate(samples):
                if local and manifest["origin"] == "private":
                    from neuroroute.benchmarking.annotations import check_private

                    check_private(path, truth, item)
                doc, timing = await anyio.to_thread.run_sync(
                    preprocess, path, item, settings, cloud, abandon_on_cancel=True
                )
                repeats = local.metadata["repeats"].get(truth.document_id, 1) if local else config.repetitions
                for repeat in range(repeats):
                    order = list(policies)
                    if local:
                        offset = (index + repeat) % len(order)
                        order = order[offset:] + order[:offset]
                    else:
                        rng.shuffle(order)
                    for strategy in order:
                        await anyio.lowlevel.checkpoint()
                        ident = dict(document_id=truth.document_id, strategy=strategy, repetition=repeat)
                        journal.write(json.dumps(dict(started=ident)).encode() + b"\n")
                        journal.flush()
                        start = perf_counter()
                        predictions = {}
                        if doc:
                            body = ProcessRequest(
                                document_id=doc.document_id,
                                policy=policies[strategy],
                                local_only=not policies[strategy].allow_cloud,
                                max_tokens=config.max_tokens,
                            )
                            outcome = await process(
                                doc,
                                body,
                                catalog,
                                engine,
                                settings.validation_tolerance_minor_units,
                                on_prediction=predictions.__setitem__,
                                adaptive=config.include_adaptive and strategy == "adaptive",
                            )
                            trace, result = outcome["trace"], outcome["result"]
                        else:
                            trace = dict(
                                attempts=[],
                                decisions=[],
                                final_status="PARSE_FAILED",
                                validation_status=None,
                                requires_human_review=True,
                                currency=config.currency,
                            )
                            result = None
                        elapsed = (perf_counter() - start) * 1000
                        for a in trace["attempts"]:
                            if local:
                                a["resources"] = local.adapter.readings.pop(str(a["attempt_id"]), {})
                            key = (a["provider_id"], a["model_id"])
                            a["first_use"] = key not in seen_models
                            seen_models.add(key)
                        record = dict(
                            **ident,
                            **timing,
                            pipeline_ms=elapsed,
                            trace=trace,
                            attempt_predictions=predictions,
                            prediction=result["invoice"].fields if result else None,
                        )
                        record = json.loads(encode(record))
                        journal.write(json.dumps(record).encode() + b"\n")
                        journal.flush()
                        results.append(record)
                        if cloud and (
                            trace["final_status"] == "BUDGET_EXHAUSTED"
                            or any(a["billing_uncertain"] for a in trace["attempts"])
                        ):
                            raise ValueError("Cloud run halted due to uncertain accounting")
    finally:
        await engine.close()
    (out / "raw_results.json").write_bytes(encode(results))
    return results
