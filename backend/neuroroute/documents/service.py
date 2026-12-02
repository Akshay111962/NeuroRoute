import subprocess
import sys
from typing import BinaryIO

from neuroroute.core.config import Settings
from neuroroute.documents.errors import DocumentRejected, ParseIssue
from neuroroute.documents.ocr.service import apply_ocr
from neuroroute.documents.schemas import OcrMode, ParsedDocument


def parse_upload(stream: BinaryIO, settings: Settings, mode: OcrMode | None = None) -> ParsedDocument:
    """Pass the spool directly to a disposable worker. A timeout kills and reaps it."""
    stream.seek(0)
    try:
        process = subprocess.run(
            [sys.executable, "-m", "neuroroute.documents.parser", str(settings.pdf_max_pages)],
            stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=settings.pdf_timeout_seconds, check=False,
        )
    except subprocess.TimeoutExpired:
        raise DocumentRejected(ParseIssue.PARSE_TIMEOUT) from None
    if process.returncode:
        try:
            issue = ParseIssue(process.returncode)
        except ValueError:
            raise RuntimeError("PDF worker exited unexpectedly") from None
        raise DocumentRejected(issue)
    native = ParsedDocument.model_validate_json(process.stdout)
    return apply_ocr(native, stream, settings, mode or settings.ocr_mode)
