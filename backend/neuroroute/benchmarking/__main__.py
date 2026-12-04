import argparse
import asyncio
from pathlib import Path
from uuid import uuid4

from neuroroute.benchmarking.dataset import encode, synthetic
from neuroroute.benchmarking.report import report
from neuroroute.benchmarking.runner import Experiment, experiment


def main():
    parser = argparse.ArgumentParser(description="Paired NeuroRoute benchmark")
    parser.add_argument("action", choices=["generate", "dry-run", "mock", "live", "score"])
    parser.add_argument("--data", type=Path, default=Path("data/benchmark/pilot"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--allow-cloud", action="store_true")
    args = parser.parse_args()
    if args.action == "generate":
        synthetic(args.data)
        return
    if args.action == "score":
        if not args.out:
            parser.error("Specify the existing run directory with --out")
        report(args.data, args.out)
        return
    config = Experiment.model_validate_json(args.config.read_bytes()) if args.config else Experiment()
    dry = args.action == "dry-run"
    if not dry and args.action != config.mode:
        parser.error("Action and experiment mode must agree")
    out = args.out or Path("artifacts/benchmarks") / f"run_{uuid4()}"
    result = asyncio.run(experiment(args.data, out, config, dry=dry, cloud=args.allow_cloud))
    if dry:
        print(encode(result).decode())
    else:
        report(args.data, out)
        print(out / "final_report.md")


if __name__ == "__main__":
    main()
