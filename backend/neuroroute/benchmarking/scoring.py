from collections import Counter
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from babel.numbers import get_currency_precision, is_currency

from neuroroute.invoices.normalize import CODES
from neuroroute.invoices.schemas import ExtractedInvoiceFields

FIELDS = dict(
    vendor_name="vendor_name",
    invoice_number="invoice_number",
    invoice_date="invoice_date",
    due_date="due_date",
    currency="currency",
    subtotal="subtotal",
    tax_amount="tax",
    discount_amount="discount",
    total_amount="total_amount",
    shipping_charges="shipping_charges",
)
AMOUNTS = {"subtotal", "tax_amount", "discount_amount", "total_amount", "shipping_charges"}


def value(field):
    return field.value if field and field.status == "FOUND" else None


def text(s):
    return " ".join(s.casefold().split())


def score(truth, prediction):
    with localcontext(Context(prec=256, rounding=ROUND_HALF_UP)):
        return evaluate(truth, ExtractedInvoiceFields.model_validate(prediction or {}))


def evaluate(truth, fields):
    code = truth.currency
    known = code in CODES and is_currency(code)
    quantum = Decimal(1).scaleb(-get_currency_precision(code)) if known else None
    same_currency = known and value(fields.currency) == code
    scorable = known and not truth.ambiguous

    def valid_amount(amount):
        return quantum is not None and abs(amount.adjusted()) < 60 and amount.quantize(quantum) == amount

    metrics = {}
    for key, name in FIELDS.items():
        if key in truth.unannotated:
            metrics[key] = "unannotated"
            continue
        expected = getattr(truth, key)
        field = getattr(fields, name)
        actual = value(field)
        if (
            not scorable
            or expected is None
            and key not in truth.optional_fields
            or key in AMOUNTS
            and expected is not None
            and not valid_amount(expected)
        ):
            status = "unscorable"
        elif expected is None:
            status = "correct_absence" if not field or field.status == "NOT_FOUND" else "false_positive"
        elif actual is None:
            status = "missing"
        else:
            matched = actual == expected
            if key == "vendor_name":
                matched = text(actual) == text(expected)
            if key in AMOUNTS:
                matched = matched and same_currency
            status = "correct" if matched else "incorrect"
        metrics[key] = status

    def key(desc, qty, unit, rate, amount):
        return (text(desc) if desc else None, qty, unit, rate, amount)

    expected_rows = Counter(
        key(r.description, r.quantity, r.unit_price, r.tax_rate, r.amount) for r in truth.line_items
    )
    items = [] if "line_items" in truth.unannotated else fields.line_items or []
    predictions = Counter(
        key(value(r.description), value(r.quantity), value(r.unit_price), value(r.tax_rate), value(r.amount))
        for r in items
        if not r.tax_rate or r.tax_rate.status != "AMBIGUOUS"
    )
    scorable &= "unscorable" not in metrics.values() and all(valid_amount(r.amount) for r in truth.line_items)
    matched = sum((expected_rows & predictions).values()) if same_currency and scorable else 0
    missing = len(truth.line_items) - matched
    incorrect = len(items) - matched
    correct = (
        scorable
        and not (missing or incorrect)
        and "correct" in metrics.values()
        and all(s in ("correct", "correct_absence", "unannotated") for s in metrics.values())
    )
    partial = matched > 0 or "correct" in metrics.values()
    grade = "correct" if correct else "partial" if partial else "incorrect"
    arithmetic = None
    operands = [
        value(getattr(fields, k)) for k in ("subtotal", "tax", "shipping_charges", "discount", "total_amount")
    ]
    if truth.exclusive and same_currency and all(x is not None and valid_amount(x) for x in operands):
        s, t, h, d, total = operands
        arithmetic = s + t + h - d == total
        amounts = []
        for r in items:
            qty, price, amount = value(r.quantity), value(r.unit_price), value(r.amount)
            if any(
                x is None or abs(x.adjusted()) > 60 or len(x.as_tuple().digits) > 60
                for x in (qty, price, amount)
            ) or value(r.tax_rate) not in (None, 0):
                continue
            amounts.append(amount)
            arithmetic &= (qty * price).quantize(quantum) == amount
        if items and len(items) == len(amounts) == len(truth.line_items):
            arithmetic &= sum(amounts) == s
        elif arithmetic:
            arithmetic = None
    return dict(
        fields=metrics,
        grade=grade if scorable else "unscorable",
        exact_rows=matched,
        missing_rows=missing,
        incorrect_rows=incorrect,
        arithmetic=arithmetic,
    )
