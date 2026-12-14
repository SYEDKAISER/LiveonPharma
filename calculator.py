"""Decimal-accurate GST invoice calculations and Indian currency word formatting."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List


def to_decimal(value: Any, default: str = "0") -> Decimal:
    """Safely convert numeric or string input to Decimal."""
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value).strip())


def fmt_num(value: Any, max_decimals: int = 3) -> str:
    """Format a number without unnecessary trailing zeros (e.g. 22528, 563.2, 419.045)."""
    d = to_decimal(value)
    if d == 0:
        return "0"
    quant = Decimal("1." + "0" * max_decimals) if max_decimals > 0 else Decimal("1")
    rounded = d.quantize(quant, rounding=ROUND_HALF_UP)
    text = format(rounded.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def fmt_rate(value: Any) -> str:
    """Format rate to 2 decimal places (e.g. 563.20, 0.00)."""
    d = to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{d:.2f}"


def fmt_money_summary(value: Any) -> str:
    """Format summary totals without trailing zeros (e.g. 57794.8, 1444.87, 60685)."""
    return fmt_num(value, max_decimals=2)


_ONES = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
]
_TENS = [
    "", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety",
]


def _two_digits(n: int) -> str:
    if n == 0:
        return ""
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return f"{_TENS[tens]} {_ONES[ones]}".strip()


def _three_digits(n: int) -> str:
    if n == 0:
        return ""
    hundreds, rem = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rem:
        parts.append(_two_digits(rem))
    return " ".join(parts)


def number_to_words_inr(amount: Any) -> str:
    """Convert a rupee amount to Indian numbering words: 'Rupees ... Only'."""
    n = int(to_decimal(amount).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if n == 0:
        return "Rupees Zero Only"
    if n < 0:
        return "Minus " + number_to_words_inr(abs(n))

    parts: List[str] = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(f"{_three_digits(crore) if crore < 1000 else number_to_words_bare(crore)} Crore")

    lakh, n = divmod(n, 100_000)
    if lakh:
        parts.append(f"{_two_digits(lakh)} Lakh")

    thousand, n = divmod(n, 1_000)
    if thousand:
        parts.append(f"{_two_digits(thousand)} Thousand")

    if n:
        parts.append(_three_digits(n))

    return f"Rupees {' '.join(parts)} Only"


def number_to_words_bare(n: int) -> str:
    """Helper for crores >= 1000."""
    text = number_to_words_inr(n)
    return text.removeprefix("Rupees ").removesuffix(" Only")


def calculate_line_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """Compute Total, SGST Amount, CGST Amount, and Total Amount for a single line item."""
    qty = to_decimal(item.get("qty"), "0")
    bonus = to_decimal(item.get("bonus"), "0")
    rate = to_decimal(item.get("rate"), "0")
    sgst_rate = to_decimal(item.get("sgst_rate"), "2.5")
    cgst_rate = to_decimal(item.get("cgst_rate"), "2.5")

    taxable_total = (qty * rate).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    sgst_amount = (taxable_total * sgst_rate / Decimal("100")).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    cgst_amount = (taxable_total * cgst_rate / Decimal("100")).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    line_total_amount = (taxable_total + sgst_amount + cgst_amount).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )

    out = dict(item)
    out["qty"] = float(qty)
    out["bonus"] = int(bonus) if bonus == bonus.to_integral_value() else float(bonus)
    out["rate"] = float(rate)
    out["sgst_rate"] = float(sgst_rate)
    out["cgst_rate"] = float(cgst_rate)
    out["line_total"] = float(taxable_total)
    out["sgst_amount"] = float(sgst_amount)
    out["cgst_amount"] = float(cgst_amount)
    out["total_amount"] = float(line_total_amount)
    return out


def calculate_invoice(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute all line items and invoice-level GST totals and rounded Total Value."""
    computed_items = [calculate_line_item(it) for it in items]

    subtotal = sum((to_decimal(it["line_total"]) for it in computed_items), Decimal("0"))
    total_cgst = sum((to_decimal(it["cgst_amount"]) for it in computed_items), Decimal("0"))
    total_sgst = sum((to_decimal(it["sgst_amount"]) for it in computed_items), Decimal("0"))

    subtotal = subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_cgst = total_cgst.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_sgst = total_sgst.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    raw_total = subtotal + total_cgst + total_sgst
    total_value = int(raw_total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    round_off = (Decimal(total_value) - raw_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "items": computed_items,
        "subtotal": float(subtotal),
        "total_cgst": float(total_cgst),
        "total_sgst": float(total_sgst),
        "raw_total": float(raw_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "round_off": float(round_off),
        "total_value": total_value,
        "amount_in_words": number_to_words_inr(total_value),
    }
