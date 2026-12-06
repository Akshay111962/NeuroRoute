import os
from importlib.metadata import version
from pathlib import Path

from neuroroute.documents.ocr.base import OcrLimit, OcrUnavailable
from neuroroute.documents.schemas import TextBlock


MODEL = "PP-OCRv6_small"
MAX_BLOCKS_PER_PAGE = 1024


def models_present(root: Path) -> bool:
    return all((root / f"{MODEL}_{kind}" / filename).is_file()
               for kind in ("det", "rec")
               for filename in ("inference.json", "inference.yml", "inference.pdiparams"))


def normalize(result, width: int, height: int) -> list[TextBlock]:
    texts = result["rec_texts"]
    scores, boxes = result.get("rec_scores"), result.get("rec_boxes")
    if len(texts) > MAX_BLOCKS_PER_PAGE:
        raise OcrLimit()
    if any(items is not None and len(items) != len(texts) for items in (scores, boxes)):
        raise ValueError("Unaligned recognition output")
    blocks = []
    for index, text in enumerate(texts):
        if not isinstance(text, str):
            raise ValueError("Invalid recognition text")
        if not text.strip():
            continue
        box = None
        if boxes is not None:
            x1, y1, x2, y2 = (int(value) for value in boxes[index])
            if 0 <= x1 <= x2 <= width and 0 <= y1 <= y2 <= height:
                box = (x1, y1, x2, y2)
        score = float(scores[index]) if scores is not None and scores[index] is not None else None
        blocks.append(TextBlock(text=text, bounding_box=box, confidence=score))
    return blocks


class PaddleEngine:
    model = MODEL

    def __init__(self, root: Path, device: str):
        det, rec = (root / f"{MODEL}_{kind}" for kind in ("det", "rec"))
        if not models_present(root):
            raise OcrUnavailable()
        os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        try:
            from paddleocr import PaddleOCR

            self.pipeline = PaddleOCR(
                text_detection_model_name=det.name, text_detection_model_dir=str(det),
                text_recognition_model_name=rec.name, text_recognition_model_dir=str(rec),
                use_doc_orientation_classify=False, use_doc_unwarping=False,
                use_textline_orientation=False, device=device, cpu_threads=2, enable_mkldnn=False,
            )
            self.engine = f"PaddleOCR {version('paddleocr')}"
        except Exception as exc:
            raise OcrUnavailable() from exc

    def recognize(self, image) -> list[TextBlock]:
        height, width = image.shape[:2]
        results = self.pipeline.predict(image)
        if len(results) != 1:
            raise ValueError("Expected one OCR page")
        return normalize(results[0], width, height)
