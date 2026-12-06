"""New Rental (checkout), Active Rentals, Rental details, Extension and Return screens."""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPlainTextEdit, QScrollArea, QSpinBox, QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from ..money import plain
from ..services import inventory, payments, rentals
from ..services.common import PAYMENT_METHODS, ServiceError, can, show_dt
from . import printing
from . import widgets as W
from .pages_customers import CustomerBox, ReceivePaymentDialog
from .pages_inventory import ItemPicker


def after_rental_saved(parent, db, rid):
    no = db.value("SELECT rental_no FROM rentals WHERE id=?", (rid,))
    d = W.Dialog(parent, "Rental Saved", 460, 220)
    d.layout_.addWidget(W.label(f"Rental {no} has been saved.", "big"))
    d.layout_.addWidget(W.label("Print the documents for the customer:", "subtitle"))
    row = QHBoxLayout()
    row.addWidget(W.button("Print Agreement (A4)", lambda: printing.rental_agreement(d, db, rid)))
    row.addWidget(W.button("Print Receipt", lambda: printing.rental_receipt(d, db, rid), "secondary"))
    row.addWidget(W.button("Close", d.accept, "secondary"))
    d.layout_.addLayout(row)
    d.exec()


# =====================================================================================================
# New Rental
# =====================================================================================================
class RentalLine:
    COLS = ["Item", "Available", "Qty", "Duration", "Periods", "Extra Hrs", "Rate", "Start", "Expected Return",
            "Line Total", ""]

    def __init__(self, page, item_id):
        self.page, self.db = page, page.db
        self.item = inventory.get_item(self.db, item_id)
        self.manual_return = False
        self._busy = False
        self.qty = QSpinBox()
        self.qty.setRange(1, 100000)
        self.duration = W.combo([])
        rates = inventory.item_rates(self.db, item_id)
        priced = {r["rate_type_id"] for r in rates}
        for t in inventory.rate_types(self.db):
            if t["id"] in priced or t["is_custom"]:
                self.duration.addItem(t["name"], t["id"])
        self.value = W.NumberEdit(1.0)
        self.extra = W.NumberEdit(0.0)
        self.extra.setEnabled(bool(self.item["extra_hour_charge"]))
        self.rate = W.MoneyEdit(0)
        self.start = W.datetime_edit(page.issued_value())
        self.ret = W.datetime_edit(page.issued_value())
        self.total = QLabel("")
        self.total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.remove = W.button("Remove", lambda: page.remove_line(self), "remove")
        self.duration.currentIndexChanged.connect(self.duration_changed)
        for sig in (self.qty.valueChanged, self.value.textChanged, self.extra.textChanged, self.rate.textChanged,
                    self.start.dateTimeChanged):
            sig.connect(lambda *_: self.recalc())
        self.ret.dateTimeChanged.connect(self.return_edited)
        self.duration_changed()

    def widgets(self):
        name = QLabel(f"{self.item['name']}\n{self.item['code']}")
        avail = QLabel(str(self.item["available_qty"]))
        avail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return [name, avail, self.qty, self.duration, self.value, self.extra, self.rate, self.start, self.ret,
                self.total, self.remove]

    def is_custom(self):
        t = self.db.one("SELECT is_custom FROM rental_rate_types WHERE id=?", (self.duration.currentData(),))
        return bool(t and t["is_custom"])

    def duration_changed(self):
        tid = self.duration.currentData()
        price = inventory.rate_for(self.db, self.item["id"], tid) if tid else None
        self._busy = True
        self.rate.set_paisa(price["price"] if price else 0)
        custom = self.is_custom()
        self.value.setEnabled(not custom)
        if custom:
            self.value.setText("1")
        self.manual_return = False
        self._busy = False
        self.recalc()

    def return_edited(self, *_):
        if not self._busy:
            self.manual_return = True
            self.recalc()

    def to_dict(self):
        d = {"item_id": self.item["id"], "qty": self.qty.value(), "rate_type_id": self.duration.currentData(),
             "duration_value": self.value.value(1) or 0, "rate": self.rate.paisa(),
             "start_at": W.dt_value(self.start), "extra_hours": self.extra.value(0)}
        if self.manual_return or self.is_custom():
            d["expected_return_at"] = W.dt_value(self.ret)
        return d

    def recalc(self):
        if self._busy:
            return
        try:
            p = rentals.prepare_line(self.db, self.to_dict(), self.page.issued_value())
        except ServiceError as exc:
            self.total.setText("-")
            self.total.setToolTip(str(exc))
            self.page.update_totals()
            return
        self.total.setToolTip("")
        self.total.setText(plain(p["line_total"]))
        if not self.manual_return and not self.is_custom():
            self._busy = True
            self.ret.setDateTime(W.to_qdatetime(p["expected_return_at"]))
            self._busy = False
        self.page.update_totals()


class NewRentalPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "New Rental", "Issue equipment to a customer")
        self.lines: list[RentalLine] = []
        self.add_action("Clear", self.clear, "secondary")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 6, 0)
        top = QHBoxLayout()
        g = QGroupBox("Customer")
        gl = QVBoxLayout(g)
        self.customer = CustomerBox(self.db)
        gl.addWidget(self.customer)
        top.addWidget(g, 3)
        g2 = QGroupBox("Issue Date and Time")
        g2l = QVBoxLayout(g2)
        self.issued = W.datetime_edit()
        self.issued.setEnabled(can(self.db, "edit_datetime"))
        self.issued.setToolTip("Current date and time. Only authorized users can correct it.")
        self.issued.dateTimeChanged.connect(self._issue_changed)
        g2l.addWidget(self.issued)
        g2l.addWidget(W.label("Captured automatically" + ("" if can(self.db, "edit_datetime") else
                                                          " (locked for your role)"), "subtitle"))
        g2l.addStretch(1)
        top.addWidget(g2, 1)
        lay.addLayout(top)

        g3 = QGroupBox("Rental Items")
        g3l = QVBoxLayout(g3)
        self.code = QLineEdit()
        self.code.setPlaceholderText("Scan barcode / type item code and press Enter")
        self.code.returnPressed.connect(self.add_by_code)
        g3l.addLayout(W.hbox(W.button("+ Add Item", self.add_item, "success"), self.code, None))
        self.grid = QTableWidget(0, len(RentalLine.COLS))
        self.grid.setHorizontalHeaderLabels(RentalLine.COLS)
        self.grid.verticalHeader().setVisible(False)
        self.grid.verticalHeader().setDefaultSectionSize(44)
        self.grid.setMinimumHeight(230)
        h = self.grid.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for c, w in enumerate((190, 70, 70, 140, 70, 70, 100, 180, 180, 110, 90)):
            self.grid.setColumnWidth(c, w)
        h.setStretchLastSection(True)
        g3l.addWidget(self.grid)
        lay.addWidget(g3)

        bottom = QHBoxLayout()
        g4 = QGroupBox("Notes")
        g4l = QVBoxLayout(g4)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Any notes for this rental (site, purpose, accessories given...)")
        g4l.addWidget(self.notes)
        bottom.addWidget(g4, 1)
        g5 = QGroupBox("Payment Summary")
        f = QGridLayout(g5)
        self.l_total = W.label("0.00", "big")
        self.discount = W.MoneyEdit(0)
        self.additional = W.MoneyEdit(0)
        self.additional_note = QLineEdit()
        self.additional_note.setPlaceholderText("Additional charges for (delivery, fuel...)")
        self.deposit = W.MoneyEdit(0)
        self.deposit_method = W.combo(PAYMENT_METHODS)
        self.l_prev = W.label("0.00")
        self.advance = W.MoneyEdit(0)
        self.advance_method = W.combo(PAYMENT_METHODS)
        self.l_remaining = W.label("0.00", "big")
        rows = [("Total Rental Charges", self.l_total, None), ("Discount", self.discount, None),
                ("Additional Charges", self.additional, self.additional_note),
                ("Security Deposit", self.deposit, self.deposit_method),
                ("Previous Customer Balance", self.l_prev, None),
                ("Advance Received", self.advance, self.advance_method),
                ("Remaining Amount", self.l_remaining, None)]
        for r, (text, w, extra) in enumerate(rows):
            f.addWidget(QLabel(text), r, 0)
            f.addWidget(w, r, 1)
            if extra is not None:
                f.addWidget(extra, r, 2)
        for w in (self.discount, self.additional, self.advance, self.deposit):
            w.changed.connect(self.update_totals)
        f.addWidget(W.label("Deposit is refundable and is not counted as income.", "subtitle"), len(rows), 0, 1, 3)
        bottom.addWidget(g5, 2)
        lay.addLayout(bottom)
        self.save_btn = W.button("Save Rental", self.save, "success")
        self.save_btn.setMinimumHeight(42)
        lay.addLayout(W.hbox(None, W.button("Clear", self.clear, "secondary"), self.save_btn))
        scroll.setWidget(body)
        self.outer.addWidget(scroll, 1)
        self.customer.on_change = lambda _: self.update_totals()

    def prepare(self, customer_id=None, **_):
        if customer_id:
            self.customer.set_customer(customer_id)

    _issued_manual = False
    _setting_issue = False

    def refresh(self):
        if not self._issued_manual:
            self._set_issue_now()

    def _set_issue_now(self):
        self._setting_issue = True
        self.issued.setDateTime(W.to_qdatetime(datetime.now()))
        self._setting_issue = False

    def issued_value(self):
        return W.dt_value(self.issued)

    def _issue_changed(self, *_):
        if not self._setting_issue:
            self._issued_manual = True
        for ln in self.lines:
            ln.start.setDateTime(self.issued.dateTime())

    # ----- lines -----
    def add_item(self):
        d = ItemPicker(self, self.db, "rent")
        if d.exec() and d.result_value:
            self._add_line(d.result_value)

    def add_by_code(self):
        item = inventory.find_by_code(self.db, self.code.text())
        if not item:
            W.error(self, "No item with this code / barcode.")
            return
        if not item["is_rentable"] or item["status"] != "Active":
            W.error(self, f"'{item['name']}' is not available for rent.")
            return
        self.code.clear()
        self._add_line(item["id"])

    def _add_line(self, item_id):
        item = inventory.get_item(self.db, item_id)
        if item["available_qty"] <= 0:
            W.error(self, f"'{item['name']}' has no available units.")
            return
        if not inventory.item_rates(self.db, item_id):
            if not W.confirm(self, f"No rental prices are set for '{item['name']}'. Add it with a Custom duration?"):
                return
        line = RentalLine(self, item_id)
        self.lines.append(line)
        r = self.grid.rowCount()
        self.grid.insertRow(r)
        for c, w in enumerate(line.widgets()):
            self.grid.setCellWidget(r, c, w)
        line.recalc()
        if not self.deposit.text() or self.deposit.paisa() == 0 or self._auto_deposit:
            self._set_suggested_deposit()

    _auto_deposit = True

    def _set_suggested_deposit(self):
        total = sum(ln.item["security_deposit"] * ln.qty.value() for ln in self.lines)
        self.deposit.set_paisa(total)

    def remove_line(self, line):
        i = self.lines.index(line)
        self.lines.pop(i)
        self.grid.removeRow(i)
        self.update_totals()

    def update_totals(self):
        total = 0
        for ln in self.lines:
            try:
                total += rentals.prepare_line(self.db, ln.to_dict(), self.issued_value())["line_total"]
            except ServiceError:
                pass
        net = total + (self.additional.paisa() or 0) - (self.discount.paisa() or 0)
        self.l_total.setText(W.money_text(self.db, total))
        prev = payments.customer_balance(self.db, self.customer.customer_id)["net_due"] if self.customer.customer_id else 0
        self.l_prev.setText(W.money_text(self.db, prev))
        remaining = net - (self.advance.paisa() or 0)
        self.l_remaining.setText(W.money_text(self.db, remaining) +
                                 (f"   (customer total due {plain(remaining + prev)})" if prev else ""))

    def clear(self):
        self.lines.clear()
        self.grid.setRowCount(0)
        self.customer.set_customer(None)
        for w in (self.discount, self.additional, self.deposit, self.advance):
            w.set_paisa(0)
        self.additional_note.clear()
        self.notes.clear()
        self._issued_manual = False
        self._set_issue_now()
        self.update_totals()

    @W.safe
    def save(self):
        if not self.customer.customer_id:
            raise ServiceError("Select or register the customer first.")
        if not self.lines:
            raise ServiceError("Add at least one item.")
        if not self._issued_manual:
            self._set_issue_now()          # the real time of issue (the screen may have been open for a while)
            self._issue_changed()
            self._issued_manual = False
        rid = rentals.create_rental(
            self.db, self.customer.customer_id, [ln.to_dict() for ln in self.lines], self.issued_value(),
            self.discount.paisa(), self.additional.paisa(), self.additional_note.text(), self.deposit.paisa(),
            self.deposit_method.currentData(), self.advance.paisa(), self.advance_method.currentData(),
            self.notes.toPlainText())
        self.clear()
        after_rental_saved(self, self.db, rid)


# =====================================================================================================
# Active rentals
# =====================================================================================================
class ActiveRentalsPage(W.Page):
    auto_refresh = True

    def __init__(self, main):
        super().__init__(main, "Active Rentals", "Equipment currently with customers")
        self.add_action("Open Details", self.open_selected, "secondary")
        self.add_action("Return", self.return_selected, "success")
        self.add_action("Extend", self.extend_selected, "secondary")
        self.add_action("Receive Payment", self.pay_selected, "secondary")
        self.add_action("Print Agreement", self.print_selected, "secondary")
        self.search = W.SearchBox("Rental ID, customer, CNIC, mobile, item code...")
        self.search.search.connect(lambda _: self.refresh())
        self.status = W.combo([("All open rentals", "open"), ("Active", "Active"), ("Due Today", "Due Today"),
                               ("Overdue", "Overdue"), ("Partially Returned", "Partially Returned"),
                               ("Completed", "Completed"), ("Cancelled", "Cancelled"), ("All rentals", "all")])
        self.status.currentIndexChanged.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(self.search, self.status, None))
        self.table = W.Table([("Rental ID", "text"), ("Customer", "text"), ("Mobile", "text"), ("Issued Items", "text"),
                              ("Total Qty", "int"), ("Issue Date", "dt"), ("Expected Return", "dt"),
                              ("Total Charges", "money"), ("Advance", "money"), ("Balance", "money"),
                              ("Status", "status")])
        self.table.activated_row.connect(self.open_rental)
        self.outer.addWidget(self.table, 1)
        self.summary = W.label("", "subtitle")
        self.outer.addWidget(self.summary)

    def prepare(self, status=None, **_):
        if status:
            W.set_combo(self.status, status)

    def refresh(self):
        rs = rentals.list_rentals(self.db, self.status.currentData(), self.search.text())
        self.table.fill([[r["rental_no"], r["customer"], r["mobile"], r["items"], r["total_qty"], r["issued_at"],
                          r["expected_return"], r["total"], r["advance"], r["balance"], r["display_status"]] for r in rs],
                        [r["id"] for r in rs])
        self.summary.setText(f"{len(rs)} rental(s)  |  balance due: {plain(sum(r['balance'] for r in rs))}  |  "
                             f"overdue: {sum(1 for r in rs if r['display_status'] == 'Overdue')}")

    def _sel(self):
        rid = self.table.current_data()
        if not rid:
            W.info(self, "Select a rental first.")
        return rid

    def open_rental(self, rid):
        if rid:
            RentalDetailsDialog(self, self.db, rid).exec()
            self.refresh()

    def open_selected(self):
        self.open_rental(self._sel())

    def return_selected(self):
        rid = self._sel()
        if rid and ReturnDialog(self, self.db, rid).exec():
            self.refresh()

    def extend_selected(self):
        rid = self._sel()
        if rid and ExtendDialog(self, self.db, rid).exec():
            self.refresh()

    def pay_selected(self):
        rid = self._sel()
        if rid:
            r = rentals.get_rental(self.db, rid)
            if ReceivePaymentDialog(self, self.db, r["customer_id"], ("rental", rid)).exec():
                self.refresh()

    def print_selected(self):
        rid = self._sel()
        if rid:
            printing.rental_agreement(self, self.db, rid)


# =====================================================================================================
# Rental details
# =====================================================================================================
class RentalDetailsDialog(W.Dialog):
    def __init__(self, parent, db, rental_id):
        super().__init__(parent, "Rental Details", 1180, 760)
        self.db, self.rid = db, rental_id
        self.head = W.label("", "big")
        self.sub = W.label("", "subtitle", wrap=True)
        self.layout_.addWidget(self.head)
        self.layout_.addWidget(self.sub)
        acts = QHBoxLayout()
        self.b_return = W.button("Return Items", self.do_return, "success")
        self.b_extend = W.button("Extend", self.do_extend, "secondary")
        self.b_pay = W.button("Receive Payment", self.do_pay, "secondary")
        self.b_dep = W.button("Deposit...", self.do_deposit, "secondary")
        self.b_charge = W.button("Add Charge / Discount", self.do_charge, "secondary")
        self.b_cancel = W.button("Cancel Rental", self.do_cancel, "remove")
        for b in (self.b_return, self.b_extend, self.b_pay, self.b_dep, self.b_charge, self.b_cancel):
            acts.addWidget(b)
        acts.addStretch(1)
        acts.addWidget(W.button("Print Agreement", lambda: printing.rental_agreement(self, db, rental_id), "secondary"))
        acts.addWidget(W.button("Print Receipt", lambda: printing.rental_receipt(self, db, rental_id), "secondary"))
        self.layout_.addLayout(acts)
        body = QHBoxLayout()
        self.tabs = QTabWidget()
        self.t_lines = W.Table([("Code", "text"), ("Item", "text"), ("Qty", "int"), ("Returned / Resolved", "int"),
                                ("Outstanding", "int"), ("Duration", "text"), ("Rate", "money"), ("Start", "dt"),
                                ("Expected Return", "dt"), ("Original Return", "dt"), ("Line Total", "money")])
        self.t_charges = W.Table([("Date", "dt"), ("Type", "text"), ("Description", "text"), ("Amount", "money"),
                                  ("By", "text")])
        self.t_pay = W.Table([("Payment ID", "text"), ("Date", "dt"), ("Type", "text"), ("Method", "text"),
                              ("Amount", "money"), ("Notes", "text")])
        self.t_dep = W.Table([("Date", "dt"), ("Entry", "text"), ("Method", "text"), ("Amount", "money"),
                              ("Notes", "text")])
        self.t_ext = W.Table([("Date", "dt"), ("Item", "text"), ("Old Return", "dt"), ("New Return", "dt"),
                              ("Charge", "money"), ("Notes", "text")])
        self.t_ret = W.Table([("Return ID", "text"), ("Returned", "dt"), ("Notes", "text")])
        self.t_ret.activated_row.connect(lambda rid: rid and printing.return_receipt(self, db, rid))
        for w, t in ((self.t_lines, "Items"), (self.t_charges, "Charges"), (self.t_pay, "Payments"),
                     (self.t_dep, "Security Deposit"), (self.t_ext, "Extensions"),
                     (self.t_ret, "Returns (double-click to print)")):
            self.tabs.addTab(w, t)
        body.addWidget(self.tabs, 3)
        panel = QGroupBox("Amounts")
        self.amounts = QFormLayout(panel)
        body.addWidget(panel, 1)
        self.layout_.addLayout(body, 1)
        self.add_buttons("Close", self.accept, "Close")
        self.ok_button.hide()
        self.load()

    def load(self):
        s = rentals.summary(self.db, self.rid)
        r = s["rental"]
        self.head.setText(f"{r['rental_no']}   -   {s['status']}")
        self.sub.setText(f"Customer: {r['customer']} ({r['customer_code']})   S/O {r['father_name'] or '-'}   CNIC "
                         f"{r['cnic']}   Mobile {r['mobile']}   |   Issued {show_dt(r['issued_at'])}   |   "
                         f"Expected return {show_dt(s['expected_return'])}" + (f"\nNotes: {r['notes']}" if r["notes"] else ""))
        self.t_lines.fill([[ln["item_code"], ln["item_name"], ln["qty"], ln["resolved_qty"], ln["outstanding"],
                            f"{ln['rate_type_name']} x {ln['duration_value']:g}" + (f" + {ln['extra_hours']:g}h" if ln["extra_hours"] else ""),
                            ln["rate"], ln["start_at"], ln["expected_return_at"],
                            ln["original_return_at"] if ln["original_return_at"] != ln["expected_return_at"] else "",
                            ln["line_total"]] for ln in s["lines"]])
        self.t_charges.fill([[c["charged_at"], rentals.CHARGE_LABELS[c["kind"]], c["description"], c["amount"],
                              c["created_by"]] for c in s["charge_rows"]])
        self.t_pay.fill([[p["payment_no"], p["paid_at"], p["payment_type"], p["method"], p["amount"], p["notes"]]
                         for p in s["payments"]], [p["id"] for p in s["payments"]])
        self.t_dep.fill([[d["entry_at"], d["kind"], d["method"], d["amount"], d["notes"]] for d in s["deposits"]])
        self.t_ext.fill([[e["created_at"], e["item_name"], e["old_return_at"], e["new_return_at"], e["amount"], e["notes"]]
                         for e in s["extensions"]])
        self.t_ret.fill([[x["return_no"], x["returned_at"], x["notes"]] for x in s["returns"]],
                        [x["id"] for x in s["returns"]])
        while self.amounts.rowCount():
            self.amounts.removeRow(0)
        ch = s["charges"]
        rows = [("Rental Charges", ch["rental"])]
        for k in ("extension", "additional", "late", "damage", "missing", "repair", "other", "discount", "cancellation"):
            if ch[k]:
                rows.append((rentals.CHARGE_LABELS[k], ch[k]))
        rows += [("Total Charges", s["total"]), ("Advance", s["advance"]), ("Paid (total)", s["paid"]),
                 ("Balance Due", s["balance"]), ("Deposit Collected", s["deposit"]["collected"]),
                 ("Deposit Applied", s["deposit"]["applied"]), ("Deposit Refunded", s["deposit"]["refunded"]),
                 ("Deposit Held", s["deposit"]["held"])]
        for label_, v in rows:
            lab = QLabel(plain(v))
            lab.setAlignment(Qt.AlignmentFlag.AlignRight)
            if label_ in ("Total Charges", "Balance Due", "Deposit Held"):
                lab.setStyleSheet("font-weight: 800;")
            self.amounts.addRow(label_, lab)
        open_ = r["status"] == "Open"
        for b in (self.b_return, self.b_extend, self.b_cancel):
            b.setEnabled(open_)
        self.b_cancel.setVisible(can(self.db, "cancel"))
        self.b_charge.setEnabled(r["status"] != "Cancelled")

    def do_return(self):
        if ReturnDialog(self, self.db, self.rid).exec():
            self.load()

    def do_extend(self):
        if ExtendDialog(self, self.db, self.rid).exec():
            self.load()

    def do_pay(self):
        r = rentals.get_rental(self.db, self.rid)
        if ReceivePaymentDialog(self, self.db, r["customer_id"], ("rental", self.rid)).exec():
            self.load()

    def do_deposit(self):
        if DepositDialog(self, self.db, self.rid).exec():
            self.load()

    def do_charge(self):
        if ChargeDialog(self, self.db, self.rid).exec():
            self.load()

    @W.safe
    def do_cancel(self):
        from PySide6.QtWidgets import QInputDialog
        reason, ok = QInputDialog.getText(self, "Cancel Rental", "Reason for cancelling this rental:")
        if ok and W.confirm(self, "Cancel this rental? All items go back to stock. Money paid becomes customer credit "
                                  "(refund it from the customer account). The deposit stays held until refunded."):
            rentals.cancel_rental(self.db, self.rid, reason)
            self.load()


class DepositDialog(W.Dialog):
    def __init__(self, parent, db, rental_id):
        super().__init__(parent, "Security Deposit", 460, 300)
        self.db, self.rid = db, rental_id
        dep = rentals.deposit_summary(db, rental_id)
        self.layout_.addWidget(W.label(f"Deposit held: {W.money_text(db, dep['held'])}", "big"))
        f = QFormLayout()
        self.action = W.combo([("Collect (more) deposit", "collect"), ("Refund to customer", "refund"),
                               ("Use to pay charges", "apply")])
        self.amount = W.MoneyEdit(0)
        self.method = W.combo(PAYMENT_METHODS)
        self.notes = QLineEdit()
        f.addRow("Action", self.action)
        f.addRow("Amount", self.amount)
        f.addRow("Method", self.method)
        f.addRow("Notes", self.notes)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Save", self.save)

    @W.safe
    def save(self):
        a = self.action.currentData()
        if a == "collect":
            rentals.collect_deposit(self.db, self.rid, self.amount.paisa(), self.method.currentData(), self.notes.text())
        elif a == "refund":
            rentals.refund_deposit(self.db, self.rid, self.amount.paisa(), self.method.currentData(), self.notes.text())
        else:
            rentals.apply_deposit(self.db, self.rid, self.amount.paisa(), self.notes.text())
        self.accept()


class ChargeDialog(W.Dialog):
    def __init__(self, parent, db, rental_id):
        super().__init__(parent, "Add Charge or Discount", 460, 260)
        self.db, self.rid = db, rental_id
        f = QFormLayout()
        self.kind = W.combo([("Additional Charges", "additional"), ("Other Charges", "other"),
                             ("Damage Charges", "damage"), ("Repair Charges", "repair"),
                             ("Missing Accessories", "missing"), ("Discount", "discount")])
        self.amount = W.MoneyEdit(0)
        self.desc = QLineEdit()
        f.addRow("Type", self.kind)
        f.addRow("Amount", self.amount)
        f.addRow("Description", self.desc)
        self.layout_.addLayout(f)
        self.layout_.addWidget(W.label("The entry is added to the rental history; nothing is overwritten.", "subtitle"))
        self.layout_.addStretch(1)
        self.add_buttons("Add", self.save)

    @W.safe
    def save(self):
        rentals.add_charge_or_discount(self.db, self.rid, self.kind.currentData(), self.amount.paisa(), self.desc.text())
        self.accept()


# =====================================================================================================
# Extension
# =====================================================================================================
class ExtendDialog(W.Dialog):
    def __init__(self, parent, db, rental_id):
        super().__init__(parent, "Extend Rental", 560, 420)
        self.db, self.rid = db, rental_id
        r = rentals.get_rental(db, rental_id)
        self.layout_.addWidget(W.label(f"{r['rental_no']} - {r['customer']}", "big"))
        f = QFormLayout()
        self.line = W.combo([(f"{ln['item_name']} x{ln['outstanding']} - due {show_dt(ln['expected_return_at'])}",
                              ln["id"]) for ln in rentals.rental_lines(db, rental_id) if ln["outstanding"] > 0])
        self.current = W.label("")
        self.new = W.datetime_edit()
        self.calc = W.label("", "subtitle")
        self.amount = W.MoneyEdit(0)
        self.payment = W.MoneyEdit(0)
        self.method = W.combo(PAYMENT_METHODS)
        self.notes = QLineEdit()
        f.addRow("Item", self.line)
        f.addRow("Current Expected Return", self.current)
        f.addRow("New Expected Return", self.new)
        f.addRow("", self.calc)
        f.addRow("Additional Charges", self.amount)
        f.addRow("Payment Now", self.payment)
        f.addRow("Payment Method", self.method)
        f.addRow("Notes", self.notes)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Extend Rental", self.save)
        self.line.currentIndexChanged.connect(self._line_changed)
        self.new.dateTimeChanged.connect(lambda *_: self._quote())
        self._line_changed()

    def _line_changed(self, *_):
        lid = self.line.currentData()
        if not lid:
            return
        li = self.db.one("SELECT * FROM rental_items WHERE id=?", (lid,))
        self.current.setText(show_dt(li["expected_return_at"]))
        from ..services.common import add_minutes
        unit = li["unit_minutes"] or 1440
        self.new.setDateTime(W.to_qdatetime(add_minutes(li["expected_return_at"], unit)))
        self._quote()

    def _quote(self):
        lid = self.line.currentData()
        if not lid:
            return
        try:
            q = rentals.extension_quote(self.db, lid, W.dt_value(self.new))
        except ServiceError as exc:
            self.calc.setText(str(exc))
            return
        if q["minutes"] <= 0:
            self.calc.setText("Choose a time after the current expected return.")
            self.amount.set_paisa(0)
            return
        self.calc.setText(f"{q['periods']} extra period(s) x {q['outstanding']} unit(s) x "
                          f"{plain(q['line']['rate'])}")
        self.amount.set_paisa(q["amount"])

    @W.safe
    def save(self):
        if not self.line.currentData():
            raise ServiceError("Nothing left to extend on this rental.")
        rentals.extend(self.db, self.line.currentData(), W.dt_value(self.new), self.amount.paisa(),
                       self.payment.paisa(), self.method.currentData(), self.notes.text())
        self.accept()


# =====================================================================================================
# Return
# =====================================================================================================
class ReturnDialog(W.Dialog):
    COLS = ["Item", "Out", "Issued", "Expected Return", "Good", "Damaged", "Under Repair", "Missing", "Late Charge",
            "Notes"]

    def __init__(self, parent, db, rental_id):
        super().__init__(parent, "Rental Return", 1200, 780)
        self.db, self.rid = db, rental_id
        self.s = rentals.summary(db, rental_id)
        r = self.s["rental"]
        if r["status"] != "Open":
            W.info(parent, f"This rental is {r['status'].lower()}.")
        self.layout_.addWidget(W.label(f"{r['rental_no']}  -  {r['customer']}  ({r['cnic']}, {r['mobile']})", "big"))
        self.layout_.addWidget(W.label(f"Issued {show_dt(r['issued_at'])}   |   Advance already paid "
                                       f"{plain(self.s['advance'])}   |   Deposit held {plain(self.s['deposit']['held'])}",
                                       "subtitle"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Actual Return Date and Time:"))
        self.when = W.datetime_edit()
        self.when.setEnabled(can(db, "edit_datetime"))
        self.when.dateTimeChanged.connect(lambda *_: self.requote())
        row.addWidget(self.when)
        row.addWidget(W.button("All returned in good condition", self.all_good, "secondary"))
        row.addStretch(1)
        self.layout_.addLayout(row)
        self.lines = [ln for ln in self.s["lines"] if ln["outstanding"] > 0]
        self.grid = QTableWidget(len(self.lines), len(self.COLS))
        self.grid.setHorizontalHeaderLabels(self.COLS)
        self.grid.verticalHeader().setVisible(False)
        self.grid.verticalHeader().setDefaultSectionSize(40)
        self.w = []
        for r_i, ln in enumerate(self.lines):
            spins = []
            for _ in range(4):
                sp = QSpinBox()
                sp.setRange(0, ln["outstanding"])
                sp.valueChanged.connect(lambda *_: self.requote())
                spins.append(sp)
            late = W.MoneyEdit(0, allow_empty=True)
            late.setPlaceholderText("auto")
            late.changed.connect(self.update_totals)
            notes = QLineEdit()
            notes.setPlaceholderText("damage description / notes")
            cells = [QLabel(f"{ln['item_name']} ({ln['item_code']})"), QLabel(str(ln["outstanding"])),
                     QLabel(show_dt(ln["start_at"])), QLabel(show_dt(ln["expected_return_at"]))] + spins + [late, notes]
            for c, w in enumerate(cells):
                self.grid.setCellWidget(r_i, c, w)
            self.w.append({"line": ln, "spins": spins, "late": late, "notes": notes, "auto_late": 0})
        for c, wd in enumerate((220, 50, 150, 150, 70, 80, 95, 75, 110, 200)):
            self.grid.setColumnWidth(c, wd)
        self.grid.horizontalHeader().setStretchLastSection(True)
        self.layout_.addWidget(self.grid, 1)

        bottom = QHBoxLayout()
        g = QGroupBox("Additional Charges for this Return")
        f = QFormLayout(g)
        self.ch = {}
        for k, t in (("damage", "Damage Charges"), ("missing", "Missing Accessories / Items"),
                     ("repair", "Repair Charges"), ("other", "Other Charges"), ("discount", "Discount")):
            self.ch[k] = W.MoneyEdit(0)
            self.ch[k].changed.connect(self.update_totals)
            f.addRow(t, self.ch[k])
        self.notes = QLineEdit()
        f.addRow("Return Notes", self.notes)
        bottom.addWidget(g, 1)
        g2 = QGroupBox("Final Payment Calculation")
        self.calc = QFormLayout(g2)
        bottom.addWidget(g2, 1)
        g3 = QGroupBox("Payment and Deposit")
        f3 = QFormLayout(g3)
        self.payment = W.MoneyEdit(0)
        self.pay_method = W.combo(PAYMENT_METHODS)
        self.dep_apply = W.MoneyEdit(0)
        self.dep_refund = W.MoneyEdit(0)
        self.dep_method = W.combo(PAYMENT_METHODS)
        for w in (self.payment, self.dep_apply, self.dep_refund):
            w.changed.connect(self.update_totals)
        f3.addRow("Receive Payment", self.payment)
        f3.addRow("Payment Method", self.pay_method)
        f3.addRow("Use Deposit for Charges", self.dep_apply)
        f3.addRow("Refund Deposit", self.dep_refund)
        f3.addRow("Refund Method", self.dep_method)
        f3.addRow(W.button("Settle automatically", self.auto_settle, "secondary"))
        bottom.addWidget(g3, 1)
        self.layout_.addLayout(bottom)
        self.add_buttons("Save Return", self.save)
        self.requote()

    def all_good(self):
        for w in self.w:
            w["spins"][0].setValue(w["line"]["outstanding"])
            for sp in w["spins"][1:]:
                sp.setValue(0)

    def _qty(self, w):
        return sum(sp.value() for sp in w["spins"])

    def requote(self):
        lines = [{"rental_item_id": w["line"]["id"], "qty": self._qty(w)} for w in self.w]
        q = rentals.return_quote(self.db, self.rid, W.dt_value(self.when), lines)
        by_id = {x["rental_item_id"]: x for x in q["lines"]}
        for w in self.w:
            x = by_id[w["line"]["id"]]
            w["auto_late"] = x["late_charge"]
            mins = x["late_minutes"]
            w["late"].setPlaceholderText(f"auto {plain(x['late_charge'])}" + (f" ({mins // 60}h {mins % 60}m late)"
                                                                              if mins > 0 else ""))
        self.update_totals()

    def _late_total(self):
        total = 0
        for w in self.w:
            if self._qty(w) == 0:
                continue
            v = w["late"].paisa()
            total += w["auto_late"] if v is None else v
        return total

    def _totals(self):
        s = self.s
        ch = s["charges"]
        late = self._late_total()
        extra = {k: self.ch[k].paisa() for k in self.ch}
        total = s["total"] + late + extra["damage"] + extra["missing"] + extra["repair"] + extra["other"] - extra["discount"]
        remaining = total - s["paid"] - self.payment.paisa() - self.dep_apply.paisa()
        return {"original": ch["rental"] + ch["additional"], "extension": ch["extension"],
                "late": ch["late"] + late, "damage": ch["damage"] + ch["repair"] + extra["damage"] + extra["repair"],
                "other": ch["other"] + ch["missing"] + extra["other"] + extra["missing"],
                "discount": ch["discount"] - extra["discount"], "total": total, "advance": s["advance"],
                "previous": s["paid"] - s["advance"], "remaining": remaining,
                "deposit_left": s["deposit"]["held"] - self.dep_apply.paisa() - self.dep_refund.paisa()}

    def update_totals(self):
        t = self._totals()
        while self.calc.rowCount():
            self.calc.removeRow(0)
        rows = [("Original Rental Charges", t["original"]), ("Additional Rental (extensions)", t["extension"]),
                ("Late Charges", t["late"]), ("Damage / Repair Charges", t["damage"]),
                ("Other / Missing Charges", t["other"]), ("Discount", t["discount"]),
                ("Security Deposit Held", self.s["deposit"]["held"]), ("Total Payable", t["total"]),
                ("Advance Already Received", t["advance"]), ("Previous Payments", t["previous"]),
                ("Remaining Balance", t["remaining"]), ("Deposit Left After This", t["deposit_left"])]
        for label_, v in rows:
            lab = QLabel(plain(v))
            lab.setAlignment(Qt.AlignmentFlag.AlignRight)
            if label_ in ("Total Payable", "Remaining Balance"):
                lab.setStyleSheet("font-weight: 800; font-size: 15px;")
            self.calc.addRow(label_, lab)

    def auto_settle(self):
        """Use the deposit for what is due, refund the rest of the deposit; ask cash for anything still due."""
        self.payment.set_paisa(0)
        self.dep_apply.set_paisa(0)
        self.dep_refund.set_paisa(0)
        t = self._totals()
        held = self.s["deposit"]["held"]
        due = max(0, t["remaining"])
        use = min(held, due)
        self.dep_apply.set_paisa(use)
        everything_back = all(self._qty(w) == w["line"]["outstanding"] for w in self.w)
        self.dep_refund.set_paisa(held - use if everything_back else 0)
        self.payment.set_paisa(due - use)
        self.update_totals()

    @W.safe
    def save(self):
        lines = []
        for w in self.w:
            if self._qty(w) == 0:
                continue
            g, d, r, m = (sp.value() for sp in w["spins"])
            late = w["late"].paisa()
            lines.append({"rental_item_id": w["line"]["id"], "good": g, "damaged": d, "repair": r, "missing": m,
                          "late_charge": late, "notes": w["notes"].text(), "damage_description": w["notes"].text()})
        if not lines:
            raise ServiceError("Enter how many units are being returned (Good / Damaged / Under Repair / Missing).")
        ret = rentals.process_return(self.db, self.rid, lines, W.dt_value(self.when),
                                     {k: self.ch[k].paisa() for k in self.ch}, self.payment.paisa(),
                                     self.pay_method.currentData(), self.dep_apply.paisa(), self.dep_refund.paisa(),
                                     self.dep_method.currentData(), self.notes.text())
        st = rentals.summary(self.db, self.rid)
        msg = "Return saved. The rental is now COMPLETED." if st["rental"]["status"] == "Completed" else \
            f"Return saved. {st['outstanding_qty']} unit(s) are still with the customer."
        if W.confirm(self, msg + "\n\nPrint the Return Receipt?", "Return saved"):
            printing.return_receipt(self, self.db, ret)
        self.accept()


class ReturnsPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Rental Returns", "Find the rental by Rental ID, customer name, CNIC, mobile or item code")
        self.search = W.SearchBox("Rental ID / customer / CNIC / mobile / item code...")
        self.search.search.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(self.search, W.button("Process Return", self.process, "success"), None))
        self.table = W.Table([("Rental ID", "text"), ("Customer", "text"), ("CNIC", "text"), ("Mobile", "text"),
                              ("Items", "text"), ("Out Qty", "int"), ("Expected Return", "dt"), ("Balance", "money"),
                              ("Status", "status")])
        self.table.activated_row.connect(self.process_id)
        self.outer.addWidget(self.table, 2)
        self.outer.addWidget(W.label("Today's Returns (double-click to print the receipt)", "section"))
        self.today = W.Table([("Return ID", "text"), ("Returned", "dt"), ("Rental ID", "text"), ("Customer", "text"),
                              ("Rental Status", "status")])
        self.today.activated_row.connect(lambda rid: rid and printing.return_receipt(self, self.db, rid))
        self.outer.addWidget(self.today, 1)

    def refresh(self):
        rs = rentals.list_rentals(self.db, "open", self.search.text())
        self.table.fill([[r["rental_no"], r["customer"], r["cnic"], r["mobile"], r["items"], r["outstanding_qty"],
                          r["expected_return"], r["balance"], r["display_status"]] for r in rs], [r["id"] for r in rs])
        from ..services.common import day_range
        from datetime import date
        a, b = day_range(date.today())
        ts = self.db.all("SELECT rr.id, rr.return_no, rr.returned_at, r.rental_no, r.status, c.name FROM rental_returns rr "
                         "JOIN rentals r ON r.id=rr.rental_id JOIN customers c ON c.id=r.customer_id "
                         "WHERE rr.returned_at BETWEEN ? AND ? ORDER BY rr.returned_at DESC", (a, b))
        self.today.fill([[t["return_no"], t["returned_at"], t["rental_no"], t["name"], t["status"]] for t in ts],
                        [t["id"] for t in ts])

    def process(self):
        rid = self.table.current_data()
        if not rid and self.table.rowCount() == 1:
            rid = self.table.item(0, 0).data(Qt.ItemDataRole.UserRole)
        if not rid:
            W.info(self, "Search and select the rental first.")
            return
        self.process_id(rid)

    def process_id(self, rid):
        if rid and ReturnDialog(self, self.db, rid).exec():
            self.refresh()
