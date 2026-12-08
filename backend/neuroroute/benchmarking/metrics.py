import math
import random
import statistics as stats
from collections import Counter, defaultdict
from decimal import Decimal

from neuroroute.benchmarking.dataset import SEED
from neuroroute.benchmarking.scoring import FIELDS, score

RESAMPLES = 2000


def ratio(n, d):
    return n / d if d else None


def summary(values):
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return {"n": 0}
    return dict(
        n=len(xs),
        mean=stats.mean(xs),
        median=stats.median(xs),
        p50=stats.median(xs),
        p95=xs[math.ceil(len(xs) * 0.95) - 1],
        min=xs[0],
        max=xs[-1],
        stddev=stats.stdev(xs) if len(xs) > 1 else None,
    )


def paired(differences):
    # Bootstrap documents, never individual repetitions.
    xs = [stats.mean(differences[k]) for k in sorted(differences)]
    ci = None
    if len(xs) >= 10:
        rng = random.Random(SEED)
        means = sorted(sum(rng.choices(xs, k=len(xs))) / len(xs) for _ in range(RESAMPLES))
        ci = [means[49], means[1949]]
    return dict(**summary(xs), ci95=ci)


def money(values):
    values = list(values)
    if any(x is None for x in values):
        return None
    return sum((Decimal(str(x)) for x in values), Decimal(0))


def accounting_key(attempt):
    return (attempt["provider_id"], attempt["cost_basis"], attempt.get("pricing_version") or "",
            attempt.get("pricing_method") or "", attempt.get("location") or "")


def document(truth, raw):
    trace = raw["trace"]
    attempts = trace["attempts"]
    result = score(truth, raw["prediction"])
    correct = result["grade"] == "correct"
    verified = trace["validation_status"] == "VERIFIED"
    review = trace["requires_human_review"]
    repair = False
    if len(attempts) > 1 and correct and trace["result_attempt_id"] == attempts[-1]["attempt_id"]:
        first = raw["attempt_predictions"].get(attempts[0]["attempt_id"])
        repair = score(truth, first)["grade"] != "correct"

    def duration(key):
        xs = [a.get(key) for a in attempts]
        return sum(xs) if xs and None not in xs else None

    row = dict(
        document_id=truth.document_id,
        strategy=raw["strategy"],
        repetition=raw["repetition"],
        grade=result["grade"],
        correct=correct,
        verified=verified,
        review=review,
        repair=repair,
        status=trace["final_status"],
        attempts=len(attempts),
        arithmetic=result["arithmetic"],
        exact_rows=result["exact_rows"],
        missing_rows=result["missing_rows"],
        incorrect_rows=result["incorrect_rows"],
        currency=trace["currency"],
    )
    for name in ("observed_cost", "estimated_cost", "billed_cost", "external_api_charge"):
        row[name] = money(a.get(name) for a in attempts)
    if len({accounting_key(a) for a in attempts}) > 1:
        row["observed_cost"] = row["estimated_cost"] = None
    row.update(
        escalation_cost=money(a["observed_cost"] for a in attempts[1:]),
        preprocess_ms=raw["preprocess_ms"],
        ocr_ms=raw["ocr_ms"],
        pipeline_ms=raw["pipeline_ms"],
        end_to_end_ms=raw["pipeline_ms"] + raw["preprocess_ms"],
        routing_us=sum(d["latency_us"] for d in trace["decisions"])
        + sum(a.get("recheck_us", 0) for a in attempts),
        inference_ms=duration("provider_latency_ms"),
        validation_ms=duration("validation_ms"),
        load_ms=duration("load_ms"),
        decode_ms=duration("decode_ms"),
        prefill_ms=duration("prefill_ms"),
    )
    return row, result["fields"]


def aggregate(rows, fields, records):
    n = len(rows)

    def count(key):
        return sum(r[key] for r in rows)

    correct = count("correct")
    verified = count("verified")
    false = sum(r["verified"] and not r["correct"] and r["grade"] != "unscorable" for r in rows)
    unchecked = sum(r["verified"] and r["grade"] == "unscorable" for r in rows)
    unnecessary = sum(r["review"] and r["correct"] for r in rows)
    tp, fn, fp = (count(k) for k in ("exact_rows", "missing_rows", "incorrect_rows"))
    escalated = sum(r["attempts"] > 1 for r in rows)
    attempts = [a for raw in records for a in raw["trace"]["attempts"]]
    statuses = Counter(r["status"] for r in rows)
    documents = len({r["document_id"] for r in rows})
    samples = dict(documents=documents, repetitions=n // documents, tasks=n)
    field_metrics = []
    matches = 0
    annotated = 0
    for k in FIELDS:
        c = Counter(f[k] for f in fields)
        hits = c["correct"] + c["correct_absence"]
        matches += hits
        annotated += n - c["unannotated"]
        field_metrics.append(
            dict(
                field=k,
                **samples,
                unannotated=c["unannotated"],
                exact_match_pct=ratio(100 * hits, n - c["unannotated"]),
                **{
                    s: c[s]
                    for s in (
                        "correct",
                        "correct_absence",
                        "incorrect",
                        "missing",
                        "false_positive",
                        "unscorable",
                    )
                },
            )
        )
    exclusions = Counter(
        f"{c['model']} ({reason})"
        for raw in records
        for d in raw["trace"]["decisions"]
        for c in d["candidates"]
        for reason in c["excluded"]
    )
    outcomes = Counter(a["provider_outcome"] for a in attempts)
    quality = dict(
        **samples,
        grades=Counter(r["grade"] for r in rows),
        document_match_pct=100 * correct / n,
        field_match_pct=ratio(100 * matches, annotated),
        verification_rate=verified / n,
        correct_among_verified=ratio(verified - false - unchecked, verified),
        false_acceptances=false,
        unscorable_verified=unchecked,
        false_acceptance_rate=ratio(false, verified - unchecked),
        review_rate=count("review") / n,
        correct_reviews=unnecessary,
        incorrect_reviews=sum(r["review"] and r["grade"] in ("partial", "incorrect") for r in rows),
        arithmetic=Counter(str(r["arithmetic"]) for r in rows),
        exact_rows=tp,
        missing_rows=fn,
        incorrect_rows=fp,
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
        statuses=statuses,
        failure_rate=(n - statuses["ACCEPTED"] - statuses["REVIEW_REQUIRED"]) / n,
        budget_exhaustion_rate=statuses["BUDGET_EXHAUSTED"] / n,
        exclusions=exclusions,
        models=Counter(a["provider_id"] + ":" + a["model_id"] for a in attempts),
        provider_outcomes=outcomes,
        provider_failure_rate=ratio(len(attempts) - outcomes["completed"], len(attempts)),
        escalations=escalated,
        repairs=count("repair"),
        escalation_rate=escalated / n,
        escalation_success_rate=ratio(count("repair"), escalated),
        failed_escalation_rate=ratio(escalated - count("repair"), escalated),
        attempts_per_document=len(attempts) / n,
    )
    currencies = {r["currency"] for r in rows}
    bases = {accounting_key(a) for a in attempts}
    breakdown = defaultdict(list)
    for raw in records:
        for a in raw["trace"]["attempts"]:
            breakdown[raw["trace"]["currency"], *accounting_key(a)].append(a)
    comparable = (
        len(currencies) == 1
        and len(bases) == 1
        and all(all(key) and key[1] == "observed_usage_estimate" for key in bases)
    )
    observed = money(r["observed_cost"] for r in rows) if comparable else None
    cost = dict(
        **samples,
        currency=next(iter(currencies)) if len(currencies) == 1 else None,
        basis=sorted(bases),
        provider_breakdown=[
            dict(currency=currency, provider=provider, basis=basis, version=version,
                 method=method, location=location, attempts=len(group),
                 usage_estimate=money(a["observed_cost"] for a in group),
                 external_api_charge=money(a.get("external_api_charge") for a in group),
                 billed_cost=money(a.get("billed_cost") for a in group))
            for (currency, provider, basis, version, method, location), group in sorted(breakdown.items())
        ],
        observed=observed,
        average=observed / n if observed is not None else None,
        per_correct=ratio(observed, correct) if observed is not None else None,
        distribution=summary([r["observed_cost"] for r in rows]) if observed is not None else None,
    )
    for k in ("billed_cost", "external_api_charge"):
        cost[k] = money(r[k] for r in rows) if len(currencies) == 1 else None
    cost["estimated_cost"] = money(r["estimated_cost"] for r in rows) if comparable else None
    cost["escalation_cost"] = money(r["escalation_cost"] for r in rows) if observed is not None else None
    cost["successful_repair_cost"] = (
        money(r["escalation_cost"] for r in rows if r["repair"]) if observed is not None else None
    )
    cost["escalation_cost_per_repair"] = (
        ratio(cost["escalation_cost"], quality["repairs"]) if observed is not None else None
    )
    latency = {k: summary(r[k] for r in rows) for k in rows[0] if k.endswith(("_ms", "_us"))}
    for first, phase in [(True, "first_use_ms"), (False, "subsequent_use_ms")]:
        latency[phase] = summary(a["provider_latency_ms"] for a in attempts if a.get("first_use") == first)
    return dict(quality=quality, fields=field_metrics, cost=cost, latency=dict(**samples, **latency))


def compare(groups, metrics):
    base = metrics["baseline"]["cost"]
    comparisons = {}
    for strategy, records in groups.items():
        if records.keys() != groups["baseline"].keys():
            raise ValueError("Unpaired document or repetition")
        cost = metrics[strategy]["cost"]
        known = (
            base["observed"] is not None
            and cost["observed"] is not None
            and base["basis"] == cost["basis"]
            and base["currency"] == cost["currency"]
        )
        savings = None
        if known and base["observed"]:
            savings = 100 * (base["observed"] - cost["observed"]) / base["observed"]
        differences = {}
        for metric in ["correct", "review", "pipeline_ms"] + (["observed_cost"] if known else []):
            pairs = defaultdict(list)
            for key, r in records.items():
                pairs[key[0]].append(r[metric] - groups["baseline"][key][metric])
            differences[metric] = paired(pairs)
        efficient = None
        if known:
            point = (cost["average"], -metrics[strategy]["quality"]["document_match_pct"])
            peers = [
                (m["cost"]["average"], -m["quality"]["document_match_pct"])
                for m in metrics.values()
                if m["cost"]["average"] is not None
                and m["cost"]["basis"] == cost["basis"]
                and m["cost"]["currency"] == cost["currency"]
            ]
            efficient = not any(p != point and p[0] <= point[0] and p[1] <= point[1] for p in peers)
        comparisons[strategy] = dict(
            documents=base["documents"],
            bootstrap=dict(method="paired document percentile", seed=SEED,
                           resamples=RESAMPLES if base["documents"] >= 10 else 0,
                           direction="strategy minus baseline"),
            total_cost_difference=cost["observed"] - base["observed"] if known else None,
            savings_pct=savings,
            pareto_efficient=efficient,
            quality_regression=differences["correct"]["mean"] < 0,
            paired_difference=differences,
        )
    return comparisons


def adaptive_behavior(raw, groups, models, metric):
    """Count observed paths. A missing assessment is not a complexity level."""
    q, c = metric["quality"], metric["cost"]
    highest = max(m["tier"] for m in models.values())
    high_calls = {
        s: sum(models[a["provider_id"], a["model_id"]]["tier"] == highest
               for record in records for a in record["trace"]["attempts"])
        for s, records in raw.items()
    }
    levels = {k: dict(tasks=0, initial_models=Counter(), final_models=Counter(), modes=Counter())
              for k in ("LOW", "MEDIUM", "HIGH", "UNASSESSED")}
    confidence, final_confidence, blocked = Counter(), Counter(), Counter()
    cascade = {(r["document_id"], r["repetition"]): r for r in raw["cascade"]}
    prevented = unresolved = 0
    for record in raw["adaptive"]:
        t = record["trace"]
        key = record["document_id"], record["repetition"]
        plan = t.get("adaptive", {})
        bucket = levels[plan.get("complexity_level", "UNASSESSED")]
        bucket["tasks"] += 1
        if "effective_mode" in plan:
            bucket["modes"][plan["effective_mode"]] += 1
        attempts = t["attempts"]
        if not attempts:
            blocked[t.get("source_issue") or t["final_status"]] += 1
            final_confidence[t.get("verification", {}).get("level", "UNKNOWN")] += 1
            continue
        first = attempts[0]
        bucket["initial_models"][first["provider_id"] + ":" + first["model_id"]] += 1
        bucket["final_models"][t["selected_model"]] += 1
        confidence.update(a["verification"]["level"] for a in attempts)
        final_confidence[attempts[-1]["verification"]["level"]] += 1
        # Attribute a stop only with a matched first extraction and a demonstrated
        # confidence veto. Otherwise changed model choice can confound the comparison.
        static = cascade[key]
        other = static["trace"]["attempts"]
        if (len(attempts) == 1 and len(other) == 2 and plan["recoverable_source"]
                and not first["verification"]["retry_recommended"]
                and "SOURCE_CONFLICT" in first["verification"]["reasons"]
                and first["provider_id"] == other[0]["provider_id"]
                and first["model_id"] == other[0]["model_id"]
                and record["prediction"] is not None
                and record["prediction"] == static["attempt_predictions"].get(other[0]["attempt_id"])):
            prevented += 1
            unresolved += groups["cascade"][key]["review"]
    return dict(
        documents=q["documents"], repetitions=q["repetitions"], tasks=q["tasks"],
        exact_matches_gained=sum(r["correct"] and not groups["baseline"][k]["correct"]
                                 for k, r in groups["adaptive"].items()),
        exact_matches_lost=sum(not r["correct"] and groups["baseline"][k]["correct"]
                               for k, r in groups["adaptive"].items()),
        by_complexity=levels, confidence_by_attempt=confidence, final_confidence=final_confidence,
        blocked=blocked, highest_catalog_tier=highest, high_tier_calls=high_calls,
        escalations=q["escalations"], successful_repairs=q["repairs"],
        unsuccessful_repairs=q["escalations"] - q["repairs"],
        successful_repair_cost=c["successful_repair_cost"],
        escalation_cost_per_repair=c["escalation_cost_per_repair"],
        accepted=q["statuses"]["ACCEPTED"], review=sum(r["review"] for r in groups["adaptive"].values()),
        matched_confidence_stops=prevented, static_still_needed_review=unresolved,
    )
