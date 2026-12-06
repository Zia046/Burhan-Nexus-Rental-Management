"""Business accounts: income (earned), cash received, receivables, refundable deposits, expenses, profit.

The figures are kept apart on purpose:
  * Rental income  = rental, extension, additional, late and other charges, less discounts (when charged).
  * Recovery income = damage / missing / repair charges billed to customers.
  * Sales income   = completed sales; cost of goods sold = purchase price of the units sold.
  * Profit         = income - cost of goods sold - expenses - stock written off. It is NOT the cash received.
  * Cash           = money actually received / paid. Deposits pass through the cash box but are a liability.
"""
from datetime import timedelta

from . import payments, settings
from .common import CASH_METHOD, DEPOSIT_METHOD, ServiceError, audit, clean, day_range, now_text, parse_d, require

RENTAL_KINDS = ("rental", "extension", "additional", "late", "other", "discount", "cancellation")
RECOVERY_KINDS = ("damage", "missing", "repair")


def _sum(db, sql, params=()):
    return db.value(sql, params, 0) or 0


def income(db, d1, d2=None) -> dict:
    a, b = day_range(d1, d2)
    marks = ",".join("?" * len(RENTAL_KINDS))
    rental = _sum(db, f"SELECT SUM(amount) FROM rental_charges WHERE kind IN ({marks}) AND charged_at BETWEEN ? AND ?",
                  (*RENTAL_KINDS, a, b))
    marks2 = ",".join("?" * len(RECOVERY_KINDS))
    recovery = _sum(db, f"SELECT SUM(amount) FROM rental_charges WHERE kind IN ({marks2}) AND charged_at BETWEEN ? AND ?",
                    (*RECOVERY_KINDS, a, b))
    sales = _sum(db, "SELECT SUM(total) FROM sales WHERE status='Completed' AND sold_at BETWEEN ? AND ?", (a, b))
    cogs = _sum(db, "SELECT SUM(cost_total) FROM sales WHERE status='Completed' AND sold_at BETWEEN ? AND ?", (a, b))
    exp = _sum(db, "SELECT SUM(amount) FROM expenses WHERE voided=0 AND spent_at BETWEEN ? AND ?", (a, b))
    written_off = _sum(db, "SELECT SUM(m.qty * i.purchase_price) FROM inventory_movements m JOIN inventory_items i "
                           "ON i.id=m.item_id WHERE m.kind='Written Off' AND m.moved_at BETWEEN ? AND ?", (a, b))
    total_income = rental + recovery + sales
    gross = total_income - cogs
    return {"rental_income": rental, "recovery_income": recovery, "sales_income": sales, "total_income": total_income,
            "cogs": cogs, "gross_profit": gross, "expenses": exp, "written_off": written_off,
            "net_profit": gross - exp - written_off}


def cash_flow(db, d1, d2=None, method=None) -> dict:
    """Money in and out in the period (all methods, or one method such as 'Cash')."""
    a, b = day_range(d1, d2)
    mf, mp = ("", ()) if not method else (" AND method=?", (method,))
    pay_in = _sum(db, f"SELECT SUM(amount) FROM payments WHERE amount>0 AND method<>? AND paid_at BETWEEN ? AND ?{mf}",
                  (DEPOSIT_METHOD, a, b, *mp))
    pay_out = -_sum(db, f"SELECT SUM(amount) FROM payments WHERE amount<0 AND method<>? AND paid_at BETWEEN ? AND ?{mf}",
                    (DEPOSIT_METHOD, a, b, *mp))
    dep_in = _sum(db, f"SELECT SUM(amount) FROM deposits WHERE kind='Collected' AND entry_at BETWEEN ? AND ?{mf}",
                  (a, b, *mp))
    dep_out = _sum(db, f"SELECT SUM(amount) FROM deposits WHERE kind='Refunded' AND entry_at BETWEEN ? AND ?{mf}",
                   (a, b, *mp))
    exp = _sum(db, f"SELECT SUM(amount) FROM expenses WHERE voided=0 AND spent_at BETWEEN ? AND ?{mf}", (a, b, *mp))
    total_in, total_out = pay_in + dep_in, pay_out + dep_out + exp
    return {"payments_in": pay_in, "refunds_out": pay_out, "deposits_in": dep_in, "deposits_out": dep_out,
            "expenses": exp, "total_in": total_in, "total_out": total_out, "net": total_in - total_out}


def opening_cash(db) -> int:
    return settings.get_int(db, "opening_cash")


def cash_in_hand(db, as_of=None) -> int:
    """Cash method only, from the beginning until the end of `as_of` (default: now)."""
    end = day_range(as_of or now_text())[1]
    f = cash_flow(db, "2000-01-01", end[:10], CASH_METHOD)
    return opening_cash(db) + f["net"]


def deposit_liability(db, as_of=None) -> int:
    end = day_range(as_of or now_text())[1]
    rows = db.all("SELECT kind, SUM(amount) AS amt FROM deposits WHERE entry_at<=? GROUP BY kind", (end,))
    d = {r["kind"]: r["amt"] for r in rows}
    return d.get("Collected", 0) - d.get("Refunded", 0) - d.get("Applied", 0)


def receivables(db) -> dict:
    """Money customers still owe (and money we owe them as credit)."""
    due_r = due_s = credit = 0
    for c in db.all("SELECT id FROM customers"):
        b = payments.customer_balance(db, c["id"])
        due_r += b["rental_due"]
        due_s += b["sale_due"]
        credit += b["credit"]
    return {"rental_due": due_r, "sale_due": due_s, "total_due": due_r + due_s, "customer_credit": credit}


def daily_summary(db, day) -> dict:
    d = parse_d(day).isoformat()
    inc = income(db, d)
    flow = cash_flow(db, d)
    cash = cash_flow(db, d, method=CASH_METHOD)
    a, b = day_range(d)
    return {
        "day": d, **inc, "cash_received": flow["total_in"], "cash_paid": flow["total_out"],
        "cash_flow": flow, "cash_only": cash,
        "opening_cash": cash_in_hand(db, (parse_d(d) - timedelta(days=1)).isoformat()),
        "closing_cash": cash_in_hand(db, d),
        "new_rentals": _sum(db, "SELECT COUNT(*) FROM rentals WHERE issued_at BETWEEN ? AND ? AND status<>'Cancelled'", (a, b)),
        "returns": _sum(db, "SELECT COUNT(*) FROM rental_returns WHERE returned_at BETWEEN ? AND ?", (a, b)),
        "sales_count": _sum(db, "SELECT COUNT(*) FROM sales WHERE sold_at BETWEEN ? AND ? AND status='Completed'", (a, b)),
        "deposits_held": deposit_liability(db, d),
        "closing": db.one("SELECT * FROM day_closings WHERE day=?", (d,)),
    }


def close_day(db, day, counted_cash, notes=""):
    require(db, "reports")
    d = parse_d(day).isoformat()
    expected = cash_in_hand(db, d)
    counted = int(counted_cash)
    if counted < 0:
        raise ServiceError("Counted cash cannot be negative.")
    with db.transaction():
        if db.one("SELECT 1 FROM day_closings WHERE day=?", (d,)):
            raise ServiceError("This day is already closed.")
        db.execute("INSERT INTO day_closings (day, expected_cash, counted_cash, difference, notes, closed_at, closed_by) "
                   "VALUES (?,?,?,?,?,?,?)", (d, expected, counted, counted - expected, clean(notes), now_text(),
                                              db.username))
        audit(db, "Day closed", "day_closings", None, f"{d} expected {expected / 100:.2f} counted {counted / 100:.2f}")


def monthly_summary(db, year: int, month: int) -> dict:
    from calendar import monthrange
    days = monthrange(year, month)[1]
    rows = []
    for d in range(1, days + 1):
        day = f"{year:04d}-{month:02d}-{d:02d}"
        inc = income(db, day)
        flow = cash_flow(db, day)
        rows.append({"day": day, **inc, "cash_in": flow["total_in"], "cash_out": flow["total_out"]})
    first, last = f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{days:02d}"
    return {"rows": rows, "totals": income(db, first, last), "flow": cash_flow(db, first, last)}
