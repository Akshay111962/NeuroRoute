"""Local human annotation records. Independence and permission are human attestations."""

from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from neuroroute.benchmarking.dataset import Truth, digest, encode, freeze
from neuroroute.benchmarking.scoring import FIELDS, score
from neuroroute.core.contracts import Contract, Text
from neuroroute.documents.schemas import SourceEvidence


class Label(Contract):
    status: Literal["FOUND", "NOT_FOUND", "AMBIGUOUS"]
    original: Text | None
    evidence: SourceEvidence | None

    @model_validator(mode="after")
    def check_source(self):
        if self.status == "FOUND" and (
            not self.original
            or not self.evidence
            or not self.evidence.page_number
            or self.original not in self.evidence.quote
        ):
            raise ValueError("Original value, excerpt and page required")
        if self.status == "NOT_FOUND" and (self.original or self.evidence):
            raise ValueError("Absent fields have no value or evidence")
        return self


class Annotation(Contract):
    document_id: Text
    annotator: Text
    timestamp: AwareDatetime
    blinded: StrictBool
    labels: dict[str, Label]


def disagreements(a, b):
    return sorted(k for k in a.labels.keys() | b.labels.keys() if a.labels.get(k) != b.labels.get(k))


class Approval(Contract):
    authorized: StrictBool
    permission_reference: Text
    minimized: StrictBool
    pdf_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    a: Annotation
    b: Annotation
    adjudicator: Text
    timestamp: AwareDatetime
    resolutions: dict[str, Text]
    unresolved: list[str]
    truth: Truth

    @model_validator(mode="after")
    def verify(self):
        t, a, b = self.truth, self.a, self.b
        if not (self.authorized and self.minimized and a.blinded and b.blinded):
            raise ValueError("Permission, minimization and independent labeling required")
        if (
            a.annotator.casefold() == b.annotator.casefold()
            or not a.document_id == b.document_id == t.document_id
        ):
            raise ValueError("Independent labels for the same document required")
        if self.timestamp < max(a.timestamp, b.timestamp):
            raise ValueError("Adjudication must follow labeling")
        if (
            set(t.unannotated) - {"line_items", "shipping_charges"}
            or t.line_items
            and "line_items" in t.unannotated
        ):
            raise ValueError("Unsupported annotation coverage")
        required = set(FIELDS) - set(t.unannotated)
        if not required <= a.labels.keys() or not required <= b.labels.keys():
            raise ValueError("Both annotators must label every evaluated header")
        conflicts = set(disagreements(a, b))
        conflicts.update(k for x in (a, b) for k, v in x.labels.items() if v.status == "AMBIGUOUS")
        for key in required:
            if any((x.labels[key].status == "FOUND") != (getattr(t, key) is not None) for x in (a, b)):
                conflicts.add(key)
        for i, row in enumerate(t.line_items):
            for name in type(row).model_fields:
                key = f"line_items[{i}].{name}"
                if getattr(row, name) is not None and not any(
                    key in x.labels and x.labels[key].status == "FOUND" for x in (a, b)
                ):
                    raise ValueError("Missing row annotation")
        if not conflicts <= self.resolutions.keys() | set(self.unresolved):
            raise ValueError("Human decision required for every disagreement")
        if self.unresolved and not t.ambiguous:
            raise ValueError("Mark unresolved truth ambiguous")
        return self


def private_path(path):
    base = Path.cwd() / "private-invoices"
    path = Path(path).resolve()
    if not path.is_relative_to(base):
        raise ValueError("Use ignored private-invoices storage")
    return path


def import_private(root, version, samples):
    root = private_path(root)

    def entries():
        for pdf, approval_file, split in samples:
            approval_file = private_path(approval_file)
            raw = approval_file.read_bytes()
            approval = Approval.model_validate_json(raw)
            data = private_path(pdf).read_bytes()
            if digest(data) != approval.pdf_sha256:
                raise ValueError("Approval PDF mismatch")
            yield (
                approval.truth,
                data,
                split,
                dict(approval_file=str(approval_file.relative_to(Path.cwd())), approval_sha256=digest(raw)),
            )

    return freeze(root, version, entries(), "private")


def check_private(path, truth, item):
    private_path(path)
    raw = private_path(item["approval_file"]).read_bytes()
    approval = Approval.model_validate_json(raw)
    if (
        digest(raw) != item["approval_sha256"]
        or approval.pdf_sha256 != item["pdf_sha256"]
        or encode(approval.truth) != encode(truth)
        or score(truth, None)["grade"] == "unscorable"
    ):
        raise ValueError("Incomplete or changed adjudication")
    return len(disagreements(approval.a, approval.b))


def import_fatura(root, version, samples):
    """Import original images with manually mapped official labels and split assignments."""
    import io

    from PIL import Image

    templates = {}

    def entries():
        for path, truth, template, split in samples:
            if templates.setdefault(template, split) != split:
                raise ValueError("Template overlap")
            if truth.line_items or "line_items" not in truth.unannotated:
                raise ValueError("Do not infer row annotations")
            if set(truth.unannotated) - {
                "line_items",
                "shipping_charges",
                "tax_amount",
                "discount_amount",
                "subtotal",
                "due_date",
            }:
                raise ValueError("Select samples with complete core fields")
            out = io.BytesIO()
            with Image.open(path) as img:
                img.convert("RGB").save(out, format="PDF", resolution=150)
            yield truth, out.getvalue(), split, dict(template=template, scan=True)

    return freeze(root, version, entries(), "FATURA-8261508")
