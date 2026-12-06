import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from neuroroute.benchmarking.dataset import digest, encode, load
from neuroroute.benchmarking.metrics import adaptive_behavior, aggregate, compare, document


def csv_file(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def checked_usage(attempt, price):
    """Reconcile usage with the frozen tariff, independent of today's prices."""
    if (not price or attempt.get("billing_uncertain") or attempt.get("observed_cost") is None
            or attempt.get("cost_basis") != "observed_usage_estimate"):
        return None
    expected = Decimal(str(price["fixed_charge"]))
    if price["method"] == "tokens":
        inputs, outputs = attempt.get("input_tokens"), attempt.get("output_tokens")
        cached_rate = price["cached_per_million"]
        cached = attempt.get("cached_tokens") if cached_rate is not None else 0
        if (any(type(x) is not int or x < 0 for x in (inputs, outputs, cached))
                or cached > inputs or price["input_per_million"] is None or price["output_per_million"] is None):
            return None
        expected += ((inputs - cached) * Decimal(str(price["input_per_million"]))
                     + cached * Decimal(str(cached_rate or 0))
                     + outputs * Decimal(str(price["output_per_million"]))) / 1_000_000
    elif price["method"] == "runtime":
        ms = attempt.get("model_time_ms")
        if ms is None or ms < 0 or price["per_second"] is None:
            return None
        expected += Decimal(str(ms)) * Decimal(str(price["per_second"])) / 1000
    else:
        return None
    return expected if expected == Decimal(str(attempt["observed_cost"])) else None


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
    models = {(m["provider_id"], m["model_id"]): m for m in info["catalog"]["models"]}
    groups, fields, raw = defaultdict(dict), defaultdict(list), defaultdict(list)
    sources = {}
    for record in results:
        s, doc = record["strategy"], record["document_id"]
        key = (doc, record["repetition"])
        if key in groups[s] or record["source_hash"] != sources.setdefault(doc, record["source_hash"]):
            raise ValueError("Duplicate trial or mismatched preprocessing")
        trace = record["trace"]
        attempts = trace["attempts"]
        if (len(attempts) != trace.get("total_attempts", 0)
                or len(attempts) > info["policies"][s]["max_attempts"]
                or len({a["attempt_id"] for a in attempts}) != len(attempts)):
            raise ValueError("Incomplete or duplicated attempts")
        if config.get("include_adaptive") and attempts:
            if (bool(trace.get("adaptive", {}).get("enabled")) != (s == "adaptive")
                    or any(("verification" in a) != (s == "adaptive") for a in attempts)):
                raise ValueError("Strategy trace mismatch")
        for a in attempts:
            model = models[a["provider_id"], a["model_id"]]
            price = model["pricing"]
            if price and (
                a["pricing_version"] != price["version"] or record["trace"]["currency"] != price["currency"]
            ):
                raise ValueError("Pricing snapshot mismatch")
            a["location"] = model["location"]
            a["pricing_method"] = price["method"] if price else None
            a["observed_cost"] = checked_usage(a, price)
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
    behavior = None
    if "adaptive" in groups:
        behavior = adaptive_behavior(raw, groups, models, metrics["adaptive"])
        (out / "adaptive_metrics.json").write_bytes(encode(behavior))
    (out / "final_report.md").write_text(
        markdown(info, manifest, metrics, comparisons, ocr, behavior), encoding="utf8"
    )
    return metrics, comparisons


def fmt(x, places=2):
    return "UNKNOWN" if x is None else f"{x:.{places}f}"


def adaptive_summary(metrics, comparisons):
    best = max(m["quality"]["document_match_pct"] for m in metrics.values())
    tied = [s for s, m in metrics.items() if m["quality"]["document_match_pct"] == best]
    lines = ["## Executive summary", "",
             f"The highest document match was {best:.2f}% for {', '.join(tied)}."]
    if all(comparisons[s]["total_cost_difference"] is not None for s in tied):
        lowest = min(metrics[s]["cost"]["average"] for s in tied)
        names = [s for s in tied if metrics[s]["cost"]["average"] == lowest]
        lines.append(f"Among those strategies, {', '.join(names)} had the lowest usage estimate per task.")
    diff = comparisons["adaptive"]["total_cost_difference"]
    quality = comparisons["adaptive"]["paired_difference"]["correct"]["mean"]
    if diff is None:
        lines.append("Adaptive cost advantage is UNKNOWN.")
    elif diff < 0 and quality >= 0:
        lines.append("Adaptive used fewer simulated dollars than baseline without reducing aggregate document match.")
    else:
        lines.append("Adaptive did not lower simulated cost while maintaining baseline document match.")
    return lines + ["These are sample comparisons. Review errors and latency also matter.", ""]


def adaptive_details(b, metrics):
    lines = ["", "## Adaptive behavior", "",
             "|Complexity|Tasks|Effective modes|First model counts|Last model counts|",
             "|---|---:|---|---|---|"]
    for level, group in b["by_complexity"].items():
        details = [", ".join(f"{k} ({v})" for k, v in group[key].items()) or "none"
                   for key in ("modes", "initial_models", "final_models")]
        lines.append(f"|{level}|{group['tasks']}|{'|'.join(details)}|")
    calls = b["high_tier_calls"]
    lines.extend([
        "",
        f"Highest-tier calls numbered {calls['adaptive']} for adaptive and {calls['baseline']} for baseline. "
        f"Adaptive accepted {b['accepted']} tasks and flagged {b['review']} for review. "
        f"Blocks before inference were {dict(b['blocked'])}.",
        f"Relative to baseline, adaptive gained {b['exact_matches_gained']} exact matches "
        f"and lost {b['exact_matches_lost']}.",
        f"Confidence across attempts was {dict(b['confidence_by_attempt'])}. "
        f"Final confidence including blocked tasks was {dict(b['final_confidence'])}.",
        f"Of {b['escalations']} escalations, {b['successful_repairs']} repaired the annotated extraction "
        f"and {b['unsuccessful_repairs']} did not. Successful second calls cost "
        f"{fmt(b['successful_repair_cost'], 6)} in total. All retry spend divided by successful repairs was "
        f"{fmt(b['escalation_cost_per_repair'], 6)}.",
        f"Confidence stopped {b['matched_confidence_stops']} retries with a source conflict where the "
        "static cascade retried the same first model and prediction. "
        f"{b['static_still_needed_review']} of those static retries still required review. "
        "Zero matched stops gives no evidence of a confidence benefit.",
        "", "## Reliability and cost", "",
        "Reviews are split by whether the reviewed extraction matched the annotation. "
        "The false acceptance rate uses scorable verified results. Arithmetic counts include unknowns.",
        "",
        "|Strategy|Row precision / recall|Arithmetic pass / fail / unknown|False rate|Unscorable verified|"
        "Reviews correct / incorrect|Usage total|Retry total|High-tier calls|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for s, m in metrics.items():
        q, c = m["quality"], m["cost"]
        ar = q["arithmetic"]
        lines.append(f"|{s}|{fmt(q['precision'], 4)} / {fmt(q['recall'], 4)}|"
                     f"{ar['True']} / {ar['False']} / {ar['None']}|{fmt(q['false_acceptance_rate'])}|"
                     f"{q['unscorable_verified']}|{q['correct_reviews']} / {q['incorrect_reviews']}|"
                     f"{fmt(c['observed'], 6)}|{fmt(c['escalation_cost'], 6)}|{calls[s]}|")
    lines += ["", "Latency components below use p50 / p95 on available measurements. "
              "Routing measures selection and recheck. Planning and confidence are included in pipeline time.",
              "", "|Strategy|Inference ms|Routing µs|Validation ms|", "|---|---:|---:|---:|"]
    for s, m in metrics.items():
        values = [m["latency"][k] for k in ("inference_ms", "routing_us", "validation_ms")]
        cells = [f"{fmt(v.get('p50'))} / {fmt(v.get('p95'))}" for v in values]
        lines.append(f"|{s}|{'|'.join(cells)}|")
    return lines


def markdown(info, manifest, metrics, comparisons, ocr, behavior=None):
    cfg = info["experiment"]
    n = metrics["baseline"]["quality"]["documents"]
    mock = cfg["mode"] == "mock"
    cascade = metrics["cascade"]["quality"]
    lines = [
        "# NeuroRoute invoice benchmark",
        "",
        "**SIMULATION — NO LIVE PROVIDER INFERENCE.** Responses, token counts and prices are synthetic."
        if mock
        else "**Live execution.** Usage-based estimates exclude preprocessing and are not bills.",
        "",
        *(adaptive_summary(metrics, comparisons) if behavior else []),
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
        "Reference annotations cover designated header fields and item rows where annotated. Document match requires "
        "all fields and rows, including known absences. Verification is scored separately. "
        "Every strategy receives the same OCR, prompts and validation settings.",
        f"Page OCR outcomes {dict(ocr)}. Configuration, model and tariff snapshots are in experiment_config.json.",
        *(["Three test fixtures (14, 15 and 17) appeared in the earlier hackathon demo. "
           "This split is separate from development but was not completely unseen."] if
           manifest["version"] == "invoice-v1-seed-8007" and cfg["split"] == "test" else []),
        *(["The adaptive arm requests cost-first ranking and permits two attempts. Complexity can promote "
           "a high-tier model. Verification can veto repair. Only this arm uses both signals. "
           "The prompt and schema hashes, call ceiling and seed are in the configuration snapshot."] if behavior else []),
        "",
        "## Cost and quality",
        "",
        f"Costs use {cfg['currency']} {'fixture units' if mock else 'usage-based estimates'}. "
        "Totals price all observed attempts. Blocked tasks incur no model usage but remain in the denominator. "
        "Per correct divides total usage cost by all exact matches. "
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
    if behavior:
        lines.extend(adaptive_details(behavior, metrics))
    lines.extend(["", "## Paired differences from baseline", "",
                  "Each cell gives the mean (strategy minus baseline) and its 95% percentile interval. "
                  f"Average repeats within each of {n} documents before 2,000 paired resamples "
                  f"(seed {info['seed']}). Withhold intervals below ten documents. "
                  "An interval spanning zero leaves direction uncertain. Identical outcomes on the sample "
                  "do not establish population equivalence.", "",
                  "|Strategy|Match (pp)|Review (pp)|Usage per invoice|Pipeline (ms)|",
                  "|---|---:|---:|---:|---:|"])
    for s, d in comparisons.items():
        cells = []
        for key, factor, places in [("correct", 100, 2), ("review", 100, 2),
                                    ("observed_cost", 1, 7), ("pipeline_ms", 1, 2)]:
            diff = d["paired_difference"].get(key)
            if diff is None:
                cells.append("UNKNOWN")
                continue
            bounds = ", ".join(fmt(x * factor, places) for x in diff["ci95"] or [])
            cells.append(f"{fmt(diff['mean'] * factor, places)} [{bounds or 'withheld'}]")
        lines.append(f"|{s}|{'|'.join(cells)}|")
    lines.extend(
        [
            "",
            "## Limitations", "",
            *([f"Scripted models and synthetic tariffs establish no actual monetary savings or real-world "
               f"model quality improvement. These {n} documents cannot represent production invoice diversity. "
               "Usage estimates exclude local infrastructure and human review."] if mock else []),
            "Small or synthetic datasets cannot establish real-world quality. Model warm state is "
            "uncontrolled. Unknown cost or unequal accounting bases preclude savings comparisons. "
            "Pareto analysis uses average cost and document match only. Examine review workload, "
            "missed discrepancies and latency before choosing a strategy.",
            "Validate these results with authorized independent samples and live tariffs before making spending decisions.",
        ]
    )
    return "\n".join(lines) + "\n"
