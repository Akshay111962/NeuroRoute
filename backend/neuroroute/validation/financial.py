import re
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext

from babel.numbers import get_currency_precision, is_currency

from neuroroute.invoices.normalize import normalize
from neuroroute.validation.evidence import Source
from neuroroute.validation.schemas import check


ADJUSTMENTS = re.compile(
    r"\b(credit|refund|inclusive|included|deposit|withholding|surcharge|fee|"
    r"rebate|adjustment|rounding|line discount|item discount|reverse charge)\b", re.IGNORECASE
)


def financial_checks(source: Source, values: dict, references: dict, row_indices: list,
                     complete: bool, tolerance_units: int):
    currency = values.get("currency")
    quantum = None
    try:
        codes = {normalize("currency", mark) for mark in source.marks}
    except ValueError:
        codes = set()
    if currency and codes == {currency} and is_currency(currency):
        quantum = Decimal((0, (1,), -get_currency_precision(currency)))
    yield check("consistency", "currency", "currency", "PASS" if quantum else "NOT_CHECKABLE",
                "Consistent currency." if quantum else "Currency is unknown, ambiguous or inconsistent.",
                actual_value=currency)

    adjusted = any(ADJUSTMENTS.search(key) for key in source.keys)
    negative = any(isinstance(value, Decimal) and value < 0 for value in values.values())
    if negative:
        yield check("consistency", "sign", "amounts", "WARNING",
                    "Negative values may represent credits or adjustments. Confirm their meaning.")
    simple = complete and source.closed_layout and not adjusted and not negative
    components = ("tax", "shipping_charges", "discount")
    positions = {name: indices[0] for name, indices in source.headers.items() if len(indices) == 1}
    summary_order = (
        all(name in positions for name in ("subtotal", "total_amount", *components))
        and all(positions["subtotal"] < positions[name] < positions["total_amount"] for name in components)
    )
    # A discount/charge before the subtotal may already be included at row level.
    before_subtotal = any(i < positions.get("subtotal", 0)
                          for name in components for i in source.headers.get(name, ()))
    exclusive = simple and source.tax_exclusive and not before_subtotal

    def compare(rule, target, operands, calculate, safe, condition):
        actual = values.get(target)
        details = dict(actual_value=str(actual) if actual is not None else None, currency=currency,
                       evidence_reference=references.get(target, []))
        if not safe or quantum is None or any(p not in values for p in [target, *operands]):
            return check("financial", rule, target, "NOT_CHECKABLE",
                         "Requires supported currency, verified operands and " + condition + ".", **details)

        inputs = [values[p] for p in operands]
        # Bound intermediate products and sums, independent of the caller's Decimal context.
        if any(len(x.as_tuple().digits) > 60 or abs(x.as_tuple().exponent) > 30
               for x in [actual, *inputs]):
            return check("financial", rule, target, "NOT_CHECKABLE", "Precision limit exceeded.", **details)
        with localcontext(Context(prec=256, rounding=ROUND_HALF_UP)):
            expected = calculate(*inputs).quantize(quantum)
            tolerance = quantum * tolerance_units
            difference = actual - expected
            passed = abs(difference) <= tolerance
        return check("financial", rule, target, "PASS" if passed else "FAIL",
                     "Within tolerance." if passed else "Difference exceeds tolerance.",
                     expected_value=str(expected), tolerance=tolerance, difference=difference, **details)

    amounts = []
    rows_complete = bool(row_indices) and set(row_indices) == source.rows and len(row_indices) == len(source.rows)
    for n, index in enumerate(row_indices):
        prefix = f"line_items[{n}]."
        target = prefix + "amount"
        amounts.append(target)
        row = source.cells.get(index, {})
        # A printed tax rate can affect whether this row's total is net or gross.
        net_row = "tax_rate" not in row or values.get(prefix + "tax_rate") == 0
        valid = simple and not before_subtotal and index is not None and net_row
        operands = [prefix + "quantity", prefix + "unit_price"]
        rows_complete &= valid and all(p in values for p in [target, *operands])
        yield compare("quantity_times_price", target, operands, lambda q, u: q * u, valid,
                      "an aligned row without unresolved adjustments")

    yield compare("sum_lines", "subtotal", amounts, lambda *xs: sum(xs, Decimal(0)),
                  exclusive and rows_complete and source.tables == 1 and source.end_of_table,
                  "a complete net table ending at the subtotal")
    yield compare("net_total", "total_amount", ["subtotal", "tax", "shipping_charges", "discount"],
                  lambda s, t, h, d: s + t + h - d, exclusive and summary_order,
                  "an explicit tax-exclusive summary without other adjustments")
    yield compare("unpaid_balance", "balance_due", ["total_amount", "amount_paid"],
                  lambda total, paid: total - paid, simple,
                  "an unadjusted payment summary")
