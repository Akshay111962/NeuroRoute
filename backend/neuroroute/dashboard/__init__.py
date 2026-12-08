"""Lightweight local MVP dashboard package."""

from neuroroute.dashboard.benchmarks import load_benchmark_snapshots
from neuroroute.dashboard.ui import render_dashboard_html

__all__ = ["load_benchmark_snapshots", "render_dashboard_html"]
