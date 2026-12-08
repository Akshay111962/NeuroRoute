"""Write aggregate NR-021.2 reports; run with python -m neuroroute.benchmarking.confidence_report."""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from neuroroute.benchmarking.confidence_evaluation import BENCHMARKS, evaluate
from neuroroute.benchmarking.dataset import encode
from neuroroute.benchmarking.report import csv_file


def fmt(value, scale=1, places=2):
    return "—" if value is None else f"{value * scale:.{places}f}"


def chart(metrics, path):
    image = Image.new("RGB", (960, 525), "white")
    draw = ImageDraw.Draw(image)
    ink, muted, blue, orange = "#152c3c", "#425760", "#006aa6", "#a94f10"
    title, label, small = [ImageFont.load_default(size=s) for s in (28, 19, 15)]
    draw.text((42, 24), "Selective risk at attainable coverage", fill=ink, font=title)
    draw.text((42, 66), "Adaptive final predictions  /  synthetic mock cohort", fill=muted, font=label)
    left, right, top, bottom = 84, 886, 139, 370
    actual = metrics["actual_scorable_point"]
    points = metrics["thresholds"]
    risks = [r["selective_risk"] for r in [*points, actual] if r["selective_risk"] is not None]
    ceiling = max(0.15, max(risks, default=0))
    draw.text((left, top - 29), "Errors among selected (%)", font=small, fill=muted)
    for i in range(4):
        y = bottom - (bottom - top) * i / 3
        draw.line((left, y, right, y), fill="#d6e0e5")
        draw.text((left - 13, y), fmt(ceiling * i / 3, 100, 1), anchor="rm", font=small, fill=muted)
    for i in range(6):
        x = left + (right - left) * i / 5
        draw.text((x, bottom + 10), str(i * 20), anchor="mt", font=small, fill=muted)
    draw.text(((left + right) / 2, bottom + 36), "Selected / complete cohort (%)", anchor="mt", font=label, fill=ink)
    for row in [*points, actual]:
        if row["selective_risk"] is None:
            continue
        x = left + row["coverage_cohort"] * (right - left)
        y = bottom - row["selective_risk"] / ceiling * (bottom - top)
        if row is actual:
            draw.ellipse((x-11, y-11, x+11, y+11), outline=orange, width=3)
        else:
            draw.ellipse((x-6, y-6, x+6, y+6), fill=blue)
    draw.ellipse((54, 448, 66, 460), fill=blue)
    draw.text((80, 442), "Hypothetical threshold", font=label, fill=ink)
    draw.ellipse((373, 446, 389, 462), outline=orange, width=3)
    draw.text((401, 442), "Actual accepted, scorable", font=label, fill=ink)
    draw.text((52, 487), "Equal-confidence groups enter together. Coincident points share a position.", font=small, fill=muted)
    image.save(path)


def markdown(m):
    rows = ["# Confidence and selective risk", "", "**Synthetic mock experiment.** Each document contributes once.",
            "", f"Of {m['documents']} documents, {m['scored_predictions']} had scorable predictions. "
            f"Missing predictions: {m['missing_predictions']}. Unscorable predictions: {m['unscorable_predictions']}.",
            "", "| Final confidence | Documents | Correct | Incorrect | Unscorable | Reviews |",
            "|---|---:|---:|---:|---:|---:|"]
    for r in m["levels"]:
        rows.append("|{confidence}|{documents}|{correct}|{incorrect}|{unscorable}|{reviews}|".format(**r))
    rows += ["", "## Hypothetical selection", "",
             "| Included levels | Selected | Scored coverage % | Cohort coverage % | Correct | Errors | Selective risk % | Generalized risk % | Deferred |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in m["thresholds"]:
        rows.append(f"|{r['threshold']}|{r['selected']}|{fmt(r['coverage_scored'],100)}|{fmt(r['coverage_cohort'],100)}|"
                    f"{r['correct']}|{r['incorrect']}|{fmt(r['selective_risk'],100)}|{fmt(r['generalized_risk'],100)}|{r['deferred']}|")
    retry = m["retry"]
    rows += ["", "UNKNOWN indicates insufficient checks. UNKNOWN, missing and unscorable predictions are deferred at every threshold. "
             "Selective risk divides selected errors by selections. Generalized risk divides them by the full cohort.",
             "", f"Actual decisions: {m['actually_accepted']} accepted, {m['false_acceptances']} false acceptances, "
             f"{m['human_reviews']} requiring review. Only VERIFIED validation can authorize acceptance.",
             "", "![Risk and coverage for hypothetical selection and recorded acceptance](risk_coverage.png)",
             "", "## Adaptive retries", "",
             f"{retry['recommendations']} recommendations across {retry['documents_with_recommendation']} documents "
             f"({retry['first_recommendations']} on first attempts). {retry['escalations']} escalations, "
             f"{retry['successful_repairs']} successful repairs, {retry['unsuccessful_repairs']} unsuccessful, "
             f"{retry['retries_ungradable']} ungradable. Reviews after unsuccessful retry: {retry['reviews_after_unsuccessful_retry']}.",
             "", f"First/final exact matches among {retry['paired']['documents']} paired scorable predictions: "
             f"{retry['paired']['first_exact']} / {retry['paired']['final_exact']}. "
             f"Simulated retry cost: {fmt(retry['simulated_retry_cost'], places=6)} USD. "
             f"All retry cost per successful repair: {fmt(retry['cost_per_successful_repair'], places=6)} USD.",
             "", "## System comparison", "",
             "| Strategy | Exact | Fields % | False acceptances | Reviews % | Simulated USD | USD / exact | End-to-end p50 ms | Escalations | Repairs |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in m["strategies"]:
        rows.append(f"|{r['strategy']}|{r['exact']}|{fmt(r['field_match_pct'])}|{r['false_acceptances']}|"
                    f"{fmt(r['review_rate'],100)}|{fmt(r['simulated_cost'],places=6)}|{fmt(r['cost_per_correct'],places=6)}|"
                    f"{fmt(r['p50_ms'])}|{r['escalations']}|{r['repairs']}|")
    rows += ["", "The comparison includes all pipeline decisions. The experiment does not isolate confidence's causal effect. "
             "The small scripted cohort supports descriptive results only. Three NR-020.4 test fixtures appeared in the hackathon demo. "
             "Independent evaluation and probability calibration remain open."]
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Evaluate frozen, synthetic confidence traces offline")
    parser.add_argument("--data", type=Path, default=Path("data/benchmark/pilot"))
    parser.add_argument("--source", type=Path, default=BENCHMARKS / "nr0204")
    parser.add_argument("--out", type=Path, default=BENCHMARKS / "nr0212")
    args = parser.parse_args()
    src, out = args.source.resolve(), args.out.resolve()
    if (not src.is_relative_to(BENCHMARKS.resolve()) or not out.is_relative_to(BENCHMARKS.resolve())
            or out.is_relative_to(src) or out.exists()):
        parser.error("Use the ignored benchmark directory and a fresh output path outside the source run.")
    metrics = evaluate(args.data, src)
    out.mkdir(parents=True, exist_ok=False)
    (out / "confidence_metrics.json").write_bytes(encode(metrics))
    csv_file(out / "confidence_by_level.csv", metrics["levels"])
    csv_file(out / "risk_coverage.csv", metrics["thresholds"])
    chart(metrics, out / "risk_coverage.png")
    (out / "confidence_report.md").write_text(markdown(metrics), encoding="utf-8")
    print(out / "confidence_report.md")


if __name__ == "__main__":
    main()
