"""Inventory items, categories, rental duration types, per-item prices and stock movements.

Every unit of an item is always in exactly one state, and the database enforces
    total = available + rented + damaged + under repair + missing
so stock can never go negative or be counted twice.
"""
import shutil
from pathlib import Path

from .common import (ServiceError, audit, clean, now_text, positive_int, require, required)
from . import settings as settings_svc

STATES = {"available": "available_qty", "rented": "rented_qty", "damaged": "damaged_qty",
          "repair": "repair_qty", "missing": "missing_qty"}
STATE_LABELS = {"available": "Available", "rented": "Rented", "damaged": "Damaged", "repair": "Under Repair",
                "missing": "Missing", "": "-"}
CONDITIONS = ("New", "Good", "Fair", "Needs Service")
ITEM_LATE_MODES = {"default": "Use the general rule (Settings)", **settings_svc.LATE_FEE_MODES}


# ---------------- categories ----------------
def categories(db):
    return db.all("SELECT * FROM categories ORDER BY name")


def add_category(db, name) -> int:
    require(db, "inventory")
    name = required(name, "Category name")
    row = db.one("SELECT id FROM categories WHERE name=?", (name,))
    if row:
        return row["id"]
    with db.transaction():
        cid = db.insert("INSERT INTO categories (name) VALUES (?)", (name,))
        audit(db, "Category added", "categories", cid, name)
    return cid


def rename_category(db, cid, name):
    require(db, "inventory")
    name = required(name, "Category name")
    if db.one("SELECT 1 FROM categories WHERE name=? AND id<>?", (name, cid)):
        raise ServiceError("A category with this name already exists.")
    with db.transaction():
        db.execute("UPDATE categories SET name=? WHERE id=?", (name, cid))


def delete_category(db, cid):
    require(db, "delete")
    if db.value("SELECT COUNT(*) FROM inventory_items WHERE category_id=?", (cid,)):
        raise ServiceError("This category is used by inventory items and cannot be deleted.")
    with db.transaction():
        db.execute("DELETE FROM categories WHERE id=?", (cid,))


# ---------------- rental duration types ----------------
def rate_types(db, active_only=True):
    sql = "SELECT * FROM rental_rate_types" + (" WHERE active=1" if active_only else "") + " ORDER BY sort_order, id"
    return db.all(sql)


def save_rate_type(db, name, unit_minutes, is_custom=False, type_id=None, active=True) -> int:
    """Add or edit a duration type. unit_minutes = length of one period (e.g. 60 for hourly, 1440 for a day)."""
    require(db, "settings")
    name = required(name, "Duration name")
    is_custom = bool(is_custom)
    minutes = 0 if is_custom else positive_int(unit_minutes, "Length of one period (minutes)")
    if db.one("SELECT 1 FROM rental_rate_types WHERE name=? AND id<>?", (name, type_id or 0)):
        raise ServiceError("A duration type with this name already exists.")
    with db.transaction():
        if type_id:
            db.execute("UPDATE rental_rate_types SET name=?, unit_minutes=?, is_custom=?, active=? WHERE id=?",
                       (name, minutes, int(is_custom), int(bool(active)), type_id))
            audit(db, "Duration type changed", "rental_rate_types", type_id, name)
            return type_id
        order = db.value("SELECT COALESCE(MAX(sort_order),0)+1 FROM rental_rate_types")
        tid = db.insert("INSERT INTO rental_rate_types (name, unit_minutes, is_custom, sort_order) VALUES (?,?,?,?)",
                        (name, minutes, int(is_custom), order))
        audit(db, "Duration type added", "rental_rate_types", tid, name)
        return tid


def remove_rate_type(db, type_id):
    """Removes a duration type. If rentals already used it, it is only hidden (history keeps its name)."""
    require(db, "settings")
    used = db.value("SELECT COUNT(*) FROM rental_items WHERE rate_type_id=?", (type_id,))
    with db.transaction():
        if used:
            db.execute("UPDATE rental_rate_types SET active=0 WHERE id=?", (type_id,))
        else:
            db.execute("DELETE FROM rental_rates WHERE rate_type_id=?", (type_id,))
            db.execute("DELETE FROM rental_rate_types WHERE id=?", (type_id,))
        audit(db, "Duration type removed", "rental_rate_types", type_id, "hidden" if used else "deleted")


# ---------------- items ----------------
ITEM_FIELDS = ("name", "category_id", "brand", "model", "serial_no", "barcode", "description", "is_rentable",
               "is_sellable", "purchase_price", "sale_price", "security_deposit", "extra_hour_charge",
               "late_fee_mode", "late_fee_amount", "late_grace_minutes", "low_stock_level", "condition", "status")


def _validated(db, data: dict, item_id=None) -> dict:
    d = {k: data.get(k) for k in ITEM_FIELDS}
    d["name"] = required(d["name"], "Item Name")
    for k in ("brand", "model", "serial_no", "barcode", "description"):
        d[k] = clean(d[k]) if k != "description" else (d[k] or "").strip()
    d["is_rentable"] = 1 if d["is_rentable"] in (None, True, 1, "1") else 0
    d["is_sellable"] = 1 if d["is_sellable"] in (True, 1, "1") else 0
    if not d["is_rentable"] and not d["is_sellable"]:
        raise ServiceError("An item must be available for rent, for sale, or both.")
    for k in ("purchase_price", "sale_price", "security_deposit", "extra_hour_charge", "late_fee_amount"):
        d[k] = int(d[k] or 0)
        if d[k] < 0:
            raise ServiceError(f"{k.replace('_', ' ').title()} cannot be negative.")
    d["late_fee_mode"] = d["late_fee_mode"] or "default"
    if d["late_fee_mode"] not in ITEM_LATE_MODES:
        raise ServiceError("Unknown late fee rule.")
    d["late_grace_minutes"] = -1 if d["late_grace_minutes"] in (None, "") else int(d["late_grace_minutes"])
    d["low_stock_level"] = max(0, int(d["low_stock_level"] or 0))
    d["condition"] = d["condition"] or "Good"
    d["status"] = d["status"] or "Active"
    if d["status"] not in ("Active", "Inactive"):
        raise ServiceError("Status must be Active or Inactive.")
    if d["category_id"] in ("", 0):
        d["category_id"] = None
    if d["serial_no"] and db.one("SELECT 1 FROM inventory_items WHERE serial_no=? AND id<>?",
                                 (d["serial_no"], item_id or 0)):
        raise ServiceError("Another item already has this Serial Number.")
    if d["barcode"] and db.one("SELECT 1 FROM inventory_items WHERE (barcode=? OR code=?) AND id<>?",
                               (d["barcode"], d["barcode"], item_id or 0)):
        raise ServiceError("Another item already uses this barcode.")
    return d


def _save_rates(db, item_id, rates: dict | None):
    """rates = {rate_type_id: price_paisa or None}. None / missing removes that price."""
    if rates is None:
        return
    valid = {r["id"] for r in rate_types(db, active_only=False)}
    for tid, price in rates.items():
        tid = int(tid)
        if tid not in valid:
            raise ServiceError("Unknown duration type.")
        if price is None or price == "":
            db.execute("DELETE FROM rental_rates WHERE item_id=? AND rate_type_id=?", (item_id, tid))
            continue
        price = int(price)
        if price < 0:
            raise ServiceError("Rental price cannot be negative.")
        db.execute("INSERT INTO rental_rates (item_id, rate_type_id, price) VALUES (?,?,?) "
                   "ON CONFLICT(item_id, rate_type_id) DO UPDATE SET price=excluded.price", (item_id, tid, price))


def _store_image(db, item_id, image_source) -> str:
    src = Path(image_source)
    if not src.exists():
        raise ServiceError("The selected picture was not found.")
    if src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        raise ServiceError("Item picture must be PNG, JPG, BMP or WEBP.")
    folder = db.data_dir / "images"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"item_{item_id}{src.suffix.lower()}"
    if src.resolve() != dest.resolve():
        for old in folder.glob(f"item_{item_id}.*"):
            old.unlink(missing_ok=True)
        shutil.copyfile(src, dest)
    return str(dest.relative_to(db.data_dir)).replace("\\", "/")


def add_item(db, data: dict, quantity: int = 0, rates: dict | None = None, image=None) -> int:
    from .common import next_number
    require(db, "inventory")
    d = _validated(db, data)
    qty = positive_int(quantity or 0, "Total Quantity", allow_zero=True)
    with db.transaction():
        code = next_number(db, "item")
        ts = now_text()
        cols = ", ".join(ITEM_FIELDS)
        marks = ", ".join("?" for _ in ITEM_FIELDS)
        item_id = db.insert(f"INSERT INTO inventory_items (code, {cols}, created_at, updated_at) "
                            f"VALUES (?, {marks}, ?, ?)", (code, *[d[k] for k in ITEM_FIELDS], ts, ts))
        if qty:
            move(db, item_id, qty, "", "available", "Opening Stock", notes="Initial quantity")
        _save_rates(db, item_id, rates)
        if image:
            db.execute("UPDATE inventory_items SET image_path=? WHERE id=?", (_store_image(db, item_id, image), item_id))
        audit(db, "Item added", "inventory_items", item_id, f"{code} {d['name']} qty={qty}")
    return item_id


def update_item(db, item_id, data: dict, rates: dict | None = None, image=None, remove_image=False):
    require(db, "inventory")
    item = get_item(db, item_id)
    d = _validated(db, data, item_id)
    with db.transaction():
        sets = ", ".join(f"{k}=?" for k in ITEM_FIELDS)
        db.execute(f"UPDATE inventory_items SET {sets}, updated_at=? WHERE id=?",
                   (*[d[k] for k in ITEM_FIELDS], now_text(), item_id))
        _save_rates(db, item_id, rates)
        if remove_image:
            db.execute("UPDATE inventory_items SET image_path='' WHERE id=?", (item_id,))
        elif image:
            db.execute("UPDATE inventory_items SET image_path=? WHERE id=?", (_store_image(db, item_id, image), item_id))
        audit(db, "Item changed", "inventory_items", item_id, f"{item['code']} {d['name']}")


def item_references(db, item_id) -> int:
    return sum(db.value(sql, (item_id,)) for sql in (
        "SELECT COUNT(*) FROM rental_items WHERE item_id=?", "SELECT COUNT(*) FROM sale_items WHERE item_id=?",
        "SELECT COUNT(*) FROM maintenance WHERE item_id=?", "SELECT COUNT(*) FROM losses WHERE item_id=?"))


def delete_item(db, item_id):
    """Only items never used in a rental, sale, repair or loss can be deleted (history must stay complete)."""
    require(db, "delete")
    item = get_item(db, item_id)
    if item_references(db, item_id):
        raise ServiceError("This item is used in rentals, sales or maintenance records and cannot be deleted. "
                           "Set its Status to Inactive instead.")
    with db.transaction():
        db.execute("DELETE FROM rental_rates WHERE item_id=?", (item_id,))
        db.execute("DELETE FROM inventory_movements WHERE item_id=?", (item_id,))
        db.execute("DELETE FROM inventory_items WHERE id=?", (item_id,))
        audit(db, "Item deleted", "inventory_items", item_id, f"{item['code']} {item['name']}")


def get_item(db, item_id):
    row = db.one("SELECT i.*, c.name AS category FROM inventory_items i LEFT JOIN categories c ON c.id=i.category_id "
                 "WHERE i.id=?", (item_id,))
    if not row:
        raise ServiceError("Item not found.")
    return row


def find_by_code(db, code):
    code = clean(code)
    if not code:
        return None
    return db.one("SELECT * FROM inventory_items WHERE code=? OR (barcode<>'' AND barcode=?) OR "
                  "(serial_no<>'' AND serial_no=?)", (code, code, code))


def item_rates(db, item_id) -> list[dict]:
    """Prices set for this item, in the order of the duration types."""
    return db.all("SELECT t.id AS rate_type_id, t.name, t.unit_minutes, t.is_custom, r.price "
                  "FROM rental_rate_types t JOIN rental_rates r ON r.rate_type_id=t.id AND r.item_id=? "
                  "WHERE t.active=1 ORDER BY t.sort_order, t.id", (item_id,))


def rate_for(db, item_id, rate_type_id):
    return db.one("SELECT price FROM rental_rates WHERE item_id=? AND rate_type_id=?", (item_id, rate_type_id))


def list_items(db, search="", category_id=None, availability="all", status="all", rentable=None, sellable=None):
    """availability: all | available | rented | damaged | repair | missing | out | low"""
    sql = ["SELECT i.*, c.name AS category FROM inventory_items i LEFT JOIN categories c ON c.id=i.category_id WHERE 1=1"]
    p = []
    s = clean(search)
    if s:
        sql.append("AND (i.name LIKE ? OR i.code LIKE ? OR i.brand LIKE ? OR i.model LIKE ? OR i.serial_no LIKE ? "
                   "OR i.barcode = ?)")
        like = f"%{s}%"
        p += [like, like, like, like, like, s]
    if category_id:
        sql.append("AND i.category_id=?")
        p.append(category_id)
    cond = {"available": "i.available_qty>0", "rented": "i.rented_qty>0", "damaged": "i.damaged_qty>0",
            "repair": "i.repair_qty>0", "missing": "i.missing_qty>0", "out": "i.available_qty=0",
            "low": "i.available_qty<=i.low_stock_level AND i.status='Active'"}.get(availability)
    if cond:
        sql.append("AND " + cond)
    if status in ("Active", "Inactive"):
        sql.append("AND i.status=?")
        p.append(status)
    if rentable is not None:
        sql.append("AND i.is_rentable=?")
        p.append(1 if rentable else 0)
    if sellable is not None:
        sql.append("AND i.is_sellable=?")
        p.append(1 if sellable else 0)
    sql.append("ORDER BY i.name, i.code")
    return db.all(" ".join(sql), p)


# ---------------- stock movements ----------------
def move(db, item_id, qty, from_state, to_state, kind, ref_type="", ref_id=None, notes=""):
    """Move `qty` units between states inside the caller's transaction. '' = outside the business
    (new stock coming in, or units leaving: sold / written off)."""
    qty = int(qty)
    if qty <= 0:
        raise ServiceError("Quantity must be more than zero.")
    item = db.one("SELECT * FROM inventory_items WHERE id=?", (item_id,))
    if not item:
        raise ServiceError("Item not found.")
    sets, params = [], []
    if from_state:
        col = STATES[from_state]
        if item[col] < qty:
            raise ServiceError(f"Not enough {STATE_LABELS[from_state].lower()} stock of '{item['name']}': "
                               f"{item[col]} available, {qty} needed.")
        sets.append(f"{col}={col}-?")
        params.append(qty)
    else:
        sets.append("total_qty=total_qty+?")
        params.append(qty)
    if to_state:
        col = STATES[to_state]
        sets.append(f"{col}={col}+?")
        params.append(qty)
    else:
        sets.append("total_qty=total_qty-?")
        params.append(qty)
    db.execute(f"UPDATE inventory_items SET {', '.join(sets)}, updated_at=? WHERE id=?",
               (*params, now_text(), item_id))
    db.execute("INSERT INTO inventory_movements (item_id, moved_at, kind, qty, from_state, to_state, ref_type, ref_id, "
               "notes, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (item_id, now_text(), kind, qty, from_state, to_state, ref_type, ref_id, notes, db.username))


def adjust_stock(db, item_id, action, qty, notes=""):
    """Manual stock adjustment. action: 'Add' (new units) | 'Remove' (correction, from available stock)."""
    require(db, "stock_adjust")
    qty = positive_int(qty, "Quantity")
    notes = required(notes, "Reason") if action == "Remove" else clean(notes)
    item = get_item(db, item_id)
    with db.transaction():
        if action == "Add":
            move(db, item_id, qty, "", "available", "Stock Added", notes=notes)
        elif action == "Remove":
            move(db, item_id, qty, "available", "", "Stock Removed", notes=notes)
        else:
            raise ServiceError("Unknown adjustment.")
        audit(db, f"Stock {action.lower()}", "inventory_items", item_id, f"{item['code']} qty={qty} {notes}")


def movements(db, item_id=None, limit=500):
    if item_id:
        return db.all("SELECT m.*, i.code, i.name FROM inventory_movements m JOIN inventory_items i ON i.id=m.item_id "
                      "WHERE m.item_id=? ORDER BY m.id DESC LIMIT ?", (item_id, limit))
    return db.all("SELECT m.*, i.code, i.name FROM inventory_movements m JOIN inventory_items i ON i.id=m.item_id "
                  "ORDER BY m.id DESC LIMIT ?", (limit,))


def stock_check(db) -> list[str]:
    """Self-test used by tests and Settings > Data check: every item's movement history must add up."""
    problems = []
    for item in db.all("SELECT * FROM inventory_items"):
        bal = {k: 0 for k in STATES}
        total = 0
        for m in db.all("SELECT * FROM inventory_movements WHERE item_id=? ORDER BY id", (item["id"],)):
            if m["from_state"]:
                bal[m["from_state"]] -= m["qty"]
            else:
                total += m["qty"]
            if m["to_state"]:
                bal[m["to_state"]] += m["qty"]
            else:
                total -= m["qty"]
        for state, col in STATES.items():
            if bal[state] != item[col]:
                problems.append(f"{item['code']}: {state} is {item[col]} but history gives {bal[state]}")
        if total != item["total_qty"]:
            problems.append(f"{item['code']}: total is {item['total_qty']} but history gives {total}")
    return problems
