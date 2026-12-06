# NR-002 decision — Native PDF text intake

**Accepted · 2026-12-02.** Use pypdf 7.2.0 for reading native text and document information. PyPI listed 7.2.0 as the latest stable release at selection time, with Python 3.10+ support, a Python 3.13 classifier, and a BSD-3-Clause license. The project keeps its Python 3.11 minimum. The base wheel handles the accepted inputs without OCR models or optional crypto dependencies. [Release metadata and license](https://pypi.org/project/pypdf/7.2.0/) · [pypdf documentation](https://pypdf.readthedocs.io/en/stable/)

**Alternatives.** Docling and PaddleOCR are candidates for a later layout or OCR evaluation. PyMuPDF is another candidate for rendering and extraction. NR-002 needs native text and metadata in an existing Python service. The small pure-Python dependency meets that need. Alternative license and distribution terms can be reviewed when an integration is proposed.

## Extraction contract

Use plain extraction to retain the text and whitespace returned by pypdf, including rotated text when supported. Layout mode approximates visual spacing and can omit rotated text by default. PDF fonts and drawing order determine what the reader can recover. The API does not reconstruct tables or validate financial values. [Text extraction options and limitations](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)

Metadata contains available standard string entries from the document info dictionary: Title, Author, Subject, Creator, Producer, CreationDate, and ModDate. Dates retain the PDF's original representation. Every extracted page has its text and Unicode character count. The document count is the sum of page counts.

| Status | Meaning |
| --- | --- |
| `TEXT_EXTRACTED` | A page contains at least one Unicode letter or number. At document level all pages meet this condition. |
| `OCR_REQUIRED` | A readable page contains no alphanumeric native text. At document level all pages meet this condition. Blank, symbol-only, and image-only pages can receive this status. Any extracted characters are retained. |
| `PARTIALLY_EXTRACTED` | At least one page yielded meaningful text and at least one needs OCR or failed. |
| `FAILED` | A page could not be decoded. A document with page failures and no meaningful text gets this status. Whole-request rejections also carry this status with a fixed error code. |

HTTP 200 includes page results for readable PDF structures, even when individual pages fail or need OCR. A page with an existing text layer can still contain images or have inaccurate text. The heuristic does not assess that layer's accuracy.

## Boundaries and operating limits

- Take exactly one multipart file named `file`. Check the PDF signature and parse the structure in strict mode. Ignore the client filename and part MIME type when determining the file format. Reject encrypted PDFs, including ones with an empty password.
- Default limits are 10 MiB and 100 actual pages. The streamed request has an additional 64 KiB allowance for multipart framing; the file itself must fit its configured limit. Two active uploads/parses per API process bound concurrent work. Excess callers can retry after a slot becomes free.
- Pass the temporary file handle to the worker as seekable stdin. This avoids loading a second complete copy of the upload into the API process. The spool is closed on success, rejection, disconnect, or timeout. Upload and worker each get a separate deadline, 15 seconds by default. A worker that exceeds its deadline is killed and reaped.
- Limit declared and selected decoded streams to 16 MiB, cumulative decoding work per stream chain to 64 MiB, and cross-reference stream entries to 100,000. Bound page-tree traversal relative to the page budget. Preserve pypdf's other built-in limits and disable the external JBIG2 decoder. These are parser-level bounds; the worker has no OS-enforced resident-memory quota. [pypdf security guidance](https://pypdf.readthedocs.io/en/stable/user/security.html) · [Parser configuration](https://pypdf.readthedocs.io/en/stable/modules/configuration.html)
- Reject an output above one million text characters or 4,096 characters in a selected metadata field. No partial amount or truncated text is returned when those limits are hit. Worker stderr is discarded, multipart diagnostics use the project's redacting JSON formatter, and HTTP errors carry a fixed code.

| HTTP | Error codes |
| --- | --- |
| 400 | `EMPTY_FILE`, `INVALID_MULTIPART` |
| 408 | `UPLOAD_TIMEOUT` |
| 413 | `LIMIT_EXCEEDED` for file, page, parser, or result budgets |
| 415 | `UNSUPPORTED_MEDIA` for an unsupported request type or missing PDF signature |
| 422 | `ENCRYPTED_PDF`, `INVALID_PDF` (includes zero-page PDFs) |
| 503 | `BUSY` |
| 504 | `PARSE_TIMEOUT` |

Each worker pays Python startup and import costs in exchange for a hard parsing deadline. A single local HTTP run on Windows/Python 3.13.5 processed a 1,062-byte, two-page synthetic PDF in 0.737 seconds, including worker startup. Throughput, peak memory, and real-document accuracy have not been measured.
