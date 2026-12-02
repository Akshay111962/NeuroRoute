"""Sequential OCR worker. Only complete, bounded page records reach the parent."""

import os
import sys
from contextlib import closing
from time import perf_counter

from neuroroute.core.config import Settings
from neuroroute.documents.ocr.base import OcrEngine, OcrLimit, OcrUnavailable, PageRecognition
from neuroroute.documents.ocr.paddle_adapter import PaddleEngine
from neuroroute.documents.ocr.renderer import render_page


def open_document(stream):
    import pypdfium2 as pdfium
    return pdfium.PdfDocument(stream, autoclose=False)


def recognize_pages(stream, numbers, settings: Settings, *, engine_factory=PaddleEngine,
                    renderer=render_page, opener=open_document):
    try:
        document = opener(stream)
    except (ImportError, OSError):
        for number in numbers:
            yield PageRecognition(page_number=number, status="unavailable")
        return
    except Exception:
        for number in numbers:
            yield PageRecognition(page_number=number, status="failed")
        return
    engine: OcrEngine | None = None
    unavailable = False
    characters = block_count = 0
    with closing(document):
        for number in numbers:
            started = perf_counter()
            result = PageRecognition(page_number=number, status="failed")
            try:
                if unavailable:
                    raise OcrUnavailable()
                with renderer(document, number, settings) as image:
                    if engine is None:
                        engine = engine_factory(settings.ocr_model_root, settings.ocr_device)
                    result.engine, result.model = engine.engine, engine.model
                    height, width = image.shape[:2]
                    result.image_size = (width, height)
                    blocks = engine.recognize(image)
                    characters += sum(len(block.text) + 1 for block in blocks)
                    block_count += len(blocks)
                    if characters > 1_000_000 or block_count > 4096:
                        raise OcrLimit()
                    result.blocks = blocks
                    result.status = "succeeded" if any(c.isalnum() for b in blocks for c in b.text) else "empty"
            except OcrUnavailable:
                unavailable = True
                result.status = "unavailable"
            except OcrLimit:
                result.status = "limit_reached"
            except Exception:
                result.status = "failed"
            result.elapsed_ms = round((perf_counter() - started) * 1000)
            yield result


def main() -> None:
    # Native libraries may print arbitrary diagnostics to either standard stream.
    # Reserve the original output pipe exclusively for JSON records.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        numbers = [int(n) for n in sys.argv[1].split(",")]
        settings = Settings.model_validate_json(sys.argv[2])
        for result in recognize_pages(sys.stdin.buffer, numbers, settings):
            output.write(result.model_dump_json().encode("utf-8") + b"\n")
            output.flush()


if __name__ == "__main__":
    main()
