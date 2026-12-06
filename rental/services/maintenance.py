"""Damage, repair and maintenance of equipment, and resolution of missing (lost) units.

Units move Available -> Damaged -> Under Repair -> Available (repaired) or out of stock (written off).
Every move is an inventory movement, so the audit trail of each item is complete."""
from . import expenses, inventory
from .common import (ServiceError, audit, clean, now_text, positive_int, require, required, to_text)

STAGE_STATE = {"Damaged": "damaged", "Under Repair": "repair"}


def report_damage(db, item_id, qty, stage="Damaged", description="", damage_at=None) -> int:
    """Equipment found damaged in the shop (not through a rental return)."""
    require(db, "stock_adjust")
    if stage not in STAGE_STATE:
        raise ServiceError("Choose Damaged or Under Repair.")
    qty = positive_int(qty, "Quantity")
    description = required(description, "Damage Description")
    with db.transaction():
        inventory.move(db, item_id, qty, "available", STAGE_STATE[stage], f"Reported {stage}", notes=description)
        mid = db.insert("INSERT INTO maintenance (item_id, qty, stage, damage_at, damage_description, created_at, "
                        "created_by) VALUES (?,?,?,?,?,?,?)",
                        (item_id, qty, stage, to_text(damage_at), description, now_text(), db.username))
        db.execute("UPDATE maintenance SET maintenance_at=? WHERE id=? AND stage='Under Repair'", (now_text(), mid))
        audit(db, "Damage reported", "maintenance", mid, f"item {item_id} x{qty} {stage}")
    return mid


def get(db, mid):
    m = db.one("SELECT m.*, i.name AS item_name, i.code AS item_code, r.rental_no FROM maintenance m "
               "JOIN inventory_items i ON i.id=m.item_id LEFT JOIN rentals r ON r.id=m.rental_id WHERE m.id=?", (mid,))
    if not m:
        raise ServiceError("Maintenance record not found.")
    return m


def _open(db, mid):
    m = get(db, mid)
    if m["status"] != "Open":
        raise ServiceError(f"This record is already {m['status'].lower()}.")
    return m


def send_to_repair(db, mid, repair_details=""):
    require(db, "stock_adjust")
    with db.transaction():
        m = _open(db, mid)
        if m["stage"] != "Damaged":
            raise ServiceError("This item is already under repair.")
        inventory.move(db, m["item_id"], m["qty"], "damaged", "repair", "Sent for Repair", "maintenance", mid)
        db.execute("UPDATE maintenance SET stage='Under Repair', maintenance_at=?, repair_details=? WHERE id=?",
                   (now_text(), clean(repair_details) or m["repair_details"], mid))
        audit(db, "Sent for repair", "maintenance", mid)


def complete_repair(db, mid, repair_details="", repair_cost=0, method="Cash", record_expense=True):
    """Repaired units go back to Available stock. The repair cost is recorded as an expense."""
    require(db, "stock_adjust")
    cost = int(repair_cost or 0)
    if cost < 0:
        raise ServiceError("Repair cost cannot be negative.")
    with db.transaction():
        m = _open(db, mid)
        inventory.move(db, m["item_id"], m["qty"], STAGE_STATE[m["stage"]], "available", "Repaired", "maintenance", mid)
        db.execute("UPDATE maintenance SET status='Repaired', repair_details=?, repair_cost=?, closed_at=?, "
                   "maintenance_at=CASE WHEN maintenance_at='' THEN ? ELSE maintenance_at END WHERE id=?",
                   (clean(repair_details) or m["repair_details"], cost, now_text(), now_text(), mid))
        if cost and record_expense:
            expenses.add_expense(db, f"Repair of {m['item_name']} x{m['qty']}", expenses.REPAIR_CATEGORY, cost,
                                 None, method, clean(repair_details), maintenance_id=mid, check=False)
        audit(db, "Repair completed", "maintenance", mid, f"cost {cost / 100:.2f}")


def write_off(db, mid, reason):
    """Unit cannot be repaired: it leaves the stock (kept in history)."""
    require(db, "stock_adjust")
    reason = required(reason, "Reason")
    with db.transaction():
        m = _open(db, mid)
        inventory.move(db, m["item_id"], m["qty"], STAGE_STATE[m["stage"]], "", "Written Off", "maintenance", mid,
                       reason)
        db.execute("UPDATE maintenance SET status='Written Off', repair_details=?, closed_at=? WHERE id=?",
                   (reason, now_text(), mid))
        audit(db, "Written off", "maintenance", mid, reason)


def list_records(db, status="Open", item_id=None, search=""):
    sql = ["SELECT m.*, i.name AS item_name, i.code AS item_code, r.rental_no FROM maintenance m "
           "JOIN inventory_items i ON i.id=m.item_id LEFT JOIN rentals r ON r.id=m.rental_id WHERE 1=1"]
    p = []
    if status in ("Open", "Repaired", "Written Off"):
        sql.append("AND m.status=?")
        p.append(status)
    if item_id:
        sql.append("AND m.item_id=?")
        p.append(item_id)
    t = clean(search)
    if t:
        sql.append("AND (i.name LIKE ? OR i.code LIKE ? OR m.damage_description LIKE ?)")
        p += [f"%{t}%"] * 3
    sql.append("ORDER BY m.damage_at DESC, m.id DESC")
    return db.all(" ".join(sql), p)


# ---------------- losses (missing units) ----------------
def list_losses(db, status="Open"):
    sql = ("SELECT l.*, i.name AS item_name, i.code AS item_code, i.purchase_price, r.rental_no, c.name AS customer "
           "FROM losses l JOIN inventory_items i ON i.id=l.item_id LEFT JOIN rentals r ON r.id=l.rental_id "
           "LEFT JOIN customers c ON c.id=r.customer_id")
    if status in ("Open", "Found", "Written Off"):
        return db.all(sql + " WHERE l.status=? ORDER BY l.reported_at DESC", (status,))
    return db.all(sql + " ORDER BY l.reported_at DESC")


def resolve_loss(db, loss_id, outcome, notes=""):
    """Authorised adjustment of a missing unit: 'Found' (back to Available) or 'Written Off' (leaves stock)."""
    require(db, "stock_adjust")
    if outcome not in ("Found", "Written Off"):
        raise ServiceError("Choose Found or Written Off.")
    with db.transaction():
        loss = db.one("SELECT * FROM losses WHERE id=?", (loss_id,))
        if not loss or loss["status"] != "Open":
            raise ServiceError("This loss is already resolved.")
        if outcome == "Found":
            inventory.move(db, loss["item_id"], loss["qty"], "missing", "available", "Missing Item Found", "loss",
                           loss_id, clean(notes))
        else:
            inventory.move(db, loss["item_id"], loss["qty"], "missing", "", "Written Off", "loss", loss_id, clean(notes))
        db.execute("UPDATE losses SET status=?, resolved_at=?, notes=notes || ? WHERE id=?",
                   (outcome, now_text(), f" | {clean(notes)}" if clean(notes) else "", loss_id))
        audit(db, f"Loss {outcome.lower()}", "losses", loss_id, clean(notes))
