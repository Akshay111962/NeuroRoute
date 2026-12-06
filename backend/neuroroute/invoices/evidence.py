import re
from collections import defaultdict
from dataclasses import dataclass
from typing import get_args

from neuroroute.documents.schemas import ParsedPage, SourceEvidence
from neuroroute.invoices.normalize import NUMBERS, normalize
from neuroroute.invoices.schemas import (
    ExtractedInvoiceFields, HeaderField, InvoiceLineItem, InvoiceProposals, ItemField, Proposal,
)
from neuroroute.providers.base import InvalidOutput


@dataclass(frozen=True)
class SourceLine:
    page: int
    text: str
    box: tuple[int, int, int, int] | None = None


def source_lines(pages: list[ParsedPage]) -> list[SourceLine]:
    lines = []
    for page in pages:
        blocks = page.text_blocks
        if page.extraction_method == "ocr" and blocks and page.text == "\n".join(b.text for b in blocks):
            for block in blocks:
                lines.extend(SourceLine(page.page_number, text, block.bounding_box)
                             for text in block.text.split("\n"))
        else:
            lines.extend(SourceLine(page.page_number, text) for text in page.text.split("\n"))
    return lines


# Explicit single-line labels catch swaps and repetitions even if only one
# of two conflicting totals was proposed. Free-form layouts still need review.
LABELS = {name.replace("_", " "): name for name in get_args(HeaderField)}
LABELS.update({
    "invoice no": "invoice_number", "invoice no.": "invoice_number", "invoice #": "invoice_number",
    "sub total": "subtotal", "grand total": "total_amount", "invoice total": "total_amount",
    "total": "total_amount", "tax amount": "tax", "total tax": "tax", "shipping": "shipping_charges",
    "total due": "balance_due", "amount due": "balance_due", "vendor": "vendor_name",
    "customer": "customer_name",
})
LABEL_PATTERN = re.compile(
    r"^\s*(" + "|".join(re.escape(s) for s in sorted(LABELS, key=len, reverse=True))
    + r")(?:\s*:\s*|\s+)(\S.*)$", re.IGNORECASE
)


def locate(proposal: Proposal, lines: list[SourceLine]) -> SourceEvidence | None:
    raw = proposal.value.strip()
    start = proposal.line_id - 1
    span = lines[start:start + raw.count("\n") + 1]
    if not raw or not span or span[0].page != span[-1].page:
        return None
    quote = "\n".join(line.text for line in span)
    # A substring of an identifier, signed number or grouped decimal is not evidence.
    boundary = r"[\w.,+/−-]" if proposal.field in NUMBERS else r"[\w/-]"
    if proposal.field in ("invoice_number", "vendor_tax_id", "customer_tax_id"):
        boundary = r"[\w./-]"
    if proposal.field == "currency":
        boundary = r"[A-Za-z]"
    match = re.search(rf"(?<!{boundary}){re.escape(raw)}(?!{boundary})", quote)
    if not match:
        return None
    if proposal.field in NUMBERS:
        before = quote[:match.start()].rstrip()
        after = quote[match.end():].lstrip()
        if re.search(r"[−\-(]\s*(?:[€₹$¥£]|[A-Z]{3})?$", before):
            return None
        if after.startswith("%") and proposal.field != "tax_rate":
            return None
    boxes = list(dict.fromkeys(line.box for line in span if line.box is not None))
    return SourceEvidence(quote=quote, page_number=span[0].page, bounding_boxes=boxes or None)


def resolve(field: str, observations: list[tuple[str, SourceEvidence]]) -> dict:
    evidence = []
    values = set()
    for raw, excerpt in observations:
        if excerpt not in evidence:
            evidence.append(excerpt)
        try:
            values.add(normalize(field, raw))
        except ValueError:
            values.add(None)
    if not evidence:
        return {"status": "NOT_FOUND", "value": None, "evidence": []}
    if len(values) != 1 or None in values:
        return {"status": "AMBIGUOUS", "value": None, "evidence": evidence}
    return {"status": "FOUND", "value": values.pop(), "evidence": evidence}


def ground(proposals: InvoiceProposals, lines: list[SourceLine]) -> tuple[ExtractedInvoiceFields, list[str]]:
    warnings = set()
    labels = {}
    for number, line in enumerate(lines, 1):
        match = LABEL_PATTERN.fullmatch(line.text)
        if match and line.text.strip().lower() != "tax invoice":
            labels[number] = (LABELS[match[1].lower()], match[2].strip())

    cited = set()

    def collect(batch, header=False):
        groups = defaultdict(list)
        for proposal in batch:
            field = proposal.field
            evidence = locate(proposal, lines)
            label = labels.get(proposal.line_id)
            if header and label and label[0] != field and field not in ("currency", "invoice_type"):
                evidence = None
            if label and label[0] == field and proposal.value.strip().split("\n")[0] not in label[1]:
                evidence = None
            if not header and label and label[0] in NUMBERS:
                evidence = None
            if not evidence:
                warnings.add(f"EVIDENCE_REJECTED:{field}")
                continue
            groups[field].append((proposal.value, evidence))
            if header:
                cited.add((field, proposal.line_id))
        return groups

    headers = collect(proposals.fields, header=True)
    # Compare labelled amounts in full, including signs and space-grouped digits.
    # Other headers can span multiple lines, so check only additional occurrences.
    for number, (field, raw) in labels.items():
        if field not in headers or len(raw) > 1000:
            continue
        if field not in NUMBERS and (field, number) in cited:
            continue
        extra = Proposal[HeaderField](field=field, line_id=number, value=raw)
        evidence = locate(extra, lines)
        if evidence:
            headers[field].append((raw, evidence))

    rows = []
    seen = set()
    for batch in proposals.line_items:
        key = frozenset((p.line_id, p.field, p.value) for p in batch)
        if key in seen:
            continue
        seen.add(key)
        groups = collect(batch)
        if groups:
            rows.append(InvoiceLineItem(**{name: resolve(name, groups[name]) for name in get_args(ItemField)}))
    if not headers and not rows and (proposals.fields or proposals.line_items):
        raise InvalidOutput()
    fields = {name: resolve(name, headers[name]) for name in get_args(HeaderField)}
    return ExtractedInvoiceFields(**fields, line_items=rows or None), sorted(warnings)
