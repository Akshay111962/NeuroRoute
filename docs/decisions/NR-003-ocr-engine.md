# NR-003 decision — Selective local OCR

**Accepted and exercised on CPU · 2026-12-03**

Retain pypdf 7.2.0 for native extraction. Render candidate pages with pypdfium2 5.15.2 and recognize them with PaddleOCR 3.7.0 using the official `PP-OCRv6_small_det` and `PP-OCRv6_small_rec` inference weights. The small pair fits the initial CPU use case. Both models were available and ran locally, so the PP-OCRv5 mobile fallback was unnecessary. [PaddleOCR release](https://github.com/PaddlePaddle/PaddleOCR/releases/tag/v3.7.0) · [Model catalog and Python API](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/OCR.html)

## Runtime and model preparation

The tested system was Windows x64 with Python 3.13.5. A pip dry run resolved the optional dependency group before installation. The environment used PaddlePaddle 3.3.1 CPU, PaddleX 3.7.2, NumPy 2.3.5, Pillow 13.0.0, pypdfium2 5.15.2, and Pydantic 2.13.4. The base application imports the optional ML and renderer libraries only inside the OCR worker. [Paddle installation guide](https://www.paddleocr.ai/main/en/quick_start.html) · [PaddlePaddle wheel](https://pypi.org/project/paddlepaddle/3.3.1/) · [PDFium Python API](https://pypdfium2.readthedocs.io/en/stable/)

Prepare weights once with `tools/prepare_ocr_models.py`. It retrieves the official inference archives, copies the three expected model files into each local directory, and publishes each directory after staging. Requests use explicit local paths with model-source checks disabled. All document parsing, rendering, and inference take place on the host. The first smoke attempt encountered a permission error when PaddlePaddle initialized its user-level dataset cache during import. Granting the service account normal cache access allowed the same model pair to run. GPU selection requires a separately provisioned device-compatible Paddle GPU runtime. GPU execution remains unverified.

## Selection and evidence

| Mode | Page selection |
| --- | --- |
| `auto` (default) | Select pages with no alphanumeric native text, native extraction failures, and potentially incomplete mixed-content pages. |
| `disabled` | Return native results and mark candidate pages as OCR disabled. |
| `force` | Attempt OCR on every page up to the page, time, and raster budgets. |

Native extraction observes PDF painting operations. An inline image or directly referenced image whose transformed area covers at least 20% of the crop box flags a text-bearing page with `POSSIBLE_SCANNED_REGION`. This heuristic can flag decorative backgrounds and miss tiled images, deeply nested forms, clipping, or poor existing OCR layers. A usable small logo can coexist with native text without triggering a render. Force mode is available for ambiguous inputs.

The existing `text`, `status`, `character_count`, and one-based page numbers remain the canonical result. `extracted_text` is a nullable copy of the page text and `extraction_status` mirrors its status. `extraction_method` identifies the source of returned text. A successful OCR page uses one joined sequence of recognized blocks. When a native line is missing or different, `native_text` preserves the original evidence separately and the page is marked partially extracted. The service does not add the two versions together.

Each OCR block contains its observed text, a nullable score, and a nullable `bounding_box` in left, top, right, bottom order. Coordinates are pixels from the top-left of the raster whose width and height appear in `image_size`. Page `ocr_confidence` is the arithmetic mean of available block scores. This is recognition confidence. Financial accuracy requires separate ground truth. Engine/model identity and processing time are returned when available.

`ocr_status` distinguishes `not_needed`, `disabled`, `succeeded`, `unavailable`, `empty`, `failed`, `limit_reached`, and `timeout`. An unsuccessful attempt retains available native text. For example, a forced OCR failure on a readable digital page can still return native text with `ocr_status="failed"`. A scan with no usable text keeps its need for OCR visible.

## Performance and resource boundaries

- Native processing keeps the NR-002 upload, parse, and admission limits. After page selection, a second process reads the retained spool. One PDFium document and one lazily initialized OCR model serve the eligible pages in sequence. Model state is reused across pages within a document. A new document pays its own cold-start cost.
- Render a single page at 300 DPI by default. Check side length and pixel area before allocating its bitmap. The default ceilings are 5,000 pixels per side, 12 million pixels per page, and eight OCR pages per document. Pages beyond budget keep their native result and a warning.
- The BGR array borrows the live bitmap. The worker releases the image and page before moving to the next page. Paddle uses two CPU threads. Orientation classification, unwarping, and text-line orientation correction are disabled. Rotated or distorted scans may require later handling.
- Limit OCR output to 1,024 blocks per page, 4,096 per document, and one million OCR text characters including block separators. The combined canonical document text is also capped at one million characters. No OS-enforced resident-memory ceiling is configured.
- The 90-second default OCR deadline covers the worker's startup, rendering, and inference across the entire selected batch. Complete page records are flushed individually. On timeout the parent stops the worker, retains completed records, and labels unfinished pages. Worker startup and OS cleanup can add wall time beyond the deadline. OCR runs outside the FastAPI event loop; PDFium and Paddle receive no concurrent calls within a worker.
- Worker diagnostics use a separate, discarded stream. The parent removes the request's PaddleX scratch directory after normal completion or timeout. Reusable model weights and the runtime's user cache outlive individual requests.

## Observed smoke result

A synthetic one-page image-only invoice was processed through the document service with default CPU settings. The raster was 1,801 × 810 pixels. The successful attempt took **14.732 seconds end to end** and reported **12,537 ms of page processing**, including first model initialization. The following is the actual recognized text.

```text
SAMPLE INVOICE
Invoice 1007
Total USD 42.50
```

This observation covers one upright synthetic scan. Real-invoice accuracy, numeric error rates, latency distributions, and GPU performance remain unmeasured.
