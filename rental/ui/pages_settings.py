"""Settings: company, durations, late fees, printing, currency, backup & restore, users, password, licence."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..config import APP_NAME, APP_VERSION, DEVELOPED_BY, DEVELOPER_EMAIL, DEVELOPER_PHONE
from ..services import auth, backup, inventory, licensing, settings
from ..services.common import ROLE_LABELS, ROLES, ServiceError, can, show_dt
from . import printing
from . import widgets as W


def _scroll(widget):
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QScrollArea.Shape.NoFrame)
    s.setWidget(widget)
    return s


class SettingsPage(W.Page):
    def __init__(self, main):
        super().__init__(main, "Settings")
        self.tabs = QTabWidget()
        admin = can(self.db, "settings")
        if admin:
            self.tabs.addTab(_scroll(self._company()), "Company")
            self.tabs.addTab(self._durations(), "Rental Durations")
            self.tabs.addTab(_scroll(self._late()), "Late Fees")
            self.tabs.addTab(_scroll(self._printing()), "Invoice && Printing")
            self.tabs.addTab(_scroll(self._general()), "Currency && Date")
        if can(self.db, "backup"):
            self.tabs.addTab(self._backup(), "Backup && Restore")
        if can(self.db, "users"):
            self.tabs.addTab(self._users(), "Users")
        self.tabs.addTab(_scroll(self._password()), "Change Password")
        self.tabs.addTab(_scroll(self._about()), "License && About")
        self.outer.addWidget(self.tabs, 1)

    # ---------------- company ----------------
    def _company(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        c = auth.company(self.db)
        g = QGroupBox("Company Information (shown on agreements, receipts and reports)")
        f = QFormLayout(g)
        self.c_name, self.c_owner, self.c_mobile = QLineEdit(c["name"]), QLineEdit(c["owner_name"]), QLineEdit(c["mobile"])
        self.c_address = QPlainTextEdit(c["address"])
        self.c_address.setFixedHeight(60)
        self.c_email = QLineEdit(c["email"])
        uid = QLineEdit(c["company_uid"])
        uid.setReadOnly(True)
        uid_row = QHBoxLayout()
        uid_row.addWidget(uid, 1)
        uid_row.addWidget(W.button("Copy", lambda: QApplication.clipboard().setText(c["company_uid"]), "secondary"))
        f.addRow("Company ID", uid_row)
        f.addRow("", W.label(f"Permanent ID, created at registration on {show_dt(c['registered_at'])}. It never changes.",
                             "subtitle"))
        f.addRow("Company Name *", self.c_name)
        f.addRow("Owner Name *", self.c_owner)
        f.addRow("Mobile Number *", self.c_mobile)
        f.addRow("Address *", self.c_address)
        f.addRow("Email", self.c_email)
        self.logo_new, self.logo_remove = None, False
        self.logo_lab = QLabel("No logo")
        self.logo_lab.setFixedSize(160, 80)
        self.logo_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_lab.setStyleSheet("border: 1px dashed #C5CFDD; border-radius: 6px; background: white;")
        lf = auth.logo_file(self.db)
        if lf:
            self._show_logo(str(lf))
        row = QHBoxLayout()
        row.addWidget(self.logo_lab)
        row.addWidget(W.button("Change Logo...", self._pick_logo, "secondary"))
        row.addWidget(W.button("Remove Logo", self._remove_logo, "secondary"))
        row.addStretch(1)
        f.addRow("Company Logo", row)
        lay.addWidget(g)
        lay.addLayout(W.hbox(None, W.button("Save Company Information", self._save_company)))
        lay.addStretch(1)
        return w

    def _show_logo(self, path):
        pm = QPixmap(path)
        if not pm.isNull():
            self.logo_lab.setPixmap(pm.scaled(156, 76, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))

    def _pick_logo(self):
        p, _ = QFileDialog.getOpenFileName(self, "Company Logo", "", "Pictures (*.png *.jpg *.jpeg *.bmp)")
        if p:
            self.logo_new, self.logo_remove = p, False
            self._show_logo(p)

    def _remove_logo(self):
        self.logo_new, self.logo_remove = None, True
        self.logo_lab.clear()
        self.logo_lab.setText("No logo")

    @W.safe
    def _save_company(self):
        auth.update_company(self.db, self.c_name.text(), self.c_owner.text(), self.c_mobile.text(),
                            self.c_address.toPlainText(), self.c_email.text(), self.logo_new, self.logo_remove)
        self.main.refresh_header()
        W.info(self, "Company information saved.")

    # ---------------- durations ----------------
    def _durations(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(W.label("Duration types used for rental pricing. The price of each duration is set per item in "
                              "Inventory - nothing is predefined.", "subtitle", wrap=True))
        self.t_types = W.Table([("Name", "text"), ("Length of one period", "text"), ("Custom", "text"),
                                ("Active", "text")])
        lay.addWidget(self.t_types, 1)
        g = QGroupBox("Add / Edit Duration Type")
        f = QFormLayout(g)
        self.dt_name = QLineEdit()
        self.dt_value = QSpinBox()
        self.dt_value.setRange(1, 100000)
        self.dt_unit = W.combo([("Minutes", 1), ("Hours", 60), ("Days", 1440), ("Weeks", 10080), ("Months (30 days)", 43200)],
                               60)
        self.dt_custom = QCheckBox("Custom (operator enters the return time and price)")
        row = QHBoxLayout()
        row.addWidget(self.dt_value)
        row.addWidget(self.dt_unit)
        row.addStretch(1)
        f.addRow("Name", self.dt_name)
        f.addRow("One period =", row)
        f.addRow("", self.dt_custom)
        lay.addWidget(g)
        lay.addLayout(W.hbox(W.button("Add New", lambda: self._save_type(False), "success"),
                             W.button("Save Changes to Selected", lambda: self._save_type(True), "secondary"),
                             W.button("Remove Selected", self._remove_type, "remove"), None))
        self.t_types.itemSelectionChanged.connect(self._type_selected)
        self._load_types()
        return w

    def _load_types(self):
        from .pages_inventory import _period_text
        ts = inventory.rate_types(self.db, active_only=False)
        self.t_types.fill([[t["name"], "-" if t["is_custom"] else _period_text(t["unit_minutes"]),
                            "Yes" if t["is_custom"] else "", "Yes" if t["active"] else "Hidden"] for t in ts],
                          [t["id"] for t in ts])

    def _type_selected(self):
        tid = self.t_types.current_data()
        if not tid:
            return
        t = self.db.one("SELECT * FROM rental_rate_types WHERE id=?", (tid,))
        self.dt_name.setText(t["name"])
        self.dt_custom.setChecked(bool(t["is_custom"]))
        m = t["unit_minutes"] or 60
        for unit in (43200, 10080, 1440, 60, 1):
            if m % unit == 0:
                W.set_combo(self.dt_unit, unit)
                self.dt_value.setValue(m // unit)
                break

    @W.safe
    def _save_type(self, edit):
        tid = self.t_types.current_data() if edit else None
        if edit and not tid:
            raise ServiceError("Select the duration type to change.")
        active = True
        inventory.save_rate_type(self.db, self.dt_name.text(), self.dt_value.value() * self.dt_unit.currentData(),
                                 self.dt_custom.isChecked(), tid, active)
        self._load_types()

    @W.safe
    def _remove_type(self):
        tid = self.t_types.current_data()
        if tid and W.confirm(self, "Remove this duration type? If rentals already used it, it is only hidden."):
            inventory.remove_rate_type(self.db, tid)
            self._load_types()

    # ---------------- late fees ----------------
    def _late(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("General Late Return Rule (an item can have its own rule in Inventory)")
        f = QFormLayout(g)
        self.l_mode = W.combo([(v, k) for k, v in settings.LATE_FEE_MODES.items()], settings.get(self.db, "late_fee_mode"))
        self.l_amount = W.MoneyEdit(settings.get_int(self.db, "late_fee_amount"))
        self.l_grace = QSpinBox()
        self.l_grace.setRange(0, 100000)
        self.l_grace.setSuffix(" minutes")
        self.l_grace.setValue(settings.get_int(self.db, "late_grace_minutes"))
        f.addRow("Rule", self.l_mode)
        f.addRow("Amount per hour / day (per unit)", self.l_amount)
        f.addRow("Grace period", self.l_grace)
        lay.addWidget(g)
        lay.addWidget(W.label("Examples: 'Charge extra periods at the item's rental rate' - a drill rented per day and "
                              "returned 1 day 3 hours late is charged 2 extra days. Within the grace period nothing is "
                              "charged. The suggested late charge can still be changed on the return screen.",
                              "subtitle", wrap=True))
        lay.addLayout(W.hbox(None, W.button("Save Late Fee Settings", self._save_late)))
        lay.addStretch(1)
        return w

    @W.safe
    def _save_late(self):
        settings.set_many(self.db, {"late_fee_mode": self.l_mode.currentData(), "late_fee_amount": self.l_amount.paisa(),
                                    "late_grace_minutes": self.l_grace.value()})
        W.info(self, "Saved.")

    # ---------------- printing ----------------
    def _printing(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("Receipts and Printer")
        f = QFormLayout(g)
        self.p_size = W.combo([("A4 page", "A4"), ("Thermal roll", "Thermal")], settings.get(self.db, "receipt_size"))
        self.p_width = W.combo([("80 mm", "80"), ("58 mm", "58")], settings.get(self.db, "thermal_width_mm"))
        self.p_printer = W.combo([("Open in PDF viewer (choose printer there)", "")] +
                                 [(p, p) for p in printing.list_printers()], settings.get(self.db, "printer_name"))
        self.p_after = QCheckBox("Ask to print the agreement after saving a rental")
        self.p_after.setChecked(settings.get_bool(self.db, "print_agreement_after_rental"))
        f.addRow("Receipt format", self.p_size)
        f.addRow("Thermal paper width", self.p_width)
        f.addRow("Printer", self.p_printer)
        f.addRow("", self.p_after)
        lay.addWidget(g)
        g2 = QGroupBox("Invoice Settings")
        f2 = QFormLayout(g2)
        self.p_footer = QLineEdit(settings.get(self.db, "invoice_footer"))
        self.p_terms = QPlainTextEdit(settings.get(self.db, "terms"))
        self.p_terms.setMinimumHeight(200)
        f2.addRow("Footer message", self.p_footer)
        f2.addRow("Rental terms and conditions", self.p_terms)
        lay.addWidget(g2)
        lay.addLayout(W.hbox(None, W.button("Save Printing Settings", self._save_printing)))
        lay.addStretch(1)
        return w

    @W.safe
    def _save_printing(self):
        settings.set_many(self.db, {"receipt_size": self.p_size.currentData(), "thermal_width_mm": self.p_width.currentData(),
                                    "printer_name": self.p_printer.currentData() or "",
                                    "print_agreement_after_rental": "1" if self.p_after.isChecked() else "0",
                                    "invoice_footer": self.p_footer.text(), "terms": self.p_terms.toPlainText()})
        W.info(self, "Saved.")

    # ---------------- general ----------------
    def _general(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("Currency")
        f = QFormLayout(g)
        self.g_sym = QLineEdit(settings.get(self.db, "currency_symbol"))
        self.g_code = QLineEdit(settings.get(self.db, "currency_code"))
        f.addRow("Currency symbol", self.g_sym)
        f.addRow("Currency code", self.g_code)
        lay.addWidget(g)
        g2 = QGroupBox("Date and Time")
        f2 = QFormLayout(g2)
        f2.addRow("Date format", QLabel("dd-mm-yyyy (e.g. 31-12-2026)"))
        f2.addRow("Time format", QLabel("12-hour (e.g. 05:30 PM)"))
        f2.addRow("", W.label("Dates and times come from the Windows clock. Keep the computer date correct.",
                              "subtitle", wrap=True))
        lay.addWidget(g2)
        lay.addLayout(W.hbox(None, W.button("Save", self._save_general)))
        lay.addStretch(1)
        return w

    @W.safe
    def _save_general(self):
        sym = self.g_sym.text().strip() or "Rs."
        settings.set_many(self.db, {"currency_symbol": sym, "currency_code": self.g_code.text().strip() or "PKR"})
        W.info(self, "Saved.")

    # ---------------- backup ----------------
    def _backup(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("Backup")
        f = QFormLayout(g)
        self.b_dir = QLineEdit(str(backup.default_folder(self.db)))
        self.b_dir.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.b_dir, 1)
        row.addWidget(W.button("Change...", self._backup_dir, "secondary"))
        self.b_auto = QCheckBox("Automatic backup once a day (when the program opens and closes)")
        self.b_auto.setChecked(settings.get_bool(self.db, "auto_backup"))
        self.b_keep = QSpinBox()
        self.b_keep.setRange(1, 365)
        self.b_keep.setValue(settings.get_int(self.db, "backup_keep") or 30)
        f.addRow("Backup location", row)
        f.addRow("", self.b_auto)
        f.addRow("Keep automatic backups", self.b_keep)
        lay.addWidget(g)
        lay.addWidget(W.label("Tip: choose a USB drive or another drive as the backup location, so a hard-disk problem "
                              "does not take your backups too.", "subtitle", wrap=True))
        lay.addLayout(W.hbox(W.button("Save Backup Settings", self._save_backup_settings, "secondary"), None,
                             W.button("Backup Now", self._backup_now, "success"),
                             W.button("Restore from Backup...", self._restore, "remove")))
        self.t_backups = W.Table([("Backup File", "text"), ("Date and Time", "dt"), ("Size (KB)", "int")])
        lay.addWidget(self.t_backups, 1)
        lay.addLayout(W.hbox(W.button("Check Selected Backup", self._validate_sel, "secondary"), None))
        self._load_backups()
        return w

    def _load_backups(self):
        bs = backup.list_backups(self.db)
        self.t_backups.fill([[b["name"], b["modified"], b["size"] // 1024] for b in bs], [b["path"] for b in bs])

    def _backup_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Backup location", self.b_dir.text())
        if d:
            self.b_dir.setText(d)

    @W.safe
    def _save_backup_settings(self):
        settings.set_many(self.db, {"backup_dir": self.b_dir.text(), "auto_backup": "1" if self.b_auto.isChecked() else "0",
                                    "backup_keep": self.b_keep.value()})
        self._load_backups()
        W.info(self, "Saved.")

    @W.safe
    def _backup_now(self):
        settings.set_many(self.db, {"backup_dir": self.b_dir.text()})
        path = W.busy(backup.create_backup)(self.db)
        self._load_backups()
        W.info(self, f"Backup created and checked:\n{path}")

    @W.safe
    def _validate_sel(self):
        p = self.t_backups.current_data()
        if p:
            m = backup.validate_backup(p)
            W.info(self, self._describe(m, p), "Backup is OK")

    @staticmethod
    def _describe(m, path):
        c = m.get("counts", {})
        return (f"File: {path}\nCompany: {m.get('company_name')}\nCompany ID: {m.get('company_uid')}\n"
                f"Made: {m.get('created_at')} (version {m.get('app_version')})\n\n"
                f"Customers {c.get('customers')}, Items {c.get('inventory_items')}, Rentals {c.get('rentals')}, "
                f"Sales {c.get('sales')}, Payments {c.get('payments')}")

    @W.safe
    def _restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose backup", str(backup.default_folder(self.db)),
                                              "Backup files (*.bnrbak)")
        if not path:
            return
        m = backup.validate_backup(path)
        if not W.confirm(self, "RESTORE THIS BACKUP?\n\n" + self._describe(m, path) +
                         "\n\nALL CURRENT DATA WILL BE REPLACED by this backup. A safety copy of the current data is "
                         "made first. The program will close after restoring.", "Restore backup"):
            return
        if not W.confirm(self, "Are you completely sure? This cannot be undone from inside the program.",
                         "Final confirmation"):
            return
        data_dir = self.db.data_dir
        self.db.close()
        result = backup.restore_backup(data_dir, path, confirmed=True)
        W.info(self, f"Backup restored.\nSafety copy of the old data:\n{result.get('safety_copy')}\n\n"
                     "The program will now close. Please open it again.")
        self.main._restored = True
        QApplication.quit()

    # ---------------- users ----------------
    def _users(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.t_users = W.Table([("Username", "text"), ("Full Name", "text"), ("Role", "text"), ("Active", "text"),
                                ("Created", "dt")])
        lay.addWidget(self.t_users, 1)
        g = QGroupBox("Add / Edit User")
        f = QFormLayout(g)
        self.u_name, self.u_full, self.u_pw = QLineEdit(), QLineEdit(), QLineEdit()
        self.u_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.u_role = W.combo([(ROLE_LABELS[r], r) for r in ROLES], "operator")
        self.u_active = QCheckBox("Active")
        self.u_active.setChecked(True)
        f.addRow("Username", self.u_name)
        f.addRow("Full Name", self.u_full)
        f.addRow("Role", self.u_role)
        f.addRow("Password", self.u_pw)
        f.addRow("", self.u_active)
        f.addRow("", W.label("Administrator: everything.  Manager: everything except Settings and Users.  "
                             "Operator: rentals, returns, sales, customers and payments only.", "subtitle", wrap=True))
        lay.addWidget(g)
        lay.addLayout(W.hbox(W.button("Add User", self._add_user, "success"),
                             W.button("Save Changes to Selected", self._edit_user, "secondary"),
                             W.button("Reset Password of Selected", self._reset_pw, "secondary"), None))
        self.t_users.itemSelectionChanged.connect(self._user_selected)
        self._load_users()
        return w

    def _load_users(self):
        us = auth.list_users(self.db)
        self.t_users.fill([[u["username"], u["full_name"], ROLE_LABELS[u["role"]], "Yes" if u["active"] else "No",
                            u["created_at"]] for u in us], [u["id"] for u in us])

    def _user_selected(self):
        uid = self.t_users.current_data()
        if uid:
            u = self.db.one("SELECT * FROM users WHERE id=?", (uid,))
            self.u_name.setText(u["username"])
            self.u_full.setText(u["full_name"])
            W.set_combo(self.u_role, u["role"])
            self.u_active.setChecked(bool(u["active"]))

    @W.safe
    def _add_user(self):
        auth.add_user(self.db, self.u_name.text(), self.u_full.text(), self.u_role.currentData(), self.u_pw.text())
        self.u_pw.clear()
        self._load_users()

    @W.safe
    def _edit_user(self):
        uid = self.t_users.current_data()
        if uid:
            auth.update_user(self.db, uid, self.u_full.text(), self.u_role.currentData(), self.u_active.isChecked())
            self._load_users()

    @W.safe
    def _reset_pw(self):
        uid = self.t_users.current_data()
        if uid:
            auth.reset_password(self.db, uid, self.u_pw.text())
            self.u_pw.clear()
            W.info(self, "Password changed.")

    # ---------------- password ----------------
    def _password(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox(f"Change your password ({(self.db.user or {}).get('username', '')})")
        f = QFormLayout(g)
        self.pw_old, self.pw_new, self.pw_new2 = QLineEdit(), QLineEdit(), QLineEdit()
        for x in (self.pw_old, self.pw_new, self.pw_new2):
            x.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Current Password", self.pw_old)
        f.addRow("New Password", self.pw_new)
        f.addRow("Confirm New Password", self.pw_new2)
        lay.addWidget(g)
        lay.addLayout(W.hbox(None, W.button("Change Password", self._change_pw)))
        lay.addStretch(1)
        return w

    @W.safe
    def _change_pw(self):
        auth.change_password(self.db, self.pw_old.text(), self.pw_new.text(), self.pw_new2.text())
        for x in (self.pw_old, self.pw_new, self.pw_new2):
            x.clear()
        W.info(self, "Your password has been changed.")

    # ---------------- licence & about ----------------
    def _about(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("License")
        f = QFormLayout(g)
        st = licensing.overall(self.main.data_dir)
        self.lic_label = QLabel(st["label"])
        self.lic_label.setStyleSheet("font-weight: 800;")
        code = licensing.machine_code()
        row = QHBoxLayout()
        mc = QLineEdit(code)
        mc.setReadOnly(True)
        row.addWidget(mc, 1)
        row.addWidget(W.button("Copy", lambda: QApplication.clipboard().setText(code), "secondary"))
        f.addRow("Status", self.lic_label)
        f.addRow("Machine Code", row)
        f.addRow("", W.button("Enter License Key...", self._activate))
        lay.addWidget(g)
        g2 = QGroupBox("About")
        f2 = QFormLayout(g2)
        f2.addRow("Software", QLabel(f"{APP_NAME}  version {APP_VERSION}"))
        f2.addRow("Developer", QLabel(f"{DEVELOPED_BY}  -  {DEVELOPER_PHONE}  -  {DEVELOPER_EMAIL}"))
        f2.addRow("Data folder", QLabel(str(self.main.data_dir)))
        f2.addRow("Database version", QLabel(str(self.db.schema_version())))
        lay.addWidget(g2)
        lay.addLayout(W.hbox(W.button("Open Data Folder", lambda: printing.open_file(self.main.data_dir), "secondary"),
                             W.button("Check Data (stock integrity)", self._check, "secondary"), None))
        lay.addStretch(1)
        return w

    def _activate(self):
        from .activation import ActivationDialog
        ActivationDialog(self.main.data_dir, "", self, from_settings=True).exec()
        self.lic_label.setText(licensing.overall(self.main.data_dir)["label"])
        self.main.refresh_header()

    def _check(self):
        problems = inventory.stock_check(self.db)
        integ = self.db.value("PRAGMA integrity_check")
        if not problems and integ == "ok":
            W.info(self, "Database is healthy. Every item's stock matches its full movement history.")
        else:
            W.error(self, "Problems found:\n" + "\n".join(problems[:30] + ([] if integ == "ok" else [integ])))

