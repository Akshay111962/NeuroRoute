"""Read-only loader for aggregate offline benchmark and risk-coverage artifacts."""

import json
from pathlib import Path

BENCHMARKS_ROOT = Path(__file__).resolve().parents[3] / "artifacts/benchmarks"


def _read_json(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_benchmark_snapshots() -> dict:
    """Return aggregate-only offline simulation summaries when present on disk."""
    nr0204_dir = BENCHMARKS_ROOT / "nr0204"
    nr0212_dir = BENCHMARKS_ROOT / "nr0212"

    comparison = _read_json(nr0204_dir / "comparison.json")
    quality_metrics = _read_json(nr0204_dir / "quality_metrics.json")
    cost_metrics = _read_json(nr0204_dir / "cost_metrics.json")
    adaptive_metrics = _read_json(nr0204_dir / "adaptive_metrics.json")
    confidence_metrics = _read_json(nr0212_dir / "confidence_metrics.json")

    return {
        "available": bool(quality_metrics or cost_metrics or confidence_metrics),
        "simulation_disclaimer": (
            "OFFLINE SIMULATION SNAPSHOTS ONLY — Synthetic fixtures (invoice-v1-seed-8007) "
            "with scripted model responses and fixture tariffs. Not live production metrics."
        ),
        "nr0204_comparison": comparison,
        "nr0204_quality_metrics": quality_metrics,
        "nr0204_cost_metrics": cost_metrics,
        "nr0204_adaptive_metrics": adaptive_metrics,
        "nr0212_confidence_metrics": confidence_metrics,
        "nr0213_independent_status": {
            "status": "BLOCKED",
            "gates_passed": 0,
            "gates_total": 8,
            "summary": (
                "Independent DocILE/private dataset authorization, blinded annotations, "
                "installed generative models, and local runtime remain blocked (NR-021.3.2)."
            ),
        },
    }
