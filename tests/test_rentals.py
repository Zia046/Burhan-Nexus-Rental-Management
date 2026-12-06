"""Rental calculations, multiple items, extensions, partial returns, late charges, damage/missing, deposits,
payments and customer balances."""
from datetime import datetime, timedelta

import pytest

from rental.services import inventory, payments, rentals, settings
from rental.services.common import ServiceError

T0 = datetime.now().replace(second=0, microsecond=0)


def stock(db, iid):
    i = inventory.get_item(db, iid)
    return {k: i[k + "_qty"] for k in ("total", "available", "rented", "damaged", "repair", "missing")}


def issue(db, s, lines, **kw):
    return rentals.create_rental(db, s["cust"], lines, issued_at=T0, **kw)


@pytest.mark.parametrize("type_name,value,expected_total,minutes", [
    ("Hourly", 3, 2 * 3 * 20000, 180),
    ("Half Day", 1, 2 * 60000, 720),
    ("Full Day", 1, 2 * 100000, 1440),
    ("Multiple Days", 4, 2 * 4 * 90000, 4 * 1440),
    ("Weekly", 2, 2 * 2 * 500000, 2 * 10080),
    ("Monthly", 1, 2 * 1800000, 43200),
])
def test_duration_types(db, setup, type_name, value, expected_total, minutes):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"][type_name],
                             "duration_value": value}])
    s = rentals.summary(db, rid)
    assert s["total"] == expected_total
    line = s["lines"][0]
    assert line["expected_return_at"] == (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")
    assert stock(db, setup["drill"])["available"] == 1 and stock(db, setup["drill"])["rented"] == 2


def test_custom_duration_and_extra_hours(db, setup):
    ret = T0 + timedelta(hours=30)
    rid = issue(db, setup, [
        {"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Custom"], "rate": 135000,
         "expected_return_at": ret},
        {"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Full Day"], "duration_value": 1,
         "extra_hours": 2},
    ])
    s = rentals.summary(db, rid)
    assert s["lines"][0]["line_total"] == 135000
    assert s["lines"][1]["line_total"] == 100000 + 2 * 15000
    assert s["lines"][1]["expected_return_at"] == (T0 + timedelta(hours=26)).strftime("%Y-%m-%d %H:%M:%S")
    with pytest.raises(ServiceError, match="return date"):
        issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Custom"], "rate": 1}])


def test_multi_item_rental_summary_and_payments(db, setup):
    rid = issue(db, setup, [
        {"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"]["Full Day"], "duration_value": 2},
        {"item_id": setup["comp"], "qty": 1, "rate_type_id": setup["types"]["Hourly"], "duration_value": 5},
    ], discount=20000, additional_charges=10000, security_deposit=300000, advance=250000)
    s = rentals.summary(db, rid)
    assert s["charges"]["rental"] == 2 * 2 * 100000 + 5 * 40000       # 600000
    assert s["total"] == 600000 + 10000 - 20000
    assert s["paid"] == 250000 and s["advance"] == 250000
    assert s["balance"] == 590000 - 250000
    assert s["deposit"]["held"] == 300000
    assert s["status"] in ("Active", "Due Today")
    assert s["rental"]["rental_no"] == "RNT-000001"
    bal = payments.customer_balance(db, setup["cust"])
    assert bal["rental_due"] == 340000 and bal["net_due"] == 340000


def test_no_over_issue_and_combined_lines(db, setup):
    with pytest.raises(ServiceError, match="available"):
        issue(db, setup, [{"item_id": setup["drill"], "qty": 4, "rate_type_id": setup["types"]["Hourly"]}])
    with pytest.raises(ServiceError, match="available"):
        issue(db, setup, [{"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"]["Hourly"]},
                          {"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"]["Full Day"]}])
    # nothing was saved by the failed attempts
    assert db.value("SELECT COUNT(*) FROM rentals") == 0
    assert stock(db, setup["drill"])["available"] == 3
    issue(db, setup, [{"item_id": setup["drill"], "qty": 3, "rate_type_id": setup["types"]["Hourly"]}])
    with pytest.raises(ServiceError, match="available"):
        issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Hourly"]}])


def test_partial_return_then_complete(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 3, "rate_type_id": setup["types"]["Full Day"],
                             "duration_value": 1}], advance=100000)
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 2}], returned_at=T0 + timedelta(hours=5))
    s = rentals.summary(db, rid)
    assert s["status"] == "Partially Returned" and s["rental"]["status"] == "Open"
    assert s["lines"][0]["outstanding"] == 1
    assert stock(db, setup["drill"]) == {"total": 3, "available": 2, "rented": 1, "damaged": 0, "repair": 0,
                                         "missing": 0}
    assert s["total"] == 300000          # charges were agreed for the full period
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1}], returned_at=T0 + timedelta(hours=20),
                           payment=200000)
    s = rentals.summary(db, rid)
    assert s["rental"]["status"] == "Completed" and s["balance"] == 0
    assert stock(db, setup["drill"])["available"] == 3
    with pytest.raises(ServiceError, match="completed"):
        rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1}])
    assert inventory.stock_check(db) == []


def test_cannot_return_more_than_outstanding(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Hourly"]}])
    li = rentals.rental_lines(db, rid)[0]
    with pytest.raises(ServiceError, match="still out"):
        rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1, "damaged": 1}])
    assert stock(db, setup["drill"])["rented"] == 1


def test_late_charges_follow_rules(db, setup):
    t = setup["types"]
    # default rule: same_rate, 30 min grace
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 2, "rate_type_id": t["Hourly"], "duration_value": 2}])
    li = rentals.rental_lines(db, rid)[0]
    due = T0 + timedelta(hours=2)
    q = rentals.return_quote(db, rid, due + timedelta(minutes=20))
    assert q["late_total"] == 0                                  # inside grace
    q = rentals.return_quote(db, rid, due + timedelta(minutes=61))
    assert q["late_total"] == 2 * 2 * 20000                     # 2 hourly periods x 2 units
    settings.set_many(db, {"late_fee_mode": "per_day", "late_fee_amount": 50000, "late_grace_minutes": 0})
    q = rentals.return_quote(db, rid, due + timedelta(hours=25))
    assert q["late_total"] == 2 * 2 * 50000
    settings.set_many(db, {"late_fee_mode": "none"})
    assert rentals.return_quote(db, rid, due + timedelta(hours=25))["late_total"] == 0
    # per-item rule overrides the general rule: per hour using the item's extra hourly charge
    item = inventory.get_item(db, setup["drill"])
    data = {k: item[k] for k in inventory.ITEM_FIELDS}
    data.update(late_fee_mode="per_hour", late_fee_amount=0, late_grace_minutes=10)
    inventory.update_item(db, setup["drill"], data)
    q = rentals.return_quote(db, rid, due + timedelta(minutes=90))
    assert q["late_total"] == 2 * 2 * 15000
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 2}], returned_at=due + timedelta(minutes=90))
    s = rentals.summary(db, rid)
    assert s["charges"]["late"] == 60000 and s["total"] == 80000 + 60000


def test_late_charge_override(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Hourly"]}])
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1, "late_charge": 5000}],
                           returned_at=T0 + timedelta(hours=10))
    assert rentals.summary(db, rid)["charges"]["late"] == 5000


def test_damaged_missing_and_repair(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 3, "rate_type_id": setup["types"]["Full Day"]}],
                security_deposit=600000)
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "damaged": 1, "repair": 1, "missing": 1,
                                      "damage_description": "Chuck broken"}],
                           returned_at=T0 + timedelta(hours=3),
                           charges={"damage": 150000, "missing": 1500000, "repair": 20000})
    st = stock(db, setup["drill"])
    assert st == {"total": 3, "available": 0, "rented": 0, "damaged": 1, "repair": 1, "missing": 1}
    s = rentals.summary(db, rid)
    assert s["rental"]["status"] == "Completed"
    assert s["total"] == 300000 + 150000 + 1500000 + 20000
    assert db.value("SELECT COUNT(*) FROM maintenance WHERE status='Open'") == 2
    assert db.value("SELECT COUNT(*) FROM losses WHERE status='Open'") == 1
    assert inventory.stock_check(db) == []


def test_extension_keeps_history(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"]["Full Day"]}])
    li = rentals.rental_lines(db, rid)[0]
    original = li["expected_return_at"]
    new = (T0 + timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    q = rentals.extension_quote(db, li["id"], new)
    assert q["periods"] == 2 and q["amount"] == 2 * 2 * 100000
    rentals.extend(db, li["id"], new, payment=100000)
    li2 = rentals.rental_lines(db, rid)[0]
    assert li2["expected_return_at"] == new and li2["original_return_at"] == original
    s = rentals.summary(db, rid)
    assert s["charges"]["extension"] == 400000 and s["total"] == 600000 and s["paid"] == 100000
    assert len(s["extensions"]) == 1 and s["extensions"][0]["old_return_at"] == original
    with pytest.raises(ServiceError, match="after"):
        rentals.extend(db, li["id"], original)


def test_deposit_is_not_income_and_can_be_applied_or_refunded(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Full Day"]}],
                security_deposit=200000)
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1}], returned_at=T0 + timedelta(hours=2),
                           deposit_apply=100000, deposit_refund=100000)
    s = rentals.summary(db, rid)
    assert s["balance"] == 0 and s["deposit"]["held"] == 0
    assert s["deposit"]["applied"] == 100000 and s["deposit"]["refunded"] == 100000
    with pytest.raises(ServiceError, match="held"):
        rentals.refund_deposit(db, rid, 1)


def test_payment_ledger_is_permanent_and_reversible(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Full Day"]}])
    pid = payments.record_payment(db, setup["cust"], 60000, "Cash", "Partial Payment", [("rental", rid, 60000)])
    with pytest.raises(Exception):
        db.execute("DELETE FROM payments WHERE id=?", (pid,))
    with pytest.raises(Exception):
        db.execute("UPDATE payments SET amount=1 WHERE id=?", (pid,))
    with pytest.raises(ServiceError, match="more than the amount due"):
        payments.record_payment(db, setup["cust"], 50000, "Cash", "Partial Payment", [("rental", rid, 50000)])
    payments.reverse_payment(db, pid, "entered twice")
    assert rentals.summary(db, rid)["balance"] == 100000
    with pytest.raises(ServiceError, match="already reversed"):
        payments.reverse_payment(db, pid, "again")
    assert db.value("SELECT COUNT(*) FROM payments") == 2


def test_overpayment_becomes_credit_and_refund(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Full Day"]}],
                advance=150000)
    assert rentals.summary(db, rid)["balance"] == 0
    bal = payments.customer_balance(db, setup["cust"])
    assert bal["credit"] == 50000 and bal["net_due"] == -50000
    # credit is used automatically for the next rental's balance when applied
    rid2 = issue(db, setup, [{"item_id": setup["drill"], "qty": 1, "rate_type_id": setup["types"]["Hourly"]}])
    assert payments.apply_credit(db, setup["cust"], "rental", rid2) == 20000
    assert payments.customer_balance(db, setup["cust"])["credit"] == 30000
    payments.refund(db, setup["cust"], 30000, "Cash", "balance returned")
    assert payments.customer_balance(db, setup["cust"])["credit"] == 0
    with pytest.raises(ServiceError, match="credit"):
        payments.refund(db, setup["cust"], 1)


def test_cancel_rental(db, setup):
    rid = issue(db, setup, [{"item_id": setup["drill"], "qty": 2, "rate_type_id": setup["types"]["Full Day"]}],
                advance=50000)
    rentals.cancel_rental(db, rid, "customer changed mind")
    s = rentals.summary(db, rid)
    assert s["status"] == "Cancelled" and s["total"] == 0 and s["balance"] == 0
    assert stock(db, setup["drill"])["available"] == 3
    assert payments.customer_balance(db, setup["cust"])["credit"] == 50000
    assert db.value("SELECT COUNT(*) FROM rental_charges WHERE rental_id=?", (rid,)) == 2   # history kept


def test_overdue_and_due_today_status(db, setup):
    past = datetime.now() - timedelta(days=2)
    rid = rentals.create_rental(db, setup["cust"], [{"item_id": setup["drill"], "qty": 1,
                                                     "rate_type_id": setup["types"]["Full Day"]}], issued_at=past)
    assert rentals.status_of(db, rentals.get_rental(db, rid)) == "Overdue"
    assert [r["id"] for r in rentals.list_rentals(db, "Overdue")] == [rid]
    assert rentals.list_rentals(db, "Active") == []


def test_operator_cannot_backdate(data_dir, db, setup):
    from rental.services import auth
    auth.add_user(db, "op", "Op", "operator", "secret1")
    op = auth.login(data_dir, "op", "secret1")
    try:
        with pytest.raises(ServiceError, match="not allowed"):
            rentals.create_rental(op, setup["cust"], [{"item_id": setup["drill"], "qty": 1,
                                                       "rate_type_id": setup["types"]["Hourly"]}],
                                  issued_at=datetime.now() - timedelta(days=1))
        rentals.create_rental(op, setup["cust"], [{"item_id": setup["drill"], "qty": 1,
                                                   "rate_type_id": setup["types"]["Hourly"]}])
    finally:
        op.close()
