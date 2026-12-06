"""Business expenses. An expense is never deleted: a wrong one is voided with a reason (kept in history)."""
from .common import (PAYMENT_METHODS, ServiceError, audit, clean, day_range, next_number, now_text, require,
                     required, to_text)

CATEGORIES = ("Rent", "Salaries", "Electricity", "Fuel", "Transport", "Repairs & Maintenance", "Purchase of Equipment",
              "Office", "Mobile & Internet", "Food & Tea", "Taxes", "Other")
REPAIR_CATEGORY = "Repairs & Maintenance"


def add_expense(db, title, category, amount, spent_at=None, method="Cash", description="", maintenance_id=None,
                check=True) -> int:
    if check:
        require(db, "expenses")
    title = required(title, "Expense Title")
    category = required(category, "Expense Category")
    amount = int(amount or 0)
    if amount <= 0:
        raise ServiceError("Amount must be more than zero.")
    method = clean(method) or "Cash"
    if method not in PAYMENT_METHODS:
        raise ServiceError("Choose a payment method.")
    with db.transaction():
        number = next_number(db, "expense")
        eid = db.insert("INSERT INTO expenses (expense_no, title, category, amount, spent_at, method, description, "
                        "maintenance_id, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (number, title, category, amount, to_text(spent_at), method, (description or "").strip(),
                         maintenance_id, now_text(), db.username))
        audit(db, "Expense added", "expenses", eid, f"{number} {title} {amount / 100:.2f}")
    return eid


def void_expense(db, expense_id, reason):
    require(db, "expenses")
    reason = required(reason, "Reason")
    e = db.one("SELECT * FROM expenses WHERE id=?", (expense_id,))
    if not e:
        raise ServiceError("Expense not found.")
    if e["voided"]:
        raise ServiceError("This expense is already voided.")
    with db.transaction():
        db.execute("UPDATE expenses SET voided=1, void_reason=? WHERE id=?", (reason, expense_id))
        audit(db, "Expense voided", "expenses", expense_id, f"{e['expense_no']}: {reason}")


def list_expenses(db, d1=None, d2=None, category=None, search="", include_voided=True):
    sql, p = ["SELECT * FROM expenses WHERE 1=1"], []
    if d1:
        a, b = day_range(d1, d2 or d1)
        sql.append("AND spent_at BETWEEN ? AND ?")
        p += [a, b]
    if category:
        sql.append("AND category=?")
        p.append(category)
    if not include_voided:
        sql.append("AND voided=0")
    t = clean(search)
    if t:
        sql.append("AND (title LIKE ? OR description LIKE ? OR expense_no LIKE ?)")
        p += [f"%{t}%"] * 3
    sql.append("ORDER BY spent_at DESC, id DESC")
    return db.all(" ".join(sql), p)


def categories(db):
    used = [r["category"] for r in db.all("SELECT DISTINCT category FROM expenses ORDER BY category")]
    return list(dict.fromkeys(list(CATEGORIES) + used))
