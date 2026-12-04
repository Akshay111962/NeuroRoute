import hashlib
import io
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Annotated

from pydantic import BeforeValidator, Field
from pydantic_core import to_jsonable_python
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)

from neuroroute.core.contracts import Contract, Text
from neuroroute.invoices.schemas import InvoiceDate
from neuroroute.routing.contracts import exact

Number = Annotated[
    Decimal, BeforeValidator(exact), Field(max_digits=28, decimal_places=10, allow_inf_nan=False)
]
SEED = 8007


class Row(Contract):
    description: Text
    quantity: Number
    unit_price: Number
    tax_rate: Number | None = None
    amount: Number


class Truth(Contract):
    document_id: Text
    vendor_name: Text
    invoice_number: Text
    invoice_date: InvoiceDate
    due_date: InvoiceDate | None
    currency: Text
    subtotal: Number | None
    tax_amount: Number | None
    discount_amount: Number | None
    total_amount: Number
    shipping_charges: Number | None
    line_items: list[Row]
    unannotated: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    optional_fields: list[str] = ["due_date"]
    ambiguous: bool = False
    exclusive: bool = False


def encode(data):
    return json.dumps(
        to_jsonable_python(data), sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
    ).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def generate(index):
    rng = random.Random(SEED + index)
    currency = ["USD", "INR", "JPY", "EUR"][index % 4]
    quantum = Decimal(1) if currency == "JPY" else Decimal("0.01")
    rows = []
    for n in range(1 + index % 4):
        qty = rng.randint(1, 9)
        price = rng.randint(200, 9900) * quantum
        rows.append(
            Row(description=f"Part {chr(65 + n)}", quantity=qty, unit_price=price, amount=price * qty)
        )
    subtotal = sum(r.amount for r in rows)
    rate = (0, 5, 12, 18, 20)[index % 5]
    tax = (subtotal * rate / 100).quantize(quantum, rounding=ROUND_HALF_UP)
    discount, shipping = rng.randint(0, 50) * quantum, rng.randint(0, 30) * quantum
    day = date(2026, 1, 1) + timedelta(days=rng.randrange(250))
    truth = Truth(
        document_id=f"syn-{index:03}",
        vendor_name=rng.choice(["Maple Tools", "Acorn Labs", "Delta Works"]),
        invoice_number=f"REF-{rng.randrange(1000, 9999)}-{index:02}",
        invoice_date=day,
        due_date=day + timedelta(days=30) if index % 5 else None,
        currency=currency,
        subtotal=subtotal,
        tax_amount=tax,
        discount_amount=discount,
        shipping_charges=shipping,
        total_amount=subtotal + tax + shipping - discount,
        line_items=rows,
        exclusive=True,
    )
    headers = [
        f"Invoice Number: {truth.invoice_number}",
        f"Vendor Name: {truth.vendor_name}",
        "Customer Name: Example Buyer",
        f"Invoice Date: {day}",
        f"Currency: {currency}",
    ]
    if truth.due_date:
        headers.append(f"Due Date: {truth.due_date}")
    rng.shuffle(headers)
    headers.insert(0, "Prices exclude tax")
    table = []
    columns = ["Description", "Qty", "Unit price", "Line total"]
    for cells in [columns, *[[r.description, r.quantity, r.unit_price, r.amount] for r in rows]]:
        order = [0, 2, 1, 3] if index % 2 else [0, 1, 2, 3]
        table.append(" | ".join(str(cells[k]) for k in order))
    table.extend(
        [
            f"Subtotal: {subtotal}",
            f"Tax: {tax}",
            f"Discount: {discount}",
            f"Shipping Charges: {shipping}",
            f"Total Amount: {truth.total_amount}",
            "Amount Paid: 0",
            f"Balance Due: {truth.total_amount}",
        ]
    )
    return truth, [headers, table] if index % 6 == 1 else [headers + table], rate


def pdf_bytes(pages, scan=False):
    writer = PdfWriter()
    N = NameObject
    font = DictionaryObject(
        {N("/Type"): N("/Font"), N("/Subtype"): N("/Type1"), N("/BaseFont"): N("/Courier")}
    )
    for lines in pages:
        page = writer.add_blank_page(width=500, height=550)
        stream = DecodedStreamObject()
        if scan:
            from PIL import Image, ImageDraw, ImageFont

            image = Image.new("L", (1500, 1650), 255)
            draw = ImageDraw.Draw(image)
            draw.multiline_text(
                (100, 90), "\n".join(lines), font=ImageFont.load_default(size=38), fill=0, spacing=26
            )
            pixels = DecodedStreamObject()
            pixels.update(
                {
                    N("/Type"): N("/XObject"),
                    N("/Subtype"): N("/Image"),
                    N("/Width"): NumberObject(image.width),
                    N("/Height"): NumberObject(image.height),
                    N("/BitsPerComponent"): NumberObject(8),
                    N("/ColorSpace"): N("/DeviceGray"),
                }
            )
            pixels.set_data(image.tobytes())
            page[N("/Resources")] = DictionaryObject(
                {N("/XObject"): DictionaryObject({N("/Scan"): writer._add_object(pixels.flate_encode())})}
            )
            stream.set_data(b"q 500 0 0 550 0 0 cm /Scan Do Q")
        else:
            page[N("/Resources")] = DictionaryObject({N("/Font"): DictionaryObject({N("/F"): font})})
            text = " T* ".join(f"<{line.encode('ascii').hex()}> Tj" for line in lines)
            stream.set_data(f"BT /F 12 Tf 23 TL 30 515 Td {text} ET".encode())
        page[N("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def freeze(root: Path, version, entries, origin):
    root.mkdir(parents=True, exist_ok=False)
    samples = []
    for i, (truth, pdf, split, metadata) in enumerate(entries):
        if split not in {"dev", "test"}:
            raise ValueError("Invalid split")
        annotation = encode(truth)
        (root / f"{i}.pdf").write_bytes(pdf)
        (root / f"{i}.json").write_bytes(annotation)
        samples.append(
            dict(
                document_id=truth.document_id,
                split=split,
                pdf_sha256=digest(pdf),
                truth_sha256=digest(annotation),
                **metadata,
            )
        )
    manifest = dict(version=version, origin=origin, samples=samples)
    (root / "manifest.json").write_bytes(encode(manifest))
    return manifest


def synthetic(root):
    def entries():
        for i in range(36):
            truth, pages, rate = generate(i)
            scan = i in (7, 24, 35)
            yield (
                truth,
                pdf_bytes(pages, scan),
                "dev" if i < 8 else "test",
                dict(scan=scan, pages=len(pages), tax_rate=rate),
            )

    return freeze(root, f"invoice-v1-seed-{SEED}", entries(), "synthetic")


def import_docile(root, version, samples, *, authorized=False):
    """Samples are (original DocILE PDF path, manually adjudicated Truth, split)."""
    if not authorized:
        raise ValueError("Research access and local processing rights required")

    def entries():
        for path, truth, split in samples:
            if path.stem != truth.document_id:
                raise ValueError("DocILE ID mismatch")
            yield truth, path.read_bytes(), split, {}

    return freeze(root, version, entries(), "docile")


def load(root, split, limit):
    manifest = json.loads((root / "manifest.json").read_bytes())
    ids, hashes, selected = set(), set(), []
    for i, item in enumerate(manifest["samples"]):
        key = item["document_id"]
        if key in ids or item["pdf_sha256"] in hashes:
            raise ValueError("Duplicate sample")
        ids.add(key)
        hashes.add(item["pdf_sha256"])
        if item["split"] != split or len(selected) == limit:
            continue
        path = root / f"{i}.pdf"
        annotation = (root / f"{i}.json").read_bytes()
        if digest(path.read_bytes()) != item["pdf_sha256"] or digest(annotation) != item["truth_sha256"]:
            raise ValueError("Dataset checksum mismatch")
        truth = Truth.model_validate_json(annotation)
        if key != truth.document_id:
            raise ValueError("Ground truth ID mismatch")
        selected.append((path, truth, item))
    if not selected:
        raise ValueError("Empty split")
    return manifest, selected
