import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from neuroroute.benchmarking.dataset import digest, encode, load
from neuroroute.benchmarking.metrics import aggregate, compare, document


def csv_file(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def report(root, out):
    info = json.loads((out / "experiment_config.json").read_bytes())
    config = info["experiment"]
    manifest, samples = load(root, config["split"], config["max_documents"])
    if (
        digest(encode(manifest)) != info["manifest_sha256"]
        or digest((out / "dataset_manifest.json").read_bytes()) != info["manifest_sha256"]
    ):
        raise ValueError("Dataset changed since execution")
    truths = {t.document_id: t for _, t, _ in samples}
    results = json.loads((out / "raw_results.json").read_bytes())
    if "local" in info:
        from neuroroute.benchmarking.resources import local_report

        local_report(out, results, truths, info)
        results = [r for r in results if r["repetition"] == 0]
    prices = {(m["provider_id"], m["model_id"]): m["pricing"] for m in info["catalog"]["models"]}
    groups, fields, raw = defaultdict(dict), defaultdict(list), defaultdict(list)
    sources = {}
    for record in results:
        s, doc = record["strategy"], record["document_id"]
        key = (doc, record["repetition"])
        if key in groups[s] or record["source_hash"] != sources.setdefault(doc, record["source_hash"]):
            raise ValueError("Duplicate trial or mismatched preprocessing")
        for a in record["trace"]["attempts"]:
            price = prices[a["provider_id"], a["model_id"]]
            if price and (
                a["pricing_version"] != price["version"] or record["trace"]["currency"] != price["currency"]
            ):
                raise ValueError("Pricing snapshot mismatch")
            if not price or (
                price["method"] == "tokens"
                and (
                    a["input_tokens"] is None
                    or a["output_tokens"] is None
                    or (price["cached_per_million"] is not None and a["cached_tokens"] is None)
                )
            ):
                a["observed_cost"] = None
        row, scores = document(truths[doc], record)
        row["mode"] = config["mode"]
        groups[s][key] = row
        fields[s].append(scores)
        raw[s].append(record)
    expected = {(d, i) for d in truths for i in range(config["repetitions"])}
    if set(groups) != set(info["policies"]) or any(set(g) != expected for g in groups.values()):
        raise ValueError("Incomplete paired experiment")
    metrics = {s: aggregate(list(groups[s].values()), fields[s], raw[s]) for s in sorted(groups)}
    for s in metrics:
        fingerprints = defaultdict(set)
        for r in raw[s]:
            fingerprints[r["document_id"]].add(digest(encode(r["prediction"])))
        metrics[s]["quality"]["variable_documents"] = sum(len(v) > 1 for v in fingerprints.values())
    comparisons = compare(groups, metrics)
    for strategy, m in metrics.items():
        for output in [m["cost"], m["quality"], m["latency"], comparisons[strategy], *m["fields"]]:
            output["mode"] = config["mode"]
        comparisons[strategy]["repetitions"] = config["repetitions"]
    sources = {p.name: digest(p.read_bytes()) for p in Path(__file__).parent.glob("*.py")}
    (out / "scoring_snapshot.json").write_bytes(
        encode(dict(modules=sources, raw_sha256=digest((out / "raw_results.json").read_bytes())))
    )
    for k in ("cost", "quality", "latency"):
        (out / f"{k}_metrics.json").write_bytes(encode({s: m[k] for s, m in metrics.items()}))
    csv_file(out / "per_document_results.csv", [r for g in groups.values() for r in g.values()])
    csv_file(
        out / "field_metrics.csv", [dict(strategy=s, **f) for s, m in metrics.items() for f in m["fields"]]
    )
    (out / "comparison.json").write_bytes(encode(comparisons))
    ocr = Counter(status for r in raw["baseline"] if r["repetition"] == 0 for status in r["ocr_status"])
    (out / "final_report.md").write_text(markdown(info, manifest, metrics, comparisons, ocr), encoding="utf8")
    return metrics, comparisons


def fmt(x, places=2):
    return "unknown" if x is None else f"{x:.{places}f}"


def markdown(info, manifest, metrics, comparisons, ocr):
    cfg = info["experiment"]
    n = metrics["baseline"]["quality"]["documents"]
    mock = cfg["mode"] == "mock"
    cascade = metrics["cascade"]["quality"]
    lines = [
        "# NeuroRoute invoice benchmark",
        "",
        "**SIMULATION.** Scripted responses, token counts and tariffs. No live inference or savings evidence."
        if mock
        else "**Live execution.** Usage-based estimates exclude preprocessing and are not bills.",
        "",
        f"The cascade repaired {cascade['repairs']} of {cascade['escalations']} escalated tasks. "
        f"Document match changed by {100 * comparisons['cascade']['paired_difference']['correct']['mean']:+.2f} "
        "percentage points from the fixed baseline.",
        "",
        "## Design",
        "",
        f"Evaluate cost and correctness on {n} documents × {cfg['repetitions']} repetitions per strategy "
        f"from {manifest['version']} ({manifest['origin']}, {cfg['split']}). Baseline model {cfg['baseline']}. "
        + (
            "Fixed smaller versus fixed larger and small-first cascade. See resource_metrics.json for "
            "additional repeats, hardware measurements and cold versus resident calls. Monetary cost UNKNOWN."
            if "local" in info
            else "Cost ranks by estimated expense. Cascade permits a second attempt. Quality ranks by configured tier."
        ),
        "Independent annotations cover designated header fields and item rows where annotated. Document match requires "
        "all fields and rows, including known absences. Verification is scored separately. "
        "Every strategy receives the same OCR, prompts and validation settings.",
        f"Page OCR outcomes {dict(ocr)}. Configuration, model and tariff snapshots are in experiment_config.json.",
        "",
        "## Cost and quality",
        "",
        f"Costs use {cfg['currency']} {'fixture units' if mock else 'usage-based estimates'}. "
        "A lower match rate than baseline is flagged even if cost drops.",
        "",
        "|Strategy|Doc %|Field %|Row F1|Review %|Per task|Per correct|Savings %|Pareto efficient|Quality regression|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for s, m in metrics.items():
        q, c, d = m["quality"], m["cost"], comparisons[s]
        lines.append(
            f"|{s}|{fmt(q['document_match_pct'])}|{fmt(q['field_match_pct'])}|{fmt(q['f1'])}|"
            f"{fmt(q['review_rate'] * 100)}|{fmt(c['average'], 6)}|{fmt(c['per_correct'], 6)}|"
            f"{fmt(d['savings_pct'])}|{d['pareto_efficient']}|{d['quality_regression']}|"
        )
    lines.extend(
        [
            "",
            "## Timing and failure analysis",
            "",
            "Times are milliseconds. End-to-end adds shared preprocessing.",
            "",
            "|Strategy|Pipeline p50 / p95|End-to-end p50 / p95|Attempts per task|False verifications|Outcomes|",
            "|---|---:|---:|---:|---:|---|",
        ]
    )
    for s, m in metrics.items():
        q, lat = m["quality"], m["latency"]
        times = [f"{fmt(lat[k]['p50'])} / {fmt(lat[k]['p95'])}" for k in ("pipeline_ms", "end_to_end_ms")]
        lines.append(
            f"|{s}|{'|'.join(times)}|{fmt(q['attempts_per_document'])}|{q['false_acceptances']}|"
            f"{dict(q['statuses'])}|"
        )
    lines.extend(
        [
            "",
            "## Uncertainty and recommendation",
            "",
            "Paired bootstrap intervals resample documents after averaging repeats. Intervals below ten "
            "documents are withheld. Match-rate differences versus baseline in percentage points follow.",
            "",
        ]
    )
    for s, d in comparisons.items():
        interval = d["paired_difference"]["correct"]["ci95"]
        label = (
            f"[{interval[0] * 100:.2f}, {interval[1] * 100:.2f}]" if interval else "insufficient documents"
        )
        lines.append(f"- {s} match difference 95% interval {label}")
        costs = d["paired_difference"].get("observed_cost", {}).get("ci95")
        if costs and s != "baseline":
            meaning = (
                " Includes zero, so the direction of the cost difference is uncertain."
                if costs[0] <= 0 <= costs[1]
                else ""
            )
            lines.append(
                f"  Mean cost difference per task 95% interval [{costs[0]:.6f}, {costs[1]:.6f}].{meaning}"
            )
    lines.extend(
        [
            "",
            "Small or synthetic datasets cannot establish real-world quality. Model warm state is "
            "uncontrolled. Unknown cost or unequal accounting bases preclude savings comparisons. "
            "Pareto analysis uses average cost and document match only. Examine review workload, "
            "missed discrepancies and latency before choosing a strategy.",
            "Validate these results with authorized independent samples and live tariffs before making spending decisions.",
        ]
    )
    return "\n".join(lines) + "\n"
