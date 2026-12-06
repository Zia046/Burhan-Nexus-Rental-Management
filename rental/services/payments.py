"""Payment ledger, allocations to transactions, refunds, reversals and customer balances.

* Every payment row is permanent (database triggers forbid delete/edit). Mistakes are corrected with a
  Reversal row (negative amount) that points at the original.
* A payment is linked to the rentals / sales it settles through payment_allocations. Money not allocated to
  any transaction is the customer's credit (an advance on account).
* Security deposits are NOT payments: they live in the deposits table (money held, a liability).
  When part of a deposit is used to settle charges, a payment with method 'Security Deposit' is written
  (no cash moves) and the deposit row 'Applied' points at it.
"""
from .common import (CASH_METHOD, DEPOSIT_METHOD, PAYMENT_METHODS, ServiceError, audit, clean, next_number,
                     now_text, require, to_text)

PAYMENT_TYPES = ("Advance", "Partial Payment", "Final Payment", "Additional Payment", "Sale Payment",
                 "Balance Payment", "Refund", "Reversal", "Deposit Adjustment")


# ---------------- balances ----------------
def doc_total(db, doc_type, doc_id) -> int:
    if doc_type == "rental":
        return db.value("SELECT COALESCE(SUM(amount),0) FROM rental_charges WHERE rental_id=?", (doc_id,), 0)
    row = db.one("SELECT total, status FROM sales WHERE id=?", (doc_id,))
    if not row:
        raise ServiceError("Sale not found.")
    return row["total"] if row["status"] == "Completed" else 0


def doc_paid(db, doc_type, doc_id) -> int:
    return db.value("SELECT COALESCE(SUM(amount),0) FROM payment_allocations WHERE doc_type=? AND doc_id=?",
                    (doc_type, doc_id), 0)


def doc_balance(db, doc_type, doc_id) -> int:
    return doc_total(db, doc_type, doc_id) - doc_paid(db, doc_type, doc_id)


def payment_unallocated(db, payment_id) -> int:
    p = db.one("SELECT amount FROM payments WHERE id=?", (payment_id,))
    used = db.value("SELECT COALESCE(SUM(amount),0) FROM payment_allocations WHERE payment_id=?", (payment_id,), 0)
    return p["amount"] - used


def customer_credit(db, customer_id) -> int:
    """Money the customer paid that is not yet set against any transaction (minus refunds)."""
    paid = db.value("SELECT COALESCE(SUM(amount),0) FROM payments WHERE customer_id=?", (customer_id,), 0)
    alloc = db.value("SELECT COALESCE(SUM(a.amount),0) FROM payment_allocations a JOIN payments p ON p.id=a.payment_id "
                     "WHERE p.customer_id=?", (customer_id,), 0)
    return paid - alloc


def outstanding_docs(db, customer_id) -> list[dict]:
    """Rentals and sales of this customer with money still due, oldest first."""
    docs = []
    for r in db.all("SELECT id, rental_no AS number, issued_at AS at FROM rentals WHERE customer_id=? ORDER BY issued_at, id",
                    (customer_id,)):
        bal = doc_balance(db, "rental", r["id"])
        if bal > 0:
            docs.append({"doc_type": "rental", "doc_id": r["id"], "number": r["number"], "at": r["at"],
                         "total": doc_total(db, "rental", r["id"]), "balance": bal})
    for s in db.all("SELECT id, sale_no AS number, sold_at AS at FROM sales WHERE customer_id=? AND status='Completed' "
                    "ORDER BY sold_at, id", (customer_id,)):
        bal = doc_balance(db, "sale", s["id"])
        if bal > 0:
            docs.append({"doc_type": "sale", "doc_id": s["id"], "number": s["number"], "at": s["at"],
                         "total": doc_total(db, "sale", s["id"]), "balance": bal})
    docs.sort(key=lambda d: (d["at"], d["number"]))
    return docs


def customer_balance(db, customer_id) -> dict:
    rentals_due = sum(d["balance"] for d in outstanding_docs(db, customer_id) if d["doc_type"] == "rental")
    sales_due = sum(d["balance"] for d in outstanding_docs(db, customer_id) if d["doc_type"] == "sale")
    credit = customer_credit(db, customer_id)
    overpaid = 0
    for r in db.all("SELECT id FROM rentals WHERE customer_id=?", (customer_id,)):
        b = doc_balance(db, "rental", r["id"])
        if b < 0:
            overpaid += -b
    for s in db.all("SELECT id FROM sales WHERE customer_id=?", (customer_id,)):
        b = doc_balance(db, "sale", s["id"])
        if b < 0:
            overpaid += -b
    return {"rental_due": rentals_due, "sale_due": sales_due, "credit": credit + overpaid,
            "net_due": rentals_due + sales_due - credit - overpaid}


# ---------------- writing ----------------
def _check_method(method):
    method = clean(method) or CASH_METHOD
    if method not in PAYMENT_METHODS and method != DEPOSIT_METHOD:
        raise ServiceError("Choose a payment method.")
    return method


def _allocate(db, payment_id, customer_id, amount, allocations, auto_rest=True):
    """allocations: list of (doc_type, doc_id, amount). Anything left is spread over the customer's oldest
    outstanding transactions when auto_rest, else kept as credit."""
    left = amount
    for doc_type, doc_id, amt in allocations or []:
        amt = int(amt)
        if amt <= 0:
            continue
        if amt > left:
            raise ServiceError("Allocated amounts are more than the payment.")
        bal = doc_balance(db, doc_type, doc_id)
        if amt > bal:
            raise ServiceError("A payment cannot be more than the amount due on the transaction "
                               f"(due: {bal / 100:,.2f}).")
        db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                   (payment_id, doc_type, doc_id, amt))
        left -= amt
    if auto_rest and left > 0 and customer_id:
        for d in outstanding_docs(db, customer_id):
            if left <= 0:
                break
            amt = min(left, d["balance"])
            db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                       (payment_id, d["doc_type"], d["doc_id"], amt))
            left -= amt
    return left


def record_payment(db, customer_id, amount, method="Cash", payment_type="Partial Payment", allocations=None,
                   notes="", paid_at=None, rental_id=None, sale_id=None, auto_rest=True, check=True) -> int:
    """Money received (amount > 0, paisa). Runs inside the caller's transaction if there is one."""
    if check:
        require(db, "payments")
    amount = int(amount)
    if amount <= 0:
        raise ServiceError("Amount must be more than zero.")
    if payment_type not in PAYMENT_TYPES:
        raise ServiceError("Unknown payment type.")
    method = _check_method(method)
    if not customer_id and (auto_rest or not allocations):
        # walk-in sale: the whole amount must go to the sale
        if not allocations or sum(a[2] for a in allocations) != amount:
            raise ServiceError("A payment without a customer must be fully used for the sale.")
    with db.transaction():
        number = next_number(db, "payment")
        pid = db.insert("INSERT INTO payments (payment_no, customer_id, rental_id, sale_id, paid_at, amount, method, "
                        "payment_type, notes, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (number, customer_id, rental_id, sale_id, to_text(paid_at), amount, method, payment_type,
                         (notes or "").strip(), now_text(), db.username))
        _allocate(db, pid, customer_id, amount, allocations, auto_rest)
        audit(db, "Payment received", "payments", pid, f"{number} {amount / 100:.2f} {method} {payment_type}")
    return pid


def apply_credit(db, customer_id, doc_type, doc_id, amount=None):
    """Use the customer's existing credit (unallocated payments) against a transaction."""
    require(db, "payments")
    with db.transaction():
        want = doc_balance(db, doc_type, doc_id) if amount is None else int(amount)
        want = min(want, doc_balance(db, doc_type, doc_id))
        used = 0
        for p in db.all("SELECT id FROM payments WHERE customer_id=? AND amount>0 ORDER BY id", (customer_id,)):
            if used >= want:
                break
            free = payment_unallocated(db, p["id"])
            if free <= 0:
                continue
            amt = min(free, want - used)
            db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                       (p["id"], doc_type, doc_id, amt))
            used += amt
        if used:
            audit(db, "Credit applied", doc_type, doc_id, f"{used / 100:.2f}")
    return used


def release_allocations(db, doc_type, doc_id, reason):
    """When a rental/sale is cancelled, the money paid on it becomes customer credit (negative allocations)."""
    for row in db.all("SELECT payment_id, SUM(amount) AS amt FROM payment_allocations WHERE doc_type=? AND doc_id=? "
                      "GROUP BY payment_id HAVING SUM(amount)<>0", (doc_type, doc_id)):
        db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                   (row["payment_id"], doc_type, doc_id, -row["amt"]))
    audit(db, "Payments released to credit", doc_type, doc_id, reason)


def refund(db, customer_id, amount, method="Cash", notes="", paid_at=None) -> int:
    """Pay back the customer's credit (not deposits - see rentals.refund_deposit)."""
    require(db, "refunds")
    amount = int(amount)
    if amount <= 0:
        raise ServiceError("Refund amount must be more than zero.")
    method = _check_method(method)
    with db.transaction():
        credit = customer_balance(db, customer_id)["credit"]
        if amount > credit:
            raise ServiceError(f"The customer's credit is only {credit / 100:,.2f}. A refund cannot be more.")
        # take back over-payments on cancelled / over-paid transactions first so the credit figure stays exact
        number = next_number(db, "payment")
        pid = db.insert("INSERT INTO payments (payment_no, customer_id, paid_at, amount, method, payment_type, notes, "
                        "created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                        (number, customer_id, to_text(paid_at), -amount, method, "Refund", (notes or "").strip(),
                         now_text(), db.username))
        _unwind_overpaid(db, customer_id, pid, amount)
        audit(db, "Refund paid", "payments", pid, f"{number} {amount / 100:.2f}")
    return pid


def _unwind_overpaid(db, customer_id, refund_payment_id, amount):
    """Transactions paid more than their total (e.g. a discount after payment): record the refund against them."""
    left = amount
    docs = [("rental", r["id"]) for r in db.all("SELECT id FROM rentals WHERE customer_id=?", (customer_id,))]
    docs += [("sale", s["id"]) for s in db.all("SELECT id FROM sales WHERE customer_id=?", (customer_id,))]
    for doc_type, doc_id in docs:
        if left <= 0:
            break
        over = -doc_balance(db, doc_type, doc_id)
        if over > 0:
            amt = min(over, left)
            db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                       (refund_payment_id, doc_type, doc_id, -amt))
            left -= amt


def reverse_payment(db, payment_id, reason):
    """Cancel a wrongly entered payment by a reversal entry. The original stays visible in the ledger."""
    require(db, "refunds")
    reason = clean(reason)
    if not reason:
        raise ServiceError("Write the reason for the reversal.")
    p = db.one("SELECT * FROM payments WHERE id=?", (payment_id,))
    if not p:
        raise ServiceError("Payment not found.")
    if p["amount"] < 0 or p["payment_type"] in ("Reversal", "Refund"):
        raise ServiceError("Only received payments can be reversed.")
    if p["method"] == DEPOSIT_METHOD:
        raise ServiceError("A deposit adjustment cannot be reversed here.")
    if db.one("SELECT 1 FROM payments WHERE reversal_of=?", (payment_id,)):
        raise ServiceError("This payment was already reversed.")
    with db.transaction():
        number = next_number(db, "payment")
        rid = db.insert("INSERT INTO payments (payment_no, customer_id, rental_id, sale_id, paid_at, amount, method, "
                        "payment_type, notes, reversal_of, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (number, p["customer_id"], p["rental_id"], p["sale_id"], now_text(), -p["amount"], p["method"],
                         "Reversal", f"Reversal of {p['payment_no']}: {reason}", payment_id, now_text(), db.username))
        for a in db.all("SELECT doc_type, doc_id, SUM(amount) AS amt FROM payment_allocations WHERE payment_id=? "
                        "GROUP BY doc_type, doc_id HAVING SUM(amount)<>0", (payment_id,)):
            db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                       (rid, a["doc_type"], a["doc_id"], -a["amt"]))
        audit(db, "Payment reversed", "payments", payment_id, f"{p['payment_no']} by {number}: {reason}")
    return rid


# ---------------- reading ----------------
def list_payments(db, d1=None, d2=None, customer_id=None, method=None, search=""):
    from .common import day_range
    sql = ["SELECT p.*, c.name AS customer, c.code AS customer_code, r.rental_no, s.sale_no FROM payments p "
           "LEFT JOIN customers c ON c.id=p.customer_id LEFT JOIN rentals r ON r.id=p.rental_id "
           "LEFT JOIN sales s ON s.id=p.sale_id WHERE 1=1"]
    prm = []
    if d1:
        a, b = day_range(d1, d2 or d1)
        sql.append("AND p.paid_at BETWEEN ? AND ?")
        prm += [a, b]
    if customer_id:
        sql.append("AND p.customer_id=?")
        prm.append(customer_id)
    if method:
        sql.append("AND p.method=?")
        prm.append(method)
    t = clean(search)
    if t:
        sql.append("AND (p.payment_no LIKE ? OR c.name LIKE ? OR r.rental_no LIKE ? OR s.sale_no LIKE ?)")
        prm += [f"%{t}%"] * 4
    sql.append("ORDER BY p.paid_at DESC, p.id DESC")
    return db.all(" ".join(sql), prm)


def allocations_of(db, payment_id):
    return db.all("SELECT a.*, CASE a.doc_type WHEN 'rental' THEN (SELECT rental_no FROM rentals WHERE id=a.doc_id) "
                  "ELSE (SELECT sale_no FROM sales WHERE id=a.doc_id) END AS number FROM payment_allocations a "
                  "WHERE a.payment_id=? ORDER BY a.id", (payment_id,))


def doc_payments(db, doc_type, doc_id):
    """Payments set against one rental/sale, with the part used for it."""
    return db.all("SELECT p.id, p.payment_no, p.paid_at, p.method, p.payment_type, p.notes, SUM(a.amount) AS amount "
                  "FROM payment_allocations a JOIN payments p ON p.id=a.payment_id "
                  "WHERE a.doc_type=? AND a.doc_id=? GROUP BY p.id HAVING SUM(a.amount)<>0 ORDER BY p.paid_at, p.id",
                  (doc_type, doc_id))
