"""Real Qt test of every screen and dialog (runs where PySide6 is installed: the GitHub Windows build).

Opens every page and dialog, runs a complete rental -> partial return -> final return, a sale, a payment,
an expense and every report through the actual widgets, and saves screenshots to the UI_SHOTS folder."""
import json
import os

import pytest

_cfg = "bn_offscreen_screen.json"
with open(_cfg, "w") as f:
    json.dump({"screens": [{"name": "laptop", "x": 0, "y": 0, "width": 1366, "height": 768,
                            "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}, f)
try:
    _rel = os.path.relpath(_cfg).replace("\\", "/")
except ValueError:
    _rel = None
os.environ.setdefault("QT_QPA_PLATFORM", f"offscreen:configfile={_rel}" if _rel and ":" not in _rel else "offscreen")
os.environ.setdefault("QT_FORCE_STDERR_LOGGING", "1")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["BN_NO_OPEN"] = "1"

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from rental.services import auth, customers, inventory, payments, rentals, sales  # noqa: E402

PW = "Strong#Pass1"


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from rental.ui.theme import STYLESHEET
    app.setStyleSheet(STYLESHEET)
    return app


@pytest.fixture
def env(tmp_path, qapp, monkeypatch):
    from rental.ui import widgets as W
    messages = []
    monkeypatch.setattr(W, "info", lambda *a, **k: messages.append(("info", a[1] if len(a) > 1 else "")))
    monkeypatch.setattr(W, "error", lambda *a, **k: messages.append(("error", a[1] if len(a) > 1 else "")))
    monkeypatch.setattr(W, "confirm", lambda *a, **k: False)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical",
                        staticmethod(lambda *a, **k: messages.append(("error", a[2] if len(a) > 2 else ""))))
    data = tmp_path / "data"
    db = auth.register(data, "Burhan Nexus Rentals", "Ziaullah", "03475093446", "Jowar Chowk, Buner", "", None,
                       "admin", PW, PW)
    db.close()
    db = auth.login(data, "admin", PW)
    t = {r["name"]: r["id"] for r in inventory.rate_types(db)}
    drill = inventory.add_item(db, {"name": "Drill Machine", "brand": "Bosch", "security_deposit": 200000,
                                    "purchase_price": 1500000, "extra_hour_charge": 15000}, 3,
                               {t["Hourly"]: 20000, t["Full Day"]: 100000, t["Weekly"]: 500000})
    comp = inventory.add_item(db, {"name": "Air Compressor", "is_sellable": 1, "sale_price": 4500000,
                                   "purchase_price": 4000000}, 2, {t["Full Day"]: 250000})
    cust = customers.add_customer(db, "Ali Khan", "Gul Khan", "15101-1234567-1", "03001234567", "Daggar, Buner")
    yield {"db": db, "data": data, "types": t, "drill": drill, "comp": comp, "cust": cust, "messages": messages}
    db.close()


def shot(widget, name):
    folder = os.environ.get("UI_SHOTS")
    if folder:
        os.makedirs(folder, exist_ok=True)
        widget.grab().save(os.path.join(folder, name + ".png"))


def errors(env):
    return [m for m in env["messages"] if m[0] == "error"]


def test_start_dialogs(tmp_path, qapp):
    from rental.ui.activation import ActivationDialog
    from rental.ui.start_dialogs import LoginDialog, RegistrationDialog
    reg = RegistrationDialog(tmp_path / "new")
    reg.show()
    shot(reg, "01_registration")
    reg.name.setText("Test Co")
    reg.owner.setText("Owner")
    reg.mobile.setText("03001234567")
    reg.address.setPlainText("Buner")
    reg.pw1.setText(PW)
    reg.pw2.setText(PW)
    import rental.ui.widgets as W
    orig = W.info
    W.info = lambda *a, **k: None
    try:
        reg.register()
    finally:
        W.info = orig
    assert reg.db is not None and auth.company(reg.db)["name"] == "Test Co"
    reg.db.close()
    login = LoginDialog(tmp_path / "new")
    login.show()
    shot(login, "02_login")
    login.user.setText("admin")
    login.pw.setText(PW)
    login.login()
    assert login.db is not None
    login.db.close()
    act = ActivationDialog(tmp_path / "new", "Your free trial has ended.")
    act.show()
    shot(act, "03_activation")
    act.close()


def test_every_page_opens(env):
    from rental.ui.main_window import NAV, MainWindow
    win = MainWindow(env["db"], env["data"])
    win.resize(1366, 768)
    win.show()
    for i, (key, *_rest) in enumerate(NAV):
        page = win.open_page(key)
        assert page is not None, key
        QtWidgets.QApplication.processEvents()
        shot(win, f"10_page_{i:02d}_{key}")
    win._restored = True
    win.close()
    assert not errors(env), errors(env)


def test_full_rental_flow_through_screens(env, monkeypatch):
    from rental.ui import pages_rentals
    from rental.ui.main_window import MainWindow
    db = env["db"]
    saved = []
    monkeypatch.setattr(pages_rentals, "after_rental_saved", lambda parent, db_, rid: saved.append(rid))
    win = MainWindow(db, env["data"])
    win.resize(1366, 768)
    win.show()
    page = win.open_page("new_rental", customer_id=env["cust"])
    page._add_line(env["drill"])
    page._add_line(env["comp"])
    assert len(page.lines) == 2
    ln = page.lines[0]
    ln.qty.setValue(2)
    from rental.ui.widgets import set_combo
    set_combo(ln.duration, env["types"]["Full Day"])
    ln.value.setText("2")
    page.advance.set_paisa(100000)
    page.update_totals()
    QtWidgets.QApplication.processEvents()
    shot(win, "20_new_rental_filled")
    page.save()
    assert not errors(env), errors(env)
    assert len(saved) == 1
    rid = saved[0]
    s = rentals.summary(db, rid)
    assert s["total"] == 2 * 2 * 100000 + 250000
    assert s["paid"] == 100000
    assert inventory.get_item(db, env["drill"])["rented_qty"] == 2

    active = win.open_page("active")
    assert active.table.rowCount() == 1
    shot(win, "21_active_rentals")

    det = pages_rentals.RentalDetailsDialog(win, db, rid)
    det.show()
    shot(det, "22_rental_details")
    det.close()

    ext = pages_rentals.ExtendDialog(win, db, rid)
    ext.show()
    shot(ext, "23_extend")
    ext.save()
    assert rentals.summary(db, rid)["charges"]["extension"] > 0

    # partial return: 1 drill good
    ret = pages_rentals.ReturnDialog(win, db, rid)
    ret.show()
    ret.w[0]["spins"][0].setValue(1)
    shot(ret, "24_return_partial")
    ret.save()
    assert not errors(env), errors(env)
    s = rentals.summary(db, rid)
    assert s["status"] in ("Partially Returned", "Overdue", "Due Today") and s["outstanding_qty"] == 2

    # final return: 1 drill damaged, compressor good, settle with deposit/payment
    ret = pages_rentals.ReturnDialog(win, db, rid)
    ret.show()
    ret.w[0]["spins"][1].setValue(1)
    ret.w[1]["spins"][0].setValue(1)
    ret.ch["damage"].set_paisa(50000)
    ret.auto_settle()
    shot(ret, "25_return_final")
    ret.save()
    assert not errors(env), errors(env)
    s = rentals.summary(db, rid)
    assert s["rental"]["status"] == "Completed" and s["balance"] == 0
    assert inventory.get_item(db, env["drill"])["damaged_qty"] == 1
    assert inventory.stock_check(db) == []
    win._restored = True
    win.close()


def test_sale_payment_expense_reports(env):
    from rental.ui import pages_customers, pages_money, pages_reports, pages_sales
    from rental.ui.main_window import MainWindow
    db = env["db"]
    win = MainWindow(db, env["data"])
    win.show()
    pos = win.open_page("sales")
    pos.customer.set_customer(env["cust"])
    pos._add(env["comp"])
    pos.paid.set_paisa(1000000)
    pos.update_totals()
    shot(win, "30_pos")
    pos.save()
    assert not errors(env), errors(env)
    sid = db.value("SELECT MAX(id) FROM sales")
    assert sales.details(db, sid)["balance"] == 3500000

    d = pages_customers.ReceivePaymentDialog(win, db, env["cust"], ("sale", sid))
    d.show()
    shot(d, "31_receive_payment")
    d.save()
    assert sales.details(db, sid)["balance"] == 0

    acc = pages_customers.CustomerAccountDialog(win, db, env["cust"])
    acc.show()
    shot(acc, "32_customer_account")
    acc.close()

    e = pages_money.ExpenseDialog(win, db)
    e.title_.setText("Shop rent")
    e.amount.set_paisa(2000000)
    e.save()
    assert db.value("SELECT COUNT(*) FROM expenses") == 1

    acc_page = win.open_page("accounts")
    shot(win, "33_accounts")
    acc_page.load_month()

    rep = win.open_page("reports")
    assert isinstance(rep, pages_reports.ReportsPage)
    for i in range(rep.list.count()):
        rep.list.setCurrentRow(i)
        assert rep.report is not None
        if i in (0, 16):
            shot(win, f"34_report_{i}")
    rep.export("pdf")
    rep.export("xlsx")
    assert not errors(env), errors(env)
    win._restored = True
    win.close()


def test_inventory_and_other_dialogs(env):
    from rental.ui import pages_customers, pages_inventory, pages_maintenance, pages_rentals
    from rental.ui.main_window import MainWindow
    db = env["db"]
    win = MainWindow(db, env["data"])
    item = pages_inventory.ItemDialog(win, db)
    item.show()
    shot(item, "40_item_new")
    item.name.setText("Generator 5kVA")
    item.qty.setValue(2)
    chk, price = item.rate_rows[env["types"]["Full Day"]]
    chk.setChecked(True)
    price.set_paisa(300000)
    item.save()
    assert item.result_value
    edit = pages_inventory.ItemDialog(win, db, env["drill"])
    edit.show()
    shot(edit, "41_item_edit")
    edit.save()
    for dlg, name in ((pages_inventory.StockAdjustDialog(win, db, env["drill"]), "42_stock_adjust"),
                      (pages_inventory.ItemHistoryDialog(win, db, env["drill"]), "43_item_history"),
                      (pages_inventory.ItemPicker(win, db, "rent"), "44_item_picker"),
                      (pages_customers.CustomerDialog(win, db), "45_customer_new"),
                      (pages_customers.CustomerPicker(win, db), "46_customer_picker"),
                      (pages_maintenance.ReportDamageDialog(win, db), "47_report_damage")):
        dlg.show()
        shot(dlg, name)
        dlg.close()
    rid = rentals.create_rental(db, env["cust"], [{"item_id": env["drill"], "qty": 1,
                                                   "rate_type_id": env["types"]["Hourly"]}], security_deposit=10000)
    for dlg, name in ((pages_rentals.DepositDialog(win, db, rid), "48_deposit"),
                      (pages_rentals.ChargeDialog(win, db, rid), "49_charge")):
        dlg.show()
        shot(dlg, name)
        dlg.close()
    payments.record_payment(db, env["cust"], 500000, "Cash", "Advance")
    r = pages_customers.RefundDialog(win, db, env["cust"])
    r.show()
    shot(r, "50_refund")
    r.close()
    assert not errors(env), errors(env)


def test_pdf_documents_render_with_qt(env, tmp_path):
    from PySide6.QtPdf import QPdfDocument
    from rental.services import documents
    db = env["db"]
    rid = rentals.create_rental(db, env["cust"], [{"item_id": env["drill"], "qty": 1,
                                                   "rate_type_id": env["types"]["Full Day"]}], advance=50000)
    for path in (documents.rental_agreement(db, rid, tmp_path / "a.pdf"),
                 documents.rental_receipt(db, rid, tmp_path / "t.pdf", "Thermal")):
        doc = QPdfDocument()
        doc.load(str(path))
        assert doc.pageCount() >= 1
        img = doc.render(0, doc.pagePointSize(0).toSize())
        assert not img.isNull()
        folder = os.environ.get("UI_SHOTS")
        if folder:
            img.save(os.path.join(folder, f"60_{path.stem}.png"))
