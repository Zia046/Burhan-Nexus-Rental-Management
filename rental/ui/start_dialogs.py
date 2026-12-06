"""First-time Company Registration and the Login window."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QVBoxLayout)

from ..config import APP_NAME, APP_VERSION, DEVELOPED_BY, DEVELOPER_PHONE
from ..services import auth
from ..services.common import ServiceError
from . import widgets as W


def _brand_header(subtitle):
    box = QVBoxLayout()
    box.setSpacing(2)
    row = QHBoxLayout()
    a = QLabel("BURHAN")
    a.setStyleSheet("font-size: 26px; font-weight: 900; color: #1F5FD6;")
    b = QLabel("NEXUS")
    b.setStyleSheet("font-size: 26px; font-weight: 900; color: #D32F3A;")
    c = QLabel("Rental Management")
    c.setStyleSheet("font-size: 20px; font-weight: 700; color: #14213D; padding-left: 8px;")
    row.addWidget(a)
    row.addWidget(b)
    row.addWidget(c)
    row.addStretch(1)
    box.addLayout(row)
    s = QLabel(subtitle)
    s.setObjectName("subtitle")
    s.setWordWrap(True)
    box.addWidget(s)
    return box


class RegistrationDialog(QDialog):
    """Shown on the very first start. Nothing else can be used until it is completed."""

    def __init__(self, data_dir, parent=None):
        super().__init__(parent)
        self.data_dir = data_dir
        self.db = None
        self.logo_path = ""
        self.setWindowTitle(f"{APP_NAME} - Company Registration")
        self.resize(720, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 18)
        lay.setSpacing(10)
        lay.addLayout(_brand_header("Welcome! Register your company once to start. These details appear on "
                                    "agreements, receipts and reports, and can be changed later in Settings."))
        g = QGroupBox("Company Information")
        f = QFormLayout(g)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.name = QLineEdit()
        self.owner = QLineEdit()
        self.mobile = QLineEdit()
        self.mobile.setPlaceholderText("03xxxxxxxxx")
        self.address = QPlainTextEdit()
        self.address.setFixedHeight(60)
        self.email = QLineEdit()
        self.email.setPlaceholderText("optional")
        f.addRow("Company Name *", self.name)
        f.addRow("Owner Name *", self.owner)
        f.addRow("Mobile Number *", self.mobile)
        f.addRow("Address *", self.address)
        f.addRow("Email", self.email)
        logo_row = QHBoxLayout()
        self.logo_preview = QLabel("No logo")
        self.logo_preview.setFixedSize(120, 60)
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setStyleSheet("border: 1px dashed #C5CFDD; border-radius: 6px; background: white;")
        logo_row.addWidget(self.logo_preview)
        logo_row.addWidget(W.button("Choose Logo...", self.choose_logo, "secondary"))
        logo_row.addWidget(W.button("Remove", self.clear_logo, "secondary"))
        logo_row.addStretch(1)
        f.addRow("Company Logo", logo_row)
        lay.addWidget(g)
        g2 = QGroupBox("Administrator Login")
        f2 = QFormLayout(g2)
        f2.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.user = QLineEdit("admin")
        self.pw1 = QLineEdit()
        self.pw1.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        f2.addRow("Username *", self.user)
        f2.addRow("Password *", self.pw1)
        f2.addRow("Confirm Password *", self.pw2)
        f2.addRow("", W.label("At least 6 characters. Keep it safe - it protects your business data.", "subtitle"))
        lay.addWidget(g2)
        self.err = W.label("", "error", wrap=True)
        lay.addWidget(self.err)
        lay.addStretch(1)
        foot = QHBoxLayout()
        foot.addWidget(W.label(f"{DEVELOPED_BY} - {DEVELOPER_PHONE}   |   Version {APP_VERSION}", "subtitle"))
        foot.addStretch(1)
        foot.addWidget(W.button("Exit", self.reject, "secondary"))
        self.save_btn = W.button("Register Company", self.register)
        self.save_btn.setDefault(True)
        foot.addWidget(self.save_btn)
        lay.addLayout(foot)

    def choose_logo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Company Logo", "", "Pictures (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.logo_path = path
            pm = QPixmap(path)
            if not pm.isNull():
                self.logo_preview.setPixmap(pm.scaled(116, 56, Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation))

    def clear_logo(self):
        self.logo_path = ""
        self.logo_preview.clear()
        self.logo_preview.setText("No logo")

    def register(self):
        try:
            self.db = auth.register(self.data_dir, self.name.text(), self.owner.text(), self.mobile.text(),
                                    self.address.toPlainText(), self.email.text(), self.logo_path or None,
                                    self.user.text(), self.pw1.text(), self.pw2.text())
        except ServiceError as exc:
            self.err.setText(str(exc))
            return
        c = auth.company(self.db)
        W.info(self, f"Your company is registered.\n\nCompany ID:\n{c['company_uid']}\n\n"
                     "Now log in with the administrator username and password.", APP_NAME)
        self.accept()


class LoginDialog(QDialog):
    def __init__(self, data_dir, parent=None):
        super().__init__(parent)
        self.data_dir = data_dir
        self.db = None
        self.setWindowTitle(f"{APP_NAME} - Login")
        self.resize(480, 330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 20)
        lay.setSpacing(10)
        try:
            from ..db import open_db
            d = open_db(data_dir)
            company = auth.company(d)["name"]
            d.close()
        except Exception:
            company = ""
        lay.addLayout(_brand_header(company))
        f = QFormLayout()
        self.user = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Username", self.user)
        f.addRow("Password", self.pw)
        lay.addLayout(f)
        self.err = W.label("", "error", wrap=True)
        lay.addWidget(self.err)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(W.label(DEVELOPED_BY, "subtitle"))
        row.addStretch(1)
        row.addWidget(W.button("Exit", self.reject, "secondary"))
        go = W.button("Login", self.login)
        go.setDefault(True)
        row.addWidget(go)
        lay.addLayout(row)
        self.user.setFocus()
        self.pw.returnPressed.connect(self.login)

    def login(self):
        try:
            self.db = auth.login(self.data_dir, self.user.text(), self.pw.text())
        except ServiceError as exc:
            self.err.setText(str(exc))
            self.pw.clear()
            return
        self.accept()
