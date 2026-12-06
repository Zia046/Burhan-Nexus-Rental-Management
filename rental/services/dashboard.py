"""Dashboard figures and alerts - all computed from the database records."""
from datetime import date

from . import accounts, rentals
from .common import day_range, now_text


def figures(db, today=None) -> dict:
    d = (today or date.today()).isoformat()
    a, b = day_range(d)
    inv = db.one("SELECT COUNT(*) AS items, COALESCE(SUM(total_qty),0) AS total, COALESCE(SUM(available_qty),0) AS avail, "
                 "COALESCE(SUM(rented_qty),0) AS rented, COALESCE(SUM(repair_qty),0) AS repair, "
                 "COALESCE(SUM(damaged_qty),0) AS damaged, COALESCE(SUM(missing_qty),0) AS missing "
                 "FROM inventory_items WHERE status='Active'")
    open_rentals = rentals.list_rentals(db, "open")
    overdue = [r for r in open_rentals if r["display_status"] == "Overdue"]
    due_today = [r for r in open_rentals if r["display_status"] == "Due Today"]
    inc = accounts.income(db, d)
    rec = accounts.receivables(db)
    return {
        "total_items": inv["items"], "total_quantity": inv["total"], "available": inv["avail"],
        "rented": inv["rented"], "under_repair": inv["repair"], "damaged": inv["damaged"], "missing": inv["missing"],
        "active_rentals": len(open_rentals), "overdue_rentals": len(overdue), "due_today": len(due_today),
        "today_rentals": db.value("SELECT COUNT(*) FROM rentals WHERE issued_at BETWEEN ? AND ? AND status<>'Cancelled'",
                                  (a, b), 0),
        "today_returns": db.value("SELECT COUNT(*) FROM rental_returns WHERE returned_at BETWEEN ? AND ?", (a, b), 0),
        "today_rental_income": inc["rental_income"] + inc["recovery_income"],
        "today_sales": inc["sales_income"],
        "today_cash_in": accounts.cash_flow(db, d)["total_in"],
        "pending_payments": rec["total_due"],
        "total_customers": db.value("SELECT COUNT(*) FROM customers", (), 0),
        "deposits_held": accounts.deposit_liability(db),
        "overdue": overdue, "due_today_list": due_today,
    }


def recent_rentals(db, limit=8):
    return rentals.list_rentals(db)[:limit]


def recent_sales(db, limit=8):
    from .sales import list_sales
    return list_sales(db)[:limit]


def alerts(db) -> list[dict]:
    """[{level: 'danger'|'warning'|'info', kind, text}] - most important first."""
    out = []
    open_rentals = rentals.list_rentals(db, "open")
    for r in open_rentals:
        if r["display_status"] == "Overdue":
            out.append({"level": "danger", "kind": "Overdue",
                        "text": f"{r['rental_no']} - {r['customer']} ({r['mobile']}): {r['items']} was due "
                                f"{r['expected_return'][:16]}", "rental_id": r["id"]})
    for r in open_rentals:
        if r["display_status"] == "Due Today":
            out.append({"level": "warning", "kind": "Due Today",
                        "text": f"{r['rental_no']} - {r['customer']}: {r['items']} due at {r['expected_return'][11:16]}",
                        "rental_id": r["id"]})
    rec = accounts.receivables(db)
    if rec["total_due"] > 0:
        n = sum(1 for c in db.all("SELECT id FROM customers") if _due(db, c["id"]) > 0)
        out.append({"level": "warning", "kind": "Pending Payments",
                    "text": f"{n} customer(s) owe a total of {rec['total_due'] / 100:,.2f}"})
    for i in db.all("SELECT name, code, repair_qty, damaged_qty FROM inventory_items WHERE repair_qty>0 OR damaged_qty>0"):
        if i["repair_qty"]:
            out.append({"level": "info", "kind": "Under Repair", "text": f"{i['name']} ({i['code']}): {i['repair_qty']} unit(s) under repair"})
        if i["damaged_qty"]:
            out.append({"level": "warning", "kind": "Damaged",
                        "text": f"{i['name']} ({i['code']}): {i['damaged_qty']} damaged unit(s) waiting for action"})
    for i in db.all("SELECT name, code, available_qty, low_stock_level FROM inventory_items WHERE status='Active' "
                    "AND total_qty>0 AND available_qty<=low_stock_level"):
        out.append({"level": "info", "kind": "Low Stock",
                    "text": f"{i['name']} ({i['code']}): only {i['available_qty']} available"})
    losses = db.value("SELECT COALESCE(SUM(qty),0) FROM losses WHERE status='Open'", (), 0)
    if losses:
        out.append({"level": "danger", "kind": "Missing Items",
                    "text": f"{losses} missing unit(s) not yet resolved (Maintenance > Missing Items)"})
    return out


def _due(db, customer_id):
    from .payments import customer_balance
    return customer_balance(db, customer_id)["rental_due"] + customer_balance(db, customer_id)["sale_due"]


def stamp() -> str:
    return now_text()
