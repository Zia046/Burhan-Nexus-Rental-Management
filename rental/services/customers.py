"""Customers: registration (Name, Father Name, CNIC, Mobile, Address), search and duplicate protection."""
import re

from .auth import validate_mobile
from .common import ServiceError, audit, clean, next_number, now_text, require, required

CNIC_RE = re.compile(r"^\d{5}-?\d{7}-?\d$")


def normalize_cnic(cnic) -> str:
    """'3520212345671' / '35202-1234567-1' -> '35202-1234567-1'."""
    raw = clean(cnic).replace(" ", "")
    if not CNIC_RE.match(raw):
        raise ServiceError("CNIC Number must have 13 digits (example: 15101-1234567-1).")
    digits = raw.replace("-", "")
    return f"{digits[:5]}-{digits[5:12]}-{digits[12]}"


def _values(name, father_name, cnic, mobile, address):
    return (required(name, "Customer Name"), clean(father_name), normalize_cnic(cnic), validate_mobile(mobile),
            required(address, "Address"))


def find_duplicate(db, cnic, exclude_id=None):
    try:
        c = normalize_cnic(cnic)
    except ServiceError:
        return None
    return db.one("SELECT * FROM customers WHERE cnic=? AND id<>?", (c, exclude_id or 0))


def add_customer(db, name, father_name, cnic, mobile, address, notes="") -> int:
    require(db, "customers")
    values = _values(name, father_name, cnic, mobile, address)
    dup = find_duplicate(db, values[2])
    if dup:
        raise ServiceError(f"A customer with this CNIC is already registered: {dup['name']} ({dup['code']}). "
                           "Select the existing customer instead.")
    with db.transaction():
        code = next_number(db, "customer")
        ts = now_text()
        cid = db.insert("INSERT INTO customers (code, name, father_name, cnic, mobile, address, notes, created_at, "
                        "updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (code, *values, (notes or "").strip(), ts, ts))
        audit(db, "Customer added", "customers", cid, f"{code} {values[0]}")
    return cid


def update_customer(db, customer_id, name, father_name, cnic, mobile, address, notes=""):
    require(db, "customers")
    get(db, customer_id)
    values = _values(name, father_name, cnic, mobile, address)
    dup = find_duplicate(db, values[2], customer_id)
    if dup:
        raise ServiceError(f"Another customer already has this CNIC: {dup['name']} ({dup['code']}).")
    with db.transaction():
        db.execute("UPDATE customers SET name=?, father_name=?, cnic=?, mobile=?, address=?, notes=?, updated_at=? "
                   "WHERE id=?", (*values, (notes or "").strip(), now_text(), customer_id))
        audit(db, "Customer changed", "customers", customer_id, values[0])


def delete_customer(db, customer_id):
    require(db, "delete")
    c = get(db, customer_id)
    used = sum(db.value(sql, (customer_id,)) for sql in (
        "SELECT COUNT(*) FROM rentals WHERE customer_id=?", "SELECT COUNT(*) FROM sales WHERE customer_id=?",
        "SELECT COUNT(*) FROM payments WHERE customer_id=?"))
    if used:
        raise ServiceError("This customer has transactions and cannot be deleted.")
    with db.transaction():
        db.execute("DELETE FROM customers WHERE id=?", (customer_id,))
        audit(db, "Customer deleted", "customers", customer_id, f"{c['code']} {c['name']}")


def get(db, customer_id):
    row = db.one("SELECT * FROM customers WHERE id=?", (customer_id,))
    if not row:
        raise ServiceError("Customer not found.")
    return row


def search(db, text="", limit=500):
    """Search by name, CNIC (with or without dashes), mobile or customer ID."""
    t = clean(text)
    if not t:
        return db.all("SELECT * FROM customers ORDER BY name LIMIT ?", (limit,))
    like = f"%{t}%"
    digits = re.sub(r"\D", "", t)
    return db.all("SELECT * FROM customers WHERE name LIKE ? OR father_name LIKE ? OR code LIKE ? OR mobile LIKE ? "
                  "OR REPLACE(cnic,'-','') LIKE ? OR REPLACE(REPLACE(mobile,'-',''),' ','') LIKE ? "
                  "ORDER BY name LIMIT ?",
                  (like, like, like, like, f"%{digits or t}%", f"%{digits or t}%", limit))
