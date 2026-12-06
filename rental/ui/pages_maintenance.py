"""Maintenance & damage: open damage / repair records, repair completion, write-off, missing items."""
from PySide6.QtWidgets import QFormLayout, QInputDialog, QLineEdit, QTabWidget, QVBoxLayout, QWidget

from ..services import maintenance
from ..services.common import PAYMENT_METHODS, can
from . import widgets as W
from .pages_inventory import ItemPicker


class RepairDoneDialog(W.Dialog):
    def __init__(self, parent, db, mid):
        super().__init__(parent, "Complete Repair", 480, 300)
        self.db, self.mid = db, mid
        m = maintenance.get(db, mid)
        self.layout_.addWidget(W.label(f"{m['item_name']} x{m['qty']}", "big"))
        self.layout_.addWidget(W.label(m["damage_description"], "subtitle", wrap=True))
        f = QFormLayout()
        self.details = QLineEdit(m["repair_details"])
        self.cost = W.MoneyEdit(0)
        self.method = W.combo(PAYMENT_METHODS)
        f.addRow("Repair Details", self.details)
        f.addRow("Repair Cost", self.cost)
        f.addRow("Paid by", self.method)
        self.layout_.addLayout(f)
        self.layout_.addWidget(W.label("The units go back to Available stock. The cost is saved as an expense.",
                                       "subtitle", wrap=True))
        self.layout_.addStretch(1)
        self.add_buttons("Mark Repaired", self.save)

    @W.safe
    def save(self):
        maintenance.complete_repair(self.db, self.mid, self.details.text(), self.cost.paisa(), self.method.currentData())
        self.accept()


class ReportDamageDialog(W.Dialog):
    def __init__(self, parent, db):
        super().__init__(parent, "Report Damage", 520, 320)
        self.db = db
        self.item_id = None
        f = QFormLayout()
        self.item = W.button("Choose item...", self.pick, "secondary")
        from PySide6.QtWidgets import QSpinBox
        self.qty = QSpinBox()
        self.qty.setRange(1, 100000)
        self.stage = W.combo(["Damaged", "Under Repair"])
        self.desc = QLineEdit()
        self.when = W.datetime_edit()
        f.addRow("Item", self.item)
        f.addRow("Quantity", self.qty)
        f.addRow("State", self.stage)
        f.addRow("Damage Description", self.desc)
        f.addRow("Damage Date", self.when)
        self.layout_.addLayout(f)
        self.layout_.addStretch(1)
        self.add_buttons("Save", self.save)

    def pick(self):
        d = ItemPicker(self, self.db, "all")
        if d.exec() and d.result_value:
            from ..services import inventory
            i = inventory.get_item(self.db, d.result_value)
            self.item_id = i["id"]
            self.item.setText(f"{i['name']} ({i['code']}) - available {i['available_qty']}")

    @W.safe
    def save(self):
        if not self.item_id:
            from ..services.common import ServiceError
            raise ServiceError("Choose the item.")
        maintenance.report_damage(self.db, self.item_id, self.qty.value(), self.stage.currentData(), self.desc.text(),
                                  W.dt_value(self.when))
        self.accept()


class MaintenancePage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Maintenance & Damage", "Damaged, under-repair and missing equipment")
        allowed = can(self.db, "stock_adjust")
        if allowed:
            self.add_action("Report Damage", self.report, "secondary")
            self.add_action("Send to Repair", self.to_repair, "secondary")
            self.add_action("Repair Completed", self.done, "success")
            self.add_action("Write Off", self.write_off, "remove")
        self.status = W.combo([("Open", "Open"), ("Repaired", "Repaired"), ("Written Off", "Written Off"),
                               ("All", "all")])
        self.status.currentIndexChanged.connect(lambda _: self.refresh())
        self.search = W.SearchBox("Search item or description...")
        self.search.search.connect(lambda _: self.refresh())
        self.tabs = QTabWidget()
        w1 = QWidget()
        l1 = QVBoxLayout(w1)
        l1.addLayout(W.hbox(self.search, self.status, None))
        self.table = W.Table([("Item Code", "text"), ("Item", "text"), ("Qty", "int"), ("State", "status"),
                              ("Damage Date", "dt"), ("Damage Description", "text"), ("Repair Details", "text"),
                              ("Maintenance Date", "dt"), ("Repair Cost", "money"), ("Rental", "text")])
        l1.addWidget(self.table)
        self.tabs.addTab(w1, "Damage && Repair")
        w2 = QWidget()
        l2 = QVBoxLayout(w2)
        self.loss_status = W.combo([("Open", "Open"), ("Found", "Found"), ("Written Off", "Written Off"), ("All", "all")])
        self.loss_status.currentIndexChanged.connect(lambda _: self.refresh())
        row = [self.loss_status, None]
        if allowed:
            row = [self.loss_status, W.button("Mark Found", lambda: self.resolve("Found"), "success"),
                   W.button("Write Off (lost)", lambda: self.resolve("Written Off"), "remove"), None]
        l2.addLayout(W.hbox(*row))
        self.losses = W.Table([("Item Code", "text"), ("Item", "text"), ("Qty", "int"), ("Rental", "text"),
                               ("Customer", "text"), ("Reported", "dt"), ("Status", "status"), ("Value", "money"),
                               ("Notes", "text")])
        l2.addWidget(self.losses)
        self.tabs.addTab(w2, "Missing Items")
        self.outer.addWidget(self.tabs, 1)

    def refresh(self):
        ms = maintenance.list_records(self.db, self.status.currentData(), search=self.search.text())
        self.table.fill([[m["item_code"], m["item_name"], m["qty"], m["stage"] if m["status"] == "Open" else m["status"],
                          m["damage_at"], m["damage_description"], m["repair_details"], m["maintenance_at"],
                          m["repair_cost"], m["rental_no"] or ""] for m in ms], [m["id"] for m in ms])
        ls = maintenance.list_losses(self.db, self.loss_status.currentData())
        self.losses.fill([[x["item_code"], x["item_name"], x["qty"], x["rental_no"] or "", x["customer"] or "",
                           x["reported_at"], x["status"], x["qty"] * x["purchase_price"], x["notes"]] for x in ls],
                         [x["id"] for x in ls])

    def _sel(self):
        mid = self.table.current_data()
        if not mid:
            W.info(self, "Select a record first.")
        return mid

    def report(self):
        if ReportDamageDialog(self, self.db).exec():
            self.refresh()

    @W.safe
    def to_repair(self):
        mid = self._sel()
        if mid:
            details, ok = QInputDialog.getText(self, "Send to Repair", "Workshop / repair details:")
            if ok:
                maintenance.send_to_repair(self.db, mid, details)
                self.refresh()

    def done(self):
        mid = self._sel()
        if mid and RepairDoneDialog(self, self.db, mid).exec():
            self.refresh()

    @W.safe
    def write_off(self):
        mid = self._sel()
        if mid:
            reason, ok = QInputDialog.getText(self, "Write Off", "Reason (cannot be repaired):")
            if ok and W.confirm(self, "Remove these units from stock permanently?"):
                maintenance.write_off(self.db, mid, reason)
                self.refresh()

    @W.safe
    def resolve(self, outcome):
        lid = self.losses.current_data()
        if not lid:
            W.info(self, "Select a missing item first.")
            return
        notes, ok = QInputDialog.getText(self, outcome, "Notes:")
        if ok and W.confirm(self, f"Mark as {outcome}?"):
            maintenance.resolve_loss(self.db, lid, outcome, notes)
            self.refresh()
