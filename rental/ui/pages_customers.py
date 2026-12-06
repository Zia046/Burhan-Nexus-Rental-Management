"""Customers: list, registration form, picker, customer account (history, balances, payments, statement)."""
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget)

from ..services import customers, payments, rentals, sales
from ..services.common import PAYMENT_METHODS, ServiceError, can
from . import printing
from . import widgets as W


class CustomerDialog(W.Dialog):
    """Add / edit. Fields in this order: Name, Father Name, CNIC, Mobile, Address."""

    def __init__(self, parent, db, customer_id=None):
        super().__init__(parent, "Edit Customer" if customer_id else "New Customer", 520, 420)
        self.db, self.customer_id = db, customer_id
        f = QFormLayout()
        self.name = QLineEdit()
        self.father = QLineEdit()
        self.cnic = QLineEdit()
        self.cnic.setInputMask("99999-9999999-9;_")
        self.mobile = QLineEdit()
        self.mobile.setPlaceholderText("03xxxxxxxxx")
        self.address = QPlainTextEdit()
        self.address.setFixedHeight(60)
        self.notes = QLineEdit()
        f.addRow("Customer Name *", self.name)
        f.addRow("Father Name", self.father)
        f.addRow("CNIC Number *", self.cnic)
        f.addRow("Mobile Number *", self.mobile)
        f.addRow("Address *", self.address)
        f.addRow("Notes", self.notes)
        self.layout_.addLayout(f)
        self.err = W.label("", "error", wrap=True)
        self.layout_.addWidget(self.err)
        self.layout_.addStretch(1)
        self.add_buttons("Save Customer", self.save)
        if customer_id:
            c = customers.get(db, customer_id)
            self.name.setText(c["name"])
            self.father.setText(c["father_name"])
            self.cnic.setText(c["cnic"].replace("-", ""))
            self.mobile.setText(c["mobile"])
            self.address.setPlainText(c["address"])
            self.notes.setText(c["notes"])
        self.cnic.editingFinished.connect(self.check_duplicate)

    def check_duplicate(self):
        dup = customers.find_duplicate(self.db, self.cnic.text(), self.customer_id)
        if dup and not self.customer_id:
            if W.confirm(self, f"This CNIC is already registered:\n\n{dup['name']} ({dup['code']})\n"
                               f"Mobile: {dup['mobile']}\n\nUse this existing customer?", "Customer already exists"):
                self.result_value = dup["id"]
                self.accept()

    def save(self):
        args = (self.name.text(), self.father.text(), self.cnic.text(), self.mobile.text(),
                self.address.toPlainText(), self.notes.text())
        try:
            if self.customer_id:
                customers.update_customer(self.db, self.customer_id, *args)
                self.result_value = self.customer_id
            else:
                self.result_value = customers.add_customer(self.db, *args)
        except ServiceError as exc:
            self.err.setText(str(exc))
            return
        self.accept()


class CustomerPicker(W.Dialog):
    """Find an existing customer (name, CNIC, mobile) or register a new one."""

    def __init__(self, parent, db):
        super().__init__(parent, "Select Customer", 860, 560)
        self.db = db
        self.search = W.SearchBox("Search by name, CNIC or mobile number...")
        self.search.search.connect(self.load)
        self.layout_.addLayout(W.hbox(self.search, None, W.button("+ New Customer", self.new, "success")))
        self.table = W.Table([("ID", "text"), ("Name", "text"), ("Father Name", "text"), ("CNIC", "text"),
                              ("Mobile", "text"), ("Address", "text"), ("Balance", "money")])
        self.table.activated_row.connect(self.pick)
        self.layout_.addWidget(self.table, 1)
        self.add_buttons("Select", lambda: self.pick(self.table.current_data()))
        self.load("")
        self.search.setFocus()

    def load(self, text):
        rows = customers.search(self.db, text, 300)
        self.table.fill([[c["code"], c["name"], c["father_name"], c["cnic"], c["mobile"], c["address"],
                          payments.customer_balance(self.db, c["id"])["net_due"]] for c in rows], [c["id"] for c in rows])
        if rows:
            self.table.selectRow(0)

    def pick(self, cid):
        if cid:
            self.result_value = cid
            self.accept()

    def new(self):
        d = CustomerDialog(self, self.db)
        if d.exec() and d.result_value:
            self.result_value = d.result_value
            self.accept()


def pick_customer(parent, db):
    d = CustomerPicker(parent, db)
    return d.result_value if d.exec() else None


class ReceivePaymentDialog(W.Dialog):
    """Receive money from a customer against a chosen transaction, or oldest dues first."""

    def __init__(self, parent, db, customer_id, doc=None):
        super().__init__(parent, "Receive Payment", 560, 420)
        self.db, self.customer_id = db, customer_id
        c = customers.get(db, customer_id)
        bal = payments.customer_balance(db, customer_id)
        self.layout_.addWidget(W.label(f"{c['name']}  ({c['code']})  -  {c['mobile']}", "big"))
        self.layout_.addWidget(W.label(f"Total due: {W.money_text(db, max(0, bal['net_due']))}"
                                       + (f"    Credit: {W.money_text(db, bal['credit'])}" if bal["credit"] else ""),
                                       "subtitle"))
        f = QFormLayout()
        self.target = W.combo([("Oldest dues first (automatic)", "")] +
                              [(f"{d['number']}  -  due {W.money_text(db, d['balance'])}", f"{d['doc_type']}:{d['doc_id']}")
                               for d in payments.outstanding_docs(db, customer_id)])
        if doc:
            W.set_combo(self.target, f"{doc[0]}:{doc[1]}")
        self.amount = W.MoneyEdit(0)
        self.method = W.combo(PAYMENT_METHODS)
        self.ptype = W.combo(["Partial Payment", "Final Payment", "Balance Payment", "Advance", "Additional Payment"])
        self.when = W.datetime_edit()
        self.when.setEnabled(can(db, "edit_datetime"))
        self.notes = QLineEdit()
        f.addRow("Apply to", self.target)
        f.addRow("Amount *", self.amount)
        f.addRow("Payment Method", self.method)
        f.addRow("Payment Type", self.ptype)
        f.addRow("Date and Time", self.when)
        f.addRow("Notes", self.notes)
        self.layout_.addLayout(f)
        self.target.currentIndexChanged.connect(self._fill_due)
        self._fill_due()
        self.layout_.addStretch(1)
        self.add_buttons("Receive Payment", self.save)

    def _target(self):
        t = self.target.currentData()
        if not t:
            return None
        kind, _, num = t.partition(":")
        return kind, int(num)

    def _fill_due(self):
        t = self._target()
        if t:
            self.amount.set_paisa(payments.doc_balance(self.db, *t))

    @W.safe
    def save(self):
        amt = self.amount.paisa()
        t = self._target()
        allocs = [(t[0], t[1], min(amt, payments.doc_balance(self.db, *t)))] if t else None
        pid = payments.record_payment(self.db, self.customer_id, amt, self.method.currentData(),
                                      self.ptype.currentData(), allocs, self.notes.text(), W.dt_value(self.when))
        self.result_value = pid
        if W.confirm(self, "Payment saved. Print a receipt?", "Payment received"):
            printing.payment_receipt(self, self.db, pid)
        self.accept()


class RefundDialog(W.Dialog):
    def __init__(self, parent, db, customer_id):
        super().__init__(parent, "Refund Customer Credit", 480, 300)
        self.db, self.customer_id = db, customer_id
        credit = payments.customer_balance(db, customer_id)["credit"]
        self.layout_.addWidget(W.label(f"Customer credit available: {W.money_text(db, credit)}", "big"))
        f = QFormLayout()
        self.amount = W.MoneyEdit(credit)
        self.method = W.combo(PAYMENT_METHODS)
        self.notes = QLineEdit()
        f.addRow("Refund Amount", self.amount)
        f.addRow("Paid by", self.method)
        f.addRow("Notes", self.notes)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Pay Refund", self.save)

    @W.safe
    def save(self):
        pid = payments.refund(self.db, self.customer_id, self.amount.paisa(), self.method.currentData(),
                              self.notes.text())
        if W.confirm(self, "Refund saved. Print a voucher?"):
            printing.payment_receipt(self, self.db, pid)
        self.accept()


class CustomerAccountDialog(W.Dialog):
    """Everything about one customer: details, rentals, sales, payments, damage / late history, balances."""

    def __init__(self, parent, db, customer_id):
        super().__init__(parent, "Customer Account", 1080, 680)
        self.db, self.customer_id = db, customer_id
        self.head = W.label("", "big")
        self.sub = W.label("", "subtitle", wrap=True)
        self.layout_.addWidget(self.head)
        self.layout_.addWidget(self.sub)
        self.cards = {}
        row = QHBoxLayout()
        for key, title in (("rental_due", "Pending Rental Balance"), ("sale_due", "Pending Sales Balance"),
                           ("credit", "Customer Credit"), ("deposit", "Security Deposit Held"),
                           ("net_due", "Net Amount Due")):
            self.cards[key] = W.StatCard(title)
            row.addWidget(self.cards[key])
        self.layout_.addLayout(row)
        acts = QHBoxLayout()
        acts.addWidget(W.button("Receive Payment", self.receive, "success"))
        acts.addWidget(W.button("Refund Credit", self.refund, "secondary"))
        acts.addWidget(W.button("Print Statement", lambda: printing.customer_statement(self, db, customer_id), "secondary"))
        acts.addWidget(W.button("Edit Customer", self.edit, "secondary"))
        acts.addWidget(W.button("New Rental", self.new_rental, "secondary"))
        acts.addStretch(1)
        self.layout_.addLayout(acts)
        self.tabs = QTabWidget()
        self.t_rentals = W.Table([("Rental ID", "text"), ("Issued", "dt"), ("Items", "text"), ("Status", "status"),
                                  ("Charges", "money"), ("Paid", "money"), ("Balance", "money")])
        self.t_rentals.activated_row.connect(self.open_rental)
        self.t_sales = W.Table([("Sale ID", "text"), ("Date", "dt"), ("Status", "status"), ("Total", "money"),
                                ("Paid", "money"), ("Balance", "money")])
        self.t_pay = W.Table([("Payment ID", "text"), ("Date", "dt"), ("Type", "text"), ("Method", "text"),
                              ("Amount", "money"), ("Notes", "text")])
        self.t_issues = W.Table([("Rental ID", "text"), ("Returned", "dt"), ("Item", "text"), ("Qty", "int"),
                                 ("Condition", "text"), ("Late (hours)", "num")])
        self.t_ledger = W.Table([("Date", "dt"), ("Reference", "text"), ("Description", "text"), ("Charges", "money"),
                                 ("Payments", "money"), ("Balance", "money")])
        for w, t in ((self.t_rentals, "Rental History"), (self.t_sales, "Sales History"), (self.t_pay, "Payment History"),
                     (self.t_issues, "Damage && Late Returns"), (self.t_ledger, "Account Ledger")):
            self.tabs.addTab(w, t)
        self.layout_.addWidget(self.tabs, 1)
        self.add_buttons("Close", self.accept, cancel_text="Close")
        self.ok_button.hide()
        self.load()

    def load(self):
        from ..services import documents
        c = customers.get(self.db, self.customer_id)
        self.head.setText(f"{c['name']}   ({c['code']})")
        self.sub.setText(f"Father Name: {c['father_name'] or '-'}    CNIC: {c['cnic']}    Mobile: {c['mobile']}    "
                         f"Address: {c['address']}")
        b = payments.customer_balance(self.db, self.customer_id)
        dep = self.db.value("SELECT COALESCE(SUM(CASE kind WHEN 'Collected' THEN amount ELSE -amount END),0) "
                            "FROM deposits WHERE customer_id=?", (self.customer_id,), 0)
        for k in ("rental_due", "sale_due", "credit", "net_due"):
            self.cards[k].set(f"{b[k] / 100:,.2f}")
        self.cards["deposit"].set(f"{dep / 100:,.2f}")
        h = rentals.customer_history(self.db, self.customer_id)
        rs = h["rentals"]
        self.t_rentals.fill([[r["rental_no"], r["issued_at"], r["items"], r["display_status"], r["total"], r["paid"],
                              r["balance"]] for r in rs], [r["id"] for r in rs])
        ss = sales.list_sales(self.db, customer_id=self.customer_id)
        self.t_sales.fill([[s["sale_no"], s["sold_at"], s["status"], s["total"], s["paid"], s["balance"]] for s in ss],
                          [s["id"] for s in ss])
        ps = payments.list_payments(self.db, customer_id=self.customer_id)
        self.t_pay.fill([[p["payment_no"], p["paid_at"], p["payment_type"], p["method"], p["amount"], p["notes"]]
                         for p in ps], [p["id"] for p in ps])
        self.t_issues.fill([[x["rental_no"], x["returned_at"], x["item_name"], x["qty"], x["condition"],
                             round(x["late_minutes"] / 60, 1)] for x in h["issues"]])
        led = documents.statement_rows(self.db, self.customer_id)
        self.t_ledger.fill([[e["at"], e["ref"], e["description"], e["debit"] or None, e["credit"] or None, e["balance"]]
                            for e in led])

    def receive(self):
        if ReceivePaymentDialog(self, self.db, self.customer_id).exec():
            self.load()

    def refund(self):
        if RefundDialog(self, self.db, self.customer_id).exec():
            self.load()

    def edit(self):
        if CustomerDialog(self, self.db, self.customer_id).exec():
            self.load()

    def new_rental(self):
        main = self.parent().main if hasattr(self.parent(), "main") else None
        self.accept()
        if main:
            main.open_page("new_rental", customer_id=self.customer_id)

    def open_rental(self, rid):
        if rid:
            from .pages_rentals import RentalDetailsDialog
            RentalDetailsDialog(self, self.db, rid).exec()
            self.load()


class CustomersPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Customers", "Search by name, CNIC or mobile number")
        self.add_action("+ New Customer", self.new, "success")
        self.add_action("Open Account", self.open_selected, "secondary")
        self.add_action("Edit", self.edit, "secondary")
        self.add_action("Delete", self.delete, "remove")
        self.search = W.SearchBox("Search customers...")
        self.search.search.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(self.search, None))
        self.table = W.Table([("Customer ID", "text"), ("Name", "text"), ("Father Name", "text"), ("CNIC", "text"),
                              ("Mobile", "text"), ("Address", "text"), ("Rentals", "int"), ("Balance Due", "money")])
        self.table.activated_row.connect(self.open_account)
        self.outer.addWidget(self.table, 1)

    def refresh(self):
        rows = customers.search(self.db, self.search.text(), 2000)
        data = []
        for c in rows:
            n = self.db.value("SELECT COUNT(*) FROM rentals WHERE customer_id=?", (c["id"],), 0)
            data.append([c["code"], c["name"], c["father_name"], c["cnic"], c["mobile"], c["address"], n,
                         payments.customer_balance(self.db, c["id"])["net_due"]])
        self.table.fill(data, [c["id"] for c in rows])

    def new(self):
        d = CustomerDialog(self, self.db)
        if d.exec():
            self.refresh()

    def edit(self):
        cid = self.table.current_data()
        if cid and CustomerDialog(self, self.db, cid).exec():
            self.refresh()

    def open_selected(self):
        self.open_account(self.table.current_data())

    def open_account(self, cid):
        if cid:
            CustomerAccountDialog(self, self.db, cid).exec()
            self.refresh()

    @W.safe
    def delete(self):
        cid = self.table.current_data()
        if cid and W.confirm(self, "Delete this customer? (Only possible when there are no transactions.)"):
            customers.delete_customer(self.db, cid)
            self.refresh()


class CustomerBox(QWidget):
    """Customer selector used on New Rental and Sales screens."""

    def __init__(self, db, parent=None, optional=False):
        super().__init__(parent)
        self.db = db
        self.customer_id = None
        self.optional = optional
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.info = W.label("No customer selected" if not optional else "Walk-in customer", "big")
        self.detail = W.label("", "subtitle", wrap=True)
        row = QHBoxLayout()
        row.addWidget(W.button("Select Customer...", self.pick))
        row.addWidget(W.button("+ New Customer", self.new, "secondary"))
        if optional:
            row.addWidget(W.button("Walk-in", lambda: self.set_customer(None), "secondary"))
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(self.info)
        lay.addWidget(self.detail)
        self.on_change = None

    def pick(self):
        cid = pick_customer(self, self.db)
        if cid:
            self.set_customer(cid)

    def new(self):
        d = CustomerDialog(self, self.db)
        if d.exec() and d.result_value:
            self.set_customer(d.result_value)

    def set_customer(self, cid):
        self.customer_id = cid
        if not cid:
            self.info.setText("Walk-in customer" if self.optional else "No customer selected")
            self.detail.setText("")
        else:
            c = customers.get(self.db, cid)
            b = payments.customer_balance(self.db, cid)
            n = self.db.value("SELECT COUNT(*) FROM rentals WHERE customer_id=?", (cid,), 0)
            open_n = self.db.value("SELECT COUNT(*) FROM rentals WHERE customer_id=? AND status='Open'", (cid,), 0)
            self.info.setText(f"{c['name']}  ({c['code']})")
            prev = (f"Previous balance: {W.money_text(self.db, b['net_due'])}" if b["net_due"] > 0 else
                    f"Credit: {W.money_text(self.db, -b['net_due'])}" if b["net_due"] < 0 else "No previous balance")
            self.detail.setText(f"S/O {c['father_name'] or '-'}  |  CNIC {c['cnic']}  |  {c['mobile']}  |  {c['address']}\n"
                                f"{prev}  |  Rentals: {n} ({open_n} open)")
        if self.on_change:
            self.on_change(cid)
