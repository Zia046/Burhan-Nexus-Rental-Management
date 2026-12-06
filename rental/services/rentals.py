"""Rentals: checkout, extensions, (partial) returns, late charges, security deposits, cancellation.

Money owed on a rental = SUM(rental_charges). Money paid = SUM(payment_allocations to the rental).
Stock moves available -> rented only inside the same transaction that saves the rental, so stock is never
reduced for a rental that was not saved, and two users can never issue the same unit (BEGIN IMMEDIATE).
"""
import math

from ..money import mul
from . import inventory, payments, settings
from .common import (CASH_METHOD, DEPOSIT_METHOD, ServiceError, audit, clean, minutes_between, next_number,
                     now, now_text, parse_dt, positive_int, require, to_text, can, add_minutes, day_range)

RETURN_CONDITIONS = ("Good", "Damaged", "Under Repair", "Missing")
CHARGE_LABELS = {"rental": "Rental Charges", "extension": "Extension Charges", "additional": "Additional Charges",
                 "late": "Late Return Charges", "damage": "Damage Charges", "missing": "Missing Items / Accessories",
                 "repair": "Repair Charges", "other": "Other Charges", "discount": "Discount",
                 "cancellation": "Cancellation"}
STATUSES = ("Active", "Due Today", "Overdue", "Partially Returned", "Completed", "Cancelled")
DATETIME_TOLERANCE_MIN = 10       # changing the issue/return time by more than this needs 'edit_datetime'


# ---------------- calculations (pure) ----------------
def line_amount(qty, rate, duration_value, extra_hours=0, extra_hour_rate=0) -> int:
    """qty x duration x rate (+ qty x extra hours x extra hourly charge), in paisa."""
    if qty <= 0 or duration_value <= 0:
        raise ServiceError("Quantity and duration must be more than zero.")
    return mul(rate, qty * duration_value) + mul(extra_hour_rate, qty * (extra_hours or 0))


def expected_return(start, unit_minutes, duration_value, extra_hours=0):
    return add_minutes(start, unit_minutes * float(duration_value) + 60 * float(extra_hours or 0))


def late_rule(db, item) -> dict:
    mode = item["late_fee_mode"] if item["late_fee_mode"] != "default" else settings.get(db, "late_fee_mode")
    if item["late_fee_mode"] != "default":
        amount = item["late_fee_amount"]
        if mode == "per_hour" and not amount:
            amount = item["extra_hour_charge"]
    else:
        amount = settings.get_int(db, "late_fee_amount")
        if mode == "per_hour" and item["extra_hour_charge"]:
            amount = item["extra_hour_charge"]
    grace = item["late_grace_minutes"] if item["late_grace_minutes"] >= 0 else settings.get_int(db, "late_grace_minutes")
    return {"mode": mode, "amount": amount, "grace": grace}


def late_charge_for(rule: dict, line: dict, qty: int, returned_at) -> tuple[int, int]:
    """(late_minutes, charge) for returning `qty` units of a rental line at `returned_at`.

    Within the grace period nothing is charged. After it, the whole late time counts, rounded up to whole
    periods (hours / days / the line's own rental period, depending on the rule)."""
    late = minutes_between(line["expected_return_at"], returned_at)
    if late <= 0:
        return 0, 0
    if late <= rule["grace"] or rule["mode"] == "none" or qty <= 0:
        return late, 0
    if rule["mode"] == "same_rate":
        unit = line["unit_minutes"] or max(1, minutes_between(line["start_at"], line["original_return_at"]))
        periods = math.ceil(late / unit)
        return late, mul(line["rate"], qty * periods)
    unit = 60 if rule["mode"] == "per_hour" else 1440
    return late, mul(rule["amount"], qty * math.ceil(late / unit))


def _check_datetime_change(db, when, label):
    if when is None or when == "":
        return now_text()
    text = to_text(when)
    if abs(minutes_between(now_text(), text)) > DATETIME_TOLERANCE_MIN and not can(db, "edit_datetime"):
        raise ServiceError(f"You are not allowed to change the {label}. Ask an administrator.")
    return text


def _charge(db, rental_id, kind, amount, description="", ref_type="", ref_id=None, at=None):
    if amount == 0:
        return
    db.execute("INSERT INTO rental_charges (rental_id, kind, amount, description, ref_type, ref_id, charged_at, "
               "created_by) VALUES (?,?,?,?,?,?,?,?)",
               (rental_id, kind, int(amount), description, ref_type, ref_id, to_text(at), db.username))


# ---------------- checkout ----------------
def prepare_line(db, line: dict, issued_at) -> dict:
    """Validate one rental line and fill in rate, expected return and total.

    line keys: item_id, qty, rate_type_id, duration_value, rate (optional override, paisa),
               start_at (optional), expected_return_at (needed for Custom), extra_hours (optional)."""
    item = inventory.get_item(db, line["item_id"])
    if item["status"] != "Active" or not item["is_rentable"]:
        raise ServiceError(f"'{item['name']}' is not available for rent.")
    qty = positive_int(line.get("qty"), f"Quantity of '{item['name']}'")
    rt = db.one("SELECT * FROM rental_rate_types WHERE id=? AND active=1", (line.get("rate_type_id"),))
    if not rt:
        raise ServiceError(f"Choose the rental duration for '{item['name']}'.")
    start = parse_dt(line.get("start_at") or issued_at)
    extra_hours = float(line.get("extra_hours") or 0)
    if extra_hours < 0:
        raise ServiceError("Extra hours cannot be negative.")
    price = inventory.rate_for(db, item["id"], rt["id"])
    rate = line.get("rate")
    if rate is None or rate == "":
        if price is None:
            raise ServiceError(f"No {rt['name']} price is set for '{item['name']}'. Set it in Inventory, or type the rate.")
        rate = price["price"]
    rate = int(rate)
    if rate < 0:
        raise ServiceError("Rental rate cannot be negative.")
    if rt["is_custom"]:
        if not line.get("expected_return_at"):
            raise ServiceError(f"Enter the return date and time for the custom rental of '{item['name']}'.")
        ret = parse_dt(line["expected_return_at"])
        if ret <= start:
            raise ServiceError("The expected return must be after the start time.")
        value, unit = 1.0, minutes_between(start, ret)
    else:
        try:
            value = float(line.get("duration_value") or 1)
        except ValueError:
            raise ServiceError("Duration must be a number.") from None
        if value <= 0:
            raise ServiceError("Duration must be more than zero.")
        unit = rt["unit_minutes"]
        ret = expected_return(start, unit, value, extra_hours)
        if line.get("expected_return_at"):           # operator corrected the time by hand
            ret = parse_dt(line["expected_return_at"])
            if ret <= start:
                raise ServiceError("The expected return must be after the start time.")
    xrate = item["extra_hour_charge"] if extra_hours else 0
    total = line_amount(qty, rate, value, extra_hours, xrate)
    return {"item": item, "item_id": item["id"], "qty": qty, "rate_type_id": rt["id"], "rate_type_name": rt["name"],
            "unit_minutes": unit if not rt["is_custom"] else 0, "duration_value": value, "rate": rate,
            "extra_hours": extra_hours, "extra_hour_rate": xrate, "line_total": total,
            "start_at": to_text(start), "expected_return_at": to_text(ret)}


def quote(db, lines, issued_at=None, discount=0, additional=0) -> dict:
    """Totals for the New Rental screen without saving anything."""
    issued = to_text(issued_at)
    prepared = [prepare_line(db, ln, issued) for ln in lines]
    rental_total = sum(p["line_total"] for p in prepared)
    net = rental_total + int(additional or 0) - int(discount or 0)
    deposit = sum(p["item"]["security_deposit"] * p["qty"] for p in prepared)
    return {"lines": prepared, "rental_total": rental_total, "net": net, "suggested_deposit": deposit}


def create_rental(db, customer_id, lines, issued_at=None, discount=0, additional_charges=0, additional_note="",
                  security_deposit=0, deposit_method=CASH_METHOD, advance=0, advance_method=CASH_METHOD,
                  notes="") -> int:
    """Save a rental: rental lines, charges, stock movement, deposit and advance - all or nothing."""
    require(db, "rentals")
    if not lines:
        raise ServiceError("Add at least one item to the rental.")
    customer = db.one("SELECT * FROM customers WHERE id=?", (customer_id,))
    if not customer:
        raise ServiceError("Select a customer.")
    discount, additional = int(discount or 0), int(additional_charges or 0)
    deposit, advance = int(security_deposit or 0), int(advance or 0)
    if min(discount, additional, deposit, advance) < 0:
        raise ServiceError("Amounts cannot be negative.")
    with db.transaction():
        issued = _check_datetime_change(db, issued_at, "issue date and time")
        prepared = [prepare_line(db, ln, issued) for ln in lines]
        # the same item on several lines: check the combined quantity
        need = {}
        for p in prepared:
            need[p["item_id"]] = need.get(p["item_id"], 0) + p["qty"]
        for item_id, qty in need.items():
            avail = db.value("SELECT available_qty FROM inventory_items WHERE id=?", (item_id,))
            if qty > avail:
                name = db.value("SELECT name FROM inventory_items WHERE id=?", (item_id,))
                raise ServiceError(f"Only {avail} unit(s) of '{name}' are available; {qty} requested.")
        gross = sum(p["line_total"] for p in prepared)
        if discount > gross + additional:
            raise ServiceError("Discount cannot be more than the rental charges.")
        number = next_number(db, "rental")
        rid = db.insert("INSERT INTO rentals (rental_no, customer_id, issued_at, notes, created_by, created_at) "
                        "VALUES (?,?,?,?,?,?)", (number, customer_id, issued, (notes or "").strip(), db.username,
                                                 now_text()))
        for p in prepared:
            li = db.insert("INSERT INTO rental_items (rental_id, item_id, qty, rate_type_id, rate_type_name, unit_minutes, "
                           "duration_value, rate, extra_hours, extra_hour_rate, line_total, start_at, original_return_at, "
                           "expected_return_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (rid, p["item_id"], p["qty"], p["rate_type_id"], p["rate_type_name"], p["unit_minutes"],
                            p["duration_value"], p["rate"], p["extra_hours"], p["extra_hour_rate"], p["line_total"],
                            p["start_at"], p["expected_return_at"], p["expected_return_at"]))
            _charge(db, rid, "rental", p["line_total"],
                    f"{p['item']['name']} x{p['qty']} - {p['rate_type_name']} x{p['duration_value']:g}",
                    "rental_item", li, issued)
            inventory.move(db, p["item_id"], p["qty"], "available", "rented", "Rented Out", "rental", rid, number)
        _charge(db, rid, "additional", additional, clean(additional_note) or "Additional charges", at=issued)
        _charge(db, rid, "discount", -discount, "Discount", at=issued)
        if deposit:
            _deposit_row(db, rid, customer_id, "Collected", deposit, deposit_method, "Security deposit at issue", issued)
        if advance:
            payments.record_payment(db, customer_id, advance, advance_method, "Advance",
                                    [("rental", rid, min(advance, payments.doc_balance(db, "rental", rid)))],
                                    f"Advance for {number}", issued, rental_id=rid, check=False)
        audit(db, "Rental issued", "rentals", rid, f"{number} customer={customer['code']} total={gross / 100:.2f}")
    return rid


# ---------------- deposits ----------------
def _deposit_row(db, rental_id, customer_id, kind, amount, method, notes, at=None, payment_id=None):
    if amount <= 0:
        raise ServiceError("Deposit amount must be more than zero.")
    if kind == "Collected" and method == DEPOSIT_METHOD:
        raise ServiceError("Choose how the deposit was paid.")
    db.execute("INSERT INTO deposits (rental_id, customer_id, kind, amount, method, entry_at, notes, payment_id, "
               "created_by) VALUES (?,?,?,?,?,?,?,?,?)",
               (rental_id, customer_id, kind, int(amount), method, to_text(at), notes, payment_id, db.username))


def deposit_summary(db, rental_id) -> dict:
    rows = db.all("SELECT kind, COALESCE(SUM(amount),0) AS amt FROM deposits WHERE rental_id=? GROUP BY kind",
                  (rental_id,))
    d = {r["kind"]: r["amt"] for r in rows}
    collected, refunded, applied = d.get("Collected", 0), d.get("Refunded", 0), d.get("Applied", 0)
    return {"collected": collected, "refunded": refunded, "applied": applied, "held": collected - refunded - applied}


def collect_deposit(db, rental_id, amount, method=CASH_METHOD, notes=""):
    require(db, "payments")
    r = get_rental(db, rental_id)
    if r["status"] != "Open":
        raise ServiceError("This rental is closed.")
    with db.transaction():
        _deposit_row(db, rental_id, r["customer_id"], "Collected", int(amount), method, notes or "Deposit collected")
        audit(db, "Deposit collected", "rentals", rental_id, f"{int(amount) / 100:.2f}")


def apply_deposit(db, rental_id, amount, notes=""):
    """Use (part of) the deposit to pay this rental's charges. No money moves."""
    require(db, "payments")
    amount = int(amount)
    with db.transaction():
        r = get_rental(db, rental_id)
        held = deposit_summary(db, rental_id)["held"]
        due = payments.doc_balance(db, "rental", rental_id)
        if amount <= 0:
            raise ServiceError("Amount must be more than zero.")
        if amount > held:
            raise ServiceError(f"Only {held / 100:,.2f} of the deposit is held.")
        if amount > due:
            raise ServiceError(f"Only {due / 100:,.2f} is due on this rental.")
        pid = payments.record_payment(db, r["customer_id"], amount, DEPOSIT_METHOD, "Deposit Adjustment",
                                      [("rental", rental_id, amount)], notes or "Paid from security deposit",
                                      rental_id=rental_id, check=False)
        _deposit_row(db, rental_id, r["customer_id"], "Applied", amount, DEPOSIT_METHOD,
                     notes or "Adjusted against charges", payment_id=pid)
        audit(db, "Deposit applied", "rentals", rental_id, f"{amount / 100:.2f}")


def refund_deposit(db, rental_id, amount, method=CASH_METHOD, notes=""):
    require(db, "payments")
    amount = int(amount)
    with db.transaction():
        r = get_rental(db, rental_id)
        held = deposit_summary(db, rental_id)["held"]
        if amount <= 0:
            raise ServiceError("Amount must be more than zero.")
        if amount > held:
            raise ServiceError(f"Only {held / 100:,.2f} of the deposit is held.")
        _deposit_row(db, rental_id, r["customer_id"], "Refunded", amount, method, notes or "Deposit refunded")
        audit(db, "Deposit refunded", "rentals", rental_id, f"{amount / 100:.2f}")


# ---------------- reading ----------------
def get_rental(db, rental_id):
    r = db.one("SELECT r.*, c.name AS customer, c.code AS customer_code, c.father_name, c.cnic, c.mobile, c.address "
               "FROM rentals r JOIN customers c ON c.id=r.customer_id WHERE r.id=?", (rental_id,))
    if not r:
        raise ServiceError("Rental not found.")
    return r


def find_rental_no(db, number):
    return db.one("SELECT id FROM rentals WHERE rental_no=?", (clean(number).upper(),))


def rental_lines(db, rental_id):
    rows = db.all("SELECT li.*, i.code AS item_code, i.name AS item_name, i.security_deposit FROM rental_items li "
                  "JOIN inventory_items i ON i.id=li.item_id WHERE li.rental_id=? ORDER BY li.id", (rental_id,))
    for r in rows:
        r["outstanding"] = r["qty"] - r["resolved_qty"]
        r["returned"] = db.value("SELECT COALESCE(SUM(qty),0) FROM rental_return_items WHERE rental_item_id=?",
                                 (r["id"],), 0)
    return rows


def status_of(db, rental, at=None) -> str:
    if rental["status"] in ("Completed", "Cancelled"):
        return rental["status"]
    at = parse_dt(at or now_text())
    today = at.date()
    open_lines = db.all("SELECT expected_return_at FROM rental_items WHERE rental_id=? AND resolved_qty<qty",
                        (rental["id"],))
    if any(parse_dt(x["expected_return_at"]) < at for x in open_lines):
        return "Overdue"
    if any(parse_dt(x["expected_return_at"]).date() == today for x in open_lines):
        return "Due Today"
    if db.value("SELECT COUNT(*) FROM rental_items WHERE rental_id=? AND resolved_qty>0", (rental["id"],)):
        return "Partially Returned"
    return "Active"


def charges_breakdown(db, rental_id) -> dict:
    rows = db.all("SELECT kind, COALESCE(SUM(amount),0) AS amt FROM rental_charges WHERE rental_id=? GROUP BY kind",
                  (rental_id,))
    out = {k: 0 for k in CHARGE_LABELS}
    for r in rows:
        out[r["kind"]] = r["amt"]
    return out


def summary(db, rental_id) -> dict:
    """Everything about one rental for the details screen, receipts and agreement."""
    r = get_rental(db, rental_id)
    br = charges_breakdown(db, rental_id)
    total = sum(br.values())
    paid = payments.doc_paid(db, "rental", rental_id)
    advance = db.value("SELECT COALESCE(SUM(a.amount),0) FROM payment_allocations a JOIN payments p ON p.id=a.payment_id "
                       "WHERE a.doc_type='rental' AND a.doc_id=? AND p.payment_type='Advance'", (rental_id,), 0)
    lines = rental_lines(db, rental_id)
    return {
        "rental": r, "status": status_of(db, r), "lines": lines, "charges": br, "total": total, "paid": paid,
        "advance": advance, "balance": total - paid, "deposit": deposit_summary(db, rental_id),
        "charge_rows": db.all("SELECT * FROM rental_charges WHERE rental_id=? ORDER BY charged_at, id", (rental_id,)),
        "payments": payments.doc_payments(db, "rental", rental_id),
        "deposits": db.all("SELECT * FROM deposits WHERE rental_id=? ORDER BY entry_at, id", (rental_id,)),
        "extensions": db.all("SELECT e.*, i.name AS item_name FROM rental_extensions e JOIN rental_items li "
                             "ON li.id=e.rental_item_id JOIN inventory_items i ON i.id=li.item_id WHERE e.rental_id=? "
                             "ORDER BY e.id", (rental_id,)),
        "returns": db.all("SELECT * FROM rental_returns WHERE rental_id=? ORDER BY returned_at, id", (rental_id,)),
        "total_qty": sum(x["qty"] for x in lines), "outstanding_qty": sum(x["outstanding"] for x in lines),
        "expected_return": max((x["expected_return_at"] for x in lines if x["outstanding"] > 0),
                               default=max((x["expected_return_at"] for x in lines), default="")),
        "rental_charges_only": br["rental"] + br["extension"] + br["additional"] + br["discount"],
    }


def list_rentals(db, status="all", search="", d1=None, d2=None, customer_id=None, item_id=None):
    """status: all | open | one of STATUSES."""
    sql = ["SELECT r.*, c.name AS customer, c.mobile, c.cnic, c.code AS customer_code FROM rentals r "
           "JOIN customers c ON c.id=r.customer_id WHERE 1=1"]
    p = []
    if status in ("Completed", "Cancelled"):
        sql.append("AND r.status=?")
        p.append(status)
    elif status not in ("all", "", None):
        sql.append("AND r.status='Open'")
    t = clean(search)
    if t:
        like = f"%{t}%"
        sql.append("AND (r.rental_no LIKE ? OR c.name LIKE ? OR c.mobile LIKE ? OR REPLACE(c.cnic,'-','') LIKE ? "
                   "OR c.cnic LIKE ? OR EXISTS (SELECT 1 FROM rental_items li JOIN inventory_items i ON i.id=li.item_id "
                   "WHERE li.rental_id=r.id AND (i.code LIKE ? OR i.name LIKE ? OR i.serial_no LIKE ?)))")
        p += [like, like, like, f"%{t.replace('-', '')}%", like, like, like, like]
    if d1:
        a, b = day_range(d1, d2 or d1)
        sql.append("AND r.issued_at BETWEEN ? AND ?")
        p += [a, b]
    if customer_id:
        sql.append("AND r.customer_id=?")
        p.append(customer_id)
    if item_id:
        sql.append("AND EXISTS (SELECT 1 FROM rental_items li WHERE li.rental_id=r.id AND li.item_id=?)")
        p.append(item_id)
    sql.append("ORDER BY r.issued_at DESC, r.id DESC")
    out = []
    for r in db.all(" ".join(sql), p):
        st = status_of(db, r)
        if status in STATUSES and status not in ("Completed", "Cancelled") and st != status:
            continue
        total = payments.doc_total(db, "rental", r["id"])
        paid = payments.doc_paid(db, "rental", r["id"])
        lines = db.all("SELECT li.qty, li.resolved_qty, li.expected_return_at, i.name FROM rental_items li "
                       "JOIN inventory_items i ON i.id=li.item_id WHERE li.rental_id=? ORDER BY li.id", (r["id"],))
        r.update({
            "display_status": st, "total": total, "paid": paid, "balance": total - paid,
            "advance": db.value("SELECT COALESCE(SUM(a.amount),0) FROM payment_allocations a JOIN payments p "
                                "ON p.id=a.payment_id WHERE a.doc_type='rental' AND a.doc_id=? AND p.payment_type='Advance'",
                                (r["id"],), 0),
            "items": ", ".join(f"{x['name']} x{x['qty']}" for x in lines),
            "total_qty": sum(x["qty"] for x in lines),
            "outstanding_qty": sum(x["qty"] - x["resolved_qty"] for x in lines),
            "expected_return": max((x["expected_return_at"] for x in lines if x["qty"] > x["resolved_qty"]),
                                   default=max((x["expected_return_at"] for x in lines), default="")),
        })
        out.append(r)
    return out


# ---------------- extension ----------------
def extension_quote(db, rental_item_id, new_return_at) -> dict:
    li = db.one("SELECT li.*, r.status FROM rental_items li JOIN rentals r ON r.id=li.rental_id WHERE li.id=?",
                (rental_item_id,))
    if not li:
        raise ServiceError("Rental line not found.")
    outstanding = li["qty"] - li["resolved_qty"]
    new = parse_dt(new_return_at)
    minutes = minutes_between(li["expected_return_at"], new)
    unit = li["unit_minutes"] or max(1, minutes_between(li["start_at"], li["original_return_at"]))
    periods = math.ceil(minutes / unit) if minutes > 0 else 0
    return {"line": li, "outstanding": outstanding, "minutes": minutes, "periods": periods,
            "amount": mul(li["rate"], outstanding * periods) if minutes > 0 else 0}


def extend(db, rental_item_id, new_return_at, amount=None, payment=0, method=CASH_METHOD, notes="") -> int:
    """Move the expected return of one rental line later and charge the extra time.
    The original return time stays in original_return_at and every extension is kept in rental_extensions."""
    require(db, "rentals")
    with db.transaction():
        q = extension_quote(db, rental_item_id, new_return_at)
        li = q["line"]
        if li["status"] != "Open":
            raise ServiceError("This rental is closed and cannot be extended.")
        if q["outstanding"] <= 0:
            raise ServiceError("All units of this item were already returned.")
        if q["minutes"] <= 0:
            raise ServiceError("The new return time must be after the current expected return time.")
        amt = q["amount"] if amount is None or amount == "" else int(amount)
        if amt < 0:
            raise ServiceError("Extension charges cannot be negative.")
        new_text = to_text(new_return_at)
        eid = db.insert("INSERT INTO rental_extensions (rental_id, rental_item_id, old_return_at, new_return_at, amount, "
                        "notes, created_at, created_by) VALUES (?,?,?,?,?,?,?,?)",
                        (li["rental_id"], li["id"], li["expected_return_at"], new_text, amt, clean(notes), now_text(),
                         db.username))
        db.execute("UPDATE rental_items SET expected_return_at=? WHERE id=?", (new_text, li["id"]))
        name = db.value("SELECT name FROM inventory_items WHERE id=?", (li["item_id"],))
        _charge(db, li["rental_id"], "extension", amt, f"Extension of {name} until {new_text[:16]}",
                "extension", eid)
        r = get_rental(db, li["rental_id"])
        if int(payment or 0) > 0:
            payments.record_payment(db, r["customer_id"], int(payment), method, "Additional Payment",
                                    [("rental", r["id"], min(int(payment), max(0, payments.doc_balance(db, "rental", r["id"]))))],
                                    f"Extension payment {r['rental_no']}", rental_id=r["id"], check=False)
        audit(db, "Rental extended", "rentals", li["rental_id"], f"line {li['id']} to {new_text} charge {amt / 100:.2f}")
    return eid


# ---------------- returns ----------------
def return_quote(db, rental_id, returned_at=None, lines=None) -> dict:
    """Suggested late charges for the units being returned (lines: [{rental_item_id, qty}]),
    by the configurable late-return rule of each item."""
    at = to_text(returned_at)
    out = []
    want = {int(x["rental_item_id"]): int(x.get("qty", 0)) for x in (lines or [])}
    for li in rental_lines(db, rental_id):
        qty = want.get(li["id"], li["outstanding"]) if lines is not None else li["outstanding"]
        item = inventory.get_item(db, li["item_id"])
        rule = late_rule(db, item)
        late_min, charge = late_charge_for(rule, li, qty, at)
        out.append({"rental_item_id": li["id"], "qty": qty, "late_minutes": late_min, "late_charge": charge,
                    "rule": rule})
    return {"returned_at": at, "lines": out, "late_total": sum(x["late_charge"] for x in out)}


def process_return(db, rental_id, lines, returned_at=None, charges=None, payment=0, payment_method=CASH_METHOD,
                   deposit_apply=0, deposit_refund=0, deposit_refund_method=CASH_METHOD, notes="") -> int:
    """Receive equipment back (all or part).

    lines: [{rental_item_id, good, damaged, repair, missing, late_charge (None = by the rules), notes,
             damage_description}]
    charges: {'damage','missing','repair','other','discount'} amounts in paisa for this return.
    Good units go back to Available; damaged -> Damaged, repair -> Under Repair (a maintenance record is
    opened); missing units stay recorded as an unresolved loss until an authorised adjustment."""
    require(db, "rentals")
    charges = {k: int(v or 0) for k, v in (charges or {}).items()}
    if any(v < 0 for v in charges.values()):
        raise ServiceError("Charges cannot be negative.")
    with db.transaction():
        r = get_rental(db, rental_id)
        if r["status"] != "Open":
            raise ServiceError(f"This rental is already {r['status'].lower()}.")
        at = _check_datetime_change(db, returned_at, "return date and time")
        if parse_dt(at) < parse_dt(r["issued_at"]):
            raise ServiceError("The return time cannot be before the issue time.")
        by_id = {li["id"]: li for li in rental_lines(db, rental_id)}
        work = []
        for ln in lines or []:
            li = by_id.get(int(ln["rental_item_id"]))
            if not li:
                raise ServiceError("A returned item does not belong to this rental.")
            counts = {c: int(ln.get(k) or 0) for c, k in (("Good", "good"), ("Damaged", "damaged"),
                                                          ("Under Repair", "repair"), ("Missing", "missing"))}
            if any(v < 0 for v in counts.values()):
                raise ServiceError("Quantities cannot be negative.")
            qty = sum(counts.values())
            if qty == 0:
                continue
            if qty > li["outstanding"]:
                raise ServiceError(f"Only {li['outstanding']} unit(s) of '{li['item_name']}' are still out; "
                                   f"{qty} entered.")
            work.append((li, counts, qty, ln))
        if not work:
            raise ServiceError("Enter the quantity being returned.")
        number = next_number(db, "return")
        ret_id = db.insert("INSERT INTO rental_returns (return_no, rental_id, returned_at, notes, created_at, created_by) "
                           "VALUES (?,?,?,?,?,?)", (number, rental_id, at, (notes or "").strip(), now_text(), db.username))
        for li, counts, qty, ln in work:
            item = inventory.get_item(db, li["item_id"])
            late_min, auto_late = late_charge_for(late_rule(db, item), li, qty, at)
            late = auto_late if ln.get("late_charge") in (None, "") else int(ln["late_charge"])
            if late < 0:
                raise ServiceError("Late charges cannot be negative.")
            for cond, n in counts.items():
                if n <= 0:
                    continue
                rri = db.insert("INSERT INTO rental_return_items (return_id, rental_item_id, item_id, condition, qty, "
                                "late_minutes, notes) VALUES (?,?,?,?,?,?,?)",
                                (ret_id, li["id"], li["item_id"], cond, n, max(0, late_min), clean(ln.get("notes"))))
                to_state = {"Good": "available", "Damaged": "damaged", "Under Repair": "repair",
                            "Missing": "missing"}[cond]
                inventory.move(db, li["item_id"], n, "rented", to_state, f"Returned ({cond})", "return", ret_id, number)
                if cond in ("Damaged", "Under Repair"):
                    db.execute("INSERT INTO maintenance (item_id, qty, stage, damage_at, damage_description, rental_id, "
                               "return_item_id, created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?)",
                               (li["item_id"], n, cond, at,
                                clean(ln.get("damage_description")) or f"Returned {cond.lower()} on {r['rental_no']}",
                                rental_id, rri, now_text(), db.username))
                elif cond == "Missing":
                    db.execute("INSERT INTO losses (item_id, qty, rental_id, return_item_id, reported_at, notes) "
                               "VALUES (?,?,?,?,?,?)", (li["item_id"], n, rental_id, rri, at,
                                                        f"Not returned on {r['rental_no']}"))
            db.execute("UPDATE rental_items SET resolved_qty=resolved_qty+? WHERE id=?", (qty, li["id"]))
            _charge(db, rental_id, "late", late, f"Late return of {li['item_name']} x{qty} ({max(0, late_min)} min late)",
                    "return", ret_id, at)
        for kind in ("damage", "missing", "repair", "other"):
            _charge(db, rental_id, kind, charges.get(kind, 0), CHARGE_LABELS[kind], "return", ret_id, at)
        disc = charges.get("discount", 0)
        if disc:
            if disc > payments.doc_total(db, "rental", rental_id):
                raise ServiceError("Discount cannot be more than the rental total.")
            _charge(db, rental_id, "discount", -disc, "Discount at return", "return", ret_id, at)
        pay = int(payment or 0)
        if pay < 0:
            raise ServiceError("Payment cannot be negative.")
        if pay:
            due = max(0, payments.doc_balance(db, "rental", rental_id))
            payments.record_payment(db, r["customer_id"], pay, payment_method,
                                    "Final Payment" if pay >= due else "Partial Payment",
                                    [("rental", rental_id, min(pay, due))], f"Payment at return {number}", at,
                                    rental_id=rental_id, check=False)
        if int(deposit_apply or 0) > 0:
            apply_deposit(db, rental_id, int(deposit_apply), f"Adjusted at return {number}")
        if int(deposit_refund or 0) > 0:
            refund_deposit(db, rental_id, int(deposit_refund), deposit_refund_method, f"Refunded at return {number}")
        if not db.value("SELECT COUNT(*) FROM rental_items WHERE rental_id=? AND resolved_qty<qty", (rental_id,)):
            db.execute("UPDATE rentals SET status='Completed', completed_at=? WHERE id=?", (at, rental_id))
        audit(db, "Rental return", "rentals", rental_id, f"{number} on {r['rental_no']}")
    return ret_id


def return_details(db, return_id) -> dict:
    ret = db.one("SELECT * FROM rental_returns WHERE id=?", (return_id,))
    if not ret:
        raise ServiceError("Return not found.")
    items = db.all("SELECT ri.*, i.name AS item_name, i.code AS item_code, li.expected_return_at, li.start_at "
                   "FROM rental_return_items ri JOIN inventory_items i ON i.id=ri.item_id "
                   "JOIN rental_items li ON li.id=ri.rental_item_id WHERE ri.return_id=? ORDER BY ri.id", (return_id,))
    ch = db.all("SELECT kind, SUM(amount) AS amt FROM rental_charges WHERE ref_type='return' AND ref_id=? GROUP BY kind",
                (return_id,))
    return {"return": ret, "items": items, "charges": {c["kind"]: c["amt"] for c in ch},
            "summary": summary(db, ret["rental_id"])}


# ---------------- cancellation ----------------
def cancel_rental(db, rental_id, reason):
    """Cancel a rental issued by mistake (nothing returned yet). Stock goes back; the charges are reversed with a
    'cancellation' entry (history kept); money already paid becomes customer credit; deposit stays held until
    refunded."""
    require(db, "cancel")
    reason = clean(reason)
    if not reason:
        raise ServiceError("Write the reason for cancelling.")
    with db.transaction():
        r = get_rental(db, rental_id)
        if r["status"] != "Open":
            raise ServiceError(f"This rental is already {r['status'].lower()}.")
        if db.value("SELECT COUNT(*) FROM rental_returns WHERE rental_id=?", (rental_id,)):
            raise ServiceError("Items were already returned on this rental, so it cannot be cancelled. "
                               "Complete the return instead.")
        for li in rental_lines(db, rental_id):
            inventory.move(db, li["item_id"], li["qty"], "rented", "available", "Rental Cancelled", "rental",
                           rental_id, r["rental_no"])
            db.execute("UPDATE rental_items SET resolved_qty=qty WHERE id=?", (li["id"],))
        total = payments.doc_total(db, "rental", rental_id)
        _charge(db, rental_id, "cancellation", -total, f"Cancelled: {reason}")
        payments.release_allocations(db, "rental", rental_id, f"Rental {r['rental_no']} cancelled")
        db.execute("UPDATE rentals SET status='Cancelled', cancelled_at=?, cancel_reason=? WHERE id=?",
                   (now_text(), reason, rental_id))
        audit(db, "Rental cancelled", "rentals", rental_id, f"{r['rental_no']}: {reason}")


def add_charge_or_discount(db, rental_id, kind, amount, description=""):
    """Manual correction on an open rental (e.g. an extra charge or a discount agreed later)."""
    require(db, "rentals")
    if kind not in ("additional", "other", "discount", "damage", "repair", "missing"):
        raise ServiceError("Unknown charge type.")
    amount = int(amount)
    if amount <= 0:
        raise ServiceError("Amount must be more than zero.")
    with db.transaction():
        r = get_rental(db, rental_id)
        if r["status"] == "Cancelled":
            raise ServiceError("This rental is cancelled.")
        if kind == "discount" and amount > payments.doc_total(db, "rental", rental_id):
            raise ServiceError("Discount cannot be more than the rental total.")
        _charge(db, rental_id, kind, -amount if kind == "discount" else amount,
                clean(description) or CHARGE_LABELS[kind])
        audit(db, "Rental charge added", "rentals", rental_id, f"{kind} {amount / 100:.2f}")


def customer_history(db, customer_id) -> dict:
    rentals = list_rentals(db, customer_id=customer_id)
    late = db.all("SELECT r.rental_no, rr.returned_at, i.name AS item_name, ri.qty, ri.late_minutes, ri.condition "
                  "FROM rental_return_items ri JOIN rental_returns rr ON rr.id=ri.return_id "
                  "JOIN rentals r ON r.id=rr.rental_id JOIN inventory_items i ON i.id=ri.item_id "
                  "WHERE r.customer_id=? AND (ri.late_minutes>0 OR ri.condition<>'Good') ORDER BY rr.returned_at DESC",
                  (customer_id,))
    return {"rentals": rentals, "issues": late}
