"""Money is stored as whole paisa (integer) so that totals never drift by floating-point rounding.

Services take and return paisa (int). The UI converts with `to_paisa` / `rupees` / `fmt`.
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CURRENCY_SYMBOL = "Rs."     # default; Settings can change the symbol shown (currency_symbol)


class MoneyError(ValueError):
    pass


def to_paisa(value) -> int:
    """'1,250.50' / 1250.5 / Decimal -> 125050. Empty -> 0."""
    if value is None:
        return 0
    if isinstance(value, int) and not isinstance(value, bool):
        return value * 100
    text = str(value).replace(",", "").strip()
    if text == "":
        return 0
    try:
        d = Decimal(text)
    except InvalidOperation as exc:
        raise MoneyError(f"'{value}' is not a valid amount") from exc
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def rupees(paisa: int) -> Decimal:
    return (Decimal(int(paisa or 0)) / 100).quantize(Decimal("0.01"))


def fmt(paisa: int, symbol: str | None = None, decimals: bool = True) -> str:
    """125050 -> 'Rs. 1,250.50' (negative: 'Rs. -1,250.50')."""
    sym = CURRENCY_SYMBOL if symbol is None else symbol
    r = rupees(paisa)
    text = f"{r:,.2f}" if decimals else f"{r:,.0f}"
    return f"{sym} {text}".strip()


def plain(paisa: int) -> str:
    """125050 -> '1,250.50' (no symbol) for tables."""
    return f"{rupees(paisa):,.2f}"


def mul(paisa: int, factor) -> int:
    """paisa x a quantity/duration (may be fractional), rounded half-up to whole paisa."""
    d = Decimal(int(paisa)) * Decimal(str(factor))
    return int(d.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
