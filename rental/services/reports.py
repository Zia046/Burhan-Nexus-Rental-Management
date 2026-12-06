"""The 19 business reports. Each returns a Report (title, columns, rows, totals) that the screen shows and that
can be printed or exported to PDF / Excel. Money values in rows are paisa (int); column kind 'money'."""
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import accounts, payments, rentals
from .common import day_range, parse_d, show_d, show_dt


@dataclass
class Report:
    title: str
    period: str
    columns: list            # [(label, kind)] kind: text | money | int | num | dt | d
    rows: list = field(default_factory=list)
    totals: list | None = None
    notes: str = ""


def _period(d1, d2):
    a, b = parse_d(d1), parse_d(d2)
    return show_d(a.isoformat()) if a == b else f"{show_d(a.isoformat())} to {show_d(b.isoformat())}"


def _tot(rows, columns, label="Total"):
    out = []
    for i, (_, kind) in enumerate(columns):
        if kind in ("money", "int", "num") and rows:
            out.append(sum((r[i] or 0) for r in rows))
        else:
            out.append("")
    out[0] = label
    return out


# ---------------- rentals ----------------
def rentals_in_period(db, d1, d2, title="Rental Report"):
    cols = [("Rental ID", "text"), ("Issue Date", "dt"), ("Customer", "text"), ("Mobile", "text"), ("Items", "text"),
            ("Qty", "int"), ("Status", "text"), ("Charges", "money"), ("Paid", "money"), ("Balance", "money")]
    rows = [[r["rental_no"], r["issued_at"], r["customer"], r["mobile"], r["items"], r["total_qty"],
             r["display_status"], r["total"], r["paid"], r["balance"]] for r in rentals.list_rentals(db, "all", d1=d1, d2=d2)]
    return Report(title, _period(d1, d2), cols, rows, _tot(rows, cols))


def daily_rentals(db, d1, d2=None):
    return rentals_in_period(db, d1, d1, "Daily Rental Report")


def weekly_rentals(db, d1, d2=None):
    start = parse_d(d1)
    return rentals_in_period(db, start, start + timedelta(days=6), "Weekly Rental Report")


def monthly_rentals(db, d1, d2=None):
    start = parse_d(d1).replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return rentals_in_period(db, start, end, "Monthly Rental Report")


def _open_rentals_report(db, title, status):
    cols = [("Rental ID", "text"), ("Customer", "text"), ("Mobile", "text"), ("Items", "text"), ("Out Qty", "int"),
            ("Issue Date", "dt"), ("Expected Return", "dt"), ("Status", "text"), ("Charges", "money"),
            ("Advance", "money"), ("Balance", "money")]
    rows = [[r["rental_no"], r["customer"], r["mobile"], r["items"], r["outstanding_qty"], r["issued_at"],
             r["expected_return"], r["display_status"], r["total"], r["advance"], r["balance"]]
            for r in rentals.list_rentals(db, status)]
    return Report(title, f"As of {show_dt(accounts.now_text())}", cols, rows, _tot(rows, cols))


def active_rentals(db, d1=None, d2=None):
    return _open_rentals_report(db, "Active Rentals Report", "open")


def overdue_rentals(db, d1=None, d2=None):
    r = _open_rentals_report(db, "Overdue Rentals Report", "Overdue")
    return r


def returns_report(db, d1, d2):
    a, b = day_range(d1, d2)
    cols = [("Return ID", "text"), ("Returned", "dt"), ("Rental ID", "text"), ("Customer", "text"), ("Item", "text"),
            ("Qty", "int"), ("Condition", "text"), ("Late (hours)", "num"), ("Expected Return", "dt")]
    rows = [[x["return_no"], x["returned_at"], x["rental_no"], x["customer"], x["item_name"], x["qty"], x["condition"],
             round(x["late_minutes"] / 60, 1), x["expected_return_at"]] for x in db.all(
        "SELECT rr.return_no, rr.returned_at, r.rental_no, c.name AS customer, i.name AS item_name, ri.qty, "
        "ri.condition, ri.late_minutes, li.expected_return_at FROM rental_return_items ri "
        "JOIN rental_returns rr ON rr.id=ri.return_id JOIN rentals r ON r.id=rr.rental_id "
        "JOIN customers c ON c.id=r.customer_id JOIN inventory_items i ON i.id=ri.item_id "
        "JOIN rental_items li ON li.id=ri.rental_item_id WHERE rr.returned_at BETWEEN ? AND ? "
        "ORDER BY rr.returned_at, ri.id", (a, b))]
    t = _tot(rows, cols)
    t[7] = ""
    return Report("Rental Return Report", _period(d1, d2), cols, rows, t)


def _item_rows(db, d1, d2):
    a, b = day_range(d1, d2)
    return db.all("SELECT i.id, i.code, i.name, COUNT(DISTINCT li.rental_id) AS times, COALESCE(SUM(li.qty),0) AS qty, "
                  "COALESCE(SUM(li.line_total),0) AS revenue, COALESCE(SUM(li.qty * li.duration_value * "
                  "CASE WHEN li.unit_minutes>0 THEN li.unit_minutes ELSE "
                  "(julianday(li.original_return_at)-julianday(li.start_at))*1440 END),0)/60.0 AS hours "
                  "FROM inventory_items i JOIN rental_items li ON li.item_id=i.id JOIN rentals r ON r.id=li.rental_id "
                  "WHERE r.status<>'Cancelled' AND r.issued_at BETWEEN ? AND ? GROUP BY i.id", (a, b))


def item_wise(db, d1, d2):
    cols = [("Item Code", "text"), ("Item", "text"), ("Rentals", "int"), ("Units Rented", "int"),
            ("Unit-Hours", "num"), ("Rental Charges", "money")]
    rows = [[x["code"], x["name"], x["times"], x["qty"], round(x["hours"], 1), x["revenue"]]
            for x in sorted(_item_rows(db, d1, d2), key=lambda x: x["name"])]
    return Report("Item-wise Rental Report", _period(d1, d2), cols, rows, _tot(rows, cols))


def most_rented(db, d1, d2):
    cols = [("Rank", "int"), ("Item Code", "text"), ("Item", "text"), ("Rentals", "int"), ("Units Rented", "int"),
            ("Rental Charges", "money")]
    data = sorted(_item_rows(db, d1, d2), key=lambda x: (-x["qty"], -x["revenue"]))
    rows = [[i + 1, x["code"], x["name"], x["times"], x["qty"], x["revenue"]] for i, x in enumerate(data)]
    t = _tot(rows, cols)
    t[0] = "Total"
    return Report("Most Rented Items", _period(d1, d2), cols, rows, t)


def customer_wise(db, d1, d2):
    a, b = day_range(d1, d2)
    cols = [("Customer ID", "text"), ("Customer", "text"), ("Mobile", "text"), ("Rentals", "int"),
            ("Charges", "money"), ("Paid", "money"), ("Balance", "money")]
    rows = []
    for c in db.all("SELECT DISTINCT c.* FROM customers c JOIN rentals r ON r.customer_id=c.id "
                    "WHERE r.issued_at BETWEEN ? AND ? ORDER BY c.name", (a, b)):
        rs = rentals.list_rentals(db, "all", d1=d1, d2=d2, customer_id=c["id"])
        rows.append([c["code"], c["name"], c["mobile"], len(rs), sum(r["total"] for r in rs),
                     sum(r["paid"] for r in rs), sum(r["balance"] for r in rs)])
    return Report("Customer-wise Rental Report", _period(d1, d2), cols, rows, _tot(rows, cols))


# ---------------- inventory ----------------
def inventory_report(db, d1=None, d2=None):
    cols = [("Code", "text"), ("Item", "text"), ("Category", "text"), ("Total", "int"), ("Available", "int"),
            ("Rented", "int"), ("Damaged", "int"), ("Repair", "int"), ("Missing", "int"), ("Purchase Price", "money"),
            ("Stock Value", "money"), ("Status", "text")]
    rows = [[i["code"], i["name"], i["category"] or "", i["total_qty"], i["available_qty"], i["rented_qty"],
             i["damaged_qty"], i["repair_qty"], i["missing_qty"], i["purchase_price"],
             i["purchase_price"] * i["total_qty"], i["status"]]
            for i in db.all("SELECT i.*, c.name AS category FROM inventory_items i LEFT JOIN categories c "
                            "ON c.id=i.category_id ORDER BY i.name")]
    t = _tot(rows, cols)
    t[9] = ""
    return Report("Inventory Report", f"As of {show_dt(accounts.now_text())}", cols, rows, t)


def damaged_report(db, d1=None, d2=None):
    cols = [("Item Code", "text"), ("Item", "text"), ("Qty", "int"), ("State", "text"), ("Since", "dt"),
            ("Description", "text"), ("Rental", "text")]
    rows = [[m["item_code"], m["item_name"], m["qty"], m["stage"], m["damage_at"], m["damage_description"],
             m["rental_no"] or ""] for m in db.all(
        "SELECT m.*, i.code AS item_code, i.name AS item_name, r.rental_no FROM maintenance m JOIN inventory_items i "
        "ON i.id=m.item_id LEFT JOIN rentals r ON r.id=m.rental_id WHERE m.status='Open' ORDER BY m.damage_at")]
    rows += [[x["item_code"], x["item_name"], x["qty"], "Missing", x["reported_at"], x["notes"], x["rental_no"] or ""]
             for x in db.all("SELECT l.*, i.code AS item_code, i.name AS item_name, r.rental_no FROM losses l "
                             "JOIN inventory_items i ON i.id=l.item_id LEFT JOIN rentals r ON r.id=l.rental_id "
                             "WHERE l.status='Open' ORDER BY l.reported_at")]
    return Report("Damaged Items Report", f"Unresolved as of {show_dt(accounts.now_text())}", cols, rows,
                  _tot(rows, cols))


def maintenance_report(db, d1, d2):
    a, b = day_range(d1, d2)
    cols = [("Item Code", "text"), ("Item", "text"), ("Qty", "int"), ("Damage Date", "dt"), ("Description", "text"),
            ("Repair Details", "text"), ("Maintenance Date", "dt"), ("Status", "text"), ("Repair Cost", "money")]
    rows = [[m["item_code"], m["item_name"], m["qty"], m["damage_at"], m["damage_description"], m["repair_details"],
             m["maintenance_at"], m["status"] if m["status"] != "Open" else m["stage"], m["repair_cost"]]
            for m in db.all("SELECT m.*, i.code AS item_code, i.name AS item_name FROM maintenance m "
                            "JOIN inventory_items i ON i.id=m.item_id WHERE m.damage_at BETWEEN ? AND ? "
                            "OR m.closed_at BETWEEN ? AND ? ORDER BY m.damage_at", (a, b, a, b))]
    return Report("Maintenance Report", _period(d1, d2), cols, rows, _tot(rows, cols))


# ---------------- money ----------------
def sales_report(db, d1, d2):
    from .sales import list_sales
    cols = [("Sale ID", "text"), ("Date", "dt"), ("Customer", "text"), ("Status", "text"), ("Subtotal", "money"),
            ("Discount", "money"), ("Total", "money"), ("Cost", "money"), ("Paid", "money"), ("Balance", "money")]
    rows = [[s["sale_no"], s["sold_at"], s["customer"] or "Walk-in", s["status"], s["subtotal"], s["discount"],
             s["total"] if s["status"] == "Completed" else 0, s["cost_total"] if s["status"] == "Completed" else 0,
             s["paid"], s["balance"]] for s in list_sales(db, d1, d2)]
    return Report("Sales Report", _period(d1, d2), cols, rows, _tot(rows, cols))


def payment_report(db, d1, d2):
    cols = [("Payment ID", "text"), ("Date", "dt"), ("Customer", "text"), ("For", "text"), ("Type", "text"),
            ("Method", "text"), ("Amount", "money"), ("Notes", "text")]
    rows = []
    for p in payments.list_payments(db, d1, d2):
        doc = ", ".join(a["number"] for a in payments.allocations_of(db, p["id"]) if a["amount"] > 0) or \
            (p["rental_no"] or p["sale_no"] or "On account")
        rows.append([p["payment_no"], p["paid_at"], p["customer"] or "Walk-in", doc, p["payment_type"], p["method"],
                     p["amount"], p["notes"]])
    rows.reverse()
    return Report("Payment Report", _period(d1, d2), cols, rows, _tot(rows, cols),
                  "Negative amounts are refunds or reversals. 'Security Deposit' rows are deposits used to settle "
                  "charges (no cash moved).")


def outstanding_report(db, d1=None, d2=None):
    cols = [("Customer ID", "text"), ("Customer", "text"), ("CNIC", "text"), ("Mobile", "text"),
            ("Rental Due", "money"), ("Sales Due", "money"), ("Credit", "money"), ("Net Due", "money")]
    rows = []
    for c in db.all("SELECT * FROM customers ORDER BY name"):
        b = payments.customer_balance(db, c["id"])
        if b["rental_due"] or b["sale_due"] or b["credit"]:
            rows.append([c["code"], c["name"], c["cnic"], c["mobile"], b["rental_due"], b["sale_due"], b["credit"],
                         b["net_due"]])
    return Report("Outstanding Balances Report", f"As of {show_dt(accounts.now_text())}", cols, rows, _tot(rows, cols))


def expense_report(db, d1, d2):
    from .expenses import list_expenses
    cols = [("Expense ID", "text"), ("Date", "dt"), ("Title", "text"), ("Category", "text"), ("Method", "text"),
            ("Amount", "money"), ("Description", "text")]
    rows = [[e["expense_no"], e["spent_at"], e["title"], e["category"], e["method"], e["amount"], e["description"]]
            for e in reversed(list_expenses(db, d1, d2, include_voided=False))]
    by_cat = {}
    for r in rows:
        by_cat[r[3]] = by_cat.get(r[3], 0) + r[5]
    notes = "By category: " + "; ".join(f"{k}: {v / 100:,.2f}" for k, v in sorted(by_cat.items())) if by_cat else ""
    return Report("Expense Report", _period(d1, d2), cols, rows, _tot(rows, cols), notes)


def profit_loss(db, d1, d2):
    i = accounts.income(db, d1, d2)
    a, b = day_range(d1, d2)
    cols = [("Account", "text"), ("Amount", "money")]
    rows = [["Rental income (incl. extensions, late fees, less discounts)", i["rental_income"]],
            ["Damage / missing / repair charges billed", i["recovery_income"]],
            ["Sales income", i["sales_income"]],
            ["TOTAL INCOME", i["total_income"]],
            ["Less: cost of goods sold", -i["cogs"]],
            ["GROSS PROFIT", i["gross_profit"]]]
    for e in db.all("SELECT category, SUM(amount) AS amt FROM expenses WHERE voided=0 AND spent_at BETWEEN ? AND ? "
                    "GROUP BY category ORDER BY category", (a, b)):
        rows.append([f"Less: expense - {e['category']}", -e["amt"]])
    if i["written_off"]:
        rows.append(["Less: equipment written off (purchase value)", -i["written_off"]])
    rows.append(["NET PROFIT / (LOSS)", i["net_profit"]])
    return Report("Profit and Loss Report", _period(d1, d2), cols, rows, None,
                  "Income is counted when charged, not when paid. Security deposits are not income.")


def cash_flow_report(db, d1, d2):
    from .common import PAYMENT_METHODS
    cols = [("Method", "text"), ("Payments In", "money"), ("Deposits In", "money"), ("Refunds Out", "money"),
            ("Deposits Refunded", "money"), ("Expenses", "money"), ("Net", "money")]
    rows = []
    for m in PAYMENT_METHODS:
        f = accounts.cash_flow(db, d1, d2, m)
        if any(f[k] for k in ("total_in", "total_out")):
            rows.append([m, f["payments_in"], f["deposits_in"], -f["refunds_out"], -f["deposits_out"], -f["expenses"],
                         f["net"]])
    notes = (f"Cash in hand at the end of the period: {accounts.cash_in_hand(db, parse_d(d2).isoformat()) / 100:,.2f}. "
             f"Of this, security deposits held for customers: {accounts.deposit_liability(db, parse_d(d2).isoformat()) / 100:,.2f}.")
    return Report("Cash Flow Report", _period(d1, d2), cols, rows, _tot(rows, cols), notes)


def deposit_report(db, d1=None, d2=None):
    cols = [("Rental ID", "text"), ("Customer", "text"), ("Mobile", "text"), ("Rental Status", "text"),
            ("Collected", "money"), ("Applied to Charges", "money"), ("Refunded", "money"), ("Held", "money")]
    rows = []
    for r in db.all("SELECT DISTINCT r.*, c.name AS customer, c.mobile FROM deposits d JOIN rentals r ON r.id=d.rental_id "
                    "JOIN customers c ON c.id=r.customer_id ORDER BY r.issued_at"):
        s = rentals.deposit_summary(db, r["id"])
        rows.append([r["rental_no"], r["customer"], r["mobile"], rentals.status_of(db, r), s["collected"], s["applied"],
                     s["refunded"], s["held"]])
    return Report("Security Deposit Report", f"As of {show_dt(accounts.now_text())}", cols, rows, _tot(rows, cols),
                  "Held deposits are money owed back to customers (a liability), not income.")


# key: (title, uses dates: 'none' | 'day' | 'range', function)
REPORTS = {
    "daily": ("Daily Rental Report", "day", daily_rentals),
    "weekly": ("Weekly Rental Report", "day", weekly_rentals),
    "monthly": ("Monthly Rental Report", "day", monthly_rentals),
    "active": ("Active Rentals Report", "none", active_rentals),
    "overdue": ("Overdue Rentals Report", "none", overdue_rentals),
    "returns": ("Rental Return Report", "range", returns_report),
    "item_wise": ("Item-wise Rental Report", "range", item_wise),
    "customer_wise": ("Customer-wise Rental Report", "range", customer_wise),
    "most_rented": ("Most Rented Items", "range", most_rented),
    "inventory": ("Inventory Report", "none", inventory_report),
    "damaged": ("Damaged Items Report", "none", damaged_report),
    "maintenance": ("Maintenance Report", "range", maintenance_report),
    "sales": ("Sales Report", "range", sales_report),
    "payments": ("Payment Report", "range", payment_report),
    "outstanding": ("Outstanding Balances Report", "none", outstanding_report),
    "expenses": ("Expense Report", "range", expense_report),
    "profit_loss": ("Profit and Loss Report", "range", profit_loss),
    "cash_flow": ("Cash Flow Report", "range", cash_flow_report),
    "deposits": ("Security Deposit Report", "none", deposit_report),
}


def run(db, key, d1=None, d2=None) -> Report:
    _, _, fn = REPORTS[key]
    d1 = d1 or date.today()
    d2 = d2 or d1
    return fn(db, d1, d2)
