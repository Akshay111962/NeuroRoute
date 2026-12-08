"""Native-format fixtures are generated locally and contain only invented labels."""

import hashlib
import json
import sys
from pathlib import Path

import pytest
from pypdf import PdfWriter

from neuroroute.benchmarking import docile
from neuroroute.benchmarking.__main__ import main
from neuroroute.benchmarking.dataset import Truth


def save(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path / "docile"
    monkeypatch.setattr(docile, "AUTHORIZED_ROOT", root)
    (root / "pdfs").mkdir(parents=True)
    (root / "annotations").mkdir()
    save(root / "val.json", ["fixture"])
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=72, height=72)
    writer.write(root / "pdfs/fixture.pdf")
    field = {"fieldtype": "document_id", "page": 0, "bbox": [0, .1, .5, 1],
             "text": "sensitive-synthetic-text"}
    item = dict(field, fieldtype="line_item_quantity", page=1, line_item_id=0)
    data = {"metadata": {"page_count": 2, "document_type": "order", "language": "en",
                         "currency": "other", "cluster_id": 0},
            "field_extractions": [field, dict(field, fieldtype="future_type")],
            "line_item_extractions": [item, dict(item, extra=1), dict(item, line_item_id=1)],
            "line_item_headers": [field], "future_metadata": ["opaque"]}
    save(root / "annotations/fixture.json", data)
    return root, data


def test_native_document_and_privacy(fixture):
    root, data = fixture
    assert docile.DocileSplit.discover(root) == ("val",)
    split = docile.DocileSplit(root, "val")
    pdf = root / "pdfs/fixture.pdf"
    annotation = root / "annotations/fixture.json"
    fingerprints = {key: hashlib.sha256(path.read_bytes()).hexdigest()
                    for key, path in [("pdf_sha256", pdf), ("annotation_sha256", annotation)]}
    doc = split.read("fixture", **fingerprints)
    assert isinstance(doc, docile.NativeDocument) and not isinstance(doc, Truth)
    assert doc.annotations == data
    assert (doc.split, doc.document_id, doc.original_pdf_path) == ("val", "fixture", Path("pdfs/fixture.pdf"))
    assert (doc.pdf_sha256, doc.annotation_sha256) == tuple(fingerprints.values())
    assert (doc.document_type, doc.language, doc.currency, doc.cluster_id) == ("order", "en", "other", 0)
    assert doc.summary() == {"validation_status": "VALID", "page_count": 2,
                             "kile_count": 2, "lir_count": 3, "missing": ()}
    assert "sensitive-synthetic-text" not in repr(doc) + str(doc.summary())
    assert doc.dataset_name == "DocILE" and doc.dataset_version == "UNKNOWN"


def test_metadata_only_vs_annotated_empty(fixture):
    root, _ = fixture
    path = root / "annotations/fixture.json"
    split = docile.DocileSplit(root, "val")
    save(path, {"metadata": {"page_count": 2}, "line_item_extractions": []})
    doc = split.read("fixture")
    assert doc.validation_status == "MISSING_ANNOTATIONS"
    assert doc.kile_count is None and doc.lir_count == 0
    assert doc.document_type is doc.language is doc.currency is doc.cluster_id is None
    assert "field_extractions" in doc.missing
    result = docile.preflight(root, "val", 1)
    assert result["coverage"] == {"kile_missing": 1, "lir_labeled_documents": 1, "lir_fields": 0}
    assert result["status"] == "MISSING_ANNOTATIONS"


@pytest.mark.parametrize(("path", "code"), [
    ("val.json", "MISSING_INDEX"), ("annotations/fixture.json", "MISSING_ANNOTATION"),
    ("pdfs/fixture.pdf", "MISSING_PDF"),
])
def test_missing_file(fixture, path, code):
    root, _ = fixture
    (root / path).unlink()
    assert docile.preflight(root, "val", 1)["errors"] == {code: 1}


@pytest.mark.parametrize(("path", "content", "code"), [
    ("annotations/fixture.json", b"{private", "INVALID_JSON"),
    ("val.json", b"[", "INVALID_JSON"),
    ("annotations/fixture.json", b'{"metadata": {}, "metadata": {}}', "DUPLICATE_JSON_KEY"),
    ("pdfs/fixture.pdf", b"private", "INVALID_PDF"),
])
def test_corrupt_file(fixture, path, content, code):
    root, _ = fixture
    (root / path).write_bytes(content)
    assert docile.preflight(root, "val", 1)["errors"] == {code: 1}


@pytest.mark.parametrize(("key", "value", "code"), [
    ("bbox", [0, 0, 1.1, 1], "INVALID_BBOX"), ("bbox", [0, 0, 0, 1], "INVALID_BBOX"),
    ("bbox", [0, 1, 1, .5], "INVALID_BBOX"), ("bbox", [0, 1], "INVALID_BBOX"),
    ("bbox", [0, False, 1, 1], "INVALID_BBOX"), ("bbox", [0, 0, float("nan"), 1], "INVALID_JSON_NUMBER"),
    ("page", 2, "INVALID_PAGE"), ("page", -1, "INVALID_PAGE"), ("page", False, "INVALID_PAGE"),
    ("line_item_id", None, "INVALID_LINE_ITEM_ID"), ("text", 12, "INVALID_TEXT"),
])
def test_invalid_field(fixture, key, value, code):
    root, data = fixture
    data["line_item_extractions"][0][key] = value
    save(root / "annotations/fixture.json", data)
    assert docile.preflight(root, "val", 1)["errors"] == {code: 1}


@pytest.mark.parametrize("ids,code", [
    (["fixture", "fixture"], "DUPLICATE_DOCUMENT_ID"), (["xyz", "XYZ"], "DUPLICATE_DOCUMENT_ID"),
    (["../other"], "INVALID_DOCUMENT_ID"), (["A:private"], "INVALID_DOCUMENT_ID"),
    (["CON"], "INVALID_DOCUMENT_ID"), (["sub\\file"], "INVALID_DOCUMENT_ID"),
])
def test_index(fixture, ids, code):
    root, _ = fixture
    save(root / "val.json", ids)
    assert docile.preflight(root, "val", 1)["errors"] == {code: 1}


def test_wrong_id_and_page_count(fixture):
    root, data = fixture
    split = docile.DocileSplit(root, "val")
    with pytest.raises(docile.DocileError, match="DOCUMENT_OUTSIDE_SPLIT"):
        split.read("other")
    path = root / "annotations/fixture.json"
    save(path, dict(data, docid="other"))
    with pytest.raises(docile.DocileError, match="DOCUMENT_ID_MISMATCH"):
        split.read("fixture")
    data["metadata"]["page_count"] = 3
    save(path, data)
    with pytest.raises(docile.DocileError, match="PDF_PAGE_MISMATCH"):
        split.read("fixture")


@pytest.mark.parametrize("key", ["pdf_sha256", "annotation_sha256"])
def test_checksum_mismatch(fixture, key):
    root, _ = fixture
    with pytest.raises(docile.DocileError, match="CHECKSUM_MISMATCH"):
        docile.DocileSplit(root, "val").read("fixture", **{key: "0" * 64})


def test_limited_cli_and_empty_split(fixture, monkeypatch, capsys):
    root, _ = fixture
    save(root / "val.json", ["fixture", "unavailable"])
    monkeypatch.setattr(sys, "argv", ["benchmarking", "docile-preflight", "--root", str(root), "--limit", "1"])
    assert main() == 0
    out = capsys.readouterr().out
    result = json.loads(out)
    assert (result["split_size"], result["inspected"], result["valid_documents"]) == (2, 1, 1)
    assert result["coverage"]["lir_fields"] == 3
    assert not any(x in out for x in ["fixture", "sensitive-synthetic-text", "future_type", str(root)])
    assert docile.preflight(root, "val", 2)["errors"] == {"MISSING_PDF": 1}
    save(root / "val.json", [])
    assert docile.preflight(root, "val", 3)["status"] == "EMPTY_SPLIT"


def test_root_and_split_boundaries(tmp_path, fixture):
    root, _ = fixture
    assert docile.preflight(tmp_path, "val", 1)["status"] == "UNAUTHORIZED_ROOT"
    assert docile.preflight(root, "../other", 1)["status"] == "INVALID_SPLIT"


def test_pending_access(tmp_path, monkeypatch):
    root = tmp_path / "absent"
    monkeypatch.setattr(docile, "AUTHORIZED_ROOT", root)
    result = docile.preflight(root, "val", 3)
    assert result["status"] == "ACCESS_PENDING" and result["inspected"] == 0
