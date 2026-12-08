"""Read-only native DocILE inspection. Raw records belong in trusted evaluation code only."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any

from pypdf import PdfReader


AUTHORIZED_ROOT = Path(__file__).resolve().parents[3] / "artifacts/datasets/docile"
DATASET_VERSION = "UNKNOWN"
INDEX_LIMIT = 8 * 1024 * 1024
ANNOTATION_LIMIT = 4 * 1024 * 1024
PDF_LIMIT = 32 * 1024 * 1024
SPLITS = ("train", "val", "trainval", "test", "synthetic", "unlabeled")
GROUPS = ("field_extractions", "line_item_extractions", "line_item_headers")
DOCUMENT_ID = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,159}")
DEVICE_NAME = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


class DocileError(ValueError):
    """A fixed diagnostic code safe to include in summary output."""


def _root(path: Path) -> Path:
    path = path.absolute()
    if path != AUTHORIZED_ROOT or path.resolve() != AUTHORIZED_ROOT:
        raise DocileError("UNAUTHORIZED_ROOT")
    if not path.exists():
        raise DocileError("ACCESS_PENDING")
    if not path.is_dir():
        raise DocileError("INVALID_ROOT")
    return path


def _file(root: Path, relative: Path, missing: str) -> Path:
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path:
        raise DocileError("UNSAFE_PATH")
    if not path.is_file():
        raise DocileError(missing)
    return path


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DocileError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _invalid_number(_):
    raise DocileError("INVALID_JSON_NUMBER")


def _json_file(path: Path, limit: int):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise DocileError("FILE_LIMIT")
    try:
        obj = json.loads(data, object_pairs_hook=_unique_object, parse_constant=_invalid_number)
    except DocileError:
        raise
    except (ValueError, RecursionError):
        raise DocileError("INVALID_JSON") from None
    return obj, hashlib.sha256(data).hexdigest()


def _pdf(path: Path, pages: int) -> str:
    with path.open("rb") as stream:
        if stream.seek(0, 2) > PDF_LIMIT:
            raise DocileError("FILE_LIMIT")
        stream.seek(0)
        try:
            reader = PdfReader(stream, strict=True)
            if reader.is_encrypted or len(reader.pages) != pages:
                raise DocileError("PDF_PAGE_MISMATCH_OR_ENCRYPTED")
        except DocileError:
            raise
        except Exception:
            # PDF parser exceptions can contain bytes from the document.
            raise DocileError("INVALID_PDF") from None
        stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _validate_group(records, pages: int, require_row: bool):
    if not isinstance(records, list):
        raise DocileError("INVALID_FIELD_GROUP")
    for record in records:
        if not isinstance(record, dict):
            raise DocileError("INVALID_FIELD")
        if not isinstance(record.get("fieldtype"), str) or not record["fieldtype"]:
            raise DocileError("INVALID_FIELD")
        if record.get("text") is not None and not isinstance(record["text"], str):
            raise DocileError("INVALID_TEXT")
        page = record.get("page")
        if type(page) is not int or not 0 <= page < pages:
            raise DocileError("INVALID_PAGE")
        bbox = record.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4 or not all(
            type(x) in (int, float) and 0 <= x <= 1 for x in bbox
        ) or not (bbox[0] < bbox[2] and bbox[1] < bbox[3]):
            raise DocileError("INVALID_BBOX")
        row = record.get("line_item_id")
        if (require_row or row is not None) and type(row) is not int:
            raise DocileError("INVALID_LINE_ITEM_ID")


@dataclass(frozen=True, repr=False)
class NativeDocument:
    split: str
    document_id: str
    original_pdf_path: Path
    pdf_sha256: str
    annotation_sha256: str
    annotations: dict[str, Any] = field(repr=False)
    missing: tuple[str, ...]
    dataset_name = "DocILE"
    dataset_version = DATASET_VERSION

    @property
    def metadata(self):
        return self.annotations["metadata"]

    @property
    def document_type(self):
        return self.metadata.get("document_type")

    @property
    def language(self):
        return self.metadata.get("language")

    @property
    def currency(self):
        return self.metadata.get("currency")

    @property
    def cluster_id(self):
        return self.metadata.get("cluster_id")

    @property
    def page_count(self):
        return self.metadata["page_count"]

    def _count(self, key):
        return len(self.annotations[key]) if key in self.annotations else None

    @property
    def kile_count(self):
        return self._count("field_extractions")

    @property
    def lir_count(self):
        return self._count("line_item_extractions")

    @property
    def validation_status(self):
        if self.kile_count is None or self.lir_count is None:
            return "MISSING_ANNOTATIONS"
        return "VALID"

    def summary(self):
        return {"validation_status": self.validation_status, "page_count": self.page_count,
                "kile_count": self.kile_count, "lir_count": self.lir_count, "missing": self.missing}


class DocileSplit:
    """Load the split index once, then read only the requested document pair."""

    @staticmethod
    def discover(root: Path) -> tuple[str, ...]:
        root = _root(root)
        return tuple(name for name in SPLITS if (root / f"{name}.json").is_file())

    def __init__(self, root: Path, split: str):
        self.root = _root(root)
        if split not in SPLITS:
            raise DocileError("INVALID_SPLIT")
        self.split = split
        index = _file(self.root, Path(f"{split}.json"), "MISSING_INDEX")
        ids, _ = _json_file(index, INDEX_LIMIT)
        if not isinstance(ids, list):
            raise DocileError("INVALID_INDEX")
        seen = set()
        for docid in ids:
            if (not isinstance(docid, str) or not DOCUMENT_ID.fullmatch(docid)
                    or docid.endswith(".") or DEVICE_NAME.fullmatch(docid)):
                raise DocileError("INVALID_DOCUMENT_ID")
            if docid.casefold() in seen:
                raise DocileError("DUPLICATE_DOCUMENT_ID")
            seen.add(docid.casefold())
        self.ids = dict.fromkeys(ids)

    def read(self, docid: str, *, pdf_sha256: str | None = None,
             annotation_sha256: str | None = None) -> NativeDocument:
        if docid not in self.ids:
            raise DocileError("DOCUMENT_OUTSIDE_SPLIT")
        relative = Path("pdfs", f"{docid}.pdf")
        pdf = _file(self.root, relative, "MISSING_PDF")
        anno = _file(self.root, Path("annotations", f"{docid}.json"), "MISSING_ANNOTATION")
        data, digest = _json_file(anno, ANNOTATION_LIMIT)
        if annotation_sha256 is not None and annotation_sha256 != digest:
            raise DocileError("ANNOTATION_CHECKSUM_MISMATCH")
        if not isinstance(data, dict) or not isinstance(data.get("metadata"), dict):
            raise DocileError("INVALID_METADATA")
        if any(data[k] != docid for k in ("docid", "document_id") if k in data):
            raise DocileError("DOCUMENT_ID_MISMATCH")
        metadata = data["metadata"]
        pages = metadata.get("page_count")
        if type(pages) is not int or pages < 1:
            raise DocileError("INVALID_PAGE_COUNT")
        for key in ("document_type", "language", "currency"):
            if metadata.get(key) is not None and not isinstance(metadata[key], str):
                raise DocileError("INVALID_METADATA")
        if metadata.get("cluster_id") is not None and type(metadata["cluster_id"]) is not int:
            raise DocileError("INVALID_METADATA")
        for group in GROUPS:
            if group in data:
                _validate_group(data[group], pages, group == "line_item_extractions")
        pdf_digest = _pdf(pdf, pages)
        if pdf_sha256 is not None and pdf_sha256 != pdf_digest:
            raise DocileError("PDF_CHECKSUM_MISMATCH")
        missing = [k for k in GROUPS if k not in data]
        missing.extend(k for k in ("document_type", "language", "currency", "cluster_id") if metadata.get(k) is None)
        return NativeDocument(self.split, docid, relative, pdf_digest, digest, data, tuple(missing))


def preflight(root: Path, split: str, limit: int) -> dict:
    counts = Counter()
    errors = Counter()
    summary = {"dataset_name": "DocILE", "dataset_version": DATASET_VERSION, "split": split,
               "status": "VALID", "split_size": None, "inspected": 0, "valid_documents": 0,
               "coverage": counts, "errors": errors}
    if limit < 1:
        raise DocileError("INVALID_LIMIT")
    try:
        dataset = DocileSplit(root, split)
        summary["split_size"] = len(dataset.ids)
        if not dataset.ids:
            summary["status"] = "EMPTY_SPLIT"
        for docid in islice(dataset.ids, limit):
            summary["inspected"] += 1
            try:
                doc = dataset.read(docid)
            except DocileError as exc:
                errors[str(exc)] += 1
                continue
            summary["valid_documents"] += 1
            for name, count in (("kile", doc.kile_count), ("lir", doc.lir_count)):
                if count is None:
                    counts[f"{name}_missing"] += 1
                else:
                    counts[f"{name}_labeled_documents"] += 1
                    counts[f"{name}_fields"] += count
        if errors:
            summary["status"] = "VALIDATION_FAILED"
        elif counts["kile_missing"] or counts["lir_missing"]:
            summary["status"] = "MISSING_ANNOTATIONS"
    except DocileError as exc:
        summary["status"] = str(exc)
        errors[str(exc)] += 1
    except (OSError, RuntimeError):
        summary["status"] = "READ_ERROR"
        errors["READ_ERROR"] += 1
    return summary
