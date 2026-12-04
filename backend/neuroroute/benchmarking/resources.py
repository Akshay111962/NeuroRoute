import asyncio
import platform
import shutil
from collections import defaultdict
from contextlib import suppress
from decimal import Decimal
from pathlib import Path

from neuroroute.benchmarking.dataset import digest, encode
from neuroroute.benchmarking.metrics import ratio, summary
from neuroroute.benchmarking.scoring import score


class Meter:
    def __init__(self):
        import psutil

        self.host = psutil
        self.nv = None
        try:
            import pynvml as nv
        except ImportError:
            return
        try:
            nv.nvmlInit()
            self.gpu = nv.nvmlDeviceGetHandleByIndex(0)
            self.nv = nv
        except nv.NVMLError:
            pass

    def close(self):
        if self.nv:
            self.nv.nvmlShutdown()

    def query(self, name, attr=None):
        if self.nv:
            with suppress(self.nv.NVMLError):
                result = getattr(self.nv, "nvmlDeviceGet" + name)(self.gpu)
                return getattr(result, attr) if attr else result

    def hardware(self):
        ram = self.host.virtual_memory()
        cpu = platform.processor()
        if platform.system() == "Windows":
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            ) as key:
                cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        return dict(
            os=platform.platform(),
            cpu=cpu,
            ram_bytes=ram.total,
            free_ram_bytes=ram.available,
            free_home_disk_bytes=shutil.disk_usage(Path.home()).free,
            free_work_disk_bytes=shutil.disk_usage(".").free,
            gpu=self.query("Name"),
            vram_bytes=self.query("MemoryInfo", "total"),
            free_vram_bytes=self.query("MemoryInfo", "free"),
            driver=self.nv.nvmlSystemGetDriverVersion() if self.nv else None,
            energy_counter_mj=self.query("TotalEnergyConsumption"),
            idle_sample=self.sample(),
        )

    def sample(self):
        return dict(
            host_ram_bytes=self.host.virtual_memory().used,
            cpu_pct=self.host.cpu_percent(),
            gpu_pct=self.query("UtilizationRates", "gpu"),
            memory_pct=self.query("UtilizationRates", "memory"),
            gpu_memory_bytes=self.query("MemoryInfo", "used"),
            power_mw=self.query("PowerUsage"),
        )

    async def record(self, readings, call):
        before = self.query("TotalEnergyConsumption")
        samples = [self.sample()]

        async def poll():
            while True:
                await asyncio.sleep(0.25)
                samples.append(self.sample())

        worker = asyncio.create_task(poll())
        try:
            reply = await call()
            durations = reply.metadata["durations_ns"]
            duration = durations["generation"]
            readings.update(
                durations_ns=durations,
                input_tokens=reply.input_tokens,
                output_tokens=reply.output_tokens,
                generation_tps=reply.output_tokens * 1e9 / duration
                if duration and duration > 0 and reply.output_tokens is not None
                else None,
            )
            return reply
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
            samples.append(self.sample())
            after = self.query("TotalEnergyConsumption")
            readings["gpu_energy_mj"] = (
                after - before if before is not None and after is not None and after >= before else None
            )
            readings["sampled_peaks"] = {
                k: max((s[k] for s in samples[1:] if s[k] is not None), default=None) for k in samples[0]
            }


def local_report(out, results, truths, info):
    local = info["local"]
    expected = {
        (s, d, r) for s in info["policies"] for d in truths for r in range(local["repeats"].get(d, 1))
    }
    sources = {}
    grouped = defaultdict(list)
    for r in results:
        s, d, i = r["strategy"], r["document_id"], r["repetition"]
        if (s, d, i) not in expected or sources.setdefault(d, r["source_hash"]) != r["source_hash"]:
            raise ValueError("Invalid paired trial")
        expected.remove((s, d, i))
        grouped[s].append(r)
    if expected:
        raise ValueError("Missing local trials")
    metrics = {}
    for strategy, records in grouped.items():
        primary = [r for r in records if r["repetition"] == 0]
        correct = [
            r for r in primary if score(truths[r["document_id"]], r["prediction"])["grade"] == "correct"
        ]
        attempts = [a for r in primary for a in r["trace"]["attempts"]]

        def total(values):
            return sum(values) if values and None not in values else None

        energy = total([a["resources"].get("gpu_energy_mj") for a in attempts])
        latency = total([a["provider_latency_ms"] for a in attempts])
        tariff = local.get("gpu_tariff_per_kwh")
        gpu_cost = (
            Decimal(energy) * Decimal(tariff) / 3600000000
            if energy is not None and tariff is not None
            else None
        )
        variants = defaultdict(set)
        for r in records:
            variants[r["document_id"]].add(digest(encode(r["prediction"])))
        metrics[strategy] = dict(
            correct=len(correct),
            documents=len(primary),
            trials=len(records),
            extra_trials=len(records) - len(primary),
            variable_documents=sum(len(v) > 1 for v in variants.values()),
            false_rejection_rate=ratio(
                sum(r["trace"]["validation_status"] == "REJECTED" for r in correct), len(correct)
            ),
            inference_ms_per_correct=ratio(latency, len(correct)) if latency is not None else None,
            gpu_mj_per_correct=ratio(energy, len(correct)) if energy is not None else None,
            energy_scope="NVIDIA device 0 across adapter calls, all processes",
            gpu_energy_mj=energy,
            gpu_electricity_cost=gpu_cost,
            currency=info["experiment"]["currency"],
            cpu_energy=None,
            total_infrastructure_cost=None,
            escalation_ms=summary(a["latency_ms"] for r in primary for a in r["trace"]["attempts"][1:]),
            provider_ms={
                state: summary(
                    a["provider_latency_ms"]
                    for a in attempts
                    if a["resources"].get("residency", "unknown") == state
                )
                for state in ("cold", "resident", "unknown")
            },
        )
    (out / "resource_metrics.json").write_bytes(encode(metrics))
