import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from neuroroute.documents.schemas import ParsedDocument, SourceEvidence
from neuroroute.invoices.evidence import LABEL_PATTERN, LABELS, source_lines
from neuroroute.invoices.normalize import CURRENCY_MARK, NUMBERS, normalize
from neuroroute.invoices.schemas import InvoiceField
from neuroroute.validation.schemas import check


def canonical(text: str) -> str:
    # NFC preserves distinctions such as superscripts and numerical punctuation.
    return " ".join(unicodedata.normalize("NFC", text).split())


COLUMNS = {"description": "description", "qty": "quantity", "quantity": "quantity",
           "unit price": "unit_price", "tax rate": "tax_rate", "line total": "amount", "amount": "amount"}
EXCLUSIVE = {"tax exclusive", "tax-exclusive", "prices exclude tax", "subtotal excludes tax"}
TITLES = {"invoice", "tax invoice", "credit note", "refund"}
MARKS = re.compile(rf"(?<![a-zA-Z]){CURRENCY_MARK}(?![a-zA-Z])")


@dataclass
class Located:
    reference: SourceEvidence
    index: int
    cells: dict[str, str]


class Source:
    """Index canonical lines once. Recognize simple labels and explicitly headed tables."""

    def __init__(self, document: ParsedDocument):
        self.lines = source_lines(document.pages)
        self.keys = [canonical(line.text) for line in self.lines]
        self.locations = defaultdict(list)
        self.headers = defaultdict(list)
        self.cells = {}
        self.rows = set()
        self.closed_layout = True
        self.tax_exclusive = False
        self.marks = set()
        self.end_of_table = False
        self.tables = 0
        columns = []
        for i, line in enumerate(self.lines):
            key = self.keys[i]
            self.locations[line.page, key].append(i)
            if i and line.page != self.lines[i - 1].page:
                columns = []
            if not key:
                continue
            delimiter = r"\|" if "|" in line.text else r"\t| {2,}"
            parts = [canonical(part) for part in re.split(delimiter, line.text.strip())]
            names = [COLUMNS.get(part.lower()) for part in parts]
            if "amount" in names and "quantity" in names and all(names) and len(names) == len(set(names)):
                self.tables += 1
                columns = names
                continue
            label = LABEL_PATTERN.fullmatch(key)
            if columns and len(parts) == len(columns) and not label:
                self.rows.add(i)
                self.cells[i] = dict(zip(columns, parts))
                raw_prices = [self.cells[i].get(name, "") for name in ("amount", "unit_price")]
                self.record_currency(i, " ".join(raw_prices))
                continue
            if columns and label and LABELS[label[1].lower()] == "subtotal":
                self.end_of_table = True
            columns = []
            if key.lower() in EXCLUSIVE:
                self.tax_exclusive = True
            elif key.lower() in TITLES:
                self.cells[i] = {"invoice_type": key}
            elif label:
                field, raw = LABELS[label[1].lower()], label[2]
                self.headers[field].append(i)
                self.cells[i] = {field: raw}
                if field in NUMBERS:
                    self.record_currency(i, raw)
                elif field == "currency":
                    self.marks.add(raw)
            else:
                self.closed_layout = False

    def record_currency(self, index: int, raw: str) -> None:
        marks = set(MARKS.findall(raw))
        self.marks.update(marks)
        if len(marks) == 1:
            self.cells[index]["currency"] = next(iter(marks))

    def locate(self, ref: SourceEvidence) -> list[Located]:
        parts = [canonical(line) for line in ref.quote.split("\n")]
        found = []
        for i in self.locations.get((ref.page_number, parts[0]), ()):
            end = i + len(parts)
            if self.keys[i:end] != parts or self.lines[end - 1].page != ref.page_number:
                continue
            span = self.lines[i:end]
            boxes = list(dict.fromkeys(line.box for line in span if line.box is not None))
            if ref.bounding_boxes is not None and ref.bounding_boxes != boxes:
                continue
            cells = self.cells.get(i, {})
            if len(parts) > 1:
                # Continuation lines may extend an address, never splice monetary digits.
                cells = {k: " ".join([v, *parts[1:]]) for k, v in cells.items()
                         if k.endswith("_address") and not any(n in self.cells for n in range(i + 1, end))}
            original = SourceEvidence(quote="\n".join(line.text for line in span),
                                      page_number=ref.page_number, bounding_boxes=boxes or None)
            found.append(Located(original, i, cells))
            if len(found) == 2:
                break
        return found


def verify(source: Source, path: str, name: str, field: InvoiceField | None):
    references = []
    indices = set()
    actual = field.value if field else None

    def result(status, reason, expected=None):
        return check("evidence", "source", path, status, reason, evidence_reference=references,
                     actual_value=str(actual) if actual is not None else None,
                     expected_value=str(expected) if expected is not None else None), indices

    if not field or not field.evidence:
        return result("NOT_CHECKABLE", "No supporting source excerpt.")
    issue = None
    for ref in field.evidence:
        if ref.page_number is None:
            issue = "Missing page number."
            continue
        matches = source.locate(ref)
        if not matches:
            return result("FAIL", "The cited page, complete source lines or OCR boxes do not match.")
        if len(matches) > 1:
            issue = "The excerpt occurs more than once on this page."
            continue
        hit = matches[0]
        references.append(hit.reference)
        if hit.index in indices:
            issue = "Repeated citation."
        indices.add(hit.index)
        if name not in hit.cells:
            if hit.cells:
                return result("FAIL", "The source label or column belongs to another field.")
            issue = "No supported label or table column establishes this field."
            continue
        if actual is None:
            continue
        if name in ("quantity", "tax_rate") and MARKS.search(hit.cells[name]):
            issue = "A currency amount cannot establish a quantity or rate."
            continue
        try:
            expected = normalize(name, hit.cells[name])
        except ValueError:
            issue = "Unsupported or ambiguous printed value."
            continue
        if expected != (canonical(actual) if isinstance(actual, str) else actual):
            return result("FAIL", "The complete printed value differs from the extraction.", expected)
    if actual is None:
        return result("WARNING", "The extraction did not resolve this field.")
    if issue:
        return result("NOT_CHECKABLE", issue)
    if len(source.headers.get(name, ())) > 1:
        return result("WARNING", "Repeated or conflicting source labels require review.")
    return result("PASS", "Matched the printed value and its source label or column.")
