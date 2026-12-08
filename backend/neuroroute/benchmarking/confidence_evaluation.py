"""Offline, document-level evaluation of the recorded ordinal verification signal."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from neuroroute.benchmarking.dataset import digest, encode, load
from neuroroute.benchmarking.metrics import ratio
from neuroroute.benchmarking.report import report
from neuroroute.benchmarking.scoring import score
from neuroroute.invoices.service import INSTRUCTIONS, SCHEMA

LEVELS = ("HIGH", "MEDIUM", "LOW", "UNKNOWN")
ERRORS = {"incorrect", "partial"}
SCORED = ERRORS | {"correct"}
BENCHMARKS = Path(__file__).resolve().parents[3] / "artifacts/benchmarks"


@dataclass(frozen=True)
class Observation:
    level: str | None
    grade: str | None
    final_status: str
    review: bool

    @property
    def accepted(self):
        return self.final_status == "ACCEPTED"


def operating_point(name, selected, n, scored):
    correct = sum(o.grade == "correct" for o in selected)
    errors = sum(o.grade in ERRORS for o in selected)
    return dict(threshold=name, selected=len(selected), coverage_scored=ratio(len(selected), scored),
                coverage_cohort=ratio(len(selected), n), correct=correct, incorrect=errors,
                selective_risk=ratio(errors, len(selected)), generalized_risk=ratio(errors, n),
                deferred=n - len(selected))


def risk_coverage(observations):
    n = len(observations)
    scored = [o for o in observations if o.grade in SCORED]
    levels = []
    for level in LEVELS:
        group = [o for o in observations if o.level == level]
        levels.append(dict(confidence=level, documents=len(group),
                           correct=sum(o.grade == "correct" for o in group),
                           incorrect=sum(o.grade in ERRORS for o in group),
                           unscorable=sum(o.grade == "unscorable" for o in group),
                           reviews=sum(o.review for o in group)))
    thresholds = []
    for label, allowed in (("HIGH", LEVELS[:1]), ("HIGH+MEDIUM", LEVELS[:2]),
                           ("HIGH+MEDIUM+LOW", LEVELS[:3]), ("ALL_SCORED_ELIGIBLE", LEVELS[:3])):
        group = [o for o in scored if o.level in allowed]
        thresholds.append(operating_point(label, group, n, len(scored)))
    accepted = [o for o in observations if o.accepted]
    actual = operating_point("ACTUALLY_ACCEPTED_SCORABLE", [o for o in accepted if o.grade in SCORED], n, len(scored))
    return dict(documents=n, scored_predictions=len(scored), levels=levels, thresholds=thresholds,
                missing_predictions=sum(o.grade is None for o in observations),
                missing_prediction_reviews=sum(o.grade is None and o.review for o in observations),
                unscorable_predictions=sum(o.grade == "unscorable" for o in observations),
                unknown_scored=sum(o.level == "UNKNOWN" for o in scored),
                final_statuses=Counter(o.final_status for o in observations),
                final_prediction_grades=Counter(o.grade for o in observations if o.grade is not None),
                actually_accepted=len(accepted), accepted_unscorable=sum(o.grade == "unscorable" for o in accepted),
                human_reviews=sum(o.review for o in observations), false_acceptances=actual["incorrect"],
                actual_scorable_point=actual)


def observe(record, truth):
    trace = record["trace"]
    attempts = trace["attempts"]
    by_id = {a["attempt_id"]: a for a in attempts}
    predictions = record["attempt_predictions"]
    if len(by_id) != len(attempts) or not predictions.keys() <= by_id.keys():
        raise ValueError("Unpaired attempt data")
    grades = {}
    for attempt in attempts:
        ident = attempt["attempt_id"]
        verification = attempt["verification"]
        if verification["level"] not in LEVELS or type(verification["retry_recommended"]) is not bool:
            raise ValueError("Invalid verification record")
        prediction = predictions.get(ident)
        grades[ident] = score(truth, prediction)["grade"] if prediction is not None else None

    ident = trace.get("result_attempt_id")
    grade = level = None
    if record["prediction"] is not None:
        if ident not in by_id or record["prediction"] != predictions.get(ident):
            raise ValueError("Final prediction does not match its result attempt")
        grade, level = grades[ident], by_id[ident]["verification"]["level"]
    elif ident is not None:
        raise ValueError("Missing final prediction for recorded result attempt")
    if trace["final_status"] == "ACCEPTED" and (
        grade is None or trace["validation_status"] != "VERIFIED" or trace["requires_human_review"]
    ):
        raise ValueError("Inconsistent recorded acceptance")
    return Observation(level, grade, trace["final_status"], trace["requires_human_review"]), list(grades.values())


def retry_metrics(trials, retry_cost):
    recs = first_recs = escalations = repairs = unsuccessful = unresolved_reviews = ungraded = 0
    first_grades, final_grades, attempt_levels = Counter(), Counter(), Counter()
    paired = Counter()
    attempts_per_doc = Counter()
    recommended_documents = 0
    for record, observation, grades in trials:
        attempts = record["trace"]["attempts"]
        attempts_per_doc[len(attempts)] += 1
        first = grades[0] if grades else None
        final = observation.grade
        first_grades[first or "missing"] += 1
        final_grades[final or "missing"] += 1
        recommendations = [a["verification"]["retry_recommended"] for a in attempts]
        recs += sum(recommendations)
        recommended_documents += any(recommendations)
        first_recs += bool(recommendations and recommendations[0])
        for a, grade in zip(attempts, grades, strict=True):
            if grade is not None:
                attempt_levels[(a["verification"]["level"], grade)] += 1
        if len(attempts) > 1:
            escalations += 1
            if first not in SCORED or final not in SCORED:
                ungraded += 1
            elif first in ERRORS and final == "correct":
                repairs += 1
            else:
                unsuccessful += 1
                unresolved_reviews += observation.review
        if first in SCORED and final in SCORED:
            paired["documents"] += 1
            paired["first_exact"] += first == "correct"
            paired["final_exact"] += final == "correct"
    return dict(recommendations=recs, documents_with_recommendation=recommended_documents,
                first_recommendations=first_recs, escalations=escalations, successful_repairs=repairs,
                unsuccessful_repairs=unsuccessful, retries_ungradable=ungraded,
                reviews_after_unsuccessful_retry=unresolved_reviews, first_grades=first_grades,
                final_grades=final_grades, paired=paired, attempts_per_document=attempts_per_doc,
                attempt_observations=[dict(confidence=k, grade=g, attempts=v)
                                      for (k, g), v in sorted(attempt_levels.items())],
                simulated_retry_cost=retry_cost,
                cost_per_successful_repair=ratio(retry_cost, repairs) if retry_cost is not None else None)


def evaluate(data: Path, source: Path):
    def read(name):
        return (source / name).read_bytes()

    raw = read("raw_results.json")
    snapshot = json.loads(read("scoring_snapshot.json"))
    config_bytes = read("experiment_config.json")
    info = json.loads(config_bytes)
    config = info["experiment"]
    manifest_bytes = read("dataset_manifest.json")
    if digest(raw) != snapshot["raw_sha256"] or digest(manifest_bytes) != info["manifest_sha256"]:
        raise ValueError("Source checksum mismatch")
    if (config["mode"] != "mock" or not config["include_adaptive"] or config["repetitions"] != 1
            or info["cloud_authorized"] or json.loads(manifest_bytes)["origin"] != "synthetic"):
        raise ValueError("Requires a paired, single-repetition synthetic mock experiment")
    if digest(INSTRUCTIONS.encode()) != info["prompt_sha256"] or digest(encode(SCHEMA)) != info["schema_sha256"]:
        raise ValueError("Prompt or schema checksum mismatch")
    for name in ("dataset.py", "metrics.py", "report.py", "scoring.py"):
        code = Path(__file__).with_name(name).read_bytes()
        lf = code.replace(b"\r\n", b"\n")
        if snapshot["modules"][name] not in {digest(lf), digest(lf.replace(b"\n", b"\r\n"))}:
            raise ValueError("Scoring implementation checksum mismatch")
    manifest, samples = load(data, config["split"], config["max_documents"])
    if digest(encode(manifest)) != info["manifest_sha256"]:
        raise ValueError("Truth manifest checksum mismatch")
    truths = {t.document_id: t for _, t, _ in samples}

    # Rescore from frozen inputs using the original pairing, tariffs and scoring checks.
    # The historical reporter writes its results, so give it an isolated scratch directory.
    with TemporaryDirectory(dir=source.parent) as tmp:
        scratch = Path(tmp)
        for name, content in (("raw_results.json", raw), ("experiment_config.json", config_bytes),
                              ("dataset_manifest.json", manifest_bytes)):
            (scratch / name).write_bytes(content)
        metrics, _ = report(data, scratch)
        for name in ("quality_metrics", "cost_metrics", "latency_metrics", "adaptive_metrics", "comparison"):
            if json.loads(read(name + ".json")) != json.loads((scratch / (name + ".json")).read_bytes()):
                raise ValueError("Saved aggregate disagrees with rescoring")

    trials = []
    records = json.loads(raw)
    for record in records:
        if record["strategy"] == "adaptive":
            observation, grades = observe(record, truths[record["document_id"]])
            trials.append((record, observation, grades))
    results = risk_coverage([o for _, o, _ in trials])
    results["retry"] = retry_metrics(trials, metrics["adaptive"]["cost"]["escalation_cost"])
    strategies = []
    for strategy, m in metrics.items():
        q, c = m["quality"], m["cost"]
        actually_accepted = [r for r in records if r["strategy"] == strategy and r["trace"]["final_status"] == "ACCEPTED"]
        if any(r["prediction"] is None or r["trace"]["validation_status"] != "VERIFIED"
               or r["trace"]["requires_human_review"] for r in actually_accepted):
            raise ValueError("Inconsistent recorded acceptance")
        false = sum(score(truths[r["document_id"]], r["prediction"])["grade"] in ERRORS for r in actually_accepted)
        strategies.append(dict(strategy=strategy, exact=q["grades"]["correct"], field_match_pct=q["field_match_pct"],
                               false_acceptances=false, review_rate=q["review_rate"], simulated_cost=c["observed"],
                               cost_per_correct=c["per_correct"], p50_ms=m["latency"]["end_to_end_ms"]["p50"],
                               escalations=q["escalations"], repairs=q["repairs"]))
    results["strategies"] = strategies
    results["provenance"] = dict(mode="synthetic_mock", dataset=manifest["version"], split=config["split"],
                                 raw_sha256=digest(raw), manifest_sha256=info["manifest_sha256"],
                                 experiment_sha256=digest(config_bytes), code_sha256=info["code_sha256"],
                                 scoring_snapshot_sha256=digest(read("scoring_snapshot.json")))
    return results
