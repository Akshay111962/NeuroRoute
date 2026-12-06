"""Conservative conversions for literals already located on a source page."""

import re
from datetime import date, datetime
from decimal import Decimal


NUMBERS = {"subtotal", "tax", "discount", "shipping_charges", "total_amount", "amount_paid",
           "balance_due", "quantity", "unit_price", "tax_rate", "amount"}
SYMBOLS = {"€": "EUR", "₹": "INR", "US$": "USD", "CA$": "CAD", "AU$": "AUD"}
CODES = set("AED AUD BDT BRL CAD CHF CNY CZK DKK EGP EUR GBP HKD HUF IDR ILS INR JPY "
            "KES KRW KWD LKR MAD MXN MYR NGN NOK NPR NZD PHP PKR PLN QAR RON RUB SAR "
            "SEK SGD THB TRY TWD UAH USD VND ZAR".split())
CURRENCY_MARK = r"(?:US\$|CA\$|AU\$|[A-Z]{3}|[€₹$¥£])"


def printed_date(value: str) -> date:
    if re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", value):
        year, month, day = map(int, re.split(r"[-/.]", value))
        return date(year, month, day)
    if re.fullmatch(r"\d{1,2}[-/.]\d{1,2}[-/.]\d{4}", value):
        first, second, year = map(int, re.split(r"[-/.]", value))
        if first <= 12 and second <= 12 and first != second:
            raise ValueError("Ambiguous date order")
        month, day = (second, first) if first > 12 else (first, second)
        return date(year, month, day)
    for pattern in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError("Unsupported date")


def printed_decimal(value: str) -> Decimal:
    value = value.replace("−", "-")
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip()
    value = re.sub(rf"^([+-]?){CURRENCY_MARK}\s*|\s*{CURRENCY_MARK}$", r"\1", value)
    if re.fullmatch(r"[+-]?\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?", value):
        value = re.sub(r"\s", "", value)
    if re.fullmatch(r"[+-]?\d{1,3}[.,]\d{3}", value):
        whole = re.split(r"[.,]", value)[0]
        if int(whole):
            raise ValueError("Ambiguous grouping")
        return Decimal(value.replace(",", "."))
    if re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d+)?", value):
        value = value.replace(",", "")
    elif re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?", value):
        value = value.replace(".", "")
    if not re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", value):
        raise ValueError("Unsupported amount")
    return Decimal(value.replace(",", "."))


def normalize(field: str, raw: str):
    value = raw.strip()
    if field in NUMBERS:
        if field == "tax_rate":
            value = value.removesuffix("%").strip()
        return printed_decimal(value)
    if field in ("invoice_date", "due_date"):
        return printed_date(value)
    if field == "currency":
        code = SYMBOLS.get(value, value.upper())
        if code not in CODES:
            raise ValueError("Ambiguous currency")
        return code
    return value
