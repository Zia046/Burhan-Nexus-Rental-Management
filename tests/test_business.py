"""Sales and rental stock interaction, expenses, maintenance, accounts, dashboard, reports, documents, backup."""
from datetime import date, datetime, timedelta

import pytest

from rental.db import open_db
from rental.services import (accounts, backup, dashboard, documents, expenses, export, inventory, maintenance,
                             payments, rentals, reports, sales, auth)
from rental.services.common import ServiceError

from .test_rentals import T0, stock


def full_day(setup, item="drill", qty=1):
    return [{"item_id": setup[item], "qty": qty, "rate_type_id": setup["types"]["Full Day"]}]


def test_sale_and_rental_share_stock(db, setup):
    rentals.create_rental(db, setup["cust"], full_day(setup, "comp", 1), issued_at=T0)
    assert stock(db, setup["comp"])["available"] == 1
    with pytest.raises(ServiceError, match="available"):
        sales.create_sale(db, None, [{"item_id": setup["comp"], "qty": 2}], paid=9000000)
    sid = sales.create_sale(db, None, [{"item_id": setup["comp"], "qty": 1}], paid=4500000)
    st = stock(db, setup["comp"])
    assert st == {"total": 1, "available": 0, "rented": 1, "damaged": 0, "repair": 0, "missing": 0}
    with pytest.raises(ServiceError, match="available"):
        rentals.create_rental(db, setup["cust"], full_day(setup, "comp", 1))
    with pytest.raises(ServiceError, match="not for sale"):
        sales.create_sale(db, None, [{"item_id": setup["drill"], "qty": 1}])
    sales.cancel_sale(db, sid, "returned")
    assert stock(db, setup["comp"])["available"] == 1 and stock(db, setup["comp"])["total"] == 2
    assert inventory.stock_check(db) == []


def test_credit_sale_needs_customer_and_balance(db, setup):
    with pytest.raises(ServiceError, match="customer"):
        sales.create_sale(db, None, [{"item_id": setup["comp"], "qty": 1}], paid=100)
    sid = sales.create_sale(db, setup["cust"], [{"item_id": setup["comp"], "qty": 1, "discount": 50000}],
                            discount=50000, paid=1000000)
    d = sales.details(db, sid)
    assert d["sale"]["total"] == 4500000 - 100000 and d["balance"] == 3400000 - 0
    assert payments.customer_balance(db, setup["cust"])["sale_due"] == 3400000
    payments.record_payment(db, setup["cust"], 3400000, "Bank Transfer", "Balance Payment", "auto" and None)
    assert sales.details(db, sid)["balance"] == 0


def test_accounts_profit_is_not_cash(db, setup):
    today = date.today().isoformat()
    rid = rentals.create_rental(db, setup["cust"], full_day(setup, "drill", 2), security_deposit=400000, advance=50000)
    sales.create_sale(db, None, [{"item_id": setup["comp"], "qty": 1}], paid=4500000)
    expenses.add_expense(db, "Shop rent", "Rent", 2000000, method="Cash")
    inc = accounts.income(db, today)
    assert inc["rental_income"] == 200000
    assert inc["sales_income"] == 4500000 and inc["cogs"] == 4000000
    assert inc["net_profit"] == 200000 + 4500000 - 4000000 - 2000000
    flow = accounts.cash_flow(db, today)
    assert flow["payments_in"] == 50000 + 4500000 and flow["deposits_in"] == 400000
    assert accounts.cash_in_hand(db) == 50000 + 4500000 + 400000 - 2000000
    assert accounts.deposit_liability(db) == 400000
    assert accounts.receivables(db)["total_due"] == 150000
    # deposit used to pay charges: not cash, not income
    rentals.apply_deposit(db, rid, 150000)
    assert accounts.cash_flow(db, today)["payments_in"] == 50000 + 4500000
    assert accounts.income(db, today)["rental_income"] == 200000
    assert accounts.receivables(db)["total_due"] == 0 and accounts.deposit_liability(db) == 250000
    accounts.close_day(db, today, accounts.cash_in_hand(db))
    with pytest.raises(ServiceError, match="already closed"):
        accounts.close_day(db, today, 0)


def test_maintenance_cycle(db, setup):
    mid = maintenance.report_damage(db, setup["drill"], 1, "Damaged", "Motor noise")
    assert stock(db, setup["drill"])["damaged"] == 1
    maintenance.send_to_repair(db, mid, "Sent to workshop")
    assert stock(db, setup["drill"])["repair"] == 1
    maintenance.complete_repair(db, mid, "Brushes replaced", 80000)
    assert stock(db, setup["drill"])["available"] == 3
    assert db.value("SELECT SUM(amount) FROM expenses WHERE maintenance_id=?", (mid,)) == 80000
    mid2 = maintenance.report_damage(db, setup["drill"], 1, "Damaged", "Burnt")
    maintenance.write_off(db, mid2, "Beyond repair")
    assert stock(db, setup["drill"])["total"] == 2
    assert accounts.income(db, date.today())["written_off"] == 1500000
    assert inventory.stock_check(db) == []


def test_missing_item_resolution(db, setup):
    rid = rentals.create_rental(db, setup["cust"], full_day(setup, "drill", 2), issued_at=T0)
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1, "missing": 1}],
                           returned_at=T0 + timedelta(hours=1))
    loss = maintenance.list_losses(db)[0]
    assert stock(db, setup["drill"])["missing"] == 1
    maintenance.resolve_loss(db, loss["id"], "Found", "customer brought it later")
    assert stock(db, setup["drill"])["available"] == 3
    with pytest.raises(ServiceError):
        maintenance.resolve_loss(db, loss["id"], "Found")


def test_dashboard_and_alerts(db, setup):
    past = datetime.now() - timedelta(days=3)
    rentals.create_rental(db, setup["cust"], full_day(setup), issued_at=past)
    maintenance.report_damage(db, setup["comp"], 1, "Under Repair", "Valve")
    f = dashboard.figures(db)
    assert f["total_items"] == 2 and f["total_quantity"] == 5
    assert f["rented"] == 1 and f["under_repair"] == 1 and f["overdue_rentals"] == 1
    assert f["pending_payments"] == 100000 and f["total_customers"] == 1
    kinds = [a["kind"] for a in dashboard.alerts(db)]
    assert kinds[0] == "Overdue" and "Under Repair" in kinds and "Pending Payments" in kinds


def test_all_reports_run_and_export(db, setup, tmp_path):
    rid = rentals.create_rental(db, setup["cust"], full_day(setup, "drill", 2), issued_at=T0, security_deposit=10000,
                                advance=20000)
    li = rentals.rental_lines(db, rid)[0]
    rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 1, "damaged": 1}],
                           returned_at=T0 + timedelta(hours=30), charges={"damage": 5000})
    sales.create_sale(db, setup["cust"], [{"item_id": setup["comp"], "qty": 1}], paid=100000)
    expenses.add_expense(db, "Fuel", "Fuel", 5000)
    today = date.today()
    for key in reports.REPORTS:
        rep = reports.run(db, key, today - timedelta(days=2), today + timedelta(days=2))
        assert rep.title and rep.columns
        assert all(len(r) == len(rep.columns) for r in rep.rows), key
        export.to_excel(db, rep, tmp_path / f"{key}.xlsx")
        export.to_pdf(db, rep, tmp_path / f"{key}.pdf")
        assert (tmp_path / f"{key}.pdf").read_bytes()[:4] == b"%PDF"
    pl = reports.run(db, "profit_loss", today - timedelta(days=2), today + timedelta(days=2))
    assert pl.rows[-1][0].startswith("NET PROFIT")
    assert reports.run(db, "returns", today - timedelta(days=5), today + timedelta(days=5)).rows


def test_documents(db, setup, tmp_path):
    logo = tmp_path / "logo.png"
    from PIL import Image
    Image.new("RGB", (200, 100), "blue").save(logo)
    auth.update_company(db, "Burhan Nexus Rentals", "Ziaullah", "03475093446", "Buner", "", logo)
    rid = rentals.create_rental(db, setup["cust"], full_day(setup, "drill", 2) + full_day(setup, "comp", 1),
                                issued_at=T0, advance=50000, security_deposit=100000)
    li = rentals.rental_lines(db, rid)[0]
    ret = rentals.process_return(db, rid, [{"rental_item_id": li["id"], "good": 2}], returned_at=T0 + timedelta(hours=2),
                                 payment=10000)
    sid = sales.create_sale(db, None, [{"item_id": setup["comp"], "qty": 1}], paid=4500000)
    pid = db.value("SELECT MAX(id) FROM payments")
    out = [documents.rental_agreement(db, rid, tmp_path / "agreement.pdf")]
    for size in ("A4", "Thermal"):
        out += [documents.rental_receipt(db, rid, tmp_path / f"receipt_{size}.pdf", size),
                documents.return_receipt(db, ret, tmp_path / f"return_{size}.pdf", size),
                documents.sale_invoice(db, sid, tmp_path / f"sale_{size}.pdf", size),
                documents.payment_receipt(db, pid, tmp_path / f"pay_{size}.pdf", size)]
    out.append(documents.customer_statement(db, setup["cust"], tmp_path / "statement.pdf"))
    for p in out:
        assert p.read_bytes()[:4] == b"%PDF" and p.stat().st_size > 1000
    rows = documents.statement_rows(db, setup["cust"])
    assert rows[-1]["balance"] == payments.customer_balance(db, setup["cust"])["net_due"]


def test_backup_restore_roundtrip(data_dir, db, setup, tmp_path):
    rid = rentals.create_rental(db, setup["cust"], full_day(setup), advance=1000)
    uid = auth.company(db)["company_uid"]
    path = backup.create_backup(db, tmp_path / "bk")
    info = backup.validate_backup(path)
    assert info["company_uid"] == uid and info["counts"]["rentals"] == 1
    # change data after the backup
    rentals.cancel_rental(db, rid, "test")
    db.close()
    with pytest.raises(ServiceError, match="confirm"):
        backup.restore_backup(data_dir, path)
    m = backup.restore_backup(data_dir, path, confirmed=True)
    assert m["safety_copy"]
    db2 = open_db(data_dir)
    try:
        assert db2.one("SELECT status FROM rentals WHERE id=?", (rid,))["status"] == "Open"
        assert auth.company(db2)["company_uid"] == uid
        assert inventory.stock_check(db2) == []
    finally:
        db2.close()
    # the safety copy holds the cancelled state
    assert backup.validate_backup(m["safety_copy"])["counts"]["rentals"] == 1


def test_damaged_backup_is_rejected(db, tmp_path):
    path = backup.create_backup(db, tmp_path)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    bad = tmp_path / "bad.bnrbak"
    bad.write_bytes(bytes(data))
    with pytest.raises(ServiceError):
        backup.validate_backup(bad)
    (tmp_path / "x.bnrbak").write_text("hello")
    with pytest.raises(ServiceError):
        backup.validate_backup(tmp_path / "x.bnrbak")


def test_auto_backup_once_a_day(db):
    assert backup.auto_backup(db) is not None
    assert backup.auto_backup(db) is None
    assert len(backup.list_backups(db)) == 1


def test_restart_persistence(data_dir, db, setup):
    rid = rentals.create_rental(db, setup["cust"], full_day(setup), advance=30000, security_deposit=5000)
    before = rentals.summary(db, rid)
    db.close()
    d2 = auth.login(data_dir, "admin", "Strong#Pass1")
    try:
        after = rentals.summary(d2, rid)
        assert (after["total"], after["paid"], after["deposit"]) == (before["total"], before["paid"], before["deposit"])
    finally:
        d2.close()
