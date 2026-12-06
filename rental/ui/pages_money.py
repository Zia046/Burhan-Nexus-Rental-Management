"""Payments ledger, Expenses, and Accounts (daily closing, monthly summary, key balances)."""
from datetime import date, timedelta

from PySide6.QtWidgets import (QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QPlainTextEdit, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..money import plain
from ..services import accounts, expenses, payments
from ..services.common import PAYMENT_METHODS, can, show_d
from . import printing
from . import widgets as W
from .pages_customers import ReceivePaymentDialog, pick_customer


class PaymentsPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Payments", "Complete payment ledger - nothing is ever deleted")
        self.add_action("Receive Payment", self.receive, "success")
        self.add_action("Print Receipt", self.print_sel, "secondary")
        if can(self.db, "refunds"):
            self.add_action("Reverse Payment", self.reverse, "remove")
        self.d1, self.d2 = W.date_edit(date.today() - timedelta(days=30)), W.date_edit()
        self.method = W.combo([("All methods", None)] + list(PAYMENT_METHODS) + ["Security Deposit"])
        self.search = W.SearchBox("Payment ID, customer, rental or sale...")
        for w in (self.d1, self.d2):
            w.dateChanged.connect(lambda *_: self.refresh())
        self.method.currentIndexChanged.connect(lambda _: self.refresh())
        self.search.search.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(QLabel("From"), self.d1, QLabel("To"), self.d2, self.method, self.search, None))
        self.table = W.Table([("Payment ID", "text"), ("Date", "dt"), ("Customer", "text"), ("Transaction", "text"),
                              ("Type", "text"), ("Method", "text"), ("Amount", "money"), ("Notes", "text"),
                              ("By", "text")])
        self.table.activated_row.connect(lambda pid: pid and printing.payment_receipt(self, self.db, pid))
        self.outer.addWidget(self.table, 1)
        self.summary = W.label("", "subtitle")
        self.outer.addWidget(self.summary)

    def refresh(self):
        ps = payments.list_payments(self.db, W.d_value(self.d1), W.d_value(self.d2), None, self.method.currentData(),
                                    self.search.text())
        rows = []
        for p in ps:
            docs = ", ".join(a["number"] for a in payments.allocations_of(self.db, p["id"]) if a["amount"] > 0)
            rows.append([p["payment_no"], p["paid_at"], p["customer"] or "Walk-in",
                         docs or p["rental_no"] or p["sale_no"] or "On account", p["payment_type"], p["method"],
                         p["amount"], p["notes"], p["created_by"]])
        self.table.fill(rows, [p["id"] for p in ps])
        inn = sum(p["amount"] for p in ps if p["amount"] > 0 and p["method"] != "Security Deposit")
        out = -sum(p["amount"] for p in ps if p["amount"] < 0)
        self.summary.setText(f"{len(ps)} entries  |  received {plain(inn)}  |  refunded / reversed {plain(out)}")

    def receive(self):
        cid = pick_customer(self, self.db)
        if cid and ReceivePaymentDialog(self, self.db, cid).exec():
            self.refresh()

    def print_sel(self):
        pid = self.table.current_data()
        if pid:
            printing.payment_receipt(self, self.db, pid)

    @W.safe
    def reverse(self):
        pid = self.table.current_data()
        if not pid:
            W.info(self, "Select the payment to reverse.")
            return
        reason, ok = QInputDialog.getText(self, "Reverse Payment", "Reason for the reversal (kept in the ledger):")
        if ok and W.confirm(self, "Record a reversal for this payment? The original stays in the ledger."):
            payments.reverse_payment(self.db, pid, reason)
            self.refresh()


class ExpenseDialog(W.Dialog):
    def __init__(self, parent, db):
        super().__init__(parent, "Add Expense", 500, 380)
        self.db = db
        f = QFormLayout()
        self.title_ = QLineEdit()
        self.category = W.combo(expenses.categories(db))
        self.category.setEditable(True)
        self.amount = W.MoneyEdit(0)
        self.when = W.datetime_edit()
        self.method = W.combo(PAYMENT_METHODS)
        self.desc = QPlainTextEdit()
        self.desc.setFixedHeight(60)
        f.addRow("Expense Title *", self.title_)
        f.addRow("Expense Category *", self.category)
        f.addRow("Amount *", self.amount)
        f.addRow("Date", self.when)
        f.addRow("Payment Method", self.method)
        f.addRow("Description", self.desc)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Save Expense", self.save)

    @W.safe
    def save(self):
        expenses.add_expense(self.db, self.title_.text(), self.category.currentText(), self.amount.paisa(),
                             W.dt_value(self.when), self.method.currentData(), self.desc.toPlainText())
        self.accept()


class ExpensesPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Expenses", "Business expenses (voided entries stay in history)")
        self.add_action("+ Add Expense", self.add, "success")
        self.add_action("Void Expense", self.void, "remove")
        self.d1, self.d2 = W.date_edit(date.today().replace(day=1)), W.date_edit()
        self.cat = W.combo([("All categories", None)] + expenses.categories(self.db))
        self.search = W.SearchBox("Search expenses...")
        for w in (self.d1, self.d2):
            w.dateChanged.connect(lambda *_: self.refresh())
        self.cat.currentIndexChanged.connect(lambda _: self.refresh())
        self.search.search.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(QLabel("From"), self.d1, QLabel("To"), self.d2, self.cat, self.search, None))
        self.table = W.Table([("Expense ID", "text"), ("Date", "dt"), ("Title", "text"), ("Category", "text"),
                              ("Method", "text"), ("Amount", "money"), ("Description", "text"), ("Status", "text")])
        self.outer.addWidget(self.table, 1)
        self.summary = W.label("", "subtitle")
        self.outer.addWidget(self.summary)

    def refresh(self):
        es = expenses.list_expenses(self.db, W.d_value(self.d1), W.d_value(self.d2), self.cat.currentData(),
                                    self.search.text())
        self.table.fill([[e["expense_no"], e["spent_at"], e["title"], e["category"], e["method"], e["amount"],
                          e["description"], f"VOID: {e['void_reason']}" if e["voided"] else "OK"] for e in es],
                        [e["id"] for e in es],
                        [("#94A3B8", None) if e["voided"] else None for e in es])
        self.summary.setText(f"Total (not voided): {plain(sum(e['amount'] for e in es if not e['voided']))}")

    def add(self):
        if ExpenseDialog(self, self.db).exec():
            self.refresh()

    @W.safe
    def void(self):
        eid = self.table.current_data()
        if not eid:
            return
        reason, ok = QInputDialog.getText(self, "Void Expense", "Reason:")
        if ok:
            expenses.void_expense(self.db, eid, reason)
            self.refresh()


class AccountsPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Accounts", "Income, cash, receivables, deposits and profit - kept separate")
        self.cards = {}
        grid = QGridLayout()
        for i, (k, t) in enumerate((("cash", "Cash in Hand"), ("receivable", "Outstanding Receivables"),
                                    ("deposits", "Security Deposits Held (liability)"),
                                    ("credit", "Customer Credit (owed back)"))):
            self.cards[k] = W.StatCard(t)
            grid.addWidget(self.cards[k], 0, i)
        self.outer.addLayout(grid)
        tabs = QTabWidget()
        # daily
        day = QWidget()
        dl = QVBoxLayout(day)
        self.day = W.date_edit()
        self.day.dateChanged.connect(lambda *_: self.refresh())
        dl.addLayout(W.hbox(QLabel("Day"), self.day, None))
        cols = QHBoxLayout()
        self.g_income = QGroupBox("Income (earned)")
        self.f_income = QFormLayout(self.g_income)
        self.g_cash = QGroupBox("Cash Movement (all methods)")
        self.f_cash = QFormLayout(self.g_cash)
        self.g_close = QGroupBox("Daily Closing (cash method)")
        self.f_close = QFormLayout(self.g_close)
        cols.addWidget(self.g_income)
        cols.addWidget(self.g_cash)
        cols.addWidget(self.g_close)
        dl.addLayout(cols)
        self.counted = W.MoneyEdit(0)
        self.close_notes = QLineEdit()
        self.close_btn = W.button("Close Day", self.close_day, "success")
        dl.addLayout(W.hbox(QLabel("Counted cash:"), self.counted, QLabel("Notes:"), self.close_notes, self.close_btn, None))
        dl.addStretch(1)
        tabs.addTab(day, "Daily Closing")
        # monthly
        mon = QWidget()
        ml = QVBoxLayout(mon)
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(date.today().year)
        self.month = W.combo([(date(2000, m, 1).strftime("%B"), m) for m in range(1, 13)], date.today().month)
        self.year.valueChanged.connect(lambda *_: self.load_month())
        self.month.currentIndexChanged.connect(lambda *_: self.load_month())
        ml.addLayout(W.hbox(QLabel("Month"), self.month, self.year, None))
        self.mtable = W.Table([("Day", "d"), ("Rental Income", "money"), ("Recoveries", "money"), ("Sales", "money"),
                               ("Cost of Sales", "money"), ("Expenses", "money"), ("Net Profit", "money"),
                               ("Cash In", "money"), ("Cash Out", "money")])
        ml.addWidget(self.mtable, 1)
        self.msum = W.label("", "subtitle", wrap=True)
        ml.addWidget(self.msum)
        tabs.addTab(mon, "Monthly Financial Summary")
        tabs.currentChanged.connect(lambda i: self.load_month() if i == 1 else None)
        self.outer.addWidget(tabs, 1)
        self.opening = W.MoneyEdit(accounts.opening_cash(self.db))
        if can(self.db, "settings"):
            self.outer.addLayout(W.hbox(QLabel("Opening cash (when you started using the software):"), self.opening,
                                        W.button("Save", self.save_opening, "secondary"), None))

    def refresh(self):
        self.cards["cash"].set(plain(accounts.cash_in_hand(self.db)))
        rec = accounts.receivables(self.db)
        self.cards["receivable"].set(plain(rec["total_due"]))
        self.cards["deposits"].set(plain(accounts.deposit_liability(self.db)))
        self.cards["credit"].set(plain(rec["customer_credit"]))
        s = accounts.daily_summary(self.db, W.d_value(self.day))
        self._fill(self.f_income, [("Rental Income", s["rental_income"]), ("Damage / Missing Recoveries", s["recovery_income"]),
                                   ("Sales Income", s["sales_income"]), ("Total Income", s["total_income"]),
                                   ("Cost of Goods Sold", -s["cogs"]), ("Expenses", -s["expenses"]),
                                   ("Net Profit", s["net_profit"])])
        f = s["cash_flow"]
        self._fill(self.f_cash, [("Payments Received", f["payments_in"]), ("Deposits Collected", f["deposits_in"]),
                                 ("Refunds Paid", -f["refunds_out"]), ("Deposits Refunded", -f["deposits_out"]),
                                 ("Expenses Paid", -f["expenses"]), ("Net Cash Flow", f["net"])])
        rows = [("Opening Cash", s["opening_cash"]), ("Cash In", s["cash_only"]["total_in"]),
                ("Cash Out", -s["cash_only"]["total_out"]), ("Expected Closing Cash", s["closing_cash"]),
                ("Of which deposits held", s["deposits_held"])]
        c = s["closing"]
        if c:
            rows += [("Counted (closed)", c["counted_cash"]), ("Difference", c["difference"])]
        self._fill(self.f_close, rows)
        self.close_btn.setEnabled(not c)
        if not c:
            self.counted.set_paisa(s["closing_cash"])
        self.f_close.addRow("Activity", QLabel(f"{s['new_rentals']} rentals, {s['returns']} returns, "
                                               f"{s['sales_count']} sales"))

    @staticmethod
    def _fill(form, rows):
        while form.rowCount():
            form.removeRow(0)
        for label_, v in rows:
            lab = QLabel(plain(v))
            if label_ in ("Total Income", "Net Profit", "Net Cash Flow", "Expected Closing Cash"):
                lab.setStyleSheet("font-weight: 800;")
            form.addRow(label_, lab)

    @W.safe
    def close_day(self):
        if W.confirm(self, f"Close {show_d(W.d_value(self.day).isoformat())} with counted cash "
                           f"{plain(self.counted.paisa())}?"):
            accounts.close_day(self.db, W.d_value(self.day), self.counted.paisa(), self.close_notes.text())
            self.refresh()

    def load_month(self):
        m = accounts.monthly_summary(self.db, self.year.value(), self.month.currentData())
        rows = [r for r in m["rows"] if any(r[k] for k in ("total_income", "expenses", "cash_in", "cash_out"))]
        self.mtable.fill([[r["day"], r["rental_income"], r["recovery_income"], r["sales_income"], r["cogs"],
                           r["expenses"], r["net_profit"], r["cash_in"], r["cash_out"]] for r in rows])
        t, f = m["totals"], m["flow"]
        self.msum.setText(f"Month total - Income {plain(t['total_income'])}  |  Cost of sales {plain(t['cogs'])}  |  "
                          f"Expenses {plain(t['expenses'])}  |  Written off {plain(t['written_off'])}  |  "
                          f"NET PROFIT {plain(t['net_profit'])}  |  Cash in {plain(f['total_in'])}, "
                          f"cash out {plain(f['total_out'])}")

    @W.safe
    def save_opening(self):
        from ..services import settings
        settings.set_value(self.db, "opening_cash", self.opening.paisa())
        self.refresh()
