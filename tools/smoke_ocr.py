"""Run a real CPU smoke check using a generated image-only invoice and local weights."""

from tempfile import TemporaryFile
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont

from neuroroute.core.config import Settings
from neuroroute.documents.service import parse_upload


if __name__ == "__main__":
    settings = Settings(ocr_device="cpu", ocr_mode="auto")
    with TemporaryFile("w+b") as stream:
        with Image.new("RGB", (1200, 540), "white") as image:
            draw = ImageDraw.Draw(image)
            font = ImageFont.load_default(size=54)
            for y, line in enumerate(("SAMPLE INVOICE", "Invoice 1007", "Total USD 42.50")):
                draw.text((80, 55 + y * 135), line, fill="black", font=font)
            image.save(stream, format="PDF", resolution=200)
        start = perf_counter()
        result = parse_upload(stream, settings)
        elapsed = perf_counter() - start
    page = result.pages[0]
    print(f"{page.ocr_status}, {page.ocr_engine}, {page.ocr_model}, {page.image_size}")
    print(f"{elapsed:.3f} seconds end to end; {page.processing_time_ms} ms page processing")
    print(page.text)
    if page.ocr_status != "succeeded" or page.extraction_method != "ocr" or not page.text_blocks:
        raise SystemExit(1)
