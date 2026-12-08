import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from uuid import uuid4

def docile_preflight(argv):
    from neuroroute.benchmarking.docile import AUTHORIZED_ROOT, SPLITS, preflight

    parser = argparse.ArgumentParser(description="Inspect a local native DocILE split")
    parser.add_argument("--root", type=Path, default=AUTHORIZED_ROOT)
    parser.add_argument("--split", choices=SPLITS, default="val")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be positive")
    # Parser diagnostics may quote source bytes. Only aggregate results leave this CLI.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        result = preflight(args.root, args.split, args.limit)
    finally:
        logging.disable(previous)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] in {"VALID", "EMPTY_SPLIT", "MISSING_ANNOTATIONS"} else 1


def main():
    if sys.argv[1:2] == ["docile-preflight"]:
        return docile_preflight(sys.argv[2:])

    from neuroroute.benchmarking.dataset import encode, synthetic
    from neuroroute.benchmarking.report import report
    from neuroroute.benchmarking.runner import Experiment, experiment

    parser = argparse.ArgumentParser(description="Paired NeuroRoute benchmark",
                                     epilog="For native dataset inspection, use docile-preflight --help.")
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
    raise SystemExit(main())
