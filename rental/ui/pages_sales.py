"""Sales & POS: new sale with barcode, cash or credit, printable invoice; sales list."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QSpinBox,
                               QTableWidget, QTabWidget, QVBoxLayout, QWidget, QInputDialog)

from ..money import mul, plain
from ..services import inventory, sales
from ..services.common import PAYMENT_METHODS, ServiceError, can
from . import printing
from . import widgets as W
from .pages_customers import CustomerBox
from .pages_inventory import ItemPicker


class SalesPage(W.Page):
    COLS = ["Code", "Product", "Available", "Qty", "Unit Price", "Discount", "Total", ""]

    def __init__(self, main):
        super().__init__(main, "Sales & POS", "Sell products (stock is shared with rentals)")
        self.rows = []
        tabs = QTabWidget()
        pos = QWidget()
        lay = QVBoxLayout(pos)
        g = QGroupBox("Customer (optional for cash sales, required for credit)")
        gl = QVBoxLayout(g)
        self.customer = CustomerBox(self.db, optional=True)
        self.customer.on_change = lambda _: self.update_totals()
        gl.addWidget(self.customer)
        lay.addWidget(g)
        self.code = QLineEdit()
        self.code.setPlaceholderText("Scan barcode / type product code and press Enter")
        self.code.returnPressed.connect(self.add_by_code)
        lay.addLayout(W.hbox(W.button("+ Add Product", self.add_product, "success"), self.code, None))
        self.grid = QTableWidget(0, len(self.COLS))
        self.grid.setHorizontalHeaderLabels(self.COLS)
        self.grid.verticalHeader().setVisible(False)
        self.grid.verticalHeader().setDefaultSectionSize(40)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for c, w in enumerate((100, 260, 80, 80, 120, 110, 120, 90)):
            self.grid.setColumnWidth(c, w)
        lay.addWidget(self.grid, 1)
        bottom = QHBoxLayout()
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Notes")
        left = QVBoxLayout()
        left.addWidget(self.notes)
        self.when = W.datetime_edit()
        self.when.setEnabled(can(self.db, "edit_datetime"))
        self._when_manual = False
        self._when_setting = False
        self.when.dateTimeChanged.connect(self._when_changed)
        left.addWidget(self.when)
        left.addStretch(1)
        bottom.addLayout(left, 1)
        g2 = QGroupBox("Totals")
        f = QFormLayout(g2)
        self.l_sub = QLabel("0.00")
        self.discount = W.MoneyEdit(0)
        self.l_total = W.label("0.00", "big")
        self.paid = W.MoneyEdit(0)
        self.method = W.combo(PAYMENT_METHODS)
        self.l_balance = QLabel("0.00")
        f.addRow("Subtotal", self.l_sub)
        f.addRow("Discount", self.discount)
        f.addRow("Grand Total", self.l_total)
        f.addRow("Amount Paid", self.paid)
        f.addRow("Payment Method", self.method)
        f.addRow("Remaining Balance", self.l_balance)
        self.discount.changed.connect(self.update_totals)
        self.paid.changed.connect(self.update_totals)
        bottom.addWidget(g2, 1)
        lay.addLayout(bottom)
        self.save_btn = W.button("Complete Sale", self.save, "success")
        self.save_btn.setMinimumHeight(42)
        lay.addLayout(W.hbox(None, W.button("Clear", self.clear, "secondary"), self.save_btn))
        tabs.addTab(pos, "New Sale")
        lst = QWidget()
        l2 = QVBoxLayout(lst)
        self.d1, self.d2 = W.date_edit(), W.date_edit()
        self.search = W.SearchBox("Sale ID or customer...")
        self.search.search.connect(lambda _: self.load_list())
        for d in (self.d1, self.d2):
            d.dateChanged.connect(lambda *_: self.load_list())
        l2.addLayout(W.hbox(QLabel("From"), self.d1, QLabel("To"), self.d2, self.search, None,
                            W.button("Print Invoice", self.print_selected, "secondary"),
                            W.button("Cancel Sale", self.cancel_selected, "remove") if can(self.db, "cancel") else None))
        self.list = W.Table([("Sale ID", "text"), ("Date", "dt"), ("Customer", "text"), ("Status", "status"),
                             ("Total", "money"), ("Paid", "money"), ("Balance", "money")])
        self.list.activated_row.connect(lambda sid: sid and printing.sale_invoice(self, self.db, sid))
        l2.addWidget(self.list, 1)
        tabs.addTab(lst, "Sales List")
        tabs.currentChanged.connect(lambda i: self.load_list() if i == 1 else None)
        self.outer.addWidget(tabs, 1)

    # ----- lines -----
    def add_product(self):
        d = ItemPicker(self, self.db, "sell")
        if d.exec() and d.result_value:
            self._add(d.result_value)

    def add_by_code(self):
        item = inventory.find_by_code(self.db, self.code.text())
        if not item:
            W.error(self, "No product with this code / barcode.")
            return
        self.code.clear()
        self._add(item["id"])

    def _add(self, item_id):
        item = inventory.get_item(self.db, item_id)
        if not item["is_sellable"]:
            W.error(self, f"'{item['name']}' is not for sale.")
            return
        for row in self.rows:
            if row["item"]["id"] == item_id:
                row["qty"].setValue(row["qty"].value() + 1)
                return
        qty = QSpinBox()
        qty.setRange(1, 100000)
        price = W.MoneyEdit(item["sale_price"])
        disc = W.MoneyEdit(0)
        total = QLabel("")
        total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row = {"item": item, "qty": qty, "price": price, "disc": disc, "total": total}
        rm = W.button("Remove", lambda: self._remove(row), "remove")
        r = self.grid.rowCount()
        self.grid.insertRow(r)
        for c, w in enumerate([QLabel(item["code"]), QLabel(item["name"]), QLabel(str(item["available_qty"])), qty,
                               price, disc, total, rm]):
            self.grid.setCellWidget(r, c, w)
        qty.valueChanged.connect(lambda *_: self.update_totals())
        price.changed.connect(self.update_totals)
        disc.changed.connect(self.update_totals)
        self.rows.append(row)
        self.update_totals()

    def _remove(self, row):
        i = self.rows.index(row)
        self.rows.pop(i)
        self.grid.removeRow(i)
        self.update_totals()

    def _lines(self):
        return [{"item_id": r["item"]["id"], "qty": r["qty"].value(), "unit_price": r["price"].paisa(),
                 "discount": r["disc"].paisa()} for r in self.rows]

    def update_totals(self):
        sub = 0
        for r in self.rows:
            t = mul(r["price"].paisa(), r["qty"].value()) - r["disc"].paisa()
            r["total"].setText(plain(t))
            sub += t
        total = sub - self.discount.paisa()
        self.l_sub.setText(plain(sub))
        self.l_total.setText(W.money_text(self.db, total))
        self.l_balance.setText(plain(total - self.paid.paisa()))

    def clear(self):
        self.rows.clear()
        self.grid.setRowCount(0)
        self.discount.set_paisa(0)
        self.paid.set_paisa(0)
        self.notes.clear()
        self.customer.set_customer(None)
        self.update_totals()

    @W.safe
    def save(self):
        if not self.rows:
            raise ServiceError("Add at least one product.")
        total = sum(mul(r["price"].paisa(), r["qty"].value()) - r["disc"].paisa() for r in self.rows) - self.discount.paisa()
        paid = self.paid.paisa()
        if not self.customer.customer_id and paid == 0 and total > 0:
            if W.confirm(self, f"Cash sale: receive the full amount {plain(total)} now?"):
                paid = total
        when = W.dt_value(self.when) if self._when_manual else None
        sid = sales.create_sale(self.db, self.customer.customer_id, self._lines(), self.discount.paisa(), paid,
                                self.method.currentData(), when, self.notes.text())
        self._when_manual = False
        self.clear()
        if W.confirm(self, "Sale completed. Print the invoice?", "Sale saved"):
            printing.sale_invoice(self, self.db, sid)

    # ----- list -----
    def load_list(self):
        ss = sales.list_sales(self.db, W.d_value(self.d1), W.d_value(self.d2), self.search.text())
        self.list.fill([[s["sale_no"], s["sold_at"], s["customer"] or "Walk-in", s["status"], s["total"], s["paid"],
                         s["balance"]] for s in ss], [s["id"] for s in ss])

    def print_selected(self):
        sid = self.list.current_data()
        if sid:
            printing.sale_invoice(self, self.db, sid)

    @W.safe
    def cancel_selected(self):
        sid = self.list.current_data()
        if not sid:
            return
        reason, ok = QInputDialog.getText(self, "Cancel Sale", "Reason:")
        if ok and W.confirm(self, "Cancel this sale? Stock comes back. Money paid becomes customer credit "
                                  "(walk-in: refunded in cash)."):
            sales.cancel_sale(self.db, sid, reason)
            self.load_list()

    def _when_changed(self, *_):
        if not self._when_setting:
            self._when_manual = True

    def refresh(self):
        self.update_totals()
        if not self._when_manual:
            from datetime import datetime
            self._when_setting = True
            self.when.setDateTime(W.to_qdatetime(datetime.now()))
            self._when_setting = False
