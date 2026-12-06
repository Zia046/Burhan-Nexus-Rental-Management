"""Ordinary sales (POS). Sold units leave the inventory through the same stock table as rentals, so an item that
is both rented and sold is never counted twice: only Available units can be sold."""
from . import inventory, payments
from .common import (CASH_METHOD, ServiceError, audit, clean, day_range, next_number, now_text, positive_int,
                     require, to_text, can, minutes_between)
from ..money import mul


def prepare(db, lines, discount=0) -> dict:
    out, subtotal, cost = [], 0, 0
    need = {}
    for ln in lines:
        item = inventory.get_item(db, ln["item_id"])
        if item["status"] != "Active" or not item["is_sellable"]:
            raise ServiceError(f"'{item['name']}' is not for sale. Tick 'Available for sale' in Inventory.")
        qty = positive_int(ln.get("qty"), f"Quantity of '{item['name']}'")
        price = item["sale_price"] if ln.get("unit_price") in (None, "") else int(ln["unit_price"])
        disc = int(ln.get("discount") or 0)
        if price < 0 or disc < 0:
            raise ServiceError("Price and discount cannot be negative.")
        gross = mul(price, qty)
        if disc > gross:
            raise ServiceError(f"Discount on '{item['name']}' is more than its price.")
        need[item["id"]] = need.get(item["id"], 0) + qty
        if need[item["id"]] > item["available_qty"]:
            raise ServiceError(f"Only {item['available_qty']} unit(s) of '{item['name']}' are available.")
        out.append({"item": item, "item_id": item["id"], "qty": qty, "unit_price": price, "discount": disc,
                    "line_total": gross - disc, "unit_cost": item["purchase_price"]})
        subtotal += gross - disc
        cost += mul(item["purchase_price"], qty)
    discount = int(discount or 0)
    if discount < 0 or discount > subtotal:
        raise ServiceError("Invoice discount must be between zero and the subtotal.")
    return {"lines": out, "subtotal": subtotal, "discount": discount, "total": subtotal - discount, "cost": cost}


def create_sale(db, customer_id, lines, discount=0, paid=0, method=CASH_METHOD, sold_at=None, notes="") -> int:
    require(db, "sales")
    if not lines:
        raise ServiceError("Add at least one product.")
    paid = int(paid or 0)
    if paid < 0:
        raise ServiceError("Amount paid cannot be negative.")
    with db.transaction():
        at = to_text(sold_at)
        if sold_at and abs(minutes_between(now_text(), at)) > 10 and not can(db, "edit_datetime"):
            raise ServiceError("You are not allowed to change the sale date and time.")
        if customer_id and not db.one("SELECT 1 FROM customers WHERE id=?", (customer_id,)):
            raise ServiceError("Customer not found.")
        p = prepare(db, lines, discount)
        if paid > p["total"] and not customer_id:
            raise ServiceError("Amount paid is more than the total. Give the change back and enter the total.")
        if paid < p["total"] and not customer_id:
            raise ServiceError("A credit sale needs a customer. Select or add the customer.")
        number = next_number(db, "sale")
        sid = db.insert("INSERT INTO sales (sale_no, customer_id, sold_at, subtotal, discount, total, cost_total, notes, "
                        "created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (number, customer_id, at, p["subtotal"], p["discount"], p["total"], p["cost"],
                         (notes or "").strip(), now_text(), db.username))
        for ln in p["lines"]:
            db.execute("INSERT INTO sale_items (sale_id, item_id, qty, unit_price, discount, line_total, unit_cost) "
                       "VALUES (?,?,?,?,?,?,?)", (sid, ln["item_id"], ln["qty"], ln["unit_price"], ln["discount"],
                                                  ln["line_total"], ln["unit_cost"]))
            inventory.move(db, ln["item_id"], ln["qty"], "available", "", "Sold", "sale", sid, number)
        if paid:
            payments.record_payment(db, customer_id, paid, method, "Sale Payment",
                                    [("sale", sid, min(paid, p["total"]))], f"Payment for {number}", at,
                                    sale_id=sid, check=False)
        audit(db, "Sale", "sales", sid, f"{number} total={p['total'] / 100:.2f}")
    return sid


def cancel_sale(db, sale_id, reason):
    """Stock comes back. Money paid becomes the customer's credit, or (walk-in customer) is refunded in cash."""
    require(db, "cancel")
    reason = clean(reason)
    if not reason:
        raise ServiceError("Write the reason for cancelling.")
    with db.transaction():
        s = get_sale(db, sale_id)
        if s["status"] != "Completed":
            raise ServiceError("This sale is already cancelled.")
        for ln in sale_lines(db, sale_id):
            inventory.move(db, ln["item_id"], ln["qty"], "", "available", "Sale Cancelled", "sale", sale_id, s["sale_no"])
        paid = payments.doc_paid(db, "sale", sale_id)
        db.execute("UPDATE sales SET status='Cancelled', cancelled_at=? WHERE id=?", (now_text(), sale_id))
        if s["customer_id"]:
            payments.release_allocations(db, "sale", sale_id, f"Sale {s['sale_no']} cancelled")
        elif paid:
            number = next_number(db, "payment")
            pid = db.insert("INSERT INTO payments (payment_no, sale_id, paid_at, amount, method, payment_type, notes, "
                            "created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                            (number, sale_id, now_text(), -paid, CASH_METHOD, "Refund",
                             f"Refund for cancelled sale {s['sale_no']}", now_text(), db.username))
            db.execute("INSERT INTO payment_allocations (payment_id, doc_type, doc_id, amount) VALUES (?,?,?,?)",
                       (pid, "sale", sale_id, -paid))
        audit(db, "Sale cancelled", "sales", sale_id, f"{s['sale_no']}: {reason}")


def get_sale(db, sale_id):
    s = db.one("SELECT s.*, c.name AS customer, c.code AS customer_code, c.mobile, c.cnic, c.address FROM sales s "
               "LEFT JOIN customers c ON c.id=s.customer_id WHERE s.id=?", (sale_id,))
    if not s:
        raise ServiceError("Sale not found.")
    return s


def sale_lines(db, sale_id):
    return db.all("SELECT si.*, i.code AS item_code, i.name AS item_name FROM sale_items si "
                  "JOIN inventory_items i ON i.id=si.item_id WHERE si.sale_id=? ORDER BY si.id", (sale_id,))


def details(db, sale_id) -> dict:
    s = get_sale(db, sale_id)
    paid = payments.doc_paid(db, "sale", sale_id)
    return {"sale": s, "lines": sale_lines(db, sale_id), "paid": paid,
            "balance": (s["total"] if s["status"] == "Completed" else 0) - paid,
            "payments": payments.doc_payments(db, "sale", sale_id)}


def list_sales(db, d1=None, d2=None, search="", customer_id=None, status="all"):
    sql = ["SELECT s.*, c.name AS customer FROM sales s LEFT JOIN customers c ON c.id=s.customer_id WHERE 1=1"]
    p = []
    if d1:
        a, b = day_range(d1, d2 or d1)
        sql.append("AND s.sold_at BETWEEN ? AND ?")
        p += [a, b]
    if customer_id:
        sql.append("AND s.customer_id=?")
        p.append(customer_id)
    if status in ("Completed", "Cancelled"):
        sql.append("AND s.status=?")
        p.append(status)
    t = clean(search)
    if t:
        sql.append("AND (s.sale_no LIKE ? OR c.name LIKE ?)")
        p += [f"%{t}%", f"%{t}%"]
    sql.append("ORDER BY s.sold_at DESC, s.id DESC")
    rows = db.all(" ".join(sql), p)
    for r in rows:
        r["paid"] = payments.doc_paid(db, "sale", r["id"])
        r["balance"] = (r["total"] if r["status"] == "Completed" else 0) - r["paid"]
    return rows
