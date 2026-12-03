# NR-005 · Financial validation and evidence verification

## Decision

Validate a completed NR-004 result against canonical NR-002/003 pages from the same recent-document store. Return a separate report. The input and cached pages stay unchanged. No PDF rendering, OCR, provider call, model selection, or durable storage is needed.

The result separates three questions. Is the cited text present? Does its label or table column support the field assignment? Do the financial relationships hold under the supported interpretation? A matching citation cannot detect a recognition error in the underlying OCR. No fuzzy match or model confidence is used as proof.

## Research and compatibility

- [Python Decimal](https://docs.python.org/3/library/decimal.html) supports explicit rounding and quantization. Calculations use a local 256-digit context and operands of at most 60 digits with absolute exponent at most 30. Inputs outside that range cannot be checked.
- [Pydantic v2 validators](https://pydantic.dev/docs/validation/latest/concepts/validators/) support field checks before conversion and model checks after parsing. The route accepts the extraction envelope, rejects floating-point field values, and requires a completed task. Send decimals as strings. Exact integers are also accepted.
- [Babel number utilities](https://babel.pocoo.org/en/latest/api/numbers.html) and the [precision implementation](https://github.com/python-babel/babel/blob/master/babel/numbers.py) distinguish currency precision from formatting. The local probe returned two digits even for an unknown code. Require recognized NR-004 currency markers, consistent codes, and Babel membership before asking for precision.

A pip dry run selected Babel 2.19.0. It is the sole new dependency. Verified installation with Python 3.13.5, Pydantic 2.13.4, FastAPI 0.139.0 and pytest 9.1.0. Existing compatible pins remain in place.

## Evidence and review

Index one-based page lines by Unicode NFC and whitespace. Compare complete cited lines in order, retaining digit characters, separators, signs, and original text. Require a unique location, original OCR boxes if supplied, and an explicit matching label or table cell. Return the canonical source excerpt and available real boxes. A wrapped address can continue onto unlabelled lines on the same page. An amount cannot combine digits across lines.

Invoice number, invoice date, vendor, customer, currency and total are required for verification. Check other observed fields and recognized source headers as well. A reversed due date or negative amounts warrant review. Repeated labels or citations, conflicting currency marks, unsupported formats and incomplete coverage prevent verification. Only fields with passing evidence checks are available for arithmetic.

| Check status | Interpretation |
| --- | --- |
| `PASS` | Supported evidence or comparison within tolerance |
| `WARNING` | Potential conflict or uncertain business meaning |
| `NOT_CHECKABLE` | Necessary evidence, currency, layout or operands unavailable |
| `FAIL` | A supplied page, excerpt, box, label, value or checkable calculation contradicts the source or rule |

Any failure gives `REJECTED`. Otherwise any warning or uncheckable rule gives `REVIEW_REQUIRED`. Both require human review. Only all passes give `VERIFIED`. This is a deliberately strict policy. Incomplete invoices can require review even if every available amount is correct. The report cannot establish authenticity, legal validity, model provenance, or payment authorization.

## Financial rules

Arithmetic requires complete coverage, a recognized layout, consistent currency, verified operands, and no unresolved adjustment. Explicit zero is a valid operand. Missing amounts are never replaced with zero.

| Rule | Calculation and additional prerequisites |
| --- | --- |
| `quantity_times_price` | Quantity × unit price for a distinct aligned row. A nonzero or unresolved line tax rate prevents comparison. |
| `sum_lines` | Sum printed line totals for a single complete net table ending at the subtotal. Require an explicit tax-exclusive statement and all source rows covered. |
| `net_total` | Subtotal + tax + shipping − discount. Require explicit tax exclusion and exactly one of each component between subtotal and total. |
| `unpaid_balance` | Printed total − amount paid, with an explicit balance due and no unresolved adjustments. |

The service rounds each calculated target once using `ROUND_HALF_UP` and the currency quantum. Examples include JPY 1, USD 0.01, and KWD 0.001. The difference is actual minus rounded expected. The inclusive tolerance is the quantum times `NEUROROUTE_VALIDATION_TOLERANCE_MINOR_UNITS` (0–5, default 0). Printed amounts stay unchanged. A failed total check does not identify which operand is wrong. The engine does not independently establish a tax rate or tax liability.

## Supported source example

```text
Prices exclude tax
Invoice Number: INV-7
Vendor Name: Café
Customer Name: Buyer
Invoice Date: 2026-10-23
Due Date: 2026-11-20
Currency: USD
Description | Qty | Unit price | Line total
Widget | 2 | 10.00 | 20.00
Subtotal: 20.00
Tax: 3.00
Discount: 1.00
Shipping Charges: 2.00
Total Amount: 24.00
Amount Paid: 5.00
Balance Due: 19.00
```

Tables use pipes, tabs, or at least two spaces between headed columns. The implementation covers a small English vocabulary. A recognized header must establish each column. Free-form blocks and unknown lines can disable arithmetic. Extra fees, multiple tax components, tax-inclusive pricing, credits, refunds, and ambiguous line discounts need review. The validator does not compute alternate formulas. Complex OCR layouts or other languages can produce many uncheckable results.

## API and limits

Send the entire successful extraction response to `POST /api/v1/invoices/validate`. [Request and response example](../../README.md#validate-an-extraction). A completed report returns HTTP 200 even for a rejected invoice. HTTP 404 indicates an unavailable document, 413 an oversized source, and 422 an invalid envelope. Limits are 100,000 canonical document characters, 100 extracted rows, 2,500 citations and 1,000,000 citation characters. The service trusts the local process and provides no authentication or transaction operations.

Each report contains document and task IDs, outcome, review flag, elapsed milliseconds and checks. A check identifies the rule and path, type, severity, status, reason and review flag. Completed calculations also record currency, tolerance, expected and actual amounts, signed difference and target excerpt. Operand excerpts are available in the corresponding source checks.

## Verification and history

On 2026-12-03, the unchanged backend passed 103 cases in 13.26 s. The final focused run passed 42 in 3.36 s and the complete suite passed 145 in 15.40 s. `pip check` found no broken requirements. The synthetic example above produced 23 passing checks in 6 ms in one local run. This excludes parsing and inference and does not establish production latency or accuracy.

Git base [ecdb099](https://github.com/Akshay111962/NeuroRoute/commit/ecdb099639e439b34054cd4eba983c57ae2b4423) preserves NR-001 through NR-004. The [feature branch history](https://github.com/Akshay111962/NeuroRoute/commits/feature/NR-005-financial-validation) identifies the delivery commit by its subject `feat(NR-005): implement financial validation and evidence verification`.

## Changed files

| Change | Files |
| --- | --- |
| Created | `backend/neuroroute/validation/{__init__,schemas,evidence,financial,service}.py`, `backend/tests/test_validation.py`, this decision, `docs/prompts/NR-005.md` |
| Modified | `backend/neuroroute/api/invoices.py`, `backend/neuroroute/core/config.py`, `backend/tests/test_api.py`, `.env.example`, `pyproject.toml`, `README.md`, and the architecture, roadmap, status, prompt log, and testing strategy under `docs/` |
