"""Inventory: items, rental prices per duration, stock adjustment, stock and maintenance history."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..money import plain
from ..services import inventory, maintenance, rentals
from ..services.common import ServiceError, can
from . import widgets as W


class ItemDialog(W.Dialog):
    def __init__(self, parent, db, item_id=None):
        super().__init__(parent, "Edit Item" if item_id else "Add Inventory Item", 1060, 740)
        self.db, self.item_id = db, item_id
        self.image_path, self.remove_image = None, False
        item = inventory.get_item(db, item_id) if item_id else None
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        cols = QHBoxLayout(body)
        left, right = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)

        g = QGroupBox("Item Details")
        f = QFormLayout(g)
        self.name = QLineEdit()
        self.code = QLineEdit(item["code"] if item else "(automatic)")
        self.code.setReadOnly(True)
        self.category = W.combo([("- none -", None)] + [(c["name"], c["id"]) for c in inventory.categories(db)])
        cat_row = QHBoxLayout()
        cat_row.addWidget(self.category, 1)
        cat_row.addWidget(W.button("+", self.add_category, "secondary", tip="Add a category"))
        self.brand, self.model, self.serial, self.barcode = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        self.desc = QPlainTextEdit()
        self.desc.setFixedHeight(54)
        self.condition = W.combo(inventory.CONDITIONS)
        self.status = W.combo(["Active", "Inactive"])
        f.addRow("Item Name *", self.name)
        f.addRow("Item Code", self.code)
        f.addRow("Category", cat_row)
        f.addRow("Brand", self.brand)
        f.addRow("Model", self.model)
        f.addRow("Serial Number", self.serial)
        f.addRow("Barcode", self.barcode)
        f.addRow("Description", self.desc)
        f.addRow("Item Condition", self.condition)
        f.addRow("Status", self.status)
        left.addWidget(g)

        g2 = QGroupBox("Quantity and Prices")
        f2 = QFormLayout(g2)
        self.qty = QSpinBox()
        self.qty.setRange(0, 100000)
        self.rentable = QCheckBox("Available for rent")
        self.sellable = QCheckBox("Available for sale (POS)")
        self.purchase = W.MoneyEdit(0)
        self.sale_price = W.MoneyEdit(0)
        self.deposit = W.MoneyEdit(0)
        self.low = QSpinBox()
        self.low.setRange(0, 100000)
        f2.addRow("Total Quantity" if not item else "Quantity", self.qty)
        f2.addRow("", self.rentable)
        f2.addRow("", self.sellable)
        f2.addRow("Purchase Price", self.purchase)
        f2.addRow("Sale Price", self.sale_price)
        f2.addRow("Security Deposit (per unit)", self.deposit)
        f2.addRow("Low Stock Alert at", self.low)
        if item:
            self.qty.setValue(item["total_qty"])
            self.qty.setEnabled(False)
            self.qty.setToolTip("Use Stock Adjustment to change the quantity (keeps the history).")
            f2.addRow("", W.label(f"Available {item['available_qty']}, Rented {item['rented_qty']}, Damaged "
                                  f"{item['damaged_qty']}, Repair {item['repair_qty']}, Missing {item['missing_qty']}",
                                  "subtitle", wrap=True))
        left.addWidget(g2)

        g3 = QGroupBox("Rental Pricing (set your own price for each duration)")
        grid = QGridLayout(g3)
        grid.addWidget(W.label("<b>Duration</b>"), 0, 0)
        grid.addWidget(W.label("<b>Price per period</b>"), 0, 1)
        self.rate_rows = {}
        existing = {r["rate_type_id"]: r["price"] for r in inventory.item_rates(db, item_id)} if item_id else {}
        for i, t in enumerate(inventory.rate_types(db), start=1):
            chk = QCheckBox(t["name"])
            hint = "price for the whole period" if t["is_custom"] else _period_text(t["unit_minutes"])
            chk.setToolTip(hint)
            price = W.MoneyEdit(existing.get(t["id"], 0))
            price.setEnabled(t["id"] in existing)
            chk.setChecked(t["id"] in existing)
            chk.toggled.connect(price.setEnabled)
            grid.addWidget(chk, i, 0)
            grid.addWidget(price, i, 1)
            grid.addWidget(W.label(hint, "subtitle"), i, 2)
            self.rate_rows[t["id"]] = (chk, price)
        n = len(self.rate_rows) + 1
        self.extra_hour = W.MoneyEdit(0)
        grid.addWidget(W.label("Additional hourly charge"), n, 0)
        grid.addWidget(self.extra_hour, n, 1)
        grid.addWidget(W.label("for extra hours added to a rental", "subtitle"), n, 2)
        right.addWidget(g3)

        g4 = QGroupBox("Late Return Charges")
        f4 = QFormLayout(g4)
        self.late_mode = W.combo([(v, k) for k, v in inventory.ITEM_LATE_MODES.items()])
        self.late_amount = W.MoneyEdit(0)
        self.grace = QSpinBox()
        self.grace.setRange(-1, 100000)
        self.grace.setSpecialValueText("Use general setting")
        self.grace.setSuffix(" min")
        self.grace.setValue(-1)
        f4.addRow("Rule", self.late_mode)
        f4.addRow("Amount (per hour/day)", self.late_amount)
        f4.addRow("Grace period", self.grace)
        right.addWidget(g4)

        g5 = QGroupBox("Item Picture")
        v5 = QHBoxLayout(g5)
        self.pic = QLabel("No picture")
        self.pic.setFixedSize(150, 110)
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setStyleSheet("border: 1px dashed #C5CFDD; border-radius: 6px; background: white;")
        v5.addWidget(self.pic)
        b = QVBoxLayout()
        b.addWidget(W.button("Choose...", self.choose_image, "secondary"))
        b.addWidget(W.button("Remove", self.clear_image, "secondary"))
        b.addStretch(1)
        v5.addLayout(b)
        v5.addStretch(1)
        right.addWidget(g5)
        right.addStretch(1)
        scroll.setWidget(body)
        self.layout_.addWidget(scroll, 1)
        self.err = W.label("", "error", wrap=True)
        self.layout_.addWidget(self.err)
        self.add_buttons("Save Item", self.save)

        if item:
            self.name.setText(item["name"])
            W.set_combo(self.category, item["category_id"])
            for w, k in ((self.brand, "brand"), (self.model, "model"), (self.serial, "serial_no"),
                         (self.barcode, "barcode")):
                w.setText(item[k])
            self.desc.setPlainText(item["description"])
            W.set_combo(self.condition, item["condition"])
            W.set_combo(self.status, item["status"])
            self.rentable.setChecked(bool(item["is_rentable"]))
            self.sellable.setChecked(bool(item["is_sellable"]))
            self.purchase.set_paisa(item["purchase_price"])
            self.sale_price.set_paisa(item["sale_price"])
            self.deposit.set_paisa(item["security_deposit"])
            self.extra_hour.set_paisa(item["extra_hour_charge"])
            self.low.setValue(item["low_stock_level"])
            W.set_combo(self.late_mode, item["late_fee_mode"])
            self.late_amount.set_paisa(item["late_fee_amount"])
            self.grace.setValue(item["late_grace_minutes"])
            if item["image_path"]:
                self._show_pic(str(db.data_dir / item["image_path"]))
        else:
            self.rentable.setChecked(True)
            self.qty.setValue(1)

    def add_category(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "New Category", "Category name:")
        if ok and name.strip():
            try:
                cid = inventory.add_category(self.db, name)
            except ServiceError as exc:
                W.error(self, str(exc))
                return
            self.category.addItem(name.strip(), cid)
            W.set_combo(self.category, cid)

    def _show_pic(self, path):
        pm = QPixmap(path)
        if not pm.isNull():
            self.pic.setPixmap(pm.scaled(146, 106, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Item Picture", "", "Pictures (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.image_path, self.remove_image = path, False
            self._show_pic(path)

    def clear_image(self):
        self.image_path, self.remove_image = None, True
        self.pic.clear()
        self.pic.setText("No picture")

    def data(self):
        return {"name": self.name.text(), "category_id": self.category.currentData(), "brand": self.brand.text(),
                "model": self.model.text(), "serial_no": self.serial.text(), "barcode": self.barcode.text(),
                "description": self.desc.toPlainText(), "is_rentable": self.rentable.isChecked(),
                "is_sellable": self.sellable.isChecked(), "purchase_price": self.purchase.paisa(),
                "sale_price": self.sale_price.paisa(), "security_deposit": self.deposit.paisa(),
                "extra_hour_charge": self.extra_hour.paisa(), "late_fee_mode": self.late_mode.currentData(),
                "late_fee_amount": self.late_amount.paisa(), "late_grace_minutes": self.grace.value(),
                "low_stock_level": self.low.value(), "condition": self.condition.currentData(),
                "status": self.status.currentData()}

    def save(self):
        rates = {tid: (price.paisa() if chk.isChecked() else None) for tid, (chk, price) in self.rate_rows.items()}
        try:
            if self.item_id:
                inventory.update_item(self.db, self.item_id, self.data(), rates, self.image_path, self.remove_image)
                self.result_value = self.item_id
            else:
                self.result_value = inventory.add_item(self.db, self.data(), self.qty.value(), rates, self.image_path)
        except ServiceError as exc:
            self.err.setText(str(exc))
            return
        self.accept()


def _period_text(minutes):
    if minutes % 43200 == 0:
        return f"per {minutes // 43200} month(s) (30 days)" if minutes != 43200 else "per month (30 days)"
    if minutes % 10080 == 0:
        return "per week" if minutes == 10080 else f"per {minutes // 10080} weeks"
    if minutes % 1440 == 0:
        return "per day" if minutes == 1440 else f"per {minutes // 1440} days"
    if minutes % 60 == 0:
        return "per hour" if minutes == 60 else f"per {minutes // 60} hours"
    return f"per {minutes} minutes"


class StockAdjustDialog(W.Dialog):
    def __init__(self, parent, db, item_id):
        super().__init__(parent, "Stock Adjustment", 480, 330)
        self.db, self.item_id = db, item_id
        item = inventory.get_item(db, item_id)
        self.layout_.addWidget(W.label(f"{item['name']} ({item['code']})", "big"))
        self.layout_.addWidget(W.label(f"Total {item['total_qty']} - Available {item['available_qty']}", "subtitle"))
        f = QFormLayout()
        self.action = W.combo([("Add new units (purchase)", "Add"), ("Remove units (correction)", "Remove"),
                               ("Report damaged units", "Damaged"), ("Send units for repair", "Under Repair")])
        self.qty = QSpinBox()
        self.qty.setRange(1, 100000)
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Reason / description")
        f.addRow("Action", self.action)
        f.addRow("Quantity", self.qty)
        f.addRow("Reason", self.notes)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Save", self.save)

    @W.safe
    def save(self):
        a = self.action.currentData()
        if a in ("Add", "Remove"):
            inventory.adjust_stock(self.db, self.item_id, a, self.qty.value(), self.notes.text())
        else:
            maintenance.report_damage(self.db, self.item_id, self.qty.value(), a, self.notes.text())
        self.accept()


class ItemHistoryDialog(W.Dialog):
    def __init__(self, parent, db, item_id):
        item = inventory.get_item(db, item_id)
        super().__init__(parent, f"History - {item['name']} ({item['code']})", 1000, 600)
        self.layout_.addWidget(W.label(
            f"{item['name']}  |  Total {item['total_qty']}  |  Available {item['available_qty']}  |  Rented "
            f"{item['rented_qty']}  |  Damaged {item['damaged_qty']}  |  Repair {item['repair_qty']}  |  "
            f"Missing {item['missing_qty']}", "big"))
        rates = inventory.item_rates(db, item_id)
        if rates:
            self.layout_.addWidget(W.label("Prices: " + ",  ".join(f"{r['name']} {plain(r['price'])}" for r in rates),
                                           "subtitle", wrap=True))
        tabs = QTabWidget()
        t1 = W.Table([("Date", "dt"), ("Movement", "text"), ("Qty", "int"), ("From", "text"), ("To", "text"),
                      ("Reference", "text"), ("Notes", "text"), ("User", "text")])
        mv = inventory.movements(db, item_id, 2000)
        t1.fill([[m["moved_at"], m["kind"], m["qty"], inventory.STATE_LABELS.get(m["from_state"], ""),
                  inventory.STATE_LABELS.get(m["to_state"], ""), m["ref_type"], m["notes"], m["created_by"]] for m in mv])
        t2 = W.Table([("Damage Date", "dt"), ("Qty", "int"), ("Description", "text"), ("Repair Details", "text"),
                      ("Cost", "money"), ("Status", "status"), ("Rental", "text")])
        ms = maintenance.list_records(db, "all", item_id)
        t2.fill([[m["damage_at"], m["qty"], m["damage_description"], m["repair_details"], m["repair_cost"],
                  m["status"] if m["status"] != "Open" else m["stage"], m["rental_no"] or ""] for m in ms])
        t3 = W.Table([("Rental ID", "text"), ("Customer", "text"), ("Issued", "dt"), ("Status", "status"),
                      ("Charges", "money")])
        rs = rentals.list_rentals(db, "all", item_id=item_id)
        t3.fill([[r["rental_no"], r["customer"], r["issued_at"], r["display_status"], r["total"]] for r in rs])
        tabs.addTab(t1, "Stock History")
        tabs.addTab(t2, "Maintenance History")
        tabs.addTab(t3, "Rental History")
        self.layout_.addWidget(tabs, 1)
        self.add_buttons("Close", self.accept)


class InventoryPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Inventory", "Equipment, tools and products")
        if can(self.db, "inventory"):
            self.add_action("+ Add Item", self.new, "success")
            self.add_action("Edit", self.edit, "secondary")
        if can(self.db, "stock_adjust"):
            self.add_action("Stock Adjustment", self.adjust, "secondary")
        self.add_action("History", self.history, "secondary")
        if can(self.db, "delete"):
            self.add_action("Delete", self.delete, "remove")
        self.search = W.SearchBox("Search name, code, brand, model, serial...")
        self.search.search.connect(lambda _: self.refresh())
        self.cat = W.combo([("All categories", None)])
        self.avail = W.combo([("All items", "all"), ("Available now", "available"), ("Out of stock", "out"),
                              ("Rented out", "rented"), ("Damaged", "damaged"), ("Under repair", "repair"),
                              ("Missing", "missing"), ("Low stock", "low")])
        self.stat = W.combo([("Active", "Active"), ("Inactive", "Inactive"), ("All statuses", "all")])
        for c in (self.cat, self.avail, self.stat):
            c.currentIndexChanged.connect(lambda _: self.refresh())
        self.outer.addLayout(W.hbox(self.search, self.cat, self.avail, self.stat, None))
        self.table = W.Table([("Code", "text"), ("Item Name", "text"), ("Category", "text"), ("Brand / Model", "text"),
                              ("Total", "int"), ("Available", "int"), ("Rented", "int"), ("Damaged", "int"),
                              ("Repair", "int"), ("Missing", "int"), ("Deposit", "money"), ("Prices", "text"),
                              ("Status", "text")])
        self.table.activated_row.connect(lambda iid: self.edit() if can(self.db, "inventory") else self.history())
        self.outer.addWidget(self.table, 1)
        self.summary = W.label("", "subtitle")
        self.outer.addWidget(self.summary)

    def refresh(self):
        cur = self.cat.currentData()
        self.cat.blockSignals(True)
        self.cat.clear()
        self.cat.addItem("All categories", None)
        for c in inventory.categories(self.db):
            self.cat.addItem(c["name"], c["id"])
        W.set_combo(self.cat, cur)
        self.cat.blockSignals(False)
        items = inventory.list_items(self.db, self.search.text(), self.cat.currentData(), self.avail.currentData(),
                                     self.stat.currentData())
        rows = []
        for i in items:
            prices = ", ".join(f"{r['name']} {plain(r['price'])}" for r in inventory.item_rates(self.db, i["id"]))
            rows.append([i["code"], i["name"], i["category"] or "", " ".join(x for x in (i["brand"], i["model"]) if x),
                         i["total_qty"], i["available_qty"], i["rented_qty"], i["damaged_qty"], i["repair_qty"],
                         i["missing_qty"], i["security_deposit"], prices, i["status"]])
        self.table.fill(rows, [i["id"] for i in items])
        self.summary.setText(f"{len(items)} item(s)  |  units: {sum(i['total_qty'] for i in items)}  |  available: "
                             f"{sum(i['available_qty'] for i in items)}  |  rented: {sum(i['rented_qty'] for i in items)}")

    def new(self):
        if ItemDialog(self, self.db).exec():
            self.refresh()

    def edit(self):
        iid = self.table.current_data()
        if iid and ItemDialog(self, self.db, iid).exec():
            self.refresh()

    def adjust(self):
        iid = self.table.current_data()
        if iid and StockAdjustDialog(self, self.db, iid).exec():
            self.refresh()

    def history(self):
        iid = self.table.current_data()
        if iid:
            ItemHistoryDialog(self, self.db, iid).exec()

    @W.safe
    def delete(self):
        iid = self.table.current_data()
        if iid and W.confirm(self, "Delete this item? Items used in any transaction cannot be deleted."):
            inventory.delete_item(self.db, iid)
            self.refresh()


class ItemPicker(W.Dialog):
    """Choose an inventory item (for rentals: rentable items; for sales: sellable items)."""

    def __init__(self, parent, db, mode="rent"):
        super().__init__(parent, "Select Item", 900, 560)
        self.db, self.mode = db, mode
        self.search = W.SearchBox("Search name, code, barcode, serial...")
        self.search.search.connect(self.load)
        self.layout_.addLayout(W.hbox(self.search, None))
        self.table = W.Table([("Code", "text"), ("Item", "text"), ("Brand / Model", "text"), ("Available", "int"),
                              ("Deposit", "money"), ("Prices" if mode == "rent" else "Sale Price", "text")])
        self.table.activated_row.connect(self.pick)
        self.layout_.addWidget(self.table, 1)
        self.add_buttons("Select", lambda: self.pick(self.table.current_data()))
        self.load("")
        self.search.setFocus()

    def load(self, text):
        items = inventory.list_items(self.db, text, status="Active",
                                     rentable=True if self.mode == "rent" else None,
                                     sellable=True if self.mode == "sell" else None)
        rows = []
        for i in items:
            if self.mode == "rent":
                info = ", ".join(f"{r['name']} {plain(r['price'])}" for r in inventory.item_rates(self.db, i["id"]))
            else:
                info = plain(i["sale_price"])
            rows.append([i["code"], i["name"], " ".join(x for x in (i["brand"], i["model"]) if x), i["available_qty"],
                         i["security_deposit"], info])
        self.table.fill(rows, [i["id"] for i in items])
        if items:
            self.table.selectRow(0)

    def pick(self, iid):
        if iid:
            self.result_value = iid
            self.accept()
