import math
from contextlib import contextmanager

from neuroroute.documents.ocr.base import OcrLimit


@contextmanager
def render_page(document, number, settings):
    """The yielded BGR array borrows its bitmap until the context exits."""
    import pypdfium2 as pdfium

    page = document[number - 1]
    try:
        scale = settings.ocr_dpi / 72
        width, height = (math.ceil(length * scale) for length in page.get_size())
        if min(width, height) < 1 or max(width, height) > settings.ocr_max_dimension:
            raise OcrLimit()
        if width * height > settings.ocr_max_pixels:
            raise OcrLimit()
        bitmap = page.render(scale=scale, force_bitmap_format=pdfium.raw.FPDFBitmap_BGR)
        try:
            yield bitmap.to_numpy()
        finally:
            bitmap.close()
    finally:
        page.close()
